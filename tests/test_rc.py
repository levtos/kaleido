"""Deterministic RC counterexamples. Only synthetic transports and disposable DBs."""

import asyncio
import json
from dataclasses import replace
from uuid import uuid4

import pytest
from aiohttp import web
from test_dispatch_guards import NAME, ON, Transport, create, postgres_runtime
from test_e0 import RESOURCE, TARGET, Memory, publication, start_ha, stop
from test_joint import database as database

from kaleido.adapters.postgres import migrations_from
from kaleido.api.diagnostics import diagnose
from kaleido.api.http import RUNTIME, RuntimeRef, install_routes
from kaleido_sdk import Evaluation, Execution


async def test_pause_wins_stale_restore(tmp_path, aiohttp_client):
    read, resume = asyncio.Event(), asyncio.Event()

    class Held(Memory):
        async def active(self, plugin):
            value = await super().active(plugin)
            read.set()
            await resume.wait()
            return value

    store, ha = Held(), Transport()
    rt, slot = await create(tmp_path, store, ha)
    rt.set_enabled(False)
    await store.set_active(NAME, True)
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    install_routes(app)
    client = await aiohttp_client(app)
    restoring = asyncio.create_task(rt.restore_active())
    await asyncio.wait_for(read.wait(), 2)
    result = await client.put(f"/api/v1/plugins/{NAME}/active", json={"enabled": False})
    assert result.status == 200
    resume.set()
    await restoring
    rt.set_enabled(True)
    assert not await store.active(NAME) and not slot.task and not slot.worker
    assert (await (await client.get("/api/v1/plugins")).json())[0]["state"] == "paused"
    assert not ha.calls


@pytest.mark.parametrize("fail", ["snapshot", "claim", "journal", "cancel"])
async def test_unlock_rollback(database, monkeypatch, fail, aiohttp_client):
    name = "unlock_" + uuid4().hex[:16]
    rt, slot, _ = await postgres_runtime(database, Transport(), name)
    await database.set_active(name, False)
    for resource in [RESOURCE, "second"]:
        await database.protect(name, resource)
        slot.uncertain.add(resource)
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    install_routes(app)
    client = await aiohttp_client(app)
    assert (
        set((await (await client.get("/api/v1/plugins")).json())[0]["guarded"])
        == slot.uncertain
    )
    release = database.release

    async def interrupt(*args):
        await release(*args)
        if fail == "snapshot":
            rt.update(None)
        if fail == "claim":
            monkeypatch.setattr(rt, "_conflicts", lambda *_: True)
        if fail == "cancel":
            raise asyncio.CancelledError

    async def broken(*args):
        raise ValueError("journal failed")

    monkeypatch.setattr(database, "release", interrupt)
    if fail == "journal":
        monkeypatch.setattr(database, "append", broken)
    with pytest.raises(asyncio.CancelledError if fail == "cancel" else ValueError):
        await rt.set_active(name, True)
    assert not await database.active(name) and not slot.task
    assert await database.guarded(name) == slot.uncertain == {RESOURCE, "second"}
    assert not await database.pool.fetchval(
        "SELECT 1 FROM journal WHERE plugin=$1", name
    )


async def test_paused_rebinding_drops_old_feedback(tmp_path, monkeypatch):
    store, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, store, ha)
    await rt._dispatch(slot, rt.publication, RESOURCE, ON, lambda: True)
    assert slot.feedback[-1].execution == Execution.SENT
    await rt.set_active(NAME, False)
    epoch = slot.binding_epoch[RESOURCE]
    rt.update(publication(2, entity="switch.b"))
    rt.update(publication(3))
    assert slot.binding_epoch[RESOURCE] == epoch + 2
    captured = []

    async def observe(current):
        captured.extend(current.feedback)

    monkeypatch.setattr(rt, "_run", observe)
    await rt.set_active(NAME, True)
    await slot.task
    assert not captured and not slot.last_feedback
    assert store.rows[-1]["payload"]["execution"] == "sent"
    await rt.close()


async def test_rebind_rolls_back_stale_evaluation(database, monkeypatch):
    name = "epoch_" + uuid4().hex[:16]
    rt, slot, snap = await postgres_runtime(database, Transport(), name)
    write = database.evaluation

    async def rebind(*args):
        await write(*args)
        rt.update(publication(2, entity="switch.b"))

    monkeypatch.setattr(database, "evaluation", rebind)

    class Worker:
        async def evaluate(self, request):
            assert not request.state
            return Evaluation(
                desired={}, state={"deadline_for": TARGET}, reasons=(), due_at=None
            )

    await rt._evaluate(slot, Worker(), snap)
    assert not slot.state and not slot.timer
    assert not await database.pool.fetchval(
        f"SELECT count(*) FROM {database.schema(name)}.plugin_state"
    )
    assert not await database.pool.fetchval(
        "SELECT 1 FROM journal WHERE plugin=$1", name
    )


