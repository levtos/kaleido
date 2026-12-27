"""Cross-package checks against the disposable PostgreSQL service and loopback HA."""

import asyncio
import json
import os
import shutil
from dataclasses import replace
from uuid import uuid4

import asyncpg
import pytest
from test_e0 import EXAMPLE, ROOT, TARGET, publication, start_ha, stop, until
from test_mcp import KEY, call
from test_plugin_ui import PROBE

from kaleido.adapters.postgres import Postgres, migrate, migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RuntimeRef
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install, mark_working, previous
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido.host.mcp import diagnostic_app
from kaleido.host.options import Options
from kaleido.host.security import Redactor
from kaleido.ports.journal import JournalFilter


@pytest.fixture
async def database():
    store = await Postgres.open(
        migrations_from(ROOT / "migrations"),
        Redactor().clean,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )
    try:
        yield store
    finally:
        await store.pool.close()


def package(tmp_path, source):
    name = "joint_" + uuid4().hex[:16]
    path = shutil.copytree(source, tmp_path / name)
    file = path / "manifest.json"
    manifest = json.loads(file.read_bytes())
    file.write_text(json.dumps(manifest | {"id": name}), encoding="utf-8")
    return PluginSpec(name, str(path), "0.1.0", {})


async def test_settings_during_worker_and_crash_with_live_diagnostics(
    database, tmp_path, aiohttp_client, aiohttp_server, monkeypatch
):
    fake, ha, task = await start_ha(aiohttp_server)
    switch, probe = package(tmp_path, EXAMPLE), package(tmp_path, PROBE)
    runtime = Runtime(
        database,
        ha,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: "kaleido:" + switch.id}),
        settings=database,
    )
    client = await aiohttp_client(
        diagnostic_app(
            Options(mcp_enabled=True, mcp_read_token=KEY), RuntimeRef(runtime)
        )
    )
    entered, resume = asyncio.Event(), asyncio.Event()
    try:
        await host.load_plugins(
            runtime, database, tmp_path / "plugins", [switch, probe], pytest.fail
        )
        runtime.update(publication(requested=False, actual=False))
        for name in (switch.id, probe.id):
            await runtime.set_active(name, True)
        healthy = runtime.slots[switch.id]
        timer = runtime.slots[probe.id]
        await until(lambda: healthy.correlation and timer.correlation)
        original = healthy.worker
        worker = timer.worker
        evaluate = worker.evaluate

        async def hold_reply(request):
            result = await evaluate(request)
            entered.set()
            await resume.wait()
            return result

        monkeypatch.setattr(worker, "evaluate", hold_reply)
        runtime.update(publication(2, requested=True, actual=True))
        await asyncio.wait_for(entered.wait(), 8)
        write = asyncio.create_task(
            runtime.configure(probe.id, 0, 1, {"delay_seconds": 17})
        )
        try:
            await until(runtime.management.locked)
            assert timer.evaluation_lock.locked() and not write.done()
            assert await database.read_settings(probe.id) is None
        finally:
            resume.set()
            await write
        await until(
            lambda: (
                timer.cause == "configuration"
                and not timer.wakeup.is_set()
                and not timer.evaluation_lock.locked()
            )
        )
        # A repeated configuration can live outside the last two journal rows.
        decisions = await database.journal(
            2, filters=JournalFilter(plugin=probe.id, kind="decision")
        )
        assert [
            (d["settings_revision"], d["configuration"]["delay_seconds"])
            for d in (row["payload"] for row in reversed(decisions))
        ] == [(0, 5), (1, 17)]
        result = await call(client, "konfiguration", plugin=probe.id)
        assert result["plugins"][probe.id]["configuration"] == {"delay_seconds": 17}
        worker.process.kill()
        await until(lambda: timer.faults and timer.worker and timer.worker.alive)
        assert timer.worker is not worker
        runtime.set_enabled(True)
        runtime.update(publication(3, requested=True, actual=False))
        await until(lambda: len(fake.calls) >= 2)
        await until(lambda: healthy.last_feedback)
        assert healthy.worker is original and original.alive and not healthy.faults
        assert len(fake.calls) == 2 and fake.calls[0]["target"] == {"entity_id": TARGET}
        cid = await database.pool.fetchval(
            "SELECT payload->>'correlation_id' FROM journal WHERE plugin=$1 AND kind='execution' ORDER BY id DESC LIMIT 1",
            switch.id,
        )
        assert cid
        why = await call(client, "warum", plugin=switch.id, correlation_id=cid)
        assert why["decision"]["payload"]["correlation_id"] == cid
        assert {"execution", "feedback"} <= {row["kind"] for row in why["trace"]}
        assert why["device_effect"] == "not_verified"
    finally:
        resume.set()
        await runtime.close()
        await stop(task)


