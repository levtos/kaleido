"""Synthetic `resource.light` contracts in the shape Prisma 1.3.0 publishes.

`tests/prisma_channels_linux.py` checks the same resolver against real Prisma code.
"""

import asyncio
import copy
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from test_e0 import Memory

from kaleido.adapters.prisma import Identity, PrismaResolver, identity
from kaleido.ports.interfaces import Publication, Receipt, Registration
from kaleido_sdk import Execution, FieldValue, Origin
from kaleido_sdk.testing import published

UNKNOWN = FieldValue(status="unknown", quality="degraded")


def lamp(
    resource,
    power=True,
    *,
    revision=2,
    at=None,
    origin=None,
    observation=None,
    reachable=True,
    quality="healthy",
    **values,
):
    """Missing attribution is a published `unknown`, never a missing field."""
    at = at or datetime.now(UTC)
    state = {"power": power, **values}
    snapshot = {
        "resource": resource,
        "revision": revision,
        "fields": {
            key: {"at": at.isoformat(), "quality": "healthy", "status": "valid"}
            for key in state
        },
        **state,
    }
    observed = published(at.isoformat()) if observation else UNKNOWN
    return {
        "resource_id": published(resource),
        "binding_revision": published(str(revision)),
        "reachable": published(reachable),
        "snapshot": published(snapshot).model_copy(update={"quality": quality})
        if reachable
        else UNKNOWN,
        "value": published(power) if reachable else UNKNOWN,
        "origin": published(origin) if origin else UNKNOWN,
        "producer_id": UNKNOWN,
        "observed_at": observed,
        "observation_id": published(observation) if observation else UNKNOWN,
    }


def lamps(rows, sequence=1, *, epoch="epoch-a", registry=2, extra=None):
    return Publication(
        {**rows, **(extra or {})},
        "synthetic-source-ref",
        epoch,
        sequence,
        datetime.now(UTC),
        registry_revision=registry,
    )


class Bound:
    """Answers immediately for every followed lamp, like a completed round."""

    def __init__(self, targets):
        self.targets = targets
        self.wanted = {}

    def follow(self, publication, resources):
        self.wanted = {r: identity(publication, r) for r in resources}

    def get(self, resource, wanted: Identity):
        if self.wanted.get(resource) != wanted:
            return None
        return self.targets.get(resource)


def resolver(targets):
    return PrismaResolver("synthetic-installation", Bound(targets))


class Store(Memory):
    """Memory storage with the guard, request and event semantics of PostgreSQL."""

    def __init__(self):
        super().__init__()
        self.proofs = {}
        self.requests = set()
        self.events = {}

    @asynccontextmanager
    async def atomic(self):
        saved = copy.deepcopy((self.proofs, self.requests, self.events))
        try:
            async with super().atomic():
                yield
        except BaseException:
            self.proofs, self.requests, self.events = saved
            raise

    async def evidence(self, plugin):
        return {r: g for (name, r), g in self.proofs.items() if name == plugin}

    async def set_evidence(self, plugin, resource, guard):
        self.proofs[plugin, resource] = guard

    async def release(self, plugin, resource):
        await super().release(plugin, resource)
        self.proofs.pop((plugin, resource), None)

    async def reconcile(self, plugin, resource, attempt):
        assert self.proofs[plugin, resource].attempt_id == attempt
        await self.release(plugin, resource)

    async def claim_request(self, plugin, resource, key, correlation):
        known = (plugin, resource, key) in self.requests
        self.requests.add((plugin, resource, key))
        return not known

    async def close_events(self, plugin, session):
        for key, row in self.events.items():
            if key[0] == plugin and row["session"] != session:
                if row["status"] == "pending":
                    row["status"] = "discarded"

    async def accept_event(self, plugin, session, event):
        key = (plugin, event.source, event.stream, event.epoch, event.event_id)
        if key in self.events:
            return False
        self.events[key] = {"session": session, "status": "pending", "event": event}
        return True

    async def finish_events(self, plugin, events, status, correlation):
        for item in events:
            row = self.events[
                plugin, item.source, item.stream, item.epoch, item.event_id
            ]
            if row["status"] != "pending":
                raise ValueError("Event already closed")
            row.update(status=status, correlation=correlation)


class Lights:
    """A transport that accepts lamps and records every handoff."""

    generation = 1
    ready = True
    outcome = Execution.SENT

    def __init__(self):
        self.calls = []
        self.release = asyncio.Event()
        self.release.set()

    def members(self, entity):
        return frozenset({entity})

    def allows(self, service, entity):
        return True

    def permits(self, action, entity):
        return True

    async def call(self, action, entity, valid):
        if not valid():
            return Receipt(Execution.SUPPRESSED)
        self.calls.append((entity, action.service))
        await self.release.wait()
        return Receipt(self.outcome, context_id=f"c{len(self.calls)}")

    async def register(self, *args):
        return Registration(Origin.ACCEPTED)
