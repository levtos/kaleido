"""Kaleido against real Prisma code with synthetic data. Run by the CI job `prisma-contract`.

The job checks out a pinned Prisma commit and uses its own test fixtures, its
real HTTP and WebSocket API and an in-memory store. Nothing leaves localhost.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import core_contracts
import pytest
from core_contracts.adapters.ha import BridgeAdapter
from core_contracts.api import API
from core_contracts.runtime import Runtime as Peer
from core_contracts.security import Tokens
from lamps import Lights, Store
from test_e0 import ROOT, stop, until
from test_prisma_events import BUTTON, MOTION, manifest
from tests import test_beta_sleep as sleep
from tests.conftest import activate
from tests.conftest import config as config
from tests.conftest import runtime as runtime
from tests.test_manual_change import advance, change, connected, request

from kaleido.adapters.prisma import Prisma, PrismaResolver
from kaleido.adapters.prisma_events import EventReason, PrismaEvents
from kaleido.adapters.prisma_targets import PrismaTargets, TargetReason
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido_channel_probe import evaluate
from kaleido_sdk import Manifest, PluginState, snapshot

PEER = Path(core_contracts.__file__).parents[2]
PROBE = ROOT / "examples/plugin-channel-probe"
LAMP, SECOND = "fixture.r01", "fixture.r02"
TARGET, OTHER = "light.private_target", "light.other_target"


def registry(config):
    """Two on/off lamps on two synthetic entities."""
    config["config_schema_version"] = config["fingerprint_version"] = 3
    config["definitions"] = json.loads(
        (PEER / "examples/lighting-templates-v1.json").read_bytes()
    )
    schema = config["definitions"][0]["inputs"][0]["schema"]
    config["sources"][0]["value_schema"] = schema
    config["bindings"][0]["adapter"]["ha_entity_id"] = TARGET
    config["sources"].append(
        {**config["sources"][0], "source_id": "source.b", "physical_source_key": "b"}
    )
    config["bindings"].append(
        {
            **config["bindings"][0],
            "binding_id": "binding.b",
            "source_id": "source.b",
            "adapter": {"kind": "ha_state", "ha_entity_id": "light.second_target"},
        }
    )
    for name, source in ((LAMP, "source.a"), (SECOND, "source.b")):
        config["contracts"].append(
            {
                "contract_id": name,
                "type_id": "resource.light",
                "type_version": 1,
                "enabled": True,
                "parameters": {},
                "inputs": [{"name": "power", "ref": source}],
            }
        )
    return config


class Worker:
    """The example's real evaluator without its process."""

    def __init__(self):
        self.requests = []

    async def evaluate(self, request):
        self.requests.append(request)
        assert "_target" not in request.model_dump_json()
        return evaluate(
            snapshot(request.inputs, request.context),
            request.configuration,
            request.state,
            request.now,
            request.feedback,
        )


def probe():
    manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
    values = {"resources": [{"resource": LAMP, "template": "adjustable"}]}
    return Plugin(manifest, PROBE, values)


class Host:
    def __init__(self, peer, installation, tokens, plugin):
        self.server, self.installation, self.tokens = peer, installation, tokens
        url = str(peer.make_url("/"))
        self.stream = Prisma(url, tokens.values["consumer"], installation)
        # Prisma 2.0 has a key that may only look up targets, 1.3.0 has not.
        key = tokens.values.get("target_read", tokens.values["admin"])
        self.targets = PrismaTargets(url, key)
        self.ha = Lights()
        self.rt = Runtime(
            Store(),
            self.ha,
            PrismaResolver(installation, self.targets),
            lambda: self.stream.ready,
            Authority({TARGET: "kaleido:channel_probe"}),
        )
        self.plugin = plugin
        self.events = PrismaEvents(url, tokens.values["consumer"], self.rt)
        self.rt.on_listening = self.events.changed
        self.tasks = []

    async def start(self):
        await self.rt.add(self.plugin, {})
        self.slot = self.rt.slots[self.plugin.manifest.id]
        self.slot.status = PluginState.ACTIVE
        self.slot.activation = "activation-1"
        self.slot.task = asyncio.create_task(asyncio.sleep(0))
        self.tasks = [
            asyncio.create_task(self.targets.run(self.rt.targets_resolved)),
            asyncio.create_task(self.stream.run(self.publish)),
            asyncio.create_task(self.events.run()),
        ]

    def publish(self, publication):
        self.rt.update(publication)
        self.events.notice(publication)

    async def close(self):
        for task in self.tasks:
            await stop(task)

    async def opened(self, check=lambda fields: True):
        await until(
            lambda: (
                LAMP in self.slot.channels and check(self.slot.channels[LAMP].fields)
            )
        )
        return self.slot.channels[LAMP]

    async def step(self):
        worker = Worker()
        self.slot.wakeup.clear()
        await self.rt._evaluate(self.slot, worker, self.rt.publication)
        return worker.requests[0]


