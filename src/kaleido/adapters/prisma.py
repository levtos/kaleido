from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

import aiohttp
from core_contracts_client import (
    AuthenticationError,
    CoreContractsClient,
    InstallationMismatch,
)
from pydantic import JsonValue, ValidationError

from kaleido.ports.interfaces import Channel, Device, Fields, Publication
from kaleido_sdk import FieldValue, Resource, Template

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


class Targets(Protocol):
    def follow(self, publication: Publication, resources: Iterable[str]) -> None: ...
    def get(self, resource: str, wanted: Identity) -> str | None: ...
    def describe(
        self, publication: Publication, resources: Iterable[str]
    ) -> tuple[dict[str, Device], int]: ...


@dataclass(frozen=True)
class Identity:
    """A target answer is only evidence for exactly this lamp state."""

    epoch: str
    revision: str


def identity(publication: Publication, resource: str) -> Identity | None:
    row = publication.fields.get(resource, {})
    values = []
    for name in ("resource_id", "binding_revision"):
        item = row.get(name)
        if item is None or item.status != "valid" or item.quality != "healthy":
            return None
        values.append(item.value)
    if values[0] != resource or not isinstance(values[1], str) or not values[1]:
        return None
    return Identity(publication.epoch, values[1])


# Kaleido's logical channel fields and their source in `resource.light`.
CHANNEL_FIELDS = {
    "actual": "snapshot",
    "origin": "origin",
    "reachable": "reachable",
    "observed_at": "observed_at",
    "observation_id": "observation_id",
    "producer_id": "producer_id",
}


def measured(value: JsonValue, resource: str, revision: str) -> datetime | None:
    """The latest measurement of a snapshot that describes exactly this lamp."""
    if (
        not isinstance(value, dict)
        or value.get("resource") != resource
        or str(value.get("revision")) != revision
        or not isinstance(fields := value.get("fields"), dict)
    ):
        return None
    stamps = []
    for item in fields.values():
        at = item.get("at") if isinstance(item, dict) else None
        if isinstance(at, str):
            try:
                stamp = datetime.fromisoformat(at)
            except ValueError:
                return None
            if stamp.tzinfo is None:
                return None
            stamps.append(stamp.astimezone(UTC))
    return max(stamps, default=None)


def exposes(target: str, item: FieldValue) -> bool:
    """A logical name may end like its target, so match whole entity IDs only."""
    pattern = rf"(?<![a-z0-9_.]){re.escape(target)}(?![a-z0-9_])"
    return re.search(pattern, item.model_dump_json()) is not None


class PrismaResolver:
    def __init__(self, installation_id: str = "", targets: Targets | None = None):
        self._key = installation_id.encode()
        self.targets = targets
        # Lamps kept closed because their published fields would name the target.
        self.exposed: set[str] = set()

    def reference(self, resource: str, target: str) -> str:
        return hmac.new(
            self._key, f"{resource}\0{target}".encode(), hashlib.sha256
        ).hexdigest()

    def follow(self, publication: Publication, resources: Iterable[str]) -> None:
        wanted = set(resources)
        self.exposed &= wanted
        if self.targets:
            self.targets.follow(publication, wanted)

    def describe(
        self, publication: Publication, resources: Iterable[str]
    ) -> tuple[dict[str, Device], int]:
        return (
            self.targets.describe(publication, resources) if self.targets else ({}, 0)
        )

    def channel(
        self, publication: Publication, resource: str, template: Template
    ) -> Channel | None:
        lamp = identity(publication, resource)
        target = self.targets.get(resource, lamp) if self.targets and lamp else None
        if lamp is None or target is None:
            return None
        ref = self.reference(resource, target)
        bound = Channel(target, ref, lamp.revision)
        row = publication.fields[resource]
        actual = row.get("snapshot")
        if (
            actual is None
            or actual.status != "valid"
            or not {"actual", "origin"}.issubset(template.fields)
        ):
            return bound
        at = measured(actual.value, resource, lamp.revision)
        fields = {
            name: row[source]
            for name, source in CHANNEL_FIELDS.items()
            if name in template.fields and source in row
        }
        self.exposed.discard(resource)
        if at is None or "origin" not in fields:
            return bound
        if any(exposes(target, item) for item in fields.values()):
            self.exposed.add(resource)
            return bound
        observed = row.get("observation_id")
        proof = json.dumps(
            [ref, observed.value if observed else None, at.isoformat()], sort_keys=True
        )
        return replace(
            bound,
            observation=Resource(
                binding_ref=ref,
                observation_ref=hashlib.sha256(proof.encode()).hexdigest(),
                observed_at=at,
                fields=fields,
            ),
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
        self._names: dict[str, str] = {}
        self._names_key: tuple[str, int | None] | None = None
        self._names_task: asyncio.Task[None] | None = None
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

    async def _read_names(self, destination: dict[str, str]) -> None:
        # Metadata is optional and must never delay the confirmed stream.
        for delay in (0, 1, 5):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with self.client.session.get(
                    f"{self.client.base_url}/api/v1/contracts",
                    params={"display_names": "1"},
                    allow_redirects=False,
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    response.raise_for_status()
                    payload = await response.json()
                    if isinstance(payload, dict):
                        destination.update(
                            {
                                key: name.strip()
                                for key, row in payload.items()
                                if isinstance(row, dict)
                                and isinstance(name := row.get("display_name"), str)
                                and name.strip()
                            }
                        )
                    return
            except aiohttp.ClientError, OSError, ValueError, RuntimeError:
                continue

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
                            revision = event.get("registry_revision")
                            identity = (
                                self.epoch,
                                revision if type(revision) is int else None,
                            )
                            if kind == "snapshot" or identity != self._names_key:
                                if self._names_task:
                                    self._names_task.cancel()
                                self._names_key = identity
                                self._names = {}
                                self._names_task = asyncio.create_task(
                                    self._read_names(self._names)
                                )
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
                if self._names_task:
                    self._names_task.cancel()
                    await asyncio.gather(self._names_task, return_exceptions=True)
                    self._names_task = None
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
        types: dict[str, str] = {}
        revision = event.get("registry_revision")
        try:
            for contract, envelope in event["contracts"].items():
                if type(seq := envelope.get("publication_seq")) is int:
                    sequences[contract] = seq
                declared = envelope.get("type")
                if isinstance(declared, dict) and isinstance(
                    type_id := declared.get("id"), str
                ):
                    types[contract] = type_id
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
                    revision if type(revision) is int else None,
                    types,
                    self._names,
                )
            )
        except AttributeError, KeyError, TypeError, ValueError:
            self.snapshot = False
            publish(None)
