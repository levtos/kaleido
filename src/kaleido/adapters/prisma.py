from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from datetime import UTC, datetime
from enum import StrEnum

import aiohttp
from core_contracts_client import (
    AuthenticationError,
    CoreContractsClient,
    InstallationMismatch,
)
from pydantic import ValidationError

from kaleido.ports.interfaces import Fields, Publication
from kaleido_sdk import FieldValue, Record, Resource, Template

log = logging.getLogger(__name__)
ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
AUTH_RETRY_SECONDS = 60


class PrismaReason(StrEnum):
    UNREACHABLE = "address_unreachable"
    TOKEN_REJECTED = "token_rejected"
    INSTALLATION_MISMATCH = "installation_mismatch"
    CONNECTING = "connecting"
    PUBLICATION_UNCONFIRMED = "publication_unconfirmed"
    WAITING_SNAPSHOT = "waiting_snapshot"
    SNAPSHOT_CONFIRMED = "snapshot_confirmed"


class ObservedClient(CoreContractsClient):
    """Observe the pinned client's states without taking over its transport retries."""

    def __init__(
        self,
        url: str,
        token: str,
        installation_id: str,
        observe: Callable[[str, str], None],
    ) -> None:
        self._state = "disconnected"
        self._observe = observe
        super().__init__(url, token, installation_id)

    @property
    def connection_state(self) -> str:
        return self._state

    @connection_state.setter
    def connection_state(self, state: str) -> None:
        previous, self._state = self._state, state
        self._observe(previous, state)


class Binding(Record):
    """Atomic K8 envelope at the port. No inference from separate E0 fields."""

    entity_id: str
    observation: Resource


class PrismaResolver:
    def channel(
        self, fields: Fields, resource: str, template: Template
    ) -> tuple[str, Resource] | None:
        row = fields.get(resource, {}).get("resource_binding")
        if not row or row.status != "valid" or row.quality != "healthy":
            return None
        try:
            binding = Binding.model_validate(row.value)
        except ValidationError:
            return None
        data = binding.observation
        if (
            not ENTITY.fullmatch(binding.entity_id)
            or not {"actual", "origin"}.issubset(data.fields)
            or not {"actual", "origin"}.issubset(template.fields)
        ):
            return None
        return binding.entity_id, data.model_copy(
            update={
                "fields": {
                    k: data.fields[k] for k in template.fields if k in data.fields
                }
            }
        )

    def resolve(self, fields: Fields, resource: str) -> str | None:
        envelope = fields.get(resource, {}).get("entity_id")
        if (
            envelope
            and envelope.status == "valid"
            and envelope.quality == "healthy"
            and isinstance(envelope.value, str)
            and ENTITY.fullmatch(envelope.value)
        ):
            return envelope.value
        return None


class Prisma:
    def __init__(
        self,
        url: str,
        token: str,
        installation_id: str,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._reason: PrismaReason | None = None
        self.attempts = 0
        self.sleep = sleep
        self.client = ObservedClient(
            url, token, installation_id, self._connection_changed
        )
        self.installation_ref = hashlib.sha256(installation_id.encode()).hexdigest()
        self.generation = 0
        self.epoch = ""
        self.snapshot = False

    @property
    def reason(self) -> PrismaReason:
        if self._reason is None or (
            self._reason == PrismaReason.SNAPSHOT_CONFIRMED and not self.ready
        ):
            return PrismaReason.CONNECTING
        return self._reason

    def _report(self, reason: PrismaReason) -> None:
        if self._reason == reason:
            return
        self._reason = reason
        level = (
            logging.WARNING
            if reason
            in {
                PrismaReason.UNREACHABLE,
                PrismaReason.TOKEN_REJECTED,
                PrismaReason.INSTALLATION_MISMATCH,
                PrismaReason.PUBLICATION_UNCONFIRMED,
            }
            else logging.INFO
        )
        log.log(
            level,
            "prisma_connection_state",
            extra={"reason": reason, "attempts": self.attempts},
        )

    def _connection_changed(self, previous: str, state: str) -> None:
        if state == "connecting":
            if previous != "disconnected":
                self.attempts += 1
            if self._reason == PrismaReason.SNAPSHOT_CONFIRMED:
                self._report(PrismaReason.CONNECTING)
        elif state == "resyncing":
            self.snapshot = False
            if self._reason != PrismaReason.PUBLICATION_UNCONFIRMED:
                self._report(PrismaReason.WAITING_SNAPSHOT)
        elif state == "reconnecting":
            self.snapshot = False
            self._report(PrismaReason.CONNECTING)

    @property
    def ready(self) -> bool:
        return bool(
            self.snapshot
            and self.client.connection_state == "connected"
            and self.client.publication_confirmed
        )

    async def run(self, publish: Callable[[Publication | None], None]) -> None:
        delay = 1
        while True:
            self.attempts += 1
            if self._reason is None:
                self._report(PrismaReason.CONNECTING)
            retry = delay
            try:
                async with self.client, aclosing(self.client.subscribe()) as events:
                    async for event in events:
                        kind = event.get("type")
                        if kind == "snapshot":
                            self.generation += 1
                            self.epoch = event["epoch_id"]
                            self.snapshot = self.client.publication_confirmed
                            delay = 1
                            retry = delay
                        elif (
                            kind == "service_state"
                            and self.client.connection_state == "connected"
                            and self.client.publication_confirmed
                            and not self.snapshot
                        ):
                            # Recovery without a stream snapshot needs a fresh subscription.
                            break
                        if kind in {"snapshot", "delta"} and self.ready:
                            self.publish(event, publish)
                        elif not self.ready:
                            self.snapshot = False
                            publish(None)
                        if self.ready:
                            self._report(PrismaReason.SNAPSHOT_CONFIRMED)
                        elif kind in {"snapshot", "service_state"}:
                            self._report(
                                PrismaReason.WAITING_SNAPSHOT
                                if self.client.publication_confirmed
                                else PrismaReason.PUBLICATION_UNCONFIRMED
                            )
            except AuthenticationError:
                self._report(PrismaReason.TOKEN_REJECTED)
                retry = AUTH_RETRY_SECONDS
            except InstallationMismatch:
                self._report(PrismaReason.INSTALLATION_MISMATCH)
                retry = AUTH_RETRY_SECONDS
            except aiohttp.ClientError, OSError, ValueError, KeyError, TypeError:
                self._report(PrismaReason.UNREACHABLE)
            finally:
                self.snapshot = False
                publish(None)
            await self.sleep(retry)
            delay = min(delay * 2, 30)

    def publish(
        self, event: dict, publish: Callable[[Publication | None], None]
    ) -> None:
        fields: dict[str, dict[str, FieldValue]] = {}
        timestamps: dict[str, datetime] = {}
        sequences: dict[str, int] = {}
        try:
            for contract, envelope in event["contracts"].items():
                if type(seq := envelope.get("publication_seq")) is int:
                    sequences[contract] = seq
                published = envelope.get("published_at")
                if isinstance(published, str):
                    timestamps[contract] = datetime.fromisoformat(published)
                contract_fields = {}
                for name, value in envelope.get("fields", {}).items():
                    try:
                        contract_fields[name] = FieldValue.model_validate(value)
                    except ValidationError:
                        continue
                fields[contract] = contract_fields
            publish(
                Publication(
                    fields,
                    self.installation_ref,
                    event["epoch_id"],
                    event["publication_seq"],
                    datetime.now(UTC),
                    timestamps,
                    event["type"] == "snapshot",
                    sequences,
                )
            )
        except AttributeError, KeyError, TypeError, ValueError:
            self.snapshot = False
            publish(None)
