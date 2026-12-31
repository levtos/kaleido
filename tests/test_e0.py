from __future__ import annotations

import ast
import asyncio
import copy
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
import yaml
from aiohttp import web
from aiohttp._websocket.reader import WebSocketReader
from pydantic import SecretStr

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import Prisma, PrismaReason, PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install
from kaleido.core.runtime import Runtime
from kaleido.host.__main__ import app_for
from kaleido.host.options import Options
from kaleido.host.security import JsonLog, Redactor
from kaleido.ports.interfaces import Publication
from kaleido_sdk import Action, Execution, Manifest, Once
from kaleido_sdk.testing import published

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/plugin-synthetic"
RESOURCE = "fixture.kaleido"
TARGET = "switch.fixture"
DEVICE = "switch.simulated_pc"


class Memory:
    def __init__(self):
        self.rows = []
        self.actions = set()
        self.guards = set()
        self.activations = {}

    @asynccontextmanager
    async def atomic(self):
        old = self.activations.copy(), self.guards.copy(), self.rows.copy()
        try:
            yield
        except BaseException:
            self.activations, self.guards, self.rows = old
            raise

    async def active(self, plugin):
        return self.activations.get(plugin, False)

    async def set_active(self, plugin, enabled):
        self.activations[plugin] = enabled

    async def prepare(self, manifest, migrations):
        return {}

    async def evaluation(self, plugin, before, after, decision):
        if decision:
            await self.append("decision", plugin, decision)

    async def append(self, kind, plugin, payload):
        self.rows.append(
            {"kind": kind, "plugin": plugin, "payload": copy.deepcopy(payload)}
        )

    async def guarded(self, plugin):
        return {resource for name, resource in self.guards if name == plugin}

    async def restart_actions(self, plugin):
        guarded = await self.guarded(plugin)
        result = {}
        for row in self.rows:
            payload = row["payload"]
            if (
                row["kind"] == "attempt"
                and row["plugin"] == plugin
                and payload["resource"] in guarded
            ):
                if payload["action_id"] is None:
                    result[payload["resource"]] = Action.model_validate(
                        payload["action"]
                    )
                else:
                    result.pop(payload["resource"], None)
        return result

    async def protect(self, plugin, resource):
        if (plugin, resource) in self.guards:
            return False
        self.guards.add((plugin, resource))
        return True

    async def release(self, plugin, resource):
        self.guards.discard((plugin, resource))

    async def reserve(self, plugin, action_id):
        key = (plugin, action_id)
        if key in self.actions:
            return False
        self.actions.add(key)
        return True

    async def journal(self, limit, before=None):
        return self.rows[-limit:]


class MemoryResolver:
    def __init__(self, targets):
        self.targets = targets

    def follow(self, publication, resources):
        pass

    def reference(self, resource, target):
        return "ref-" + resource

    def resolve(self, fields, resource):
        return self.targets.get(resource)


async def until(check, timeout=8):
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.01)


def fields(requested=True, actual=False, entity=TARGET):
    return {
        RESOURCE: {
            "requested": published(requested),
            "actual": published(actual),
            "manual": published(False),
            "entity_id": published(entity),
        }
    }


def publication(sequence=1, **values):
    return Publication(
        fields(**values), "synthetic-source-ref", "epoch-a", sequence, datetime.now(UTC)
    )


