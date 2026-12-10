from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime

import aiohttp
from core_contracts_client import (
    AuthenticationError,
    CoreContractsClient,
    InstallationMismatch,
)
from pydantic import ValidationError

from kaleido.ports.interfaces import Fields, Publication
from kaleido_sdk import FieldValue

log = logging.getLogger(__name__)
ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")


class PrismaResolver:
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
    def __init__(self, url: str, token: str, installation_id: str) -> None:
        self.client = CoreContractsClient(url, token, installation_id)
        self.installation_ref = hashlib.sha256(installation_id.encode()).hexdigest()
        self.snapshot = False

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
            try:
                async with self.client:
                    async for event in self.client.subscribe():
                        kind = event.get("type")
                        if kind == "snapshot":
                            self.snapshot = self.client.publication_confirmed
                            delay = 1
                        elif (
                            kind == "service_state"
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
            except AuthenticationError, InstallationMismatch:
                log.warning("Prisma rejected authentication or installation identity")
                return
            except aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError:
                log.warning("Prisma connection unavailable")
            finally:
                self.snapshot = False
                publish(None)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    def publish(
        self, event: dict, publish: Callable[[Publication | None], None]
    ) -> None:
        fields: dict[str, dict[str, FieldValue]] = {}
        timestamps: dict[str, datetime] = {}
        try:
            for contract, envelope in event["contracts"].items():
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
                )
            )
        except AttributeError, KeyError, TypeError, ValueError:
            self.snapshot = False
            publish(None)