@pytest.fixture
async def peer(runtime, config, aiohttp_server, tmp_path):
    adapter = await connected(runtime, config)
    config = registry(config)
    await activate(runtime, config)
    tokens = Tokens(tmp_path)
    installation = str(uuid4())
    server = await aiohttp_server(API(runtime, tokens, installation).application())
    host = Host(server, installation, tokens, probe())
    await host.start()
    yield runtime, config, adapter, host
    await host.close()


def power(value):
    return lambda fields: fields["actual"].value["power"] is value


async def test_lamp_states_and_same_target_after_activation(peer):
    runtime, config, adapter, host = peer
    await until(lambda: host.slot.bindings == {LAMP: TARGET})
    # Bound but never observed: no channel, and no claim that it is off.
    assert not host.slot.channels
    await change(adapter, "first", kind="snapshot")
    first = await host.opened()
    assert first.fields["origin"].status == "unknown"
    assert first.fields["observation_id"].status == "unknown"
    # Attribution is pending, then settled by the registered context.
    await change(adapter, "automatic", user="synthetic", old="on", new="off")
    seen = await host.opened(power(False))
    assert seen.fields["origin"].status == "unknown"
    assert seen.fields["observation_id"].status == "valid"
    assert (await adapter.incoming_registration(request(adapter, "automatic")))[
        "status"
    ] == "accepted"
    seen = await host.opened(lambda f: f["origin"].value == "automatic")
    assert seen.observed_at > first.observed_at
    # The same value reported again is a new measurement of the same lamp.
    await change(adapter, "again", user="synthetic", old="off", new="off")
    again = await host.opened(
        lambda f: host.slot.channels[LAMP].observation_ref != seen.observation_ref
    )
    assert again.observed_at > seen.observed_at
    epoch = host.slot.event_epoch
    revision = runtime.state.active_revision
    config["contracts"][0]["display_name"] = "unrelated change"
    await activate(runtime, config)
    await until(lambda: host.slot.revisions.get(LAMP) == str(revision + 1))
    after = await host.opened()
    assert after.fields["origin"].status == "unknown"
    assert after.binding_ref == first.binding_ref and host.slot.event_epoch == epoch


async def test_manual_change_survives_restart_and_activation(peer, aiohttp_server):
    """The exception lives in the plugin. An unknown origin must not erase it."""
    runtime, config, adapter, host = peer
    await change(adapter, "first", kind="snapshot")
    await change(adapter, "hand", user="synthetic-person")
    await advance(runtime, 6)
    await host.opened(lambda f: f["origin"].value == "manual")
    await host.step()
    assert host.slot.state["manual"] == [LAMP]
    binding = host.slot.channels[LAMP].binding_ref

    config["contracts"][0]["display_name"] = "unrelated change"
    await activate(runtime, config)
    await until(
        lambda: host.slot.revisions.get(LAMP) == str(runtime.state.active_revision)
    )
    await still_manual(host, binding)

    # A restart: same database, new process, new epoch, same address.
    epoch, port = host.rt.publication.epoch, host.server.port
    await host.server.close()
    await runtime.stop()
    restarted = Peer(runtime.store, runtime.clock, runtime.types)
    restarted.installation_id = runtime.installation_id
    await restarted.start()
    try:
        assert restarted.state.epoch_id != epoch
        adapter = BridgeAdapter(restarted, None, "", "")
        adapter.protocol_selected = restarted.bridge_protocol_selected = 2
        restarted.bridge_features = ["context_registration_v1"]
        adapter.contexts.set_epoch("ha-first")
        await restarted.submit("bridge_state", ("connected", "connected"))
        api = API(restarted, host.tokens, host.installation).application()
        host.server = await aiohttp_server(api, port=port)
        await change(adapter, "second", kind="snapshot")
        await until(
            lambda: (
                getattr(host.rt.publication, "epoch", None) == restarted.state.epoch_id
            ),
            10,
        )
        await still_manual(host, binding)
    finally:
        await restarted.stop()


async def still_manual(host, binding):
    seen = await host.opened(lambda f: f["origin"].status == "unknown")
    assert seen.binding_ref == binding
    request = await host.step()
    assert request.context.resources[LAMP].fields["origin"].status == "unknown"
    assert host.slot.state["manual"] == [LAMP] and not host.slot.desired


