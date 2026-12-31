from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.api.http import RUNTIME
from kaleido.host import __main__ as host
from kaleido.host.security import Redactor
from kaleido.ports.journal import JournalFilter

ROOT = Path(__file__).resolve().parents[1]
JOURNAL = "/api/v1/journal"

CID = "a" * 32
SENSITIVE = "do-not-export"


def row(kind, **payload):
    return {
        "id": 25,
        "kind": kind,
        "plugin": "synthetic",
        "at": "2026-03-01T10:00:00Z",
        "payload": {"correlation_id": CID, **payload},
    }


@pytest.fixture
async def ingress(monkeypatch, aiohttp_client):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    app = host.app_for(None, ROOT)
    client = await aiohttp_client(app)
    runtime = SimpleNamespace(
        store=SimpleNamespace(journal=AsyncMock(return_value=[])),
        stop_sending=AsyncMock(),
    )
    app[RUNTIME].instance = runtime
    return client, runtime


async def test_history_predicates_and_read_privacy(ingress):
    client, runtime = ingress
    runtime.store.journal.return_value = [
        row(
            "feedback",
            origin="accepted",
            previous={
                "accessToken": SENSITIVE,
                "api_key": SENSITIVE,
                "AUTHORIZATION": SENSITIVE,
                "message": "Bearer " + SENSITIVE,
                "private_key": SENSITIVE,
                "secret": SENSITIVE,
                "url": f"https://user:{SENSITIVE}@example.invalid",
                "installation_id": SENSITIVE,
            },
        )
    ]
    response = await client.get(
        JOURNAL,
        params={
            "before": "60",
            "kind": "feedback",
            "plugin": "synthetic",
            "execution": "sent",
            "resource": "fixture.lamp",
            "correlation_id": CID,
            "since": "2026-03-01T10:00:00+01:00",
            "until": "2026-03-01T10:00:00Z",
        },
    )
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert SENSITIVE not in await response.text()
    assert (await response.json())[0]["payload"]["origin"] == "accepted"
    call = runtime.store.journal.await_args
    assert call.args == (50, 60)
    match = call.kwargs["filters"]
    assert match.plugin == "synthetic" and match.resource == "fixture.lamp"
    assert match.until - match.since == timedelta(hours=1)
    assert match.execution == "sent" and match.correlation_id == CID
    runtime.store.journal.reset_mock()
    await client.get(JOURNAL + "?before=51")
    runtime.store.journal.assert_awaited_once_with(50, 51)


@pytest.mark.parametrize(
    "query",
    [
        "before=-1",
        "before=0.1",
        "before=9999999999999999999",
        "plugin=bad%20value",
        "kind=decision&kind=worker",
        "since=2026-03-01",
        "until=2026-03-01T10:00:00",
        "since=2026-03-01T10:00:00Z&until=2026-03-01T09:00:00Z",
        "since=12345",
        "resource=Not%20valid",
        "entity=switch.fixture",
        "execution=ok",
        "correlation_id=bad",
        "query=unsupported",
    ],
)
async def test_invalid_queries_do_not_read_storage(ingress, query):
    client, runtime = ingress
    response = await client.get(JOURNAL + "?" + query)
    assert response.status == 400
    runtime.store.journal.assert_not_awaited()


async def test_external_peers_cannot_read_or_call(aiohttp_client):
    client = await aiohttp_client(host.app_for(None, ROOT))
    assert (await client.get(JOURNAL)).status == 403


async def test_postgres_journal_window():
    database = await Postgres.open(
        migrations_from(ROOT / "migrations"),
        Redactor((SENSITIVE,)).clean,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )
    plugin = "diag_" + uuid4().hex
    try:
        # Use the test database clock and a unique plugin, preserving append-only history.
        start = await database.pool.fetchval("SELECT clock_timestamp()")
        await database.append(
            "decision",
            plugin,
            {
                "correlation_id": CID,
                "resolved_targets": {"fixture": "switch.fixture"},
                "message": SENSITIVE,
            },
        )
        await database.append(
            "feedback",
            plugin,
            {
                "correlation_id": CID,
                "resource": "fixture",
                "entity": "switch.fixture",
                "execution": "sent",
            },
        )
        await database.append(
            "feedback",
            plugin,
            {"correlation_id": "b" * 32, "resource": "other", "execution": "sent"},
        )
        await database.append("worker", plugin, {"reason": "restarted"})
        filters = JournalFilter(
            plugin=plugin,
            resource="fixture",
            correlation_id=CID,
            since=start.isoformat(),
        )
        latest = await database.journal(1, filters=filters)
        assert len(latest) == 1 and latest[0]["kind"] == "feedback"
        earlier = await database.journal(50, latest[0]["id"], filters=filters)
        assert len(earlier) == 1 and earlier[0]["kind"] == "decision"
        assert SENSITIVE not in json.dumps(earlier)
        # Rows written up to beta 6 are shown without their physical target.
        assert "switch.fixture" not in json.dumps([*earlier, *latest])
        await database.append(
            "decision", plugin, {"bindings": {"lamp": "ref", "other": None}}
        )
        await database.append("worker", plugin, {"resources": ["lamp"]})
        named = await database.journal(
            10, filters=JournalFilter(plugin=plugin, resource="lamp")
        )
        assert [row["kind"] for row in named] == ["worker", "decision"]
        assert (
            await database.journal(
                10,
                filters=JournalFilter(
                    plugin=plugin, kind="feedback", execution="rejected"
                ),
            )
            == []
        )
        assert (
            await database.journal(
                10, filters=JournalFilter(plugin=plugin, until=start.isoformat())
            )
            == []
        )
    finally:
        await database.pool.close()
