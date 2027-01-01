"""Portable, inert data contract for Kaleido plugins."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Literal, Protocol

from pydantic import (
    AfterValidator,
    AliasChoices,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

SDK_VERSION = "0.8.0"
LEGACY_VERSION = "0.1.0"
# Data tables and color sources arrived with this version and stay available.
TABLE_VERSIONS = {"0.4.0", "0.5.0", "0.6.0", "0.7.0", SDK_VERSION}
SUPPORTED = {LEGACY_VERSION, "0.2.0", "0.3.0", *TABLE_VERSIONS}
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")]
Service = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")]
Document = dict[str, JsonValue]
Revision = Annotated[int, Field(ge=1, strict=True)]
UtcInstant = Annotated[
    AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))
]
Version = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)?$",
        max_length=64,
    ),
]


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class PluginState(StrEnum):
    SETUP = "setup"
    ACTIVE = "active"
    PAUSED = "paused"
    FAULTED = "faulted"


class Execution(StrEnum):
    SENT = "sent"
    REJECTED = "rejected"
    UNKNOWN = "unknown_outcome"
    NO_AUTHORITY = "no_authority"
    PAUSED = "paused"
    SUPPRESSED = "suppressed"


class Origin(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNKNOWN = "unknown_result"


class Feedback(Record):
    correlation_id: str
    resource: Identifier
    execution: Execution
    reason: str | None = None
    origin: Origin | None = None
    request_id: Key | None = None
    restricted: None = None


class FieldValue(Record):
    model_config = ConfigDict(extra="ignore")
    value: JsonValue = None
    status: str
    quality: str | Document | None = None
    since: AwareDatetime | None = Field(
        default=None, validation_alias=AliasChoices("since", "since_at")
    )
    freshness: str | None = None


class LinkInfo(Record):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    contract_type: Identifier | None = None
    required: bool = True


class InputRef(LinkInfo):
    contract: Identifier
    field: Identifier
    source: Literal["prisma"] = "prisma"
    auto_select: bool = True


class PluginView(Record):
    """One local, prebuilt ES module under the plugin's ui/ directory."""

    entrypoint: str = Field(pattern=r"^[a-zA-Z0-9_-]+\.mjs$", max_length=128)
    standalone: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    design_system_version: Version
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=80,
            pattern=r"^[^\x00-\x1f\x7f]+$",
        ),
    ]


class Template(Record):
    services: tuple[Service, ...]
    fields: tuple[Identifier, ...]


class Selection(Record):
    template: Identifier
    resource: Identifier


class PrismaEvent(Record):
    """Where Prisma reports this event. Motion belongs to one contract."""

    stream: Literal["button", "motion"]
    contract: Annotated[Identifier, Field(max_length=120)] | None = None

    @model_validator(mode="after")
    def _one_source(self) -> PrismaEvent:
        if (self.stream == "motion") != (self.contract is not None):
            raise ValueError("Only motion names a contract")
        return self

    @property
    def name(self) -> str:
        """The stream name every event of this source carries."""
        return f"motion.{self.contract}" if self.contract else self.stream


class EventSpec(Record):
    ttl_seconds: int = Field(strict=True, ge=1, le=300)
    payload_schema: Document
    prisma: PrismaEvent | None = None


class Event(Record):
    source: Literal["view", "prisma"]
    stream: Identifier
    epoch: Key
    sequence: Revision
    order: Revision
    event_id: Key
    kind: Identifier
    payload: Document
    occurred_at: UtcInstant
    valid_until: UtcInstant


class Resource(Record):
    binding_ref: Key
    observation_ref: Key
    observed_at: UtcInstant
    fields: dict[Identifier, FieldValue]


class Guard(Record):
    attempt_id: Key
    binding_ref: Key
    observation_ref: Key
    after: UtcInstant


class ReleaseGuard(Record):
    resource: Identifier
    attempt_id: Key
    binding_ref: Key
    observation_ref: Key