class FakeHA:
    def __init__(self):
        self.app = web.Application()
        self.app.router.add_get("/ws", self.connect)
        self.calls = []
        self.registration_status = "accepted"
        self.drop = False
        self.socket = None
        self.subscriptions = {}
        self.registry = {"platform": "mqtt", "id": "fixture", "unique_id": "probe"}
        self.states = [
            {"entity_id": TARGET, "state": "off"},
            {"entity_id": DEVICE, "state": "off"},
            {
                "entity_id": "group.outside",
                "attributes": {"entity_id": ["switch.outside"]},
            },
        ]
        self.services = {
            "switch": {"turn_on": {}, "turn_off": {}},
            "traber": {
                "register_context": {
                    "fields": {"context_id": {}, "producer_id": {}, "lifetime_s": {}}
                }
            },
        }

    async def connect(self, request):
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.socket = socket
        await socket.send_json({"type": "auth_required"})
        assert (await socket.receive_json())["type"] == "auth"
        await socket.send_json({"type": "auth_ok"})
        async for message in socket:
            data = message.json()
            kind = data["type"]
            result = None
            if kind == "subscribe_events":
                self.subscriptions[data["event_type"]] = data["id"]
            elif kind == "get_services":
                result = self.services
            elif kind == "get_config":
                result = {}
            elif kind == "get_states":
                result = self.states
            elif kind == "config/entity_registry/get":
                result = {"entity_id": data["entity_id"], **self.registry}
            elif kind == "call_service":
                self.calls.append(data)
                if data["domain"] in {"traber", "orbis"}:
                    result = {
                        "response": {
                            "status": self.registration_status,
                            "reason": "busy",
                        }
                    }
                elif self.drop:
                    self.drop = False
                    await socket.close()
                    break
                else:
                    result = {"context": {"id": "test-command-context"}}
            else:
                raise AssertionError("Unexpected HA operation")
            await socket.send_json(
                {
                    "id": data["id"],
                    "type": "result",
                    "success": True,
                    "result": result,
                }
            )
        return socket

    async def event(self, event_type):
        await self.socket.send_json(
            {"type": "event", "id": self.subscriptions[event_type], "event": {}}
        )


class FakePrisma:
    def __init__(self, installation):
        self.app = web.Application()
        self.app.router.add_get("/api/v1/info", self.info)
        self.app.router.add_get("/api/v1/ws", self.connect)
        self.installation = installation
        self.info_status = 200
        self.subscriptions = 0
        self.socket = None
        self.subscribed = asyncio.Event()
        self.resubscribed = asyncio.Event()
        self.connections = 0

    async def info(self, request):
        assert request.headers.get("Authorization", "").startswith("Bearer ")
        if self.info_status != 200:
            return web.Response(status=self.info_status)
        return web.json_response({"installation_id": self.installation})

    async def connect(self, request):
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.socket = socket
        self.connections += 1
        hello = await socket.receive_json()
        if hello.get("expected_installation_id") != self.installation:
            await socket.send_json({"type": "installation_mismatch"})
            return socket
        await socket.send_json(
            {"type": "welcome", "installation_id": self.installation}
        )
        await self.service_state(True)
        async for message in socket:
            if message.json()["id"] == "resync":
                self.resubscribed.set()
            else:
                self.subscriptions += 1
                self.subscribed.set()
        return socket

    async def service_state(self, confirmed):
        await self.socket.send_json(
            {"type": "service_state", "publication_confirmed": confirmed}
        )

    async def publish(self, kind, sequence, *, confirmed=True, **values):
        await self.socket.send_json(
            {
                "type": kind,
                "epoch_id": "epoch-a",
                "prev_seq": sequence - 1,
                "publication_seq": sequence,
                "publication_confirmed": confirmed,
                "contracts": {
                    contract: {
                        "fields": {
                            name: value.model_dump(mode="json")
                            for name, value in items.items()
                        }
                    }
                    for contract, items in fields(**values).items()
                },
            }
        )


