"""Ingress-only settings and a single declared module per trusted plugin."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiohttp import web
from pydantic import Field, JsonValue, ValidationError

from kaleido.core.runtime import Runtime, Slot
from kaleido.core.settings import SettingsConflict
from kaleido_sdk import Document, Record


class SettingsChange(Record):
    plugin: str
    revision: int = Field(strict=True, ge=0, le=2**53 - 1)
    schema_version: int = Field(strict=True, ge=1)
    configuration: Document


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


def _module(directory: Path, filename: str) -> bytes:
    # The request contributes no part of the filename. Never expose a static
    # directory containing plugin sources, migrations, or another version.
    folder = directory / "ui"
    module = folder / filename
    if (
        folder.is_symlink()
        or module.is_symlink()
        or module.resolve().parent != directory.resolve() / "ui"
        or not module.is_file()
    ):
        raise ValueError("No view")
    with module.open("rb") as stream:
        content = stream.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise ValueError("Oversized module")
    content.decode("utf-8")
    return content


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