type ChannelByte = Annotated[int, Field(strict=True, ge=0, le=255)]
type RGB = tuple[ChannelByte, ChannelByte, ChannelByte]
type ColorName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,40}$")]


class SequencePick(Record):
    key: Identifier
    elapsed_ms: int = Field(default=0, ge=0, le=2**53 - 1, strict=True)
    loop: bool = True
    duration_ms: int | None = Field(default=None, ge=1000, le=2**53 - 1, strict=True)


class SequenceInfo(Record):
    revision: Revision
    index: int
    count: int
    interval_ms: int
    fade_ms: int
    remaining_ms: int


class ColorSample(Record):
    frame: SequenceInfo | None = None
    state: Literal["ready", "black", "inactive", "error"] = "error"
    sequence: int | None = Field(default=None, strict=True, ge=0, le=2**63 - 1)
    captured_at: UtcInstant | None = None
    colors: dict[Identifier, RGB] = Field(default_factory=dict, max_length=128)


class ColorGrid(Record):
    """Ephemeral, row-major sRGB. Never part of a replay frame."""

    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")
    sample: ColorSample
    pixels: bytes = Field(repr=False, max_length=1728)
    columns: Literal[32] = 32
    rows: Literal[18] = 18


type TableName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
type TableData = dict[TableName, dict[Key, Document]]


class DataRequest(Record):
    """Exact logical keys, no SQL or range scans from plugins."""

    tables: dict[TableName, tuple[Key, ...]]
    sequences: dict[ColorName, SequencePick] = Field(default_factory=dict, max_length=6)


class Context(Record):
    activation: Key | None = Field(default=None, exclude_if=lambda value: value is None)
    data: TableData = Field(default_factory=dict)
    colors: dict[ColorName, ColorSample] = Field(default_factory=dict)
    events: tuple[Event, ...] = ()
    resources: dict[Identifier, Resource] = Field(default_factory=dict)
    guards: dict[Identifier, Guard] = Field(default_factory=dict)


@dataclass(frozen=True)
class Snapshot(Mapping[str, Mapping[str, FieldValue]]):
    _fields: Mapping[str, Mapping[str, FieldValue]]
    events: tuple[Event, ...]
    resources: Mapping[str, Resource]
    guards: Mapping[str, Guard]
    colors: Mapping[str, ColorSample] = field(default_factory=dict)
    data: Mapping[str, Mapping[str, Document]] = field(default_factory=dict)

    activation: str | None = None

    def __getitem__(self, key: str) -> Mapping[str, FieldValue]:
        return MappingProxyType(self._fields[key])

    def __len__(self) -> int:
        return len(self._fields)

    def __iter__(self) -> Iterator[str]:
        return iter(self._fields)


def snapshot(
    inputs: Mapping[str, Mapping[str, FieldValue]], context: Context | None
) -> Mapping[str, Mapping[str, FieldValue]]:
    if context is None:
        return inputs
    return Snapshot(
        inputs,
        context.events,
        MappingProxyType(context.resources),
        MappingProxyType(context.guards),
        MappingProxyType(context.colors),
        MappingProxyType({k: MappingProxyType(v) for k, v in context.data.items()}),
        context.activation,
    )


DashboardKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
DashboardText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]


class DashboardElement(Record):
    label: DashboardText
    display: Literal["status", "progress", "timeline"] = "status"


class DashboardEvent(Record):
    id: Key
    at: UtcInstant
    label: DashboardText


