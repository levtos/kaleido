"""The host reads only requested keys. State, writes and decision commit together."""

import importlib.util
import json
from pathlib import Path

import asyncpg
import pytest
from test_dispatch_guards import Transport
from test_e0 import EXAMPLE, ROOT, publication
from test_joint import database as database
from test_joint import package

from kaleido.adapters.postgres import migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import install
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import FRAME_LIMIT, Request, Worker
from kaleido.ports.journal import JournalFilter
from kaleido_sdk import SDK_VERSION, DataRequest, PluginState, selections
from kaleido_sdk.replay import Frame, replay

PROBE = ROOT / "examples/plugin-data-probe"


async def test_selected_data_and_atomic_failure(database, tmp_path):
    plugin = install(tmp_path / "plugins", package(tmp_path, PROBE))
    manifest = plugin.manifest
    name = manifest.id
    schema = database.schema(name)
    migrations = migrations_from(plugin.directory / "migrations")
    rt = Runtime(database, Transport(), PrismaResolver(), lambda: True, Authority({}))
    await rt.add(plugin, migrations)
    slot = rt.slots[name]
    slot.status = PluginState.ACTIVE
    await database.pool.execute(f"""
        INSERT INTO {schema}.samples
        SELECT 'item_'||i,jsonb_build_object('visits',0,'sample',repeat('x',1024))
        FROM generate_series(0,255) AS i""")
    size = await database.pool.fetchval(
        f"SELECT sum(octet_length(value::text)) FROM {schema}.samples"
    )
    assert size > 2 * FRAME_LIMIT
    worker = Worker(plugin.directory, manifest.entrypoint)
    try:
        await worker.ready()
        await rt._evaluate(slot, worker, publication())
        assert slot.state == {"cursor": 1}
        assert await database.prepare(manifest, migrations) == slot.state
        query = DataRequest(tables={"samples": ["item_0", "item_1", "marker"]})
        stored = await database.read_data(manifest, query)
        assert stored["samples"]["item_0"]["visits"] == 1
        assert stored["samples"]["marker"] == {"last": 0}
        filters = JournalFilter(plugin=name, kind="decision")
        rows = await database.journal(10, filters=filters)
        assert len(rows) == 1
        payload = rows[0]["payload"]
        assert list(payload["context"]["data"]["samples"]) == ["item_0"]
        assert len(json.dumps(payload).encode()) < FRAME_LIMIT
        spec = importlib.util.spec_from_file_location(
            "probe", plugin.directory / "src/kaleido_data_probe/__init__.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        frame = Frame(
            inputs=payload["inputs"],
            configuration=payload["configuration"],
            context=payload["context"],
            now=payload["evaluated_at"],
            desired={},
            writes=payload["result"]["writes"],
            checkpoint={"state": slot.state, "due_at": None},
        )
        replay(module.evaluate, [frame], payload["prior_state"], manifest=manifest)
        # Second upsert fails after the new cursor, decision and first data row.
        await database.pool.execute(f"""ALTER TABLE {schema}.samples ADD CONSTRAINT fixture_failure
            CHECK(key<>'marker' OR (value->>'last')::int=0)""")
        with pytest.raises(asyncpg.CheckViolationError):
            await rt._evaluate(slot, worker, publication(2))
        assert (
            await database.prepare(manifest, migrations) == slot.state == {"cursor": 1}
        )
        assert await database.read_data(manifest, query) == stored
        assert await database.journal(10, filters=filters) == rows
        with pytest.raises(ValueError, match="exceeds"):
            await database.read_data(
                manifest,
                DataRequest(tables={"samples": [f"item_{i}" for i in range(256)]}),
            )
    finally:
        await worker.close()


async def test_tables_are_scoped(database, tmp_path):
    plugin = install(tmp_path / "plugins", package(tmp_path, PROBE))
    manifest = plugin.manifest
    await database.prepare(manifest, migrations_from(plugin.directory / "migrations"))
    for table in ("plugin_state", "schema_migrations", "unknown"):
        with pytest.raises(ValueError, match="Undeclared"):
            await database.read_data(manifest, DataRequest(tables={table: ["x"]}))
        with pytest.raises(ValueError, match="Undeclared"):
            async with database.atomic():
                await database.write_data(manifest, {table: {"x": {}}})
    for version in ("0.1.0", "0.2.0", "0.3.0"):
        with pytest.raises(ValueError):
            selections(manifest.model_copy(update={"sdk_version": version}), {})
    # Tables arrived with 0.4.0 and stay available to such packages.
    selections(manifest.model_copy(update={"sdk_version": "0.4.0"}), {})
    with pytest.raises(ValueError, match="Protected"):
        async with database.atomic():
            await database.write_data(
                manifest, {"samples": {"x": {"token": "synthetic"}}}
            )


@pytest.mark.parametrize(
    "version", ["0.1.0", "0.2.0", "0.3.0", "0.4.0", "0.5.0", "0.6.0"]
)
async def test_old_sdk_package_runs_unchanged_in_worker(tmp_path, version):
    spec = package(tmp_path, EXAMPLE)
    directory = Path(spec.source)
    for file in ("manifest.json", "pyproject.toml"):
        path = directory / file
        path.write_text(
            path.read_text(encoding="utf-8").replace(SDK_VERSION, version),
            encoding="utf-8",
        )
    plugin = install(tmp_path / "plugins", spec)
    assert plugin.manifest.sdk_version == version
    worker = Worker(plugin.directory, plugin.manifest.entrypoint)
    try:
        await worker.ready()
        current = publication()
        fields = {
            ref.field: current.fields[ref.contract][ref.field]
            for ref in plugin.manifest.inputs
        }
        result = await worker.evaluate(
            Request(
                inputs={"fixture.kaleido": fields},
                configuration={},
                now=current.received,
                feedback=(),
                state={},
            )
        )
        assert result.state == {"last_requested": True}
        assert result.desired["fixture.kaleido"].action.service == "switch.turn_on"
        assert not result.writes
    finally:
        await worker.close()
