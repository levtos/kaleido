"""A plugin may ship one PNG that Kaleido shows next to its name."""

import json
import shutil
import struct

import pytest
from pydantic import ValidationError
from test_plugin_ui import PROBE, Settings

from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RUNTIME
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido_sdk import SDK_VERSION, Manifest, selections

API = "/api/v1/plugins/timer_probe/icon.png?version=0.1.0"


def png(width=64, height=64, padding=0):
    header = struct.pack(">I4sII", 13, b"IHDR", width, height)
    return b"\x89PNG\r\n\x1a\n" + header + bytes(padding)


def manifest(**change):
    data = json.loads((PROBE / "manifest.json").read_bytes()) | change
    return Manifest.model_validate(data)


@pytest.mark.parametrize(
    "path",
    [
        "logo.png",
        "../logo.png",
        "/assets/logo.png",
        "assets/../logo.png",
        "assets/logo.svg",
        "src/logo.png",
        "https://example.invalid/logo.png",
        "assets/logo.png?x",
    ],
)
def test_only_a_png_inside_the_package_can_be_declared(path):
    with pytest.raises(ValidationError):
        manifest(icon=path)


def test_an_icon_needs_the_sdk_that_knows_it():
    selections(manifest(icon="assets/logo.png"), {})
    with pytest.raises(ValueError, match="icon"):
        selections(manifest(icon="assets/logo.png", sdk_version="0.4.0"), {})
    assert manifest().icon is None
    assert SDK_VERSION == "0.7.0"  # luma#47 T2/R34


async def serve(aiohttp_client, tmp_path, monkeypatch, content, declared=True):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    source = shutil.copytree(PROBE, tmp_path / "source")
    if declared:
        file = source / "manifest.json"
        data = json.loads(file.read_bytes()) | {"icon": "assets/logo.png"}
        file.write_text(json.dumps(data), encoding="utf-8")
    if content is not None:
        (source / "assets").mkdir()
        (source / "assets/logo.png").write_bytes(content)
    plugin = install(
        tmp_path / "installed", PluginSpec("timer_probe", str(source), "0.1.0", {})
    )
    store = Settings()
    app = host.app_for(None, tmp_path)
    rt = Runtime(
        store, None, PrismaResolver(), lambda: False, Authority(), settings=store
    )
    await rt.add(plugin, {})
    app[RUNTIME].instance = rt
    return await aiohttp_client(app)


async def listed(client):
    (row,) = await (await client.get("/api/v1/plugins")).json()
    return row["icon"]


async def test_a_declared_icon_is_served(aiohttp_client, tmp_path, monkeypatch):
    client = await serve(aiohttp_client, tmp_path, monkeypatch, png(1024, 1024))
    assert await listed(client) is True
    response = await client.get(API)
    assert response.content_type == "image/png"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert await response.read() == png(1024, 1024)
    assert (await client.get(API.replace("0.1.0", "0.2.0"))).status == 404


@pytest.mark.parametrize(
    "content",
    [
        None,
        b"<svg/>",
        png(0, 64),
        png(1025, 64),
        png(64, 4096),
        png(padding=256 * 1024),
    ],
    ids=["missing", "svg", "empty", "wide", "tall", "heavy"],
)
async def test_an_unusable_icon_is_not_served(
    aiohttp_client, tmp_path, monkeypatch, content
):
    client = await serve(aiohttp_client, tmp_path, monkeypatch, content)
    assert (await client.get(API)).status == 404


async def test_without_declaration_nothing_is_served(
    aiohttp_client, tmp_path, monkeypatch
):
    client = await serve(aiohttp_client, tmp_path, monkeypatch, png(), declared=False)
    assert await listed(client) is False
    assert (await client.get(API)).status == 404