@pytest.mark.parametrize("confirmed", [True, False])
async def test_prisma_welcome_service_state_then_snapshot(
    aiohttp_server, confirmed, caplog
):
    fake = FakePrisma(uuid4().hex)
    server = await aiohttp_server(fake.app)
    token = uuid4().hex
    prisma = Prisma(str(server.make_url("/")), token, fake.installation)
    publications = []
    with caplog.at_level(logging.INFO, logger="kaleido.adapters.prisma"):
        task = asyncio.create_task(prisma.run(publications.append))
        try:
            await until(
                lambda: (
                    fake.subscriptions == 1
                    and prisma.reason == PrismaReason.WAITING_SNAPSHOT
                )
            )
            assert not prisma.ready
            await fake.publish("snapshot", 1, confirmed=confirmed)
            if not confirmed:
                await until(
                    lambda: prisma.reason == PrismaReason.PUBLICATION_UNCONFIRMED
                )
                assert not prisma.ready and not any(publications)
                await fake.service_state(True)
                await until(lambda: fake.subscriptions == 2)
                assert not prisma.ready and not any(publications)
                await fake.publish("snapshot", 2)
            await until(lambda: prisma.ready)
            assert prisma.reason == PrismaReason.SNAPSHOT_CONFIRMED
            assert fake.connections == (1 if confirmed else 2)
            assert [item.sequence for item in publications if item] == [
                1 if confirmed else 2
            ]
        finally:
            await stop(task)
    logs = [
        JsonLog(Redactor()).format(record)
        for record in caplog.records
        if record.name == "kaleido.adapters.prisma"
    ]
    assert token not in "".join(logs) and fake.installation not in "".join(logs)
    entries = [json.loads(line) for line in logs]
    assert all(
        entry["event"] == "prisma_connection_state" and entry["attempts"] >= 1
        for entry in entries
    )
    assert entries[-1]["reason"] == "snapshot_confirmed"


@pytest.mark.parametrize(
    "reason", [PrismaReason.TOKEN_REJECTED, PrismaReason.INSTALLATION_MISMATCH]
)
async def test_prisma_auth_recovers_after_sixty_seconds(aiohttp_server, reason):
    installation = uuid4().hex
    fake = FakePrisma(
        uuid4().hex if reason == PrismaReason.INSTALLATION_MISMATCH else installation
    )
    fake.info_status = 401 if reason == PrismaReason.TOKEN_REJECTED else 200
    server = await aiohttp_server(fake.app)
    waits = asyncio.Queue()
    retry = asyncio.Event()

    async def sleep(seconds):
        waits.put_nowait(seconds)
        await retry.wait()

    prisma = Prisma(str(server.make_url("/")), uuid4().hex, installation, sleep=sleep)
    task = asyncio.create_task(prisma.run(lambda publication: None))
    try:
        assert await asyncio.wait_for(waits.get(), 3) == 60
        assert not prisma.ready and prisma.reason == reason
        assert prisma.attempts == 1 and fake.connections == 0
        fake.info_status = 200
        fake.installation = installation
        retry.set()
        await until(fake.subscribed.is_set)
        await fake.publish("snapshot", 1)
        await until(lambda: prisma.ready)
        assert prisma.attempts == 2
    finally:
        await stop(task)


async def start_ha(aiohttp_server, target=TARGET, *, fake=None):
    fake = fake or FakeHA()
    server = await aiohttp_server(fake.app)
    adapter = HomeAssistantSocket(
        str(server.make_url("/ws")).replace("http:", "ws:"), "fixture", target
    )
    task = asyncio.create_task(adapter.run())
    await until(lambda: adapter.ready)
    return fake, adapter, task


async def stop(task):
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def add_plugin(runtime, directory, source=EXAMPLE, name="synthetic"):
    plugin = install(directory, PluginSpec(name, str(source), "0.1.0", {}))
    await runtime.add(plugin, migrations_from(plugin.directory / "migrations"))
    return runtime.slots[name]


