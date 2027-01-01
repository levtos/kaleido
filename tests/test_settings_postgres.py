"""Use the CI PostgreSQL service, two independent clients and the real HTTP API."""

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from test_plugin_ui import HEADERS, probe

from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RUNTIME
from kaleido.api.mcp_settings import settings_tool
from kaleido.core.authority import Authority
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido.host.security import Redactor


async def test_two_editors_compete_and_restart_with_saved_revision(
    aiohttp_client, tmp_path, monkeypatch
):
    """Ensure the database lock works without the in-process management lock."""
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    root = Path(__file__).resolve().parents[1]
    fixture = probe(tmp_path)
    name = f"probe_{uuid4().hex}"
    plugin = replace(
        fixture,
        manifest=fixture.manifest.model_copy(update={"id": name, "config_revision": 2}),
        memory_limit_mib=128,
    )
    endpoint = f"/api/v1/plugins/{name}/settings"
    schema = migrations_from(plugin.directory / "migrations")
    store = await Postgres.open(
        migrations_from(root / "migrations"),
        Redactor().clean,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )

    async def editor():
        instance = Runtime(
            store, None, PrismaResolver(), lambda: False, Authority(), settings=store
        )
        await instance.add(plugin, schema)
        app = host.app_for(None, tmp_path)
        app[RUNTIME].instance = instance
        return await aiohttp_client(app)

    async def save(client, revision, delay):
        # A compatible export from the previous schema is validated against v2.
        body = {
            "plugin": name,
            "schema_version": 1,
            "revision": revision,
            "configuration": {"delay_seconds": delay},
        }
        return await client.put(endpoint, json=body, headers=HEADERS)

    async def row_version():
        return await store.pool.fetchval(
            "SELECT xmin::text FROM plugin_settings WHERE plugin=$1", name
        )

    try:
        a, b = await editor(), await editor()
        assert await store.protect(name, "fixture.synthetic")
        first, second = await asyncio.gather(save(a, 0, 7), save(b, 0, 11))
        assert sorted([first.status, second.status]) == [200, 409]
        winner = 7 if first.status == 200 else 11
        expected = {"delay_seconds": winner}
        assert await store.read_settings(name) == (1, 2, expected)
        restarted = await editor()
        for client in (a, b, restarted):
            slot = client.app[RUNTIME].instance.slots[name]
            assert slot.plugin.memory_limit_mib == 128
        assert slot.uncertain == {"fixture.synthetic"}
        restored = await (await restarted.get(endpoint)).json()
        assert restored["revision"] == 1 and restored["schema_version"] == 2
        assert restored["configuration"] == expected
        before = await row_version()
        assert (await save(restarted, 1, winner)).status == 200
        assert (await save(restarted, 1, 301)).status == 400
        assert before is not None and before == await row_version()
        assert await store.read_settings(name) == (1, 2, expected)
        rows = await store.pool.fetch(
            "SELECT payload FROM journal WHERE plugin=$1 ORDER BY id", name
        )
        assert [json.loads(row["payload"])["settings_revision"] for row in rows] == [1]

        # A database failure after writing the row must roll back the entire save.
        async def fail_append(*args):
            raise RuntimeError("simulated journal outage")

        with monkeypatch.context() as patch:
            patch.setattr(store, "_append", fail_append)
            with pytest.raises(RuntimeError, match="journal outage"):
                await store.write_settings(name, 1, 2, {"delay_seconds": 19})
        assert await store.read_settings(name) == (1, 2, expected)
        assert before == await row_version()
        assert (await save(restarted, 1, 19)).status == 200
        assert await store.read_settings(name) == (2, 2, {"delay_seconds": 19})

        old = replace(
            plugin, manifest=plugin.manifest.model_copy(update={"config_revision": 1})
        )
        rollback = Runtime(
            store, None, PrismaResolver(), lambda: False, Authority(), settings=store
        )
        with pytest.raises(ValueError, match="Incompatible configuration schema"):
            await rollback.add(old, schema)
        assert not rollback.slots and not rollback.enabled

        assert await (await restarted.get(endpoint + "/history")).json() == {
            "revision": 2,
            "revisions": [1, 0],
        }
        instance = restarted.app[RUNTIME].instance
        instance.mcp_actions = True
        undone = await settings_tool(
            instance,
            "einstellungen_wiederherstellen",
            {
                "plugin": name,
                "explicit_user_request": True,
                "change": {"revision": 2, "restore_revision": 1},
            },
        )
        assert undone["revision"] == 3
        assert await store.read_settings(name) == (3, 2, expected)
        assert (
            await store.pool.fetchval(
                "SELECT payload->>'actor' FROM journal WHERE id=$1",
                undone["journal_id"],
            )
            == "mcp"
        )
        manual = await restarted.post(
            endpoint + "/restore",
            json={"revision": 3, "restore_revision": 2},
            headers=HEADERS,
        )
        assert manual.status == 200 and (await manual.json())["configuration"] == {
            "delay_seconds": 19
        }
    finally:
        await store.pool.close()