def manual_update(tmp_path):
    spec = package(tmp_path, PROBE)
    root = tmp_path / "plugins"
    working = install(root, spec)
    mark_working(working)
    update = replace(spec, version="0.2.0", memory_limit_mib=144)
    source = tmp_path / spec.id
    file = source / "manifest.json"
    file.write_text(
        json.dumps(json.loads(file.read_bytes()) | {"version": update.version}),
        encoding="utf-8",
    )
    return root, spec, working, update, source


async def test_manual_update_failing_worker_import_restores_previous(
    database, tmp_path, aiohttp_server
):
    root, spec, working, update, source = manual_update(tmp_path)
    (source / "src/kaleido_timer_probe/__init__.py").write_text(
        'raise RuntimeError("startup failure")', encoding="utf-8"
    )
    candidate = install(root, update)
    assert candidate.manifest.version == "0.2.0"
    fake, ha, task = await start_ha(aiohttp_server)
    runtime = Runtime(
        database, ha, PrismaResolver(), lambda: True, Authority(), settings=database
    )
    try:
        await host.load_plugins(runtime, database, root, [update], pytest.fail)
        slot = runtime.slots[spec.id]
        assert slot.plugin == previous(root, update)
        assert (
            slot.plugin.directory == working.directory
            and slot.plugin.memory_limit_mib == 144
        )
        assert (
            await database.pool.fetchval(
                "SELECT payload->>'version' FROM journal WHERE plugin=$1 AND kind='worker'",
                spec.id,
            )
            == spec.version
        )
        runtime.update(publication())
        await runtime.set_active(spec.id, True)
        await until(lambda: slot.correlation)
        assert not slot.faults and not fake.calls
    finally:
        await runtime.close()
        await stop(task)


async def test_real_journal_failure_rolls_back_state(database, tmp_path):
    spec = package(tmp_path, PROBE)
    plugin = install(tmp_path / "plugins", spec)
    migrations = migrations_from(plugin.directory / "migrations")
    assert await database.prepare(plugin.manifest, migrations) == {}
    await database.evaluation(spec.id, {}, {"stable": 1}, None)
    with pytest.raises(asyncpg.CheckViolationError):
        async with database.pool.acquire() as conn, conn.transaction():
            await conn.execute("SET LOCAL search_path TO " + database.schema(spec.id))
            await migrate(
                conn,
                migrations | {"999_test.sql": "CREATE TABLE partial(x int); SELECT 1;"},
            )
            await conn.execute(
                "CREATE TABLE failure (x INT CHECK (x>0)); INSERT INTO failure VALUES(0)"
            )
    assert (
        await database.pool.fetchval(
            "SELECT to_regclass($1)", database.schema(spec.id) + ".partial"
        )
        is None
    )
    with pytest.raises(asyncpg.PostgresError):
        await database.evaluation(
            spec.id, {"stable": 1}, {"new": 2}, {"invalid": "\u0000"}
        )
    assert await database.prepare(plugin.manifest, migrations) == {"stable": 1}
    assert not await database.pool.fetchval(
        "SELECT count(*) FROM journal WHERE plugin=$1", spec.id
    )


