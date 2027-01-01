"""Ingress-only settings and a single declared module per trusted plugin."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiohttp import web
from jsonschema import Draft202012Validator
from pydantic import Field, JsonValue, ValidationError

from kaleido.core.manual_light import MCP_ACTION_PREFIX, MCP_MANUAL
from kaleido.core.runtime import OPEN_EVENTS, Runtime, Slot
from kaleido.core.settings import SettingsConflict
from kaleido_sdk import Document, Event, Identifier, Key, PluginState, Record


class SettingsChange(Record):
    plugin: str
    revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    schema_version: int = Field(strict=True, ge=1)
    configuration: Document


class SettingsRestore(Record):
    revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    restore_revision: int = Field(strict=True, ge=0, le=2**53 - 1)


def _unique(items: list[tuple[str, JsonValue]]) -> Document:
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("Duplicate key")
    return data


def _slot(instance: Runtime, request: web.Request) -> Slot:
    name = request.match_info["name"]
    slot = instance.slots.get(name)
    if slot is None:
        raise web.HTTPNotFound(text="Plugin not found")
    return slot


def settings(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if not instance.public_settings(slot):
        raise web.HTTPForbidden(text="Protected settings")
    plugin = slot.plugin
    return web.json_response(
        {
            "plugin": plugin.manifest.id,
            "schema_version": plugin.manifest.config_revision,
            "revision": slot.settings_revision,
            "schema": plugin.manifest.config_schema,
            "configuration": plugin.configuration,
        },
        headers={"Cache-Control": "no-store"},
    )


async def save(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType
    try:
        body = SettingsChange.model_validate(
            json.loads(await request.read(), object_pairs_hook=_unique)
        )
        if body.plugin != slot.plugin.manifest.id:
            raise ValueError("Mismatched plugin")
        await instance.configure(
            body.plugin, body.revision, body.schema_version, body.configuration
        )
    except SettingsConflict:
        raise web.HTTPConflict(text="Settings changed") from None
    except KeyError:
        raise web.HTTPNotFound(text="Plugin not found") from None
    except ValueError, RecursionError, ValidationError:
        raise web.HTTPBadRequest(text="Invalid plugin settings") from None
    return settings(instance, request)


async def settings_history(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if not instance.settings or not instance.public_settings(slot):
        raise web.HTTPForbidden(text="Protected settings")
    revisions = await instance.settings.settings_revisions(slot.plugin.manifest.id)
    return web.json_response(
        {
            "revision": slot.settings_revision,
            "revisions": [r for r in revisions if r < slot.settings_revision],
        },
        headers={"Cache-Control": "no-store"},
    )


async def settings_restore(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType
    try:
        body = SettingsRestore.model_validate(
            json.loads(await request.read(), object_pairs_hook=_unique)
        )
        await instance.restore_configuration(
            slot.plugin.manifest.id, body.revision, body.restore_revision
        )
    except SettingsConflict:
        raise web.HTTPConflict(text="Settings changed") from None
    except LookupError:
        raise web.HTTPNotFound(text="Settings revision not found") from None
    except ValueError, RecursionError:
        raise web.HTTPBadRequest(text="Invalid plugin settings") from None
    return settings(instance, request)


class LinkChange(Record):
    plugin: Identifier | None = None
    revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    changes: dict[str, str | None]


async def links(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if request.method == "PUT":
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType
        try:
            body = LinkChange.model_validate(
                json.loads(await request.read(), object_pairs_hook=_unique)
            )
            if body.plugin is not None and body.plugin != slot.plugin.manifest.id:
                raise ValueError("Mismatched plugin")
            await instance.set_links(
                slot.plugin.manifest.id,
                body.revision,
                body.changes,
                group_only=body.plugin is not None,
            )
        except SettingsConflict:
            raise web.HTTPConflict(text="Links changed") from None
        except ValueError, RecursionError:
            raise web.HTTPBadRequest(text="Invalid link") from None
    page = instance.link_page(slot)
    if instance.settings and not instance.settings.public_parameters(page):
        raise web.HTTPForbidden()
    return web.json_response(page, headers={"Cache-Control": "no-store"})


class Submission(Record):
    epoch: Key
    version: str
    revision: int = Field(strict=True, ge=0)
    event_id: Key
    kind: Identifier
    payload: Document


def decision(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    if not slot.plugin.manifest.view:
        raise web.HTTPNotFound()
    latest = slot.latest
    if latest and (
        not instance.settings or not instance.settings.public_parameters(latest)
    ):
        raise web.HTTPForbidden()
    return web.json_response(
        {
            "epoch": slot.event_epoch,
            "lastDecision": latest,
            "execution": {
                r: {
                    "execution": v.execution,
                    "origin": v.origin,
                    "correlation_id": v.correlation_id,
                }
                for r, v in slot.last_feedback.items()
            },
        },
        headers={"Cache-Control": "no-store"},
    )


def live_color(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    source = request.match_info["source"]
    if (
        not slot.plugin.manifest.view
        or source not in slot.plugin.manifest.color_sources
    ):
        raise web.HTTPNotFound()
    grid = instance.preview_color(slot, source)
    return web.json_response(
        {
            "state": grid.sample.state if grid else "unlinked",
            "captured_at": grid.sample.captured_at.isoformat()
            if grid and grid.sample.captured_at
            else None,
            "pixels": base64.b64encode(grid.pixels).decode()
            if grid and grid.pixels
            else None,
        },
        headers={"Cache-Control": "no-store"},
    )


def receipt(event: Event, status: str, correlation: str | None) -> web.Response:
    return web.json_response(
        {
            "event_id": event.event_id,
            "epoch": event.epoch,
            "status": status,
            "correlation_id": correlation,
        },
        status=202 if status == "pending" else 200,
        headers={"Cache-Control": "no-store"},
    )


async def event(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    manifest = slot.plugin.manifest
    name = manifest.id
    if (
        not manifest.view
        or not manifest.events
        or not instance.settings
        or not instance.public_settings(slot)
    ):
        raise web.HTTPForbidden()
    if request.method in {"GET", "HEAD"}:
        if request.match_info["id"].startswith(MCP_ACTION_PREFIX):
            raise web.HTTPNotFound()
        row = await instance.store.event_status(
            name, request.query.get("epoch", ""), request.match_info["id"]
        )
        if not row:
            raise web.HTTPNotFound()
        return receipt(*row)
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        body = Submission.model_validate(
            json.loads(await request.read(), object_pairs_hook=_unique)
        )
        spec = manifest.events[body.kind]
        # Only Prisma may report a button or motion. A view cannot pretend to.
        if (
            spec.prisma
            or body.kind == MCP_MANUAL
            or body.event_id.startswith(MCP_ACTION_PREFIX)
        ):
            raise ValueError
        if (
            not instance.settings.public_parameters(body.model_dump(mode="json"))
            or len(body.model_dump_json().encode()) > 4096
        ):
            raise ValueError
        if not await asyncio.to_thread(
            Draft202012Validator(spec.payload_schema).is_valid, body.payload
        ):
            raise ValueError
    except ValueError, RecursionError, KeyError:
        raise web.HTTPBadRequest(text="Ungültige Bedienung") from None
    async with slot.evaluation_lock:
        if (
            instance.slots.get(name) is not slot
            or slot.plugin.manifest is not manifest
            or slot.status != PluginState.ACTIVE
            or not instance.prisma_ready()
            or instance.publication is None
            or body.epoch != slot.event_epoch
            or body.version != manifest.version
            or body.revision != slot.settings_revision
        ):
            raise web.HTTPConflict(text="Ansicht veraltet oder Modul inaktiv")
        known = await instance.store.event_status(name, body.epoch, body.event_id)
        if known:
            previous = known[0]
            if previous.kind != body.kind or json.dumps(
                previous.payload, sort_keys=True
            ) != json.dumps(body.payload, sort_keys=True):
                raise web.HTTPConflict(text="Kennung bereits vergeben")
            return receipt(*known)
        async with slot.intake:
            if slot.event_epoch != body.epoch:
                raise web.HTTPConflict(text="Ansicht veraltet oder Modul inaktiv")
            if len(slot.events) >= OPEN_EVENTS:
                raise web.HTTPTooManyRequests(text="Modul ausgelastet")
            now = datetime.now(UTC)
            number = slot.sequence + 1
            item = Event(
                source="view",
                stream=name,
                epoch=body.epoch,
                event_id=body.event_id,
                sequence=number,
                order=number,
                occurred_at=now,
                valid_until=now + timedelta(seconds=spec.ttl_seconds),
                kind=body.kind,
                payload=body.payload,
            )
            if not await instance.store.accept_event(name, body.epoch, item):
                raise web.HTTPConflict(text="Kennung bereits vergeben")
            if slot.event_epoch != body.epoch or slot.status != PluginState.ACTIVE:
                await instance.store.close_events(name, slot.event_epoch)
                raise web.HTTPConflict()
            slot.sequence = number
            slot.events.append(item)
            slot.offer("view_event")
            return receipt(item, "pending", None)


ICON_BYTES = 256 * 1024
ICON_PIXELS = 1024


def _file(directory: Path, relative: str, limit: int) -> bytes:
    # The request contributes no part of the name. Never expose a static
    # directory containing plugin sources, migrations, or another version.
    folder_name, filename = relative.split("/")
    folder = directory / folder_name
    path = folder / filename
    if (
        folder.is_symlink()
        or path.is_symlink()
        or path.resolve().parent != directory.resolve() / folder_name
        or not path.is_file()
    ):
        raise ValueError("No such plugin file")
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Oversized plugin file")
    return content


def _module(directory: Path, filename: str) -> bytes:
    content = _file(directory, f"ui/{filename}", 1024 * 1024)
    content.decode("utf-8")
    return content


def _icon(directory: Path, relative: str) -> bytes:
    content = _file(directory, relative, ICON_BYTES)
    return checked_png(content)


def checked_png(content: bytes) -> bytes:
    if len(content) > ICON_BYTES:
        raise ValueError("Icon too large")
    # Signature and IHDR: the browser never gets another format or a huge canvas.
    size = content[16:20], content[20:24]
    if (
        content[:8] != b"\x89PNG\r\n\x1a\n"
        or content[12:16] != b"IHDR"
        or not all(0 < int.from_bytes(side) <= ICON_PIXELS for side in size)
    ):
        raise ValueError("Not a supported PNG")
    return content


async def icon(instance: Runtime, request: web.Request) -> web.Response:
    plugin = _slot(instance, request).plugin
    path = plugin.manifest.icon
    if not path or plugin.manifest.version != request.query.get("version"):
        raise web.HTTPNotFound
    try:
        content = await asyncio.to_thread(_icon, plugin.directory, path)
    except ValueError, OSError, RuntimeError:
        raise web.HTTPNotFound(text="Plugin icon unavailable") from None
    return web.Response(
        body=content,
        content_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


async def view(instance: Runtime, request: web.Request) -> web.Response:
    plugin = _slot(instance, request).plugin
    spec = plugin.manifest.view
    if not spec or plugin.manifest.version != request.query.get("version"):
        raise web.HTTPNotFound
    try:
        content = await asyncio.to_thread(_module, plugin.directory, spec.entrypoint)
    except ValueError, OSError, RuntimeError:
        raise web.HTTPNotFound(text="Plugin view unavailable") from None
    return web.Response(
        body=content,
        content_type="text/javascript",
        charset="utf-8",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


class SequenceChange(Record):
    plugin: Identifier
    key: Identifier
    revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    name: str | None = Field(default=None, min_length=1, max_length=128)
    interval_ms: int | None = Field(default=None, ge=1000, le=2**31 - 1, strict=True)
    fade_ms: int | None = Field(default=None, ge=0, le=2**31 - 1, strict=True)
    thumbnail: str | None = Field(default=None, max_length=87384)
    frames: list[str] | None = Field(default=None, min_length=1)
    delete: bool = Field(default=False, strict=True)


def parse_sequence(body: bytes) -> Document:
    change = SequenceChange.model_validate(json.loads(body, object_pairs_hook=_unique))
    values = change.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    if change.delete and set(values) - {"plugin", "key", "revision", "delete"}:
        raise ValueError("Invalid deletion")
    if change.name is not None and not change.name.strip():
        raise ValueError("Empty name")
    if change.thumbnail is not None:
        data = base64.b64decode(change.thumbnail, validate=True)
        if (
            not change.frames
            or len(data) > 65536
            or not data.startswith(b"\xff\xd8\xff")
            or not data.endswith(b"\xff\xd9")
        ):
            raise ValueError("Invalid thumbnail")
    if change.frames and any(len(x) != 2304 for x in change.frames):
        raise ValueError("Invalid frame")
    return values


async def sequences(instance: Runtime, request: web.Request) -> web.Response:
    slot = _slot(instance, request)
    manifest = slot.plugin.manifest
    if not manifest.sequence_sources or not instance.public_settings(slot):
        raise web.HTTPForbidden(text="Protected settings")
    try:
        values = None
        if request.method == "PUT":
            if request.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType
            values = await asyncio.to_thread(parse_sequence, await request.read())
            if values["plugin"] != manifest.id:
                raise ValueError("Plugin mismatch")
        async with instance.management, slot.evaluation_lock:
            if instance.slots.get(
                manifest.id
            ) is not slot or not instance.public_settings(slot):
                raise SettingsConflict
            items = await instance.store.sequences(manifest, values)
            if values and slot.task is not None:
                slot.offer("configuration")
    except SettingsConflict:
        raise web.HTTPConflict(text="Sequence changed") from None
    except ValueError, RecursionError, ValidationError:
        raise web.HTTPBadRequest(text="Invalid sequence") from None
    return web.json_response(items, headers={"Cache-Control": "no-store"})


async def browse(instance: Runtime, request: web.Request) -> web.Response:
    """Bounded view reads, outside evaluation and journal."""
    slot = _slot(instance, request)
    m = slot.plugin.manifest
    q = request.query
    if not m.view or not instance.public_settings(slot):
        raise web.HTTPForbidden()
    try:
        if "table" in q:
            if q["table"] not in m.data_tables:
                raise web.HTTPNotFound()
            after = q.get("after", "")
            prefix = q.get("prefix", "")
            if max(len(after), len(prefix)) > 128:
                raise ValueError
            result = await instance.store.data_page(
                m, q["table"], after, prefix, int(q.get("limit", "12"))
            )
        else:
            if not m.sequence_sources:
                raise web.HTTPNotFound()
            position = int(q["position"])
            revision = int(q["revision"])
            if (
                not 0 <= position < 2**31
                or not 0 <= revision < 2**53
                or len(q["key"]) > 128
            ):
                raise ValueError
            result = {
                "frame": await instance.store.preview(m, q["key"], revision, position)
            }
    except SettingsConflict:
        raise web.HTTPConflict(text="Sequence changed") from None
    except ValueError, KeyError:
        raise web.HTTPBadRequest(text="Invalid request") from None
    if instance.slots.get(m.id) is not slot:
        raise web.HTTPConflict()
    return web.json_response(result, headers={"Cache-Control": "no-store"})