class DashboardReading(Record):
    headline: DashboardText
    detail: DashboardText | None = None
    progress: float | None = Field(default=None, ge=0, le=100)
    events: tuple[DashboardEvent, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def unique_events(self) -> "DashboardReading":
        if len({event.id for event in self.events}) != len(self.events):
            raise ValueError("Duplicate dashboard event ID")
        return self


DiagnosticMessage = Annotated[str, Field(min_length=1, max_length=400)]


class Manifest(Record):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    version: Version
    sdk_version: Version
    minimum_kaleido_version: Version | None = None
    producer_id: Identifier
    entrypoint: str = Field(pattern=r"^[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*$")
    inputs: tuple[InputRef, ...] = ()
    resources: dict[Identifier, tuple[Service, ...]]
    config_schema: Document
    config_revision: Revision
    legacy: str
    storage_revision: Revision
    resource_templates: dict[Identifier, Template] = Field(default_factory=dict)
    events: dict[Identifier, EventSpec] = Field(default_factory=dict)
    data_tables: tuple[TableName, ...] = ()
    retained_sequences: tuple[Identifier, ...] = ()
    sequence_sources: tuple[ColorName, ...] = Field(default=(), max_length=6)
    color_info: dict[ColorName, LinkInfo] = Field(default_factory=dict)
    color_sources: tuple[ColorName, ...] = Field(default=(), max_length=8)
    liefert: None = None
    view: PluginView | None = None
    dashboard: dict[DashboardKey, DashboardElement] = Field(
        default_factory=dict, max_length=16
    )
    mcp_reason_messages: dict[
        Identifier, Annotated[tuple[DiagnosticMessage, ...], Field(max_length=32)]
    ] = Field(default_factory=dict, max_length=64)
    # A PNG shipped inside the package, shown next to the plugin's name.
    icon: str | None = Field(
        default=None, pattern=r"^(?:assets|ui)/[a-zA-Z0-9_-]+\.png$", max_length=128
    )


def selections(manifest: Manifest, configuration: Document) -> dict[str, Template]:
    if manifest.sdk_version not in SUPPORTED or (
        manifest.sdk_version == LEGACY_VERSION
        and (manifest.resource_templates or manifest.events)
    ):
        raise ValueError("Incompatible SDK version")
    if manifest.sequence_sources and (
        manifest.sdk_version not in {"0.7.0", SDK_VERSION}
        or len(set(manifest.sequence_sources)) != len(manifest.sequence_sources)
        or set(manifest.sequence_sources).intersection(manifest.color_sources)
        or {"sequence_index", "sequence_frames"}.intersection(manifest.data_tables)
    ):
        raise ValueError("Invalid sequence sources")
    if set(manifest.color_info) - set(manifest.color_sources):
        raise ValueError("Unknown color source")
    if manifest.icon and manifest.sdk_version not in {
        "0.5.0",
        "0.6.0",
        "0.7.0",
        SDK_VERSION,
    }:
        raise ValueError("Invalid icon declaration")
    if manifest.data_tables and (
        manifest.sdk_version not in TABLE_VERSIONS
        or len(set(manifest.data_tables)) != len(manifest.data_tables)
        or {"plugin_state", "schema_migrations"}.intersection(manifest.data_tables)
    ):
        raise ValueError("Invalid data table declaration")
    if manifest.color_sources and (
        manifest.sdk_version not in TABLE_VERSIONS
        or len(set(manifest.color_sources)) != len(manifest.color_sources)
    ):
        raise ValueError("Invalid color source declaration")
    sources = [spec.prisma.name for spec in manifest.events.values() if spec.prisma]
    if sources and manifest.sdk_version in {LEGACY_VERSION, "0.2.0"}:
        raise ValueError("Incompatible SDK version")
    if len(set(sources)) != len(sources):
        raise ValueError("Duplicate Prisma event source")
    if not manifest.resource_templates:
        return {}
    values = configuration.get("resources", [])
    if not isinstance(values, list):
        raise ValueError("Invalid resource selection")
    result: dict[str, Template] = {}
    for raw in values:
        item = Selection.model_validate(raw)
        template = manifest.resource_templates.get(item.template)
        if (
            not template
            or item.resource in manifest.resources
            or item.resource in result
            or "entity_id" in template.fields
        ):
            raise ValueError("Invalid or duplicate resource")
        result[item.resource] = template
    return result


class Action(Record):
    service: Service
    data: Document = Field(default_factory=dict)
    service_only: bool = Field(default=False, strict=True)


class Desired(Record):
    value: JsonValue
    action: Action | None = None
    request_id: Key | None = None
    priority_class: None = None
    goals: None = None
    constraints: None = None
    facet: None = None


class Once(Record):
    id: str = Field(min_length=1, max_length=128)
    resource: Identifier
    action: Action
    valid_until: UtcInstant


def _unique_ids(actions: tuple[Once, ...]) -> tuple[Once, ...]:
    if len({item.id for item in actions}) != len(actions):
        raise ValueError("Duplicate one-time action ID")
    return actions


OnceActions = Annotated[tuple[Once, ...], AfterValidator(_unique_ids)]


class Reason(Record):
    rule_id: Identifier
    message: str
    input: InputRef | None = None
    need: JsonValue = None


class Evaluation(Record):
    desired: dict[Identifier, Desired]
    reasons: tuple[Reason, ...]
    due_at: UtcInstant | None
    state: Document
    writes: TableData = Field(default_factory=dict)
    once: OnceActions = ()
    releases: tuple[ReleaseGuard, ...] = ()
    color_demand: tuple[ColorName, ...] = Field(default=(), max_length=8)
    dashboard: dict[DashboardKey, DashboardReading] = Field(
        default_factory=dict, max_length=16
    )
    measurement: None = None


def validate_result(
    manifest: Manifest,
    configuration: Document,
    context: Context | None,
    result: Evaluation,
) -> None:
    selected = selections(manifest, configuration)
    for key, reading in result.dashboard.items():
        element = manifest.dashboard.get(key)
        if (
            element is None
            or (reading.progress is not None and element.display != "progress")
            or (reading.events and element.display != "timeline")
        ):
            raise ValueError("Invalid dashboard reading")
    if result.color_demand and (
        manifest.sdk_version != SDK_VERSION
        or len(set(result.color_demand)) != len(result.color_demand)
        or set(result.color_demand) - set(manifest.color_sources)
    ):
        raise ValueError("Invalid live color demand")
    if set(context.colors if context else ()) != set(manifest.color_sources).union(
        manifest.sequence_sources
    ):
        raise ValueError("Color inputs do not match manifest")
    if (result.writes.keys() | (context.data.keys() if context else set())) - set(
        manifest.data_tables
    ):
        raise ValueError("Undeclared data table")
    allowed = {**manifest.resources, **{k: t.services for k, t in selected.items()}}
    if manifest.sdk_version == LEGACY_VERSION and (
        context or result.releases or any(d.request_id for d in result.desired.values())
    ):
        raise ValueError("Incompatible SDK version")
    actions = {k for k, d in result.desired.items() if d.action or d.request_id}
    for once in result.once:
        if (
            manifest.resource_templates or manifest.events
        ) and once.resource in actions:
            raise ValueError("Ambiguous resource action")
        actions.add(once.resource)
    if (result.desired.keys() | actions) - allowed.keys():
        raise ValueError("Undeclared replay output or worker resource")
    for item in result.releases:
        r = item.resource
        guard = context.guards.get(r) if context else None
        observation = context.resources.get(r) if context else None
        if (
            r not in selected
            or not guard
            or not observation
            or r in actions
            or not result.reasons
            or guard.attempt_id != item.attempt_id
            or guard.binding_ref != item.binding_ref
            or observation.binding_ref != item.binding_ref
            or observation.observation_ref != item.observation_ref
            or guard.observation_ref == item.observation_ref
            or observation.observed_at <= guard.after
        ):
            raise ValueError("Invalid guard release")
        actions.add(r)


type Inputs = Mapping[str, Mapping[str, FieldValue]]


class Evaluate(Protocol):
    def __call__(
        self,
        inputs: Inputs,
        configuration: Document,
        state: Document,
        now: AwareDatetime,
        feedback: tuple[Feedback, ...],
        /,
    ) -> Evaluation: ...
