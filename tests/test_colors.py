"""Synthetic image-colors feed, real worker and dispatch transport."""

import asyncio
import json
from base64 import b64encode
from datetime import UTC, datetime

import pytest
from aiohttp import web
from test_dispatch_guards import Transport
from test_e0 import RESOURCE, Memory, publication, stop, until
from test_ke_integration import PINS, TARGETS, Peer

from kaleido.adapters.colors import ColorFeed, decode
from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import Worker
from kaleido.host.options import Options
from kaleido_sdk import (
    SDK_VERSION,
    Action,
    Execution,
    Manifest,
    PluginState,
    selections,
)
from kaleido_sdk.replay import Sample, simulate

SENSOR = "sensor.fixture_grid"
BINDING = {"plugin": "probe", "source": "screen", "entity": SENSOR}
STAMP = datetime(2026, 1, 1, tzinfo=UTC).isoformat()


def row(seq, state="ready"):
    return {
        "entity_id": SENSOR,
        "state": state,
        "attributes": {
            "sequence": seq,
            "captured_at": STAMP,
            "format_version": 1,
            "columns": 32,
            "rows": 18,
            "grid": b64encode(bytes((seq, 2, 3)) * 576).decode()
            if state in ("ready", "black")
            else "",
            "reason": "private fixture",
        },
    }


async def test_grid_burst_and_outage_never_revoke_lamp_dispatch(aiohttp_server):
    peer = Peer()
    app = web.Application()
    app.router.add_get("/ws", peer.connect)
    server = await aiohttp_server(app)
    options = Options(color_sources=[BINDING])
    assert SENSOR not in repr(options)
    ha = HomeAssistantSocket(
        str(server.make_url("/ws")).replace("http:", "ws:"),
        "fixture",
        None,
        targets=PINS,
    )
    seen = []
    ha.colors = ColorFeed(
        options.color_bindings(),
        lambda plugin, source, grid: seen.append(grid.sample.state),
    )
    task = asyncio.create_task(ha.run())
    try:
        await until(lambda: ha.ready)
        generation, verified = ha.generation, ha.verified.copy()
        action = Action(service="light.turn_on")
        targets = list(TARGETS.values())

        def send(i):
            return ha.call(action, targets[i], lambda: ha.generation == generation)

        pending = asyncio.create_task(send(0))
        await until(lambda: peer.sent)
        for state in [row(i) for i in range(1, 51)] + [
            row(51, "black"),
            row(52, "inactive"),
            row(53, "error"),
            None,
        ]:
            await peer.ws.send_json(
                {
                    "type": "event",
                    "event": {
                        "event_type": "state_changed",
                        "data": {"entity_id": SENSOR, "new_state": state},
                    },
                }
            )
        await until(lambda: len(seen) == 54)
        assert seen == ["ready"] * 50 + ["black", "inactive", "error", "error"]
        assert ha.ready and ha.generation == generation and ha.verified == verified
        assert not ha.catalog_dirty.is_set()
        peer.release.set()
        assert (await pending).execution == Execution.SENT
        assert (await send(1)).execution == Execution.SENT
        assert peer.snapshots == 1 and len(peer.sent) == 2
    finally:
        peer.release.set()
        await stop(task)


CODE = """
from kaleido_sdk import Evaluation

def measure_colors(source,grid,inputs,configuration,state):
    offset=configuration["offset"] if inputs["fixture.kaleido"]["requested"].value else 0
    return {"accent":tuple(grid.pixels[offset:offset+3])}

def evaluate(inputs,configuration,state,now,feedback):
    color=inputs.colors["screen"]
    return Evaluation(desired={},reasons=(),due_at=None,state={"sample":color.model_dump(mode="json")})
"""


async def test_only_latest_grid_to_subscriber_and_replay_without_grid(tmp_path):
    directory = tmp_path / "src"
    directory.mkdir()
    (directory / "color_probe.py").write_text(CODE, encoding="utf-8")
    manifest = Manifest(
        id="probe",
        version="0.1.0",
        sdk_version=SDK_VERSION,
        producer_id="probe",
        entrypoint="color_probe:evaluate",
        resources={},
        inputs=[{"contract": RESOURCE, "field": "requested"}],
        config_schema={},
        config_revision=1,
        storage_revision=1,
        legacy="",
        color_sources=["screen"],
    )
    for version in ("0.1.0", "0.2.0", "0.3.0"):
        with pytest.raises(ValueError):
            selections(manifest.model_copy(update={"sdk_version": version}), {})
    store = Memory()
    rt = Runtime(store, Transport(), PrismaResolver(), lambda: True, Authority({}))
    await rt.add(Plugin(manifest, tmp_path, {"offset": 3}), {})
    slot = rt.slots["probe"]
    slot.status = PluginState.ACTIVE
    worker = Worker(tmp_path, manifest.entrypoint)
    try:
        await worker.ready()
        feed = ColorFeed(Options(color_sources=[BINDING]).color_bindings(), rt.color)
        rt.color("probe", "undeclared", decode(row(1)))
        rt.color("unknown", "screen", decode(row(1)))
        for seq in range(1, 30):
            feed.update(SENSOR, row(seq))
        feed.seed([row(1)])
        assert list(slot.grids) == ["screen"]
        await rt._evaluate(slot, worker, publication())
        payload = store.rows[-1]["payload"]
        sample = payload["context"]["colors"]["screen"]
        assert sample["sequence"] == 29 and sample["colors"] == {"accent": [29, 2, 3]}
        assert sample["captured_at"] and sample["state"] == "ready"
        assert len(store.rows) == 1 and "grid" not in json.dumps(store.rows)
        assert SENSOR not in json.dumps(
            store.rows
        ) and "private fixture" not in json.dumps(store.rows)
        namespace = {}
        exec(CODE, namespace)
        replay = Sample(
            inputs=payload["inputs"],
            context=payload["context"],
            configuration=payload["configuration"],
            now=payload["evaluated_at"],
        )
        assert (
            simulate(namespace["evaluate"], replay, {}, manifest=manifest).state
            == slot.state
        )
        broken = row(30)
        broken["attributes"]["grid"] = "!" * 2304
        feed.update(SENSOR, broken)
        await rt._evaluate(slot, worker, publication())
        assert (
            slot.state["sample"]["state"] == "error"
            and not slot.state["sample"]["colors"]
        )
        assert worker.alive and slot.status == PluginState.ACTIVE
    finally:
        await worker.close()