@pytest.mark.parametrize("origin", ["accepted", "rejected", "unknown_result"])
async def test_complete_prisma_worker_websocket_journal(
    aiohttp_server, tmp_path, origin
):
    fake_ha, ha, ha_task = await start_ha(aiohttp_server)
    fake_ha.registration_status = origin
    fake_prisma = FakePrisma(uuid4().hex)
    prisma_server = await aiohttp_server(fake_prisma.app)
    prisma = Prisma(
        str(prisma_server.make_url("/")), "fixture", fake_prisma.installation
    )
    memory = Memory()
    runtime = Runtime(
        memory,
        ha,
        PrismaResolver(),
        lambda: prisma.ready,
        Authority({TARGET: "kaleido:synthetic"}),
    )
    ha.on_ready = lambda: runtime.refresh("HA returned")
    slot = await add_plugin(runtime, tmp_path)
    prisma_task = asyncio.create_task(prisma.run(runtime.update))
    try:
        assert slot.desired == {}
        await until(fake_prisma.subscribed.is_set)
        with pytest.raises(ValueError, match="confirmed Prisma snapshot"):
            await runtime.set_active("synthetic", True)
        await fake_prisma.publish("snapshot", 1, requested=True, actual=True)
        await until(lambda: runtime.publication is not None)
        await runtime.set_active("synthetic", True)
        await until(lambda: bool(slot.desired))
        assert not fake_ha.calls
        await fake_prisma.publish("delta", 2)
        await until(
            lambda: any(
                row["payload"].get("execution") == "paused" for row in memory.rows
            )
        )
        assert not fake_ha.calls
        assert slot.worker.process.pid != os.getpid()
        runtime.set_enabled(True)
        await until(
            lambda: any(row["payload"].get("origin") == origin for row in memory.rows)
        )
        assert len(fake_ha.calls) == 2
        action, register = fake_ha.calls
        assert action["target"] == {"entity_id": TARGET}
        assert register["service_data"] == {
            "context_id": "test-command-context",
            "producer_id": "kaleido.synthetic",
            "lifetime_s": 60,
        }
        assert register["return_response"]
        entries = [row["payload"] for row in memory.rows if row["kind"] == "decision"]
        assert entries[-1]["inputs"][RESOURCE]["requested"]["value"] is True
        assert "entity_id" not in entries[-1]["inputs"][RESOURCE]
        assert entries[-1]["publication_seq"] == 2 and entries[-1]["epoch"] == "epoch-a"
        assert entries[-1]["installation_ref"] == prisma.installation_ref
        assert fake_prisma.installation not in json.dumps(memory.rows)
        assert TARGET not in json.dumps(memory.rows)
        execution = next(
            row["payload"] for row in memory.rows if row["kind"] == "execution"
        )
        assert (
            execution["binding_ref"] == PrismaResolver().reference(RESOURCE, TARGET)
            and execution["context_id"] == "test-command-context"
        )
        assert execution["correlation_id"] == entries[-1]["correlation_id"]
        elapsed = datetime.fromisoformat(execution["sent_at"]) - datetime.fromisoformat(
            entries[-1]["evaluated_at"]
        )
        print(
            f"E0 synthetic evaluation start to dispatch: {elapsed.total_seconds() * 1000:.1f} ms"
        )
        count = len(memory.rows)
        runtime.refresh("unchanged")
        await until(lambda: not slot.wakeup.is_set())
        await fake_prisma.publish("delta", 4, requested=False, actual=True)
        await until(fake_prisma.resubscribed.is_set)
        assert not prisma.ready
        runtime.refresh("during resync")
        await until(lambda: not slot.wakeup.is_set())
        assert len(memory.rows) == count
        assert len(fake_ha.calls) == 2
        await fake_prisma.publish("snapshot", 4, requested=True, actual=True)
        await until(lambda: slot.desired[RESOURCE].action is None)
        assert len(fake_ha.calls) == 2
    finally:
        await runtime.close()
        await stop(prisma_task)
        await stop(ha_task)


async def test_restore_activation_waits_for_confirmed_snapshot(
    aiohttp_server, tmp_path
):
    fake, ha, task = await start_ha(aiohttp_server)
    memory = Memory()
    runtime = Runtime(
        memory,
        ha,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: "kaleido:synthetic"}),
    )
    await memory.set_active("synthetic", True)
    slot = await add_plugin(runtime, tmp_path)
    restoring = asyncio.create_task(runtime.restore_active())
    try:
        assert not slot.desired and not slot.task
        runtime.update(publication(requested=True, actual=True))
        await restoring
        await until(lambda: RESOURCE in slot.desired)
        assert slot.desired[RESOURCE].action is None
        assert not fake.calls and not runtime.enabled
    finally:
        await stop(restoring)
        await runtime.close()
        await stop(task)


async def test_context_registration_tracks_service_changes(aiohttp_server):
    fake, ha, task = await start_ha(aiohttp_server)
    try:
        for domain in ("traber", "orbis", "traber"):
            await until(lambda: f"{domain}.register_context" in ha.catalog)
            result = await ha.register("example", "synthetic", 60)
            assert result.status == "accepted"
            other = "orbis" if domain == "traber" else "traber"
            fake.services[other] = fake.services.pop(domain)
            await fake.event("service_registered")
        assert [row["domain"] for row in fake.calls] == ["traber", "orbis", "traber"]
    finally:
        await stop(task)


