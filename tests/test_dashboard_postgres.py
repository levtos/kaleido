import asyncio
import os
from pathlib import Path
from uuid import uuid4

from test_dashboard import tile
from test_plugin_ui import HEADERS

from kaleido.adapters.dashboard_storage import PostgresDashboards
from kaleido.adapters.postgres import Postgres, migrate, migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RUNTIME
from kaleido.api.mcp_dashboards import dashboard_tool
from kaleido.core.authority import Authority
from kaleido.core.dashboard import Dashboards
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido.host.security import Redactor


async def test_dashboard_conflict_restore_restart_and_legacy_migration(
    aiohttp_client, tmp_path, monkeypatch
):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    legacy = migrations_from(Path(__file__).resolve().parents[1] / "migrations")
    dsn = os.environ["KALEIDO_TEST_DATABASE"]
    endpoint = f"/api/v1/dashboards/module:probe_{uuid4().hex}"
    config = {"version": 1, "tiles": [tile()]}

    async def editor(store):
        app = host.app_for(None, tmp_path)
        app[RUNTIME].instance = Runtime(
            store,
            None,
            PrismaResolver(),
            lambda: False,
            Authority(),
            dashboards=Dashboards(PostgresDashboards(store.pool)),
        )
        return await aiohttp_client(app)

    store = await Postgres.open(legacy, Redactor().clean, dsn=dsn)
    try:
        assert not await PostgresDashboards(store.pool).activity(uuid4().hex)
        a, b = await editor(store), await editor(store)
        payload = {"revision": 0, "configuration": config}
        assert (await a.put(endpoint, json=payload)).status == 403
        one, two = await asyncio.gather(
            a.put(endpoint, json=payload, headers=HEADERS),
            b.put(endpoint, json=payload, headers=HEADERS),
        )
        assert sorted([one.status, two.status]) == [200, 409]
        assert await (await a.get(endpoint)).json() == {
            "revision": 1,
            "configuration": config,
        }
        assert (
            await a.post(
                endpoint + "/restore",
                json={"revision": 1, "restore_revision": 0},
                headers=HEADERS,
            )
        ).status == 200
        assert await (await b.get(endpoint)).json() == {
            "revision": 2,
            "configuration": None,
        }
        assert (
            await b.post(
                endpoint + "/restore",
                json={"revision": 2, "restore_revision": 1},
                headers=HEADERS,
            )
        ).status == 200
        async with store.pool.acquire() as connection, connection.transaction():
            # The core migration set is still exactly the set beta.22 accepts.
            await migrate(connection, legacy)
    finally:
        await store.pool.close()

    restarted = await Postgres.open(legacy, Redactor().clean, dsn=dsn)
    try:
        c = await editor(restarted)
        assert await (await c.get(endpoint)).json() == {
            "revision": 3,
            "configuration": config,
        }
        assert await (await c.get(endpoint + "/history?before=3")).json() == {
            "revisions": [2, 1]
        }
        instance = c.app[RUNTIME].instance
        instance.mcp_actions = True
        result = await dashboard_tool(
            instance,
            "dashboard_wiederherstellen",
            {
                "scope": endpoint.rsplit("/", 1)[-1],
                "explicit_user_request": True,
                "change": {"revision": 3, "restore_revision": 0},
            },
        )
        assert result["revision"] == 4
        assert await (await c.get(endpoint)).json() == {
            "revision": 4,
            "configuration": None,
        }
        actor = await restarted.pool.fetchval(
            "SELECT payload->>'actor' FROM journal WHERE id=$1", result["journal_id"]
        )
        assert actor == "mcp"
    finally:
        await restarted.pool.close()