async def test_other_target_and_partial_revision(peer):
    runtime, config, adapter, host = peer
    await change(adapter, "first", kind="snapshot")
    first = await host.opened()
    epoch = host.slot.event_epoch
    # A registry revision beyond the lamp's own is what a partial save leaves.
    answers = []
    original = host.targets._query

    async def record(session, resource):
        answers.append(host.targets.registry_revision)
        await original(session, resource)

    host.targets._query = record
    config["bindings"][0]["adapter"]["ha_entity_id"] = OTHER
    await activate(runtime, config)
    await until(lambda: host.slot.bindings == {LAMP: OTHER})
    assert host.slot.references[LAMP] != first.binding_ref
    assert host.slot.event_epoch != epoch
    assert answers == [runtime.state.active_revision]
    assert host.targets.reason == TargetReason.RESOLVED
    assert host.rt._claims(host.slot) == {OTHER}


def with_hallway(build):
    """Prisma's synthetic sleep configuration plus one real motion contract."""
    templates = json.loads((PEER / "examples/activity-templates-v1.json").read_bytes())
    definition = next(d for d in templates if d["type_id"] == "presence.hallway")

    def configured(config, **options):
        document = build(config, **options)
        document["definitions"].append(definition)
        like = next(
            s for s in document["sources"] if s["source_id"] == "source.hallway"
        )
        for name in ("motion", "door", "arrival"):
            document["sources"].append(
                {**like, "source_id": f"source.{name}", "physical_source_key": name}
            )
            document["bindings"].append(
                {
                    "binding_id": f"binding.{name}",
                    "source_id": f"source.{name}",
                    "adapter": {"kind": "manual"},
                }
            )
        document["contracts"].append(
            {
                "contract_id": MOTION.contract,
                "type_id": "presence.hallway",
                "type_version": definition["type_version"],
                "enabled": True,
                "parameters": {},
                "inputs": [
                    {"name": n, "ref": f"source.{n}"}
                    for n in ("motion", "door", "arrival")
                ],
            }
        )
        return document

    return configured


def on_time(runtime):
    """Prisma's test clock follows the real one, because events expire for real."""
    behind = datetime.now(UTC) - runtime.clock.now_utc()
    runtime.clock.advance(max(behind.total_seconds(), 0.001))


async def press(runtime, source, button, gesture):
    on_time(runtime)
    values = {"source": source, "button": button, "gesture": gesture}
    result = await sleep.command(runtime, "button_gesture", str(uuid4()), values)
    assert result["status"] == "accepted"


async def test_buttons_and_motion(
    runtime, config, aiohttp_server, tmp_path, monkeypatch
):
    monkeypatch.setattr(sleep, "configuration", with_hallway(sleep.configuration))
    on_time(runtime)
    await sleep.ready(runtime, config, wake_time="13:02")
    for name in ("motion", "door", "arrival"):
        await sleep.observe(runtime, name, False, kind="snapshot")
    await press(runtime, "room", "on_key", "short")  # Before Kaleido has started.
    tokens, installation = Tokens(tmp_path), str(uuid4())
    server = await aiohttp_server(API(runtime, tokens, installation).application())
    host = Host(server, installation, tokens, Plugin(manifest(), ROOT, {}))
    await host.start()
    try:
        streams = host.events.streams
        await until(
            lambda: len(streams) == 2 and all(s.members for s in streams.values())
        )
        slot = host.slot
        assert not slot.events and host.events.reason == EventReason.READING
        assert "sleep.flow" in host.rt.publication.types.values()

        # Two fast presses of the same key are two events, each within a second.
        await press(runtime, "room", "on_key", "short")
        await press(runtime, "room", "on_key", "short")
        await until(lambda: len(slot.events) == 2, 1)
        assert [ev.sequence for ev in slot.events] == [2, 3]
        assert {ev.kind for ev in slot.events} == {"press"}
        assert slot.events[0].payload == {"button": "on_key", "gesture": "short"}

        on_time(runtime)
        await sleep.observe(runtime, "motion", True)
        await until(lambda: len(slot.events) == 3, 1)
        assert slot.events[2].stream == MOTION.name
        assert slot.events[2].kind == "walk" and slot.events[2].payload["active"]
        assert [ev.order for ev in slot.events] == [1, 2, 3]

        # Prisma itself declares a cursor it cannot continue.
        streams[BUTTON].after = f"{runtime.state.epoch_id}:999"
        await press(runtime, "room", "off_key", "short")
        await until(lambda: slot.cause == "event_gap", 1)
        assert len(slot.events) == 3
        await press(runtime, "room", "off_key", "short")
        await until(lambda: len(slot.events) == 4, 1)

        # Without an active sleep contract nothing announces a button.
        assert host.events._interval(BUTTON) == 20
        document = sleep.configuration(config)
        document["contracts"] = [
            c for c in document["contracts"] if c["type_id"] != "sleep.flow"
        ]
        await activate(runtime, document)
        await until(lambda: host.events._interval(BUTTON) == 2)
    finally:
        await host.close()
