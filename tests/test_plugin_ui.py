import json
from pathlib import Path

import pytest
from test_e0 import Memory

from kaleido.adapters.ha import display_names
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RUNTIME
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install
from kaleido.core.runtime import Runtime
from kaleido.core.settings import configuration_for
from kaleido.host import __main__ as host

PROBE = Path(__file__).resolve().parents[1] / "examples/plugin-timer-probe"
API = "/api/v1/plugins/timer_probe/"
HEADERS = {"X-Kaleido-Request": "1"}


class Settings(Memory):
    saved = None

    async def read_links(self, name):
        return 0, {}

    def public_parameters(self, values):
        return "password" not in values

    async def read_settings(self, name):
        return self.saved

    async def write_settings(
        self, name, expected, version, values, *, baseline=None, actor="ui"
    ):
        if self.saved and self.saved[0] != expected:
            return None
        self.saved = (expected + 1, version, values)
        return expected + 1


def probe(tmp_path):
    return install(tmp_path, PluginSpec("timer_probe", str(PROBE), "0.1.0", {}))


async def test_ingress_module_settings_conflict_restart(
    aiohttp_client, tmp_path, monkeypatch
):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    store = Settings()
    plugin = probe(tmp_path)
    app = host.app_for(None, tmp_path)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend/index.html").write_text("<head></head>")
    rt = Runtime(
        store, None, PrismaResolver(), lambda: False, Authority(), settings=store
    )
    await rt.add(plugin, {})
    app[RUNTIME].instance = rt
    client = await aiohttp_client(app)
    for header in ("X-Forwarded-Prefix", "X-Ingress-Path"):
        response = await client.get("/", headers={header: "/api/hassio_ingress/test/"})
        assert '<base href="/api/hassio_ingress/test/">' in await response.text()
    response = await client.get(API + "view.mjs?version=0.1.0")
    assert response.content_type == "text/javascript"
    assert await response.read() == (PROBE / "ui/view.mjs").read_bytes()
    assert (await client.get(API + "view.mjs?version=wrong")).status == 404
    assert (await client.get(API + "manifest.json")).status == 404
    endpoint = API + "settings"
    assert (await (await client.get(endpoint)).json())["configuration"] == {
        "delay_seconds": 5
    }
    body = {
        "plugin": "timer_probe",
        "schema_version": 1,
        "revision": 0,
        "configuration": {"delay_seconds": 9},
    }
    assert (await client.put(endpoint, json=body)).status == 403
    for changes in (
        {"plugin": "other"},
        {"revision": True},
        {"configuration": {"delay_seconds": 0}},
        {"schema_version": 2},
    ):
        assert (
            await client.put(endpoint, json=body | changes, headers=HEADERS)
        ).status == 400
    assert store.saved is None
    response = await client.put(endpoint, json=body, headers=HEADERS)
    assert response.status == 200 and (await response.json())["revision"] == 1
    assert (await client.put(endpoint, json=body, headers=HEADERS)).status == 409
    restarted = Runtime(
        store,
        None,
        PrismaResolver(),
        lambda: False,
        authority=Authority(),
        settings=store,
    )
    await restarted.add(plugin, {})
    slot = restarted.slots["timer_probe"]
    assert slot.plugin.configuration == {"delay_seconds": 9}
    assert slot.settings_revision == 1 and not slot.task and not restarted.enabled


def test_import_older_schema_only_with_valid_values(tmp_path):
    manifest = probe(tmp_path).manifest.model_copy(update={"config_revision": 2})
    assert configuration_for(manifest, {}, schema_version=1) == {"delay_seconds": 5}
    for values in ({"delay_seconds": False}, {"delay_seconds": -1}, {"unknown": 2}):
        with pytest.raises(ValueError):
            configuration_for(manifest, values, schema_version=1)
    schema = json.loads('{"$ref":"https://example.invalid/schema"}')
    with pytest.raises(ValueError, match="local"):
        configuration_for(
            manifest.model_copy(update={"config_schema": schema}), {}, schema_version=1
        )


def test_display_names_only_takes_real_friendly_names():
    assert display_names(
        [
            {"entity_id": "light.named", "attributes": {"friendly_name": "Testlampe"}},
            {"entity_id": "light.bare", "attributes": {}},
            {"entity_id": "light.odd"},
        ]
    ) == {"light.named": "Testlampe"}