@pytest.mark.parametrize("incompatible", [False, True])
async def test_failure_after_successful_update_probe(
    database, tmp_path, aiohttp_server, incompatible
):
    root, spec, working, update, source = manual_update(tmp_path)
    if incompatible:
        (source / "migrations/002_new.sql").write_text(
            "CREATE TABLE new_data(value int)", encoding="utf-8"
        )
    fake, ha, task = await start_ha(aiohttp_server)
    runtime = Runtime(
        database, ha, PrismaResolver(), lambda: True, Authority(), settings=database
    )
    try:
        await database.prepare(
            working.manifest, migrations_from(working.directory / "migrations")
        )
        assert await database.protect(spec.id, "fixture")
        await host.load_plugins(runtime, database, root, [update], pytest.fail)
        slot = runtime.slots[spec.id]
        assert slot.plugin.manifest.version == update.version
        await runtime.configure(spec.id, 0, 1, {"delay_seconds": 27})
        # The disposable probe succeeded. Fail the installed worker on its first start.
        (slot.plugin.directory / "src/kaleido_timer_probe/__init__.py").write_text(
            'raise RuntimeError("installed worker startup failed")', encoding="utf-8"
        )
        runtime.update(publication())
        await runtime.set_active(spec.id, True, manual=False)
        await until(lambda: slot.correlation or slot.faults >= 2)
        assert not fake.calls and slot.uncertain == {"fixture"}
        assert slot.settings_revision == 1 and slot.plugin.configuration == {
            "delay_seconds": 27
        }
        assert slot.plugin.memory_limit_mib == 144
        if incompatible:
            assert (
                slot.plugin.manifest.version == update.version and not slot.correlation
            )
        else:
            assert slot.plugin.directory == working.directory and slot.correlation
            assert slot.faults == 1 and slot.worker.alive
            assert (
                await database.pool.fetchval(
                    "SELECT count(*) FROM journal WHERE plugin=$1 AND kind='worker' AND payload->>'version'=$2",
                    spec.id,
                    spec.version,
                )
                == 1
            )
    finally:
        await runtime.close()
        await stop(task)


async def test_manual_update_keeps_new_version_after_later_crash(
    database, tmp_path, aiohttp_server
):
    root, spec, working, update, source = manual_update(tmp_path)
    fake, ha, task = await start_ha(aiohttp_server)
    runtime = Runtime(
        database, ha, PrismaResolver(), lambda: True, Authority(), settings=database
    )
    try:
        await host.load_plugins(runtime, database, root, [update], pytest.fail)
        slot = runtime.slots[spec.id]
        runtime.update(publication())
        await runtime.set_active(spec.id, True)
        await until(lambda: slot.correlation)
        assert (
            slot.plugin.manifest.version == update.version
            and previous(root, replace(spec, memory_limit_mib=144)) == slot.plugin
        )
        first = slot.worker
        first.process.kill()
        await until(
            lambda: (
                slot.faults
                and slot.worker
                and slot.worker is not first
                and slot.worker.alive
                and slot.status == "active"
            )
        )
        assert slot.plugin.manifest.version == update.version and not fake.calls
    finally:
        await runtime.close()
        await stop(task)


async def test_unjournaled_fallback_cannot_restore_activation(
    database, tmp_path, monkeypatch
):
    root, spec, working, update, source = manual_update(tmp_path)
    (source / "manifest.json").write_text("{}", encoding="utf-8")
    runtime = Runtime(
        database, None, PrismaResolver(), lambda: False, Authority(), settings=database
    )

    async def unavailable(*args):
        raise RuntimeError("journal unavailable")

    monkeypatch.setattr(database, "append", unavailable)
    errors = []
    await host.load_plugins(runtime, database, root, [update], errors.append)
    assert errors and spec.id not in runtime.slots