async def test_ha_loss_and_catalogue_changes(aiohttp_server, tmp_path):
    fake, ha, task = await start_ha(aiohttp_server)
    fake.drop = True
    memory = Memory()
    runtime = Runtime(
        memory,
        ha,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: "kaleido:synthetic"}),
    )
    ha.on_ready = lambda: runtime.refresh("HA returned")
    await add_plugin(runtime, tmp_path)
    try:
        runtime.update(publication())
        await runtime.set_active("synthetic", True)
        runtime.set_enabled(True)
        await until(
            lambda: any(
                r["payload"].get("execution") == "unknown_outcome" for r in memory.rows
            )
        )
        await until(lambda: ha.ready)
        await until(
            lambda: any(
                r["payload"].get("execution") == "suppressed" for r in memory.rows
            )
        )
        assert len(fake.calls) == 1
        del fake.services["switch"]["turn_off"]
        await fake.event("service_removed")
        await until(lambda: "switch.turn_off" in ha.removed)
        fake.services["switch"]["turn_on"]["fields"] = {"added": {}}
        await fake.event("service_registered")
        await until(lambda: "switch.turn_on" in ha.changed)
        assert not ha.allows("switch.turn_on", TARGET)
    finally:
        await runtime.close()
        await stop(task)


async def test_ha_c_reader_accepts_large_state_message(aiohttp_server):
    assert WebSocketReader.__module__ == "aiohttp._websocket.reader_c"
    fake = FakeHA()
    fake.states.append(
        {
            "entity_id": "group.large_snapshot",
            "attributes": {"entity_id": [TARGET], "fixture": "x" * (5 * 1024 * 1024)},
        }
    )
    _, ha, task = await start_ha(aiohttp_server, fake=fake)
    try:
        assert ha.members("group.large_snapshot") == frozenset({TARGET})
    finally:
        await stop(task)


async def test_unknown_outcome_requires_pause_and_manual_activation(
    aiohttp_server, tmp_path
):
    fake, ha, task = await start_ha(aiohttp_server)
    fake.drop = True
    memory = Memory()
    runtime = Runtime(
        memory,
        ha,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: "kaleido:synthetic"}),
    )
    ha.on_ready = lambda: runtime.refresh("HA returned")
    slot = await add_plugin(runtime, tmp_path)
    try:
        runtime.update(publication())
        await runtime.set_active("synthetic", True)
        runtime.set_enabled(True)
        await until(
            lambda: any(
                row["payload"].get("execution") == "unknown_outcome"
                for row in memory.rows
            )
        )
        await until(lambda: ha.ready)
        await until(
            lambda: any(
                row["payload"].get("execution") == "suppressed" for row in memory.rows
            )
        )
        assert slot.uncertain == {RESOURCE}
        assert len(fake.calls) == 1
        await runtime.set_active("synthetic", True)
        assert slot.uncertain == {RESOURCE}
        await runtime.set_active("synthetic", False)
        assert slot.uncertain == {RESOURCE}
        await runtime.set_active("synthetic", True)
        assert not slot.uncertain
        assert not slot.dispatched
        assert not slot.last_feedback
        await until(lambda: len(fake.calls) == 3)
        assert [call["service"] for call in fake.calls] == [
            "turn_on",
            "turn_on",
            "register_context",
        ]
        assert [row["payload"] for row in memory.rows if row["kind"] == "worker"] == [
            {"reason": "Sperre durch Aktivierung aufgehoben", "resources": [RESOURCE]},
        ]
    finally:
        await runtime.close()
        await stop(task)


