"""Portable, inert data contract for Kaleido plugins."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import (
    AliasChoices,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
)

SDK_VERSION = "0.1.0"
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")]
Service = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$")]
Document = dict[str, JsonValue]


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


class InputRef(Record):
    contract: Identifier
    field: Identifier
    source: Literal["prisma"] = "prisma"


class PluginView(Record):
    """One local, prebuilt ES module under the plugin's ui/ directory."""

    entrypoint: str = Field(pattern=r"^[a-zA-Z0-9_-]+\.mjs$", max_length=128)
    design_system_version: str = Field(
        pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?$", max_length=64
    )
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=80,
            pattern=r"^[^\x00-\x1f\x7f]+$",
        ),
    ]


class Manifest(Record):
    id: Identifier
    version: str
    sdk_version: str
    producer_id: Identifier
    entrypoint: str
    inputs: tuple[InputRef, ...] = ()
    resources: dict[Identifier, tuple[Service, ...]]
    config_schema: Document
    config_revision: int = Field(ge=1)
    legacy: str
    storage_revision: int = Field(ge=1)
    liefert: None = None
    view: PluginView | None = None


class Action(Record):
    service: Service
    data: Document = Field(default_factory=dict)
    service_only: bool = False


class Desired(Record):
    value: JsonValue
    action: Action | None = None
    priority_class: None = None
    goals: None = None
    constraints: None = None
    facet: None = None


class Once(Record):
    id: str = Field(min_length=1, max_length=128)
    resource: Identifier
    action: Action
    valid_until: AwareDatetime


class Reason(Record):
    rule_id: Identifier
    message: str
    input: InputRef | None = None
    need: JsonValue = None


class Evaluation(Record):
    desired: dict[Identifier, Desired]
    reasons: tuple[Reason, ...]
    due_at: AwareDatetime | None
    state: Document
    once: tuple[Once, ...] = ()
    measurement: None = None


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
