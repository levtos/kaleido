"""Migrate and deliberately restore a disposable plugin, without replacing history."""

import json
import os
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest
from test_data_tables import PROBE
from test_joint import database as database
from test_joint import package

from kaleido.adapters.postgres import migrations_from
from kaleido.adapters.storage_changes import revision
from kaleido.core.plugins import install
from kaleido.host.restore import restore
from kaleido.ports.journal import JournalFilter
from kaleido_sdk import DataRequest

EXTRA = {
    "002_second.sql": "CREATE TABLE second (key text PRIMARY KEY, value jsonb NOT NULL)"
}


async def test_storage_switch_restore_and_old_journal(database, tmp_path, monkeypatch):
    plugin = install(tmp_path / "plugins", package(tmp_path, PROBE))
    old = plugin.manifest
    name = old.id
    schema = database.schema(name)
    migrations = migrations_from(plugin.directory / "migrations")
    new = old.model_copy(
        update={"storage_revision": 2, "data_tables": ("samples", "second")}
    )
    first = {"phase": 1}
    second = {"phase": 2}
    await database.prepare(old, migrations)
    await database.write_settings(name, 0, 1, {})
    # A legacy, entirely inline decision and a later reference survive both directions.
    legacy = await database.pool.fetchrow(
        "INSERT INTO journal(kind,plugin,payload) VALUES ('decision',$1,$2::jsonb) RETURNING id,xmin::text",
        name,
        json.dumps({"prior_state": first, "configuration": {}}),
    )
    decision = {"configuration": {}, "prior_state": first, "inputs": {}}
    async with database.atomic():
        await database.evaluation(name, {}, first, decision)
        await database.write_data(old, {"samples": {"entry": first}})
    await database.append("decision", name, decision)
    filters = JournalFilter(plugin=name, kind="decision")
    history = await database.journal(10, filters=filters)
    assert (
        len(history) == 3 and history[0]["payload"] == history[1]["payload"] == decision
    )
    assert await database.prepare(new, migrations | EXTRA) == first
    assert await database.prepare(new, migrations | EXTRA) == first
    backups = await database.pool.fetch(
        "SELECT * FROM plugin_storage_change WHERE plugin=$1", name
    )
    assert len(backups) == 1
    backup = backups[0]
    assert json.loads(backup["settings"])["configuration"] == {}
    assert (backup["previous_revision"], backup["revision"]) == (1, 2)
    query = DataRequest(tables={"samples": ["entry"]})
    assert await database.read_data(new, query) == {"samples": {"entry": first}}
    async with database.atomic():
        await database.evaluation(name, first, second, None)
        await database.write_data(
            new, {"samples": {"entry": second}, "second": {"entry": second}}
        )
    with pytest.raises(ValueError, match="Downgrade"):
        await database.prepare(old, migrations)
    with pytest.raises(ValueError, match="checksum"):
        await database.prepare(
            old,
            {k: v + " " for k, v in migrations.items()},
            restore_backup=backup["id"],
        )
    with pytest.raises(ValueError, match="original migrations"):
        await database.prepare(old, migrations | EXTRA, restore_backup=backup["id"])
    assert await database.prepare(new, migrations | EXTRA) == second
    assert await database.journal(10, filters=filters) == history

    # Exercise the actual offline entry point with the isolated test connection.
    url = urlsplit(os.environ["KALEIDO_TEST_DATABASE"])
    for key, value in {
        "PGHOST": url.hostname,
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username,
        "PGDATABASE": url.path[1:],
    }.items():
        monkeypatch.setenv(key, value)
    await restore(plugin.directory, backup["id"], name)
    assert await database.prepare(old, migrations) == first
    assert await database.read_data(old, query) == {"samples": {"entry": first}}
    assert (
        await database.pool.fetchval("SELECT to_regclass($1)", schema + ".second")
        is None
    )
    archived = await database.pool.fetch(
        "SELECT * FROM plugin_storage_change WHERE plugin=$1 ORDER BY id", name
    )
    assert len(archived) == 2 and archived[1]["restored_from"] == backup["id"]
    for row, data in zip(archived, (first, second), strict=True):
        assert (
            json.loads(
                await database.pool.fetchval(
                    f"SELECT value FROM {row['backup_schema']}.samples WHERE key='entry'"
                )
            )
            == data
        )
    assert await database.journal(10, filters=filters) == history
    assert (
        await database.pool.fetchval(
            "SELECT xmin::text FROM journal WHERE id=$1", legacy["id"]
        )
    ) == legacy["xmin"]
    assert await database.read_settings(name) == (1, 1, {})
    async with database.pool.acquire() as db:
        assert await revision(db, name) == 1


async def test_failed_upgrade_leaves_no_partial_schema(database, tmp_path):
    plugin = install(tmp_path / "plugins", package(tmp_path, PROBE))
    old = plugin.manifest
    migrations = migrations_from(plugin.directory / "migrations")
    name = old.id
    await database.prepare(old, migrations)
    await database.evaluation(name, {}, {"ok": 1}, None)
    with pytest.raises(asyncpg.DivisionByZeroError):
        await database.prepare(
            old.model_copy(update={"storage_revision": 2}),
            migrations | EXTRA | {"003_failure.sql": "SELECT 1/0"},
        )
    assert await database.prepare(old, migrations) == {"ok": 1}
    assert not await database.pool.fetchval(
        "SELECT count(*) FROM plugin_storage_change WHERE plugin=$1", name
    )
    assert (
        await database.pool.fetchval(
            "SELECT to_regclass($1)", database.schema(name) + ".second"
        )
        is None
    )
    # Extra migrations at the same revision still require a conscious return.
    await database.prepare(old, migrations | EXTRA)
    with pytest.raises(ValueError, match="history"):
        await database.prepare(old, migrations)
    backup = await database.pool.fetchval(
        "SELECT id FROM plugin_storage_change WHERE plugin=$1", name
    )
    assert await database.prepare(old, migrations, restore_backup=backup) == {"ok": 1}
    with pytest.raises(ValueError, match="Incompatible"):
        await database.prepare(
            old, migrations, restore_backup=uuid4().int % 1000000000 + 1000000000
        )