@pytest.mark.parametrize(
    ("target", "accepted"),
    [("switch.fixture", True), ("input_boolean.fixture", False)],
)
async def test_registered_fixture_matches_the_synthetic_domain(
    aiohttp_server, target, accepted
):
    fake = FakeHA()
    fake.services["input_boolean"] = {"turn_on": {}, "turn_off": {}}
    _, ha, task = await start_ha(aiohttp_server, target, fake=fake)
    try:
        # Even a complete catalogue and registry entry cannot widen the E0 profile.
        domain = target.split(".")[0]
        assert ha.direct is accepted
        for service in ("turn_on", "turn_off"):
            name = f"{domain}.{service}"
            assert name in ha.catalog
            assert ha.allows(name, target) is accepted
            if not accepted:
                receipt = await ha.call(Action(service=name), target, lambda: True)
                assert receipt.execution == Execution.REJECTED
        assert not fake.calls
    finally:
        await stop(task)


async def test_authority_and_only_on(aiohttp_server):
    fake, ha, task = await start_ha(aiohttp_server, DEVICE)
    manifest = Manifest.model_validate_json((EXAMPLE / "manifest.json").read_bytes())
    policy = Authority({DEVICE: "kaleido:synthetic"}, frozenset({DEVICE}))
    on, off = Action(service="switch.turn_on"), Action(service="switch.turn_off")
    try:
        assert policy.owner(TARGET) == "keiner"
        assert (
            policy.check(manifest, RESOURCE, on, TARGET, ha).execution
            == Execution.NO_AUTHORITY
        )
        assert (
            policy.check(manifest, RESOURCE, off, DEVICE, ha).execution
            == Execution.REJECTED
        )
        assert (
            policy.check(
                manifest, RESOURCE, Action(service="switch.shutdown"), DEVICE, ha
            ).execution
            == Execution.REJECTED
        )
        assert (
            policy.check(
                manifest,
                RESOURCE,
                on.model_copy(update={"service_only": True}),
                None,
                ha,
            ).execution
            == Execution.REJECTED
        )
        assert (
            policy.check(manifest, RESOURCE, on, "group.outside", ha).execution
            == Execution.NO_AUTHORITY
        )
        for entity in ("script.fixture", "scene.fixture"):
            assert (
                policy.check(manifest, RESOURCE, on, entity, ha).execution
                == Execution.REJECTED
            )
        assert policy.check(manifest, RESOURCE, on, DEVICE, ha) is None
        assert not fake.calls
        assert (await ha.call(on, DEVICE, lambda: True)).execution == Execution.SENT
        assert len(fake.calls) == 1
    finally:
        await stop(task)


async def test_independent_worker_restart_conflict_and_latest(aiohttp_server, tmp_path):
    _, ha, task = await start_ha(aiohttp_server)
    memory = Memory()
    resolver = MemoryResolver({RESOURCE: TARGET})
    runtime = Runtime(memory, ha, resolver, lambda: True, Authority())
    source = tmp_path / "second"
    import shutil

    shutil.copytree(EXAMPLE, source)
    file = source / "manifest.json"
    manifest = json.loads(file.read_text())
    manifest["id"] = "second"
    file.write_text(json.dumps(manifest))
    install_dir = tmp_path / "installed"
    first = await add_plugin(runtime, install_dir)
    second = await add_plugin(runtime, install_dir, source, "second")
    try:
        runtime.update(publication())
        await runtime.set_active("synthetic", True)
        with pytest.raises(ValueError, match="already claims"):
            await runtime.set_active("second", True)
        resolver.targets.clear()
        await runtime.set_active("second", True)
        await until(lambda: bool(first.desired and second.desired))
        old_worker = first.worker
        second_worker = second.worker
        old_worker.process.kill()
        await asyncio.gather(
            asyncio.to_thread(lambda: None),
            asyncio.sleep(0),
        )
        runtime.update(publication(2, requested=False))
        runtime.update(publication(3, requested=True, actual=True))
        await until(
            lambda: (
                first.worker is not None
                and first.worker is not old_worker
                and bool(first.desired)
            )
        )
        await until(lambda: second.desired[RESOURCE].value is True)
        assert second.worker is second_worker and second_worker.alive
        assert first.faults == 1
        await until(
            lambda: any(
                row["payload"].get("publication_seq") == 3 for row in memory.rows
            )
        )
        assert not any(
            row["payload"].get("publication_seq") == 2 for row in memory.rows
        )
        await runtime.remove("second")
        assert list(runtime.slots) == ["synthetic"]
    finally:
        await runtime.close()
        await stop(task)


