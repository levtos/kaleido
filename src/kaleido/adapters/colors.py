"""Narrow image-colors input. No registry, dispatch or persistence access."""

from base64 import b64decode
from collections.abc import Callable
from typing import Any

from kaleido_sdk import ColorGrid, ColorSample

MISSING = ColorGrid(sample=ColorSample(), pixels=b"")


def decode(row: Any) -> ColorGrid:
    if not isinstance(row, dict) or not isinstance(
        attrs := row.get("attributes"), dict
    ):
        return MISSING
    try:
        if (attrs["format_version"], attrs["columns"], attrs["rows"]) != (1, 32, 18):
            return MISSING
        sample = ColorSample(
            state=row["state"],
            sequence=attrs["sequence"],
            captured_at=attrs["captured_at"],
        )
        if sample.sequence is None or sample.captured_at is None:
            return MISSING
        pixels = b""
        if sample.state in ("ready", "black"):
            payload = attrs["grid"]
            if not isinstance(payload, str) or len(payload) != 2304:
                return MISSING
            pixels = b64decode(payload, validate=True)
            if len(pixels) != 1728:
                return MISSING
        return ColorGrid(sample=sample, pixels=pixels)
    except ValueError, TypeError, KeyError, OverflowError:
        return MISSING


class ColorFeed:
    def __init__(
        self,
        bindings: dict[tuple[str, str], str],
        deliver: Callable[[str, str, ColorGrid], None],
    ):
        self.subscribers: dict[str, list[tuple[str, str]]] = {}
        self.defaults = bindings.copy()
        self.grids: dict[str, ColorGrid] = {}
        self.names: dict[str, str] = {}
        for key, entity in bindings.items():
            self.subscribers.setdefault(entity, []).append(key)
        self.deliver = deliver
        self.seen: set[str] = set()

    def bind(self, plugin: str, source: str, choice: str | None) -> ColorGrid:
        key = plugin, source
        for keys in self.subscribers.values():
            if key in keys:
                keys.remove(key)
        entity = choice or self.defaults.get(key)
        if entity:
            self.subscribers.setdefault(entity, []).append(key)
            return self.grids.get(entity, MISSING)
        return MISSING

    def update(self, entity: str, row: Any) -> None:
        attrs = row.get("attributes") if isinstance(row, dict) else None
        if (
            entity.startswith("sensor.")
            and isinstance(attrs, dict)
            and (attrs.get("format_version"), attrs.get("columns"), attrs.get("rows"))
            == (1, 32, 18)
            and "grid" in attrs
            and "sequence" in attrs
        ):
            self.names[entity] = str(attrs.get("friendly_name") or entity)
            self.grids[entity] = decode(row)
        elif entity in self.names:
            self.grids.pop(entity, None)
            if row is None:
                self.names.pop(entity, None)
        if entity in self.names or entity in self.subscribers:
            self.seen.add(entity)
            grid = self.grids.get(entity, MISSING)
            for plugin, source in self.subscribers.get(entity, []):
                self.deliver(plugin, source, grid)

    def seed(self, states: list[dict[str, Any]]) -> None:
        # A subscribed event can overtake the initial snapshot.
        for row in states:
            entity = row.get("entity_id", "")
            if entity not in self.seen:
                self.update(entity, row)

    def offline(self) -> None:
        for entity in self.subscribers:
            self.update(entity, None)
        self.names.clear()
        self.grids.clear()
        self.seen.clear()
