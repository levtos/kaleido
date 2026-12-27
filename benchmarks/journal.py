"""Six hours of synthetic decisions on a disposable, loopback test database."""

import asyncio
import json
import os
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg

from kaleido.adapters.journal_parts import append_decision, complete
from kaleido.adapters.postgres import migrate, migrations_from
from kaleido_sdk import Desired, Evaluation
from kaleido_sdk.replay import Frame, replay
from kaleido_sdk.testing import published

COUNT = 6 * 3600 // 15
START = datetime(2026, 1, 1, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[1]


def evaluate(inputs, configuration, state, now, feedback):
    index = inputs["fixture.frame"]["index"].value
    colors = configuration["palette"]
    return Evaluation(
        desired={
            name: Desired(value=colors[(index + offset + state["phase"]) % len(colors)])
            for name, offset in configuration["offsets"].items()
        },
        reasons=(),
        due_at=None,
        state=state,
    )


def decisions():
    rng = random.Random(27)
    offsets = {f"lamp{i}": i for i in range(20)}
    config = {
        "offsets": offsets,
        "palette": [[rng.randrange(256) for _ in range(3)] for _ in range(60)],
        "profiles": {key: [rng.randrange(256) for _ in range(180)] for key in offsets},
    }
    state = {"phase": 2, "last": {key: rng.randbytes(70).hex() for key in offsets}}
    stable = {
        f"fixture.{key}": {
            "levels": published([rng.randrange(256) for _ in range(215)])
        }
        for key in offsets
    }
    for seq in range(COUNT):
        now = START + timedelta(seconds=seq * 15)
        inputs = stable | {"fixture.frame": {"index": published(seq)}}
        result = evaluate(inputs, config, state, now, ())
        frame = Frame(
            inputs=inputs, configuration=config, now=now, desired=result.desired
        )
        yield {
            "correlation_id": f"{seq:032x}",
            "plugin_version": "0.1.0",
            "settings_revision": 1,
            "bindings": {key: "fixture" for key in offsets},
            "publication_seq": seq,
            "evaluated_at": now.isoformat(),
            "inputs": frame.model_dump(mode="json")["inputs"],
            "configuration": config,
            "prior_state": state,
            "result": result.model_dump(mode="json", exclude={"state"}),
            "feedback": [],
        }


async def measure(db, compact):
    schema = "bench_" + uuid4().hex
    tx = db.transaction()
    await tx.start()
    try:
        await db.execute(f"CREATE SCHEMA {schema}")
        await db.execute(f"SET LOCAL search_path TO {schema}")
        end = "020" if compact else "019"
        await migrate(
            db,
            {k: v for k, v in migrations_from(ROOT / "migrations").items() if k < end},
        )
        for item in decisions():
            if compact:
                await append_decision(db, "probe", item)
            else:
                await db.execute(
                    "INSERT INTO journal(kind,plugin,payload) VALUES ('decision','probe',$1::jsonb)",
                    json.dumps(item),
                )
        assert await db.fetchval("SELECT count(*) FROM journal") == COUNT
        size = await db.fetchval("SELECT pg_total_relation_size('journal')")
        if compact:
            size += await db.fetchval("SELECT pg_total_relation_size('journal_part')")
            rows = await db.fetch(
                "SELECT payload,part_refs FROM journal ORDER BY id DESC LIMIT 1"
            )
            data = (await complete(db, rows))[0]
            assert data == item
            frame = Frame(
                inputs=data["inputs"],
                configuration=data["configuration"],
                now=data["evaluated_at"],
                desired=data["result"]["desired"],
            )
            replay(evaluate, [frame], data["prior_state"])
        return size
    finally:
        await tx.rollback()


async def run():
    dsn = os.environ["KALEIDO_TEST_DATABASE"]
    if urlsplit(dsn).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Use a local disposable database")
    db = await asyncpg.connect(dsn)
    try:
        print(
            "PostgreSQL",
            db.get_server_version().major,
            COUNT,
            "decisions",
            len(json.dumps(next(decisions()), separators=(",", ":"))),
            "bytes in first JSON",
        )
        before = await measure(db, False)
        after = await measure(db, True)
        print(
            "Bytes including indexes and TOAST",
            before,
            after,
            "saved",
            round(100 * (1 - after / before), 1),
            "%",
            "replay OK",
        )
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(run())