@pytest.mark.parametrize("change", ["group", "replace", "remove", "during"])
async def test_fake_ha_replaced_without_reconnect(aiohttp_server, tmp_path, change):
    fake, ha, task = await start_ha(aiohttp_server)

    class Store(Memory):
        async def protect(self, plugin, resource):
            if change == "during":
                fake.registry["unique_id"] = "other"
            return await super().protect(plugin, resource)

    rt, slot = await create(tmp_path, Store(), ha)
    socket = fake.socket
    try:
        assert ha.direct
        if change == "group":
            fake.states[0]["attributes"] = {"entity_id": ["switch.other"]}
        if change == "replace":
            fake.registry["id"] = "different"
        if change == "remove":
            fake.states.pop(0)
            await fake.event("entity_registry_updated")
            async with asyncio.timeout(2):
                while ha.direct:
                    await asyncio.sleep(0)
        await rt._dispatch(slot, rt.publication, RESOURCE, ON, lambda: True)
        assert not fake.calls and fake.socket is socket and not ha.direct
    finally:
        await rt.close()
        await stop(task)


async def test_failed_feedback_is_one_unresolved_attempt(database, monkeypatch):
    ha = Transport()
    name = "lost_" + uuid4().hex[:16]
    rt, slot, snap = await postgres_runtime(database, ha, name)
    slot.correlation = uuid4().hex
    append = database.append

    async def fail(kind, *args):
        if kind == "feedback":
            raise ValueError("lost")
        await append(kind, *args)

    monkeypatch.setattr(database, "append", fail)
    with pytest.raises(ValueError):
        await rt._dispatch(slot, snap, RESOURCE, ON, lambda: True)
    rows = await database.pool.fetch(
        "SELECT kind,payload FROM journal WHERE plugin=$1", name
    )
    assert [row["kind"] for row in rows] == ["attempt"]
    data = json.loads(rows[0]["payload"])
    assert data["correlation_id"] == slot.correlation and data["entity"] == TARGET
    assert data["resource"] == RESOURCE and data["attempt_id"]
    assert await database.guarded(name) == {RESOURCE}
    monkeypatch.setattr(database, "append", append)
    await rt._dispatch(slot, snap, RESOURCE, ON, lambda: True)
    assert ha.calls == [TARGET] and slot.feedback[-1].execution == Execution.SUPPRESSED


async def test_no_fictitious_timestamps(tmp_path):
    class Withdraw(Memory):
        async def protect(self, *args):
            rt.set_enabled(False)
            return await super().protect(*args)

    store = Withdraw()
    rt, slot = await create(tmp_path, store, Transport())
    await rt._dispatch(slot, rt.publication, RESOURCE, ON, lambda: True)
    assert [r["kind"] for r in store.rows] == ["attempt", "feedback"]
    assert not any(
        "sent_at" in r["payload"] or "acknowledged_at" in r["payload"]
        for r in store.rows
    )
    assert len({r["payload"]["attempt_id"] for r in store.rows}) == 1


async def test_postgres_typed_state_restart(database):
    name = "typed_" + uuid4().hex[:16]
    rt, slot, _ = await postgres_runtime(database, Transport(), name)
    before = {"n": {"b": True, "list": [False]}}
    after = {"n": {"b": 1, "list": [0], "token_count": 5}}
    await database.evaluation(name, {}, before, None)
    await database.evaluation(name, before, {"n": {"b": 1, "list": [0]}}, None)
    restored = await database.prepare(
        slot.plugin.manifest, migrations_from(slot.plugin.directory / "migrations")
    )
    assert type(restored["n"]["b"]) is int and type(restored["n"]["list"][0]) is int
    await database.evaluation(name, restored, after, None)
    _, new, _ = await postgres_runtime(database, Transport(), name)
    assert new.state == after
    with pytest.raises(ValueError):
        await database.evaluation(name, after, {"n": {"token": "protected"}}, None)
    _, new, _ = await postgres_runtime(database, Transport(), name)
    assert new.state == after


