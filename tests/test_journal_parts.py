"""Journal reads span old rows, partial changes, pages and immutable parts."""

import json
from uuid import uuid4

import asyncpg
import pytest
from test_joint import database as database

from kaleido.ports.journal import JournalFilter
from kaleido_sdk.replay import Frame, replay
from kaleido_sdk.testing import published
from kaleido_timer_probe import evaluate


async def test_mixed_journal_filter_and_replay(database):
    plugin = "p" + uuid4().hex
    old = {
        "inputs": {},
        "prior_state": {"old": True},
        "configuration": {"delay_seconds": 8},
    }
    legacy = await database.pool.fetchrow(
        "INSERT INTO journal(kind,plugin,payload) VALUES ('decision',$1,$2::jsonb) RETURNING id,xmin::text",
        plugin,
        json.dumps(old),
    )
    first = {
        "correlation_id": uuid4().hex,
        "bindings": {"fixture": "ref"},
        "inputs": {
            "fixture.kaleido": {"requested": published(True).model_dump(mode="json")},
            "other": {},
        },
        "prior_state": {"started_at": "2026-01-01T00:00:00+00:00", "counter": 1},
        "configuration": {"delay_seconds": 8},
        "context": {"guards": {}, "resources": {}},
    }
    await database.append("decision", plugin, first)
    second = first | {
        "correlation_id": uuid4().hex,
        "prior_state": first["prior_state"] | {"counter": 2},
        "inputs": first["inputs"]
        | {"other": {"extra": published(False).model_dump(mode="json")}},
    }
    await database.append("decision", plugin, second)
    third = second | {"correlation_id": uuid4().hex}
    await database.append("decision", plugin, third)
    raw = await database.pool.fetch(
        "SELECT id,payload,part_refs FROM journal WHERE plugin=$1 ORDER BY id", plugin
    )
    assert raw[0]["part_refs"] is None
    assert (
        await database.pool.fetchval(
            "SELECT xmin::text FROM journal WHERE id=$1", legacy["id"]
        )
    ) == legacy["xmin"]
    assert json.loads(raw[-1]["payload"]) == {
        "inputs": {},
        "prior_state": {},
        "bindings": third["bindings"],
        "correlation_id": third["correlation_id"],
        "context": third["context"],
    }
    refs = json.loads(raw[-1]["part_refs"])
    assert refs["configuration"]["configuration"] == raw[1]["id"]
    assert refs["inputs"] == {"fixture.kaleido": raw[1]["id"], "other": raw[2]["id"]}
    assert refs["prior_state"] == {"started_at": raw[1]["id"], "counter": raw[2]["id"]}
    page = await database.journal(
        1,
        filters=JournalFilter(
            plugin=plugin, resource="fixture", correlation_id=third["correlation_id"]
        ),
    )
    assert len(page) == 1 and page[0]["payload"] == third
    earlier = await database.journal(
        3, page[0]["id"], filters=JournalFilter(plugin=plugin)
    )
    assert [row["payload"] for row in earlier] == [second, first, old]
    data = page[0]["payload"]
    frame = Frame(
        inputs=data["inputs"],
        configuration=data["configuration"],
        now="2026-01-01T00:00:05Z",
        desired={},
        checkpoint={
            "state": {"phase": "waiting", "started_at": "2026-01-01T00:00:00+00:00"},
            "due_at": "2026-01-01T00:00:08Z",
            "rule_ids": ["waiting"],
        },
    )
    replay(evaluate, [frame], data["prior_state"])
    with pytest.raises(asyncpg.PostgresError, match="append-only"):
        await database.pool.execute("UPDATE journal_part SET entry=entry WHERE false")


async def test_parts_are_private_and_atomic(database):
    plugin = "p" + uuid4().hex
    data = {"configuration": {"token": "synthetic-private"}, "inputs": {}}
    with pytest.raises(RuntimeError):
        async with database.atomic():
            await database.append("decision", plugin, data)
            raise RuntimeError("abort")
    await database.append("decision", plugin, data)
    await database.append("decision", plugin, data)
    rows = await database.journal(2, filters=JournalFilter(plugin=plugin))
    assert len(rows) == 2 and all(
        r["payload"]["configuration"] == {"token": "[REDACTED]"} for r in rows
    )
    assert data["configuration"]["token"] == "synthetic-private"
    assert "synthetic-private" not in str(
        await database.pool.fetch("SELECT payload FROM journal WHERE plugin=$1", plugin)
    )
