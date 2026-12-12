"""Run with uv run --locked python scripts/verify_beta4.py on disposable loopback PG."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BETA = "29541a7345deeec9c6145e35afbe0ab804c2cdcd"


async def probe(work, stage, database):
    source = ROOT if stage == "upgrade" else work / "beta4"
    sys.path[:0] = [str(source / "src"), str(source / "sdk/src")]
    from kaleido.adapters.postgres import MigrationError, Postgres, migrations_from
    from kaleido.core.plugins import install, mark_working
    from kaleido.host.options import Options
    from kaleido.host.security import Redactor

    try:
        db = await Postgres.open(
            migrations_from(source / "migrations"),
            Redactor().clean,
            host="127.0.0.1",
            port=int(os.environ["PGPORT"]),
            user="postgres",
            database=database,
        )
    except MigrationError:
        if stage != "reject":
            raise
        print("Beta 4 refused upgraded schema")
        return
    try:
        assert stage != "reject"
        data = work / stage
        if stage == "seed":
            data.mkdir()
            (data / "synthetic.json").write_text(
                json.dumps(
                    {
                        "plugins": [
                            {
                                "id": "synthetic",
                                "version": "0.1.0",
                                "source": str(source / "examples/plugin-synthetic"),
                                "configuration": json.dumps({"invert": True}),
                            }
                        ]
                    }
                )
            )
        else:
            shutil.copytree(work / "seed", data)
        (spec,) = Options.model_validate_json(
            (data / "synthetic.json").read_bytes()
        ).plugin_specs()
        plugin = install(data / "plugins", spec)
        name = spec.id
        assert plugin.configuration["invert"] is True
        sql = migrations_from(plugin.directory / "migrations")
        state = await db.prepare(plugin.manifest, sql)
        expected = {"counter": 12, "flags": [False, 1]}
        if stage == "seed":
            mark_working(plugin)
            await db.evaluation(name, state, expected, None)
            await db.set_active(name, True)
            assert await db.reserve(name, "once")
            await db.append("feedback", name, {"result": "unknown_outcome"})
        else:
            assert state == expected and await db.active(name)
            assert not await db.reserve(name, "once")
            rows = await db.journal(20)
            assert len(rows) == 1 and rows[0]["payload"]["result"] == "unknown_outcome"
            assert (
                json.loads((plugin.directory.parent / "last-working.json").read_bytes())
                == spec.version
            )
            if stage == "upgrade":
                from kaleido.core.runtime import Runtime

                rt = Runtime(db, None, None, lambda: False, None)
                await rt.add(plugin, sql)
                assert not rt.enabled and rt.slots[name].uncertain == {"__upgrade__"}
                await db.append("worker", name, {"event": "after_upgrade"})
                assert await db.reserve(name, "second")
                assert await db.protect(name, "fixture.kaleido")
            else:
                assert (
                    await db.pool.fetchval("SELECT count(*) FROM claimed_action") == 1
                )
                assert (
                    await db.pool.fetchval("SELECT to_regclass('dispatch_guard')")
                    is None
                )
        print(
            stage,
            await db.pool.fetchval("SELECT count(*) FROM schema_migrations"),
            "migrations OK",
        )
    finally:
        await db.pool.close()


def verify(work):
    def run(*args):
        subprocess.run(args, check=True, cwd=ROOT)

    def check(stage, database):
        run(sys.executable, __file__, str(work), stage, database)

    archive = work / "beta.zip"
    run("git", "archive", BETA, "-o", archive)
    with zipfile.ZipFile(archive) as z:
        z.extractall(work / "beta4")
    prefix = "rc_test_" + uuid4().hex
    created = []
    try:
        for stage in ("seed", "upgrade", "restore"):
            db = prefix + "_" + stage
            run("createdb", db)
            created.append(db)
            dump = work / "beta.dump"
            if stage != "seed":
                run("pg_restore", "--exit-on-error", "-d", db, dump)
            check(stage, db)
            if stage == "seed":
                run("pg_dump", "-Fc", "-f", dump, db)
            elif stage == "upgrade":
                check("reject", db)
    finally:
        for db in reversed(created):
            run("dropdb", db)


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("PGHOST") != "127.0.0.1"
        or not os.environ.get("PGPORT")
        or os.environ.get("PGUSER") != "postgres"
        or os.environ.get("PGSERVICE")
        or os.environ.get("PGHOSTADDR")
    ):
        raise SystemExit(
            "Set PGHOST=127.0.0.1, PGPORT and PGUSER=postgres for a disposable cluster"
        )
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as tmp:
            verify(Path(tmp))
    else:
        asyncio.run(probe(Path(sys.argv[1]), *sys.argv[2:]))
