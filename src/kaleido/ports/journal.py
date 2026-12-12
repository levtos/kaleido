"""Shared predicates for the journal API and read-only diagnosis."""

from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from kaleido_sdk import Execution

type PluginId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
type Correlation = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
type Entity = Annotated[str, Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$", max_length=255)]
type Cursor = Annotated[int, Field(gt=0, le=999999999999999999, strict=True)]


class JournalFilter(BaseModel):
    """Exact matches, with an inclusive start and exclusive end in absolute time."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    plugin: PluginId | None = None
    kind: Literal["attempt", "decision", "execution", "feedback", "worker"] | None = (
        None
    )
    execution: Execution | None = None
    entity: Entity | None = None
    correlation_id: Correlation | None = None
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None

    @field_validator("since", "until", mode="before")
    @classmethod
    def absolute_time(cls, value: object) -> object:
        # Keep Unix timestamps and accidental numeric strings out of RFC 3339 queries.
        if value is not None and (not isinstance(value, str) or "T" not in value):
            raise ValueError("Expected an ISO timestamp with an offset")
        return value

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.since and self.until and self.since >= self.until:
            raise ValueError("Expected a non-empty time range")
        return self
