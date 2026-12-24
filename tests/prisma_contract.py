"""Kaleido against real Prisma code with synthetic data. Run by the CI job `prisma-contract`.

The job checks out a pinned Prisma commit and uses its own test fixtures, its
real HTTP and WebSocket API and an in-memory store. Nothing leaves localhost.
"""

import asyncio
import json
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
from tests.conftest import activate
from tests.conftest import config as config
from tests.conftest import runtime as runtime
from tests.test_manual_change import advance, change, connected, request

from kaleido.adapters.prisma import Prisma, PrismaResolver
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


class Host:
    def __init__(self, peer, installation, tokens):
        url = str(peer.make_url("/"))
        self.stream = Prisma(url, tokens.values["consumer"], installation)
        self.targets = PrismaTargets(url, tokens.values["admin"])
        self.ha = Lights()
        manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
        self.rt = Runtime(
            Store(),
            self.ha,
            PrismaResolver(installation, self.targets),
            lambda: self.stream.ready,
            Authority({TARGET: "kaleido:channel_probe"}),
        )
        self.plugin = Plugin(
            manifest,
            PROBE,
            {"resources": [{"resource": LAMP, "template": "adjustable"}]},
        )
        self.tasks = []

    async def start(self):
        await self.rt.add(self.plugin, {})
        self.slot = self.rt.slots["channel_probe"]
        self.slot.status = PluginState.ACTIVE
        self.tasks = [
            asyncio.create_task(self.targets.run(self.rt.targets_resolved)),
            asyncio.create_task(self.stream.run(self.rt.update)),
        ]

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
    host = Host(server, installation, tokens)
    host.server, host.installation, host.tokens = server, installation, tokens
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