async def test_once_persists_across_runtime_restart(aiohttp_server, tmp_path):
    fake, ha, task = await start_ha(aiohttp_server)
    memory = Memory()
    action = Action(service="switch.turn_on")
    once = Once(
        id="once",
        resource=RESOURCE,
        action=action,
        valid_until=datetime.now(UTC) + timedelta(seconds=30),
    )
    try:
        for directory in ("first", "second"):
            runtime = Runtime(
                memory,
                ha,
                PrismaResolver(),
                lambda: True,
                Authority({TARGET: "kaleido:synthetic"}),
            )
            slot = await add_plugin(runtime, tmp_path / directory)
            runtime.set_enabled(True)
            for _ in range(2):
                await runtime._dispatch(
                    slot, publication(), RESOURCE, action, lambda: True, once
                )
        assert len(fake.calls) == 2
    finally:
        await stop(task)


async def test_postgres_isolated_rows_and_append_only(tmp_path):
    dsn = os.environ["KALEIDO_TEST_DATABASE"]
    marker = uuid4().hex
    redactor = Redactor((marker,))
    database = await Postgres.open(
        migrations_from(ROOT / "migrations"), redactor.clean, dsn=dsn
    )
    try:
        manifest = Manifest.model_validate_json(
            (EXAMPLE / "manifest.json").read_bytes()
        )
        assert (
            await database.prepare(manifest, migrations_from(EXAMPLE / "migrations"))
            == {}
        )
        await database.evaluation(
            "synthetic", {}, {"one": True, "two": 2}, {"proof": marker}
        )
        before = await database.pool.fetchval(
            "SELECT xmin::text FROM kaleido_plugin_synthetic.plugin_state WHERE key='two'"
        )
        await database.evaluation(
            "synthetic", {"one": True, "two": 2}, {"two": 2}, None
        )
        assert (
            await database.pool.fetchval(
                "SELECT xmin::text FROM kaleido_plugin_synthetic.plugin_state WHERE key='two'"
            )
            == before
        )
        entries = await database.journal(50)
        assert entries[0]["payload"] == {"proof": "[REDACTED]"}
        assert marker not in json.dumps(entries)
        assert await database.protect("synthetic", RESOURCE)
        assert not await database.protect("synthetic", RESOURCE)
        assert await database.guarded("synthetic") == {RESOURCE}
        await database.release("synthetic", RESOURCE)
        assert await database.guarded("synthetic") == set()
        assert await database.reserve("synthetic", "single")
        assert not await database.reserve("synthetic", "single")
        with pytest.raises(asyncpg.PostgresError, match="append-only"):
            await database.pool.execute("DELETE FROM journal")
    finally:
        await database.pool.close()


def test_imports_and_metadata():
    data = yaml.safe_load((ROOT / "kaleido/config.yaml").read_text())
    assert data["homeassistant_api"] and data["ingress"] and data["arch"] == ["amd64"]
    assert data["watchdog"].endswith("/health/live")
    assert not data["options"]["authority"]
    for path in (EXAMPLE / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                assert all(
                    alias.name.split(".")[0] == "kaleido_sdk" for alias in node.names
                )
            elif isinstance(node, ast.ImportFrom):
                assert node.module and node.module.split(".")[0] == "kaleido_sdk"


async def test_health_and_ingress_boundary(aiohttp_client):
    client = await aiohttp_client(app_for(Options(), ROOT))
    live = await client.get("/health/live")
    ready = await client.get("/health/ready")
    api = await client.put("/api/v1/sending", json={"enabled": True})
    assert (live.status, ready.status, api.status) == (200, 503, 403)


def test_log_and_options_mask_secrets():
    marker = uuid4().hex
    options = Options(postgres_password=SecretStr(marker))
    event = logging.LogRecord(
        "kaleido.test", logging.ERROR, "", 0, "test " + marker, None, None
    )
    clean = JsonLog(Redactor(options.secrets())).format(event)
    assert marker not in clean and "[REDACTED]" in clean
    assert marker not in repr(options)