async def test_next_ipc_frame_must_fit(tmp_path):
    store = Memory()
    rt, slot = await create(tmp_path, store, Transport())
    slot.plugin = replace(slot.plugin, configuration={"config": "x" * 38000})

    class Response:
        async def evaluate(self, request):
            return Evaluation(
                desired={}, state={"value": "y" * 100000}, reasons=(), due_at=None
            )

    with pytest.raises(ValueError, match="overflow"):
        await rt._evaluate(slot, Response(), rt.publication)
    assert not slot.state and not store.rows


async def test_why_cursor_and_provenance(database):
    name = "why_" + uuid4().hex[:16]
    rt, slot, snap = await postgres_runtime(database, Transport(), name)

    class Response:
        async def evaluate(self, request):
            return Evaluation(desired={}, state={}, reasons=(), due_at=None)

    await rt._evaluate(
        slot, Response(), replace(snap, sequence=44, contract_sequences={RESOURCE: 42})
    )
    query = {"plugin": name, "correlation_id": slot.correlation}
    for _ in range(12):
        await database.append("feedback", name, {"correlation_id": slot.correlation})
    first = await diagnose(rt, "warum", query)
    second = await diagnose(rt, "warum", dict(query, before=first["next_before"]))
    assert (
        len({r["id"] for r in first["trace"] + second["trace"]}) == 12
        and not second["next_before"]
    )
    row = (await diagnose(rt, "eingaenge", query))["entries"][0]["payload"]
    assert row["publication_seq"] == 44 and row["contract_sequences"][RESOURCE] == 42


async def test_producer_is_checked_even_when_old_schema_rejects_new_options(
    database, tmp_path
):
    from test_joint import manual_update

    from kaleido.adapters.prisma import PrismaResolver
    from kaleido.core.authority import Authority
    from kaleido.core.runtime import Runtime
    from kaleido.host import __main__ as host

    root, _, _, update, source = manual_update(tmp_path)
    file = source / "manifest.json"
    manifest = json.loads(file.read_bytes())
    manifest["producer_id"] = "foreign.producer"
    manifest["config_schema"]["properties"]["new_option"] = {"type": "boolean"}
    file.write_text(json.dumps(manifest), encoding="utf-8")
    rt = Runtime(database, Transport(), PrismaResolver(), lambda: True, Authority())
    errors = []
    await host.load_plugins(
        rt,
        database,
        root,
        [replace(update, configuration={"new_option": True})],
        errors.append,
    )
    assert errors and not rt.slots


@pytest.mark.parametrize(
    "version,valid",
    [("1.0.0-rc-x", True), ("1.0.0-rc.1", True), ("1.0.0-..", False), ("../x", False)],
)
def test_shared_version_format(version, valid):
    from pydantic import TypeAdapter

    from kaleido.core.plugins import PluginSpec, _validate_spec
    from kaleido_sdk import Version

    def validate():
        _validate_spec(PluginSpec(NAME, "fixture", version, {}))

    if valid:
        validate()
        assert TypeAdapter(Version).validate_python(version) == version
    else:
        with pytest.raises(ValueError):
            validate()
        with pytest.raises(ValueError):
            TypeAdapter(Version).validate_python(version)


async def test_loss_of_db_and_restart_evidence(database, monkeypatch):
    from unittest.mock import AsyncMock

    from kaleido.host import __main__ as host

    await database.record_start()
    payload = json.loads(
        await database.pool.fetchval(
            "SELECT payload FROM journal WHERE plugin='host' ORDER BY id DESC LIMIT 1"
        )
    )
    assert (
        payload["restart_reason"] == "unknown"
        and "gap_since_last_decision_s" in payload
    )
    state = {"database": True}

    async def once(*args):
        raise asyncio.CancelledError

    monkeypatch.setattr(host.asyncio, "sleep", once)
    db = AsyncMock()
    db.pool.fetchval.side_effect = ConnectionError
    with pytest.raises(asyncio.CancelledError):
        await host.monitor_database(db, state)
    assert not state["database"]


async def test_timeout_records_handoff_without_ack(aiohttp_server, tmp_path):
    fake, ha, task = await start_ha(aiohttp_server)
    fake.drop = True
    store = Memory()
    rt, slot = await create(tmp_path, store, ha)
    try:
        await rt._dispatch(slot, rt.publication, RESOURCE, ON, lambda: True)
        attempt, execution, feedback = [r["payload"] for r in store.rows]
        assert (
            attempt["attempt_id"] == execution["attempt_id"] == feedback["attempt_id"]
        )
        assert execution["sent_at"] and execution["acknowledged_at"] is None
        assert feedback["execution"] == "unknown_outcome" and slot.uncertain
    finally:
        await stop(task)
