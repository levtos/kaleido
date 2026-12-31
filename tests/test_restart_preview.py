import asyncio
import multiprocessing
import os
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from aiohttp import web
from lamps import Lights, Store, lamp, lamps, resolver
from test_colors import CODE, SENSOR, row
from test_e0 import ROOT
from test_ke_integration import PROBE

from kaleido.adapters.colors import ColorFeed
from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.api.http import RUNTIME, RuntimeRef, install_routes
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import Worker
from kaleido_sdk import SDK_VERSION, Action, Manifest, Once, PluginState
from kaleido_sdk.testing import published

LAMP = "fixture.r01"
TARGET = "light.fixture_restart"
OLD = Action(service="light.turn_on", data={"brightness": 50})


class ConfirmedLights(Lights):
    confirmed = True

    def confirms(self, entity, power, at):
        return self.confirmed and entity == TARGET and power

    async def call(self, action, entity, valid):
        receipt = await super().call(action, entity, valid)
        if self.calls:
            self.action = action
        return receipt


async def start(store, ha, name, wanted, *, origin=None):
    manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
    plugin = Plugin(
        manifest.model_copy(update={"id": name}),
        PROBE,
        {"resources": [{"resource": LAMP, "template": "adjustable"}]},
    )
    rt = Runtime(
        store,
        ha,
        resolver({LAMP: TARGET}),
        lambda: True,
        Authority({TARGET: "kaleido:" + name}),
    )
    await rt.add(plugin, migrations_from(PROBE / "migrations"))
    publication = lamps(
        {LAMP: lamp(LAMP, brightness=100, origin=origin, observation="current")},
        extra={"fixture.commands": {"levels": published({LAMP: wanted})}},
    )
    rt.update(publication)
    rt.set_enabled(True)
    slot = rt.slots[name]
    slot.status = PluginState.ACTIVE
    return rt, slot, publication


def crash(name, once):
    class Crashing(ConfirmedLights):
        async def call(self, action, entity, valid):
            assert valid()
            os._exit(73)

    async def send():
        db = await Postgres.open(
            migrations_from(ROOT / "migrations"),
            lambda value: value,
            dsn=os.environ["KALEIDO_TEST_DATABASE"],
        )
        rt, slot, publication = await start(db, Crashing(), name, 50)
        action = (
            Once(
                id="single",
                resource=LAMP,
                action=OLD,
                valid_until=datetime.now(UTC) + timedelta(seconds=30),
            )
            if once
            else None
        )
        await rt._dispatch(slot, publication, LAMP, OLD, lambda: True, action)

    asyncio.run(send())


@pytest.mark.skipif(
    not os.environ.get("KALEIDO_TEST_DATABASE"), reason="Isolated PostgreSQL required"
)
@pytest.mark.parametrize(
    ("wanted", "origin", "once", "sent"),
    [
        (100, None, False, None),
        (180, None, False, 180),
        (180, "manual", False, None),
        (180, None, True, None),
    ],
)
async def test_crash_recovers_only_a_current_repeatable_light_goal(
    wanted, origin, once, sent
):
    name = f"restart_{uuid4().hex}"
    process = multiprocessing.get_context("spawn").Process(
        target=crash, args=(name, once)
    )
    process.start()
    try:
        await asyncio.to_thread(process.join, 15)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            await asyncio.to_thread(process.join, 5)
        process.close()
    db = await Postgres.open(
        migrations_from(ROOT / "migrations"),
        lambda value: value,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )
    ha = ConfirmedLights()
    rt, slot, publication = await start(db, ha, name, wanted, origin=origin)
    worker = Worker(PROBE, slot.plugin.manifest.entrypoint)
    try:
        await worker.ready()
        assert slot.uncertain == {LAMP}
        ha.confirmed = False
        await rt._recover_guards(slot, publication)
        assert slot.uncertain == {LAMP}
        ha.confirmed = True
        await rt._evaluate(slot, worker, publication)
        assert slot.uncertain == ({LAMP} if once else set())
        assert len(ha.calls) == (1 if sent else 0), (slot.latest, slot.last_feedback)
        if sent:
            assert ha.action.data["brightness"] == sent
        if once:
            assert not await db.reserve(name, "single")
        else:
            assert await db.guarded(name) == set()
    finally:
        await worker.close()
        await rt.close()
        await db.pool.close()


async def test_shutdown_waits_for_an_open_send_and_refuses_new_work():
    store, ha = Store(), ConfirmedLights()
    rt, slot, publication = await start(store, ha, "shutdown_fixture", 50)
    ha.release.clear()
    slot.outbox.task = asyncio.create_task(
        rt._dispatch(slot, publication, LAMP, OLD, lambda: True)
    )
    async with asyncio.timeout(1):
        while not ha.calls:
            await asyncio.sleep(0.01)
    stopping = asyncio.create_task(rt.stop_sending())
    await asyncio.sleep(0)
    assert rt.closing and not rt.enabled and not stopping.done()
    ha.release.set()
    await stopping
    assert not slot.uncertain
    await rt._dispatch(slot, publication, LAMP, OLD, lambda: True)
    assert len(ha.calls) == 1
    await rt.close()


async def test_preview_scoped_to_the_plugin_and_never_journalled(
    tmp_path, aiohttp_client, monkeypatch
):
    name = "preview"
    manifest = Manifest(
        id=name,
        version="0.1.0",
        sdk_version=SDK_VERSION,
        producer_id=name,
        entrypoint="preview:evaluate",
        resources={},
        config_schema={},
        config_revision=1,
        storage_revision=1,
        legacy="",
        color_sources=["screen", "unlinked"],
        view={
            "title": "Preview",
            "entrypoint": "view.mjs",
            "design_system_version": "1.0.0",
        },
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "preview.py").write_text(CODE, encoding="utf-8")
    store, ha = Store(), ConfirmedLights()
    rt = Runtime(store, ha, resolver({}), lambda: True, Authority({}))
    await rt.add(Plugin(manifest, tmp_path, {}), {})
    ha.colors = ColorFeed({(name, "screen"): SENSOR}, rt.color)
    ha.colors.update(SENSOR, row(42))
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    install_routes(app)
    client = await aiohttp_client(app)
    base = f"/api/v1/plugins/{name}/live-color"
    time = 10.0
    monkeypatch.setattr("kaleido.core.runtime.monotonic", lambda: time)
    assert (await client.post(f"{base}/stranger")).status == 404
    assert (
        await client.post("/api/v1/plugins/stranger/live-color/screen")
    ).status == 404
    assert (await (await client.post(f"{base}/unlinked")).json())["state"] == "unlinked"
    assert not rt.color_requests()
    result = await client.post(f"{base}/screen")
    assert result.headers["Cache-Control"] == "no-store"
    frame = await result.json()
    assert frame["state"] == "ready" and frame["captured_at"]
    assert frame["pixels"] == b64encode(bytes((42, 2, 3)) * 576).decode()
    assert rt.color_requests() == {(name, "screen")}
    time += 4.1
    assert not rt.color_requests()
    assert not store.rows
