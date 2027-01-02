"""Shared validation and revision operations for the dashboard transports."""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kaleido_sdk import Document

Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}$")]
Revision = Annotated[int, Field(ge=0, le=2**53 - 1)]
DashboardScope = Annotated[str, Field(pattern=r"^(home|module:[a-z][a-z0-9_]{0,40})$")]
Actor = Literal["ui", "mcp"]


class DashboardRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Position(DashboardRecord):
    x: int = Field(ge=0, le=11)
    y: int = Field(ge=0, le=512)
    w: int = Field(ge=1, le=12)
    h: int = Field(ge=1, le=24)


class Tile(DashboardRecord):
    id: Key
    source: Key
    display: Key
    desktop: Position
    mobile: Position

    @model_validator(mode="after")
    def check_columns(self) -> "Tile":
        if self.desktop.x + self.desktop.w > 12 or self.mobile.x + self.mobile.w > 4:
            raise ValueError("Position exceeds the available columns")
        return self


class Dashboard(DashboardRecord):
    version: Literal[1] = 1
    tiles: list[Tile] = Field(max_length=32)

    @model_validator(mode="after")
    def unique_tiles(self) -> "Dashboard":
        if len({tile.id for tile in self.tiles}) != len(self.tiles):
            raise ValueError("Tile identifiers must be unique")
        return self


class SaveDashboard(DashboardRecord):
    revision: Revision
    configuration: Dashboard


class RestoreDashboard(DashboardRecord):
    revision: Revision
    restore_revision: Revision


class DashboardConflict(Exception):
    pass


class DashboardStore(Protocol):
    async def activity(self, plugin: str) -> list[Document]: ...

    async def read_dashboard(
        self, scope: str, revision: int | None = None
    ) -> tuple[int, Document | None] | None: ...

    async def dashboard_revisions(self, scope: str, before: int) -> list[int]: ...

    async def write_dashboard(
        self, scope: str, expected: int, config: Document | None, actor: Actor
    ) -> tuple[int, int] | None: ...


class Dashboards:
    def __init__(self, store: DashboardStore) -> None:
        self.store = store

    async def read(self, scope: str) -> tuple[int, Document | None]:
        return await self.store.read_dashboard(scope) or (0, None)

    async def save(
        self, scope: str, request: SaveDashboard, *, actor: Actor = "ui"
    ) -> tuple[int, int]:
        return await self._write(
            scope,
            request.revision,
            request.configuration.model_dump(mode="json"),
            actor,
        )

    async def restore(
        self, scope: str, request: RestoreDashboard, *, actor: Actor = "ui"
    ) -> tuple[int, int]:
        config = None
        if request.restore_revision:
            old = await self.store.read_dashboard(scope, request.restore_revision)
            if old is None:
                raise LookupError("Unknown dashboard revision")
            _, config = old
            if config is not None:
                config = Dashboard.model_validate(config).model_dump(mode="json")
        return await self._write(scope, request.revision, config, actor)

    async def _write(
        self, scope: str, revision: int, config: Document | None, actor: Actor
    ) -> tuple[int, int]:
        result = await self.store.write_dashboard(scope, revision, config, actor)
        if result is None:
            raise DashboardConflict
        return result


def changes(
    rows: list[Document], catalog: dict[str, tuple[str, ...]]
) -> list[Document]:
    """Newest first. Never turn the start of the sample window into a transition."""
    events: list[Document] = []
    previous: set[tuple[str, str]] | None = None
    for row in reversed(rows):
        entries = row.get("reasons")
        if not isinstance(entries, list):
            previous = None
            continue
        current: set[tuple[str, str]] = set()
        for item in entries:
            if not isinstance(item, dict):
                continue
            rule, text = item.get("rule_id"), item.get("message")
            if (
                isinstance(rule, str)
                and isinstance(text, str)
                and text in catalog.get(rule, ())
            ):
                current.add((rule, text))
        if previous is not None:
            for index, (_, text) in enumerate(sorted(current - previous)):
                events.append(
                    {"at": row["at"], "id": f"{row['id']}-{index}", "label": text}
                )
        previous = current
    return events[-12:][::-1]
