from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from pydantic import JsonValue

from kaleido.ports.journal import JournalFilter
from kaleido_sdk import (
    Action,
    ColorGrid,
    DataRequest,
    Document,
    Event,
    Execution,
    FieldValue,
    Guard,
    Manifest,
    Origin,
    Resource,
    TableData,
    Template,
)

Fields = Mapping[str, Mapping[str, FieldValue]]
Sanitize = Callable[[JsonValue], JsonValue]


@dataclass(frozen=True)
class Publication:
    fields: Fields
    installation_ref: str
    epoch: str
    sequence: int
    received: datetime
    published_at: Mapping[str, datetime] = field(default_factory=dict)
    full_snapshot: bool = False
    contract_sequences: Mapping[str, int] = field(default_factory=dict)
    registry_revision: int | None = None
    types: Mapping[str, str] = field(default_factory=dict)
    display_names: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Arrival:
    """One row of a Prisma event stream, not yet reduced to what a plugin declared."""

    sequence: int
    event_id: str
    occurred_at: datetime
    valid_until: datetime
    row: Document


@dataclass(frozen=True)
class Channel:
    """One bound lamp. The target stays in the core, only `observation` leaves it."""

    target: str = field(repr=False)
    binding_ref: str
    # Changes with every Prisma revision of the lamp, even for the same target.
    revision: str
    # None while the lamp is unreachable. The binding itself remains.
    observation: Resource | None = None


@dataclass(frozen=True)
class Device:
    """A lamp or cover as a selection list knows it. Nothing is sent on this basis."""

    target: str | None = field(default=None, repr=False)
    name: str | None = None


class Resolver(Protocol):
    def follow(self, publication: Publication, resources: Iterable[str]) -> None: ...
    def describe(
        self, publication: Publication, resources: Iterable[str]
    ) -> tuple[dict[str, Device], int]:
        """What is known for a list, and how many answers are still missing."""
        ...

    def channel(
        self, publication: Publication, resource: str, template: Template
    ) -> Channel | None: ...
    def resolve(self, fields: Fields, resource: str) -> str | None: ...
    def reference(self, resource: str, target: str) -> str:
        """A stable, irreversible name of a binding for plugins and the journal."""
        ...


@dataclass(frozen=True)
class Receipt:
    execution: Execution
    reason: str | None = None
    context_id: str | None = None
    sent_at: str | None = None
    acknowledged_at: str | None = None


@dataclass(frozen=True)
class Registration:
    status: Origin
    reasons: tuple[str, ...] = ()


class HomeAssistant(Protocol):
    @property
    def ready(self) -> bool: ...

    @property
    def generation(self) -> int: ...

    def members(self, entity: str) -> frozenset[str] | None: ...

    def confirms(self, entity: str, power: bool, at: datetime) -> bool: ...

    def allows(self, service: str, entity: str | None) -> bool: ...

    async def call(
        self, action: Action, entity: str | None, valid: Callable[[], bool]
    ) -> Receipt: ...

    async def register(
        self, context_id: str, producer_id: str, lifetime_s: int
    ) -> Registration: ...


class SettingsStore(Protocol):
    async def read_links(self, plugin: str) -> tuple[int, dict[str, str]]: ...

    async def write_links(
        self, plugin: str, expected: int, choices: dict[str, str]
    ) -> int | None: ...

    def public_parameters(self, value: Document) -> bool: ...

    async def read_settings(self, plugin: str) -> tuple[int, int, Document] | None: ...

    async def write_settings(
        self,
        plugin: str,
        expected: int,
        schema_version: int,
        configuration: Document,
        *,
        baseline: Document | None = None,
        actor: str = "ui",
    ) -> int | None: ...

    async def settings_revisions(self, plugin: str) -> list[int]: ...

    async def read_settings_revision(
        self, plugin: str, revision: int
    ) -> tuple[int, Document] | None: ...

    async def settings_receipt(self, plugin: str, revision: int) -> int | None: ...


class Storage(Protocol):
    def atomic(self) -> AbstractAsyncContextManager[None]: ...

    async def prepare(
        self, manifest: Manifest, migrations: Mapping[str, str]
    ) -> Document: ...

    async def sequence_grids(
        self, manifest: Manifest, query: DataRequest
    ) -> dict[str, ColorGrid]: ...
    async def preview(
        self, manifest: Manifest, key: str, revision: int, position: int
    ) -> str: ...
    async def data_page(
        self, manifest: Manifest, table: str, after: str, prefix: str, limit: int
    ) -> Document: ...
    async def sequences(
        self, manifest: Manifest, change: Document | None = None
    ) -> list[Document]: ...
    async def read_data(self, manifest: Manifest, query: DataRequest) -> TableData: ...

    async def write_data(self, manifest: Manifest, writes: TableData) -> None: ...

    async def evaluation(
        self, plugin: str, before: Document, after: Document, decision: Document | None
    ) -> None: ...

    async def active(self, plugin: str) -> bool: ...

    async def set_active(self, plugin: str, enabled: bool) -> None: ...

    async def append(self, kind: str, plugin: str, payload: Document) -> None: ...

    async def claim_request(
        self, plugin: str, resource: str, key: str, correlation: str
    ) -> bool: ...
    async def evidence(self, plugin: str) -> dict[str, Guard]: ...
    async def restart_actions(self, plugin: str) -> dict[str, Action]: ...
    async def set_evidence(self, plugin: str, resource: str, guard: Guard) -> None: ...
    async def reconcile(self, plugin: str, resource: str, attempt: str) -> None: ...
    async def close_events(self, plugin: str, session: str) -> None: ...
    async def event_status(
        self, plugin: str, epoch: str, key: str
    ) -> tuple[Event, str, str | None] | None: ...
    async def accept_event(self, plugin: str, session: str, event: Event) -> bool: ...
    async def finish_events(
        self,
        plugin: str,
        events: tuple[Event, ...],
        status: str,
        correlation: str | None,
    ) -> None: ...

    async def guarded(self, plugin: str) -> set[str]: ...

    async def protect(self, plugin: str, resource: str) -> bool: ...

    async def release(self, plugin: str, resource: str) -> None: ...

    async def reserve(self, plugin: str, action_id: str) -> bool: ...

    async def journal(
        self,
        limit: int,
        before: int | None = None,
        *,
        filters: JournalFilter | None = None,
    ) -> list[Document]: ...
