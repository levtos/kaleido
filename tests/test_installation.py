import json
from pathlib import Path
from runpy import run_path
from uuid import uuid4

import pytest
from test_joint import database as database

from kaleido.adapters.postgres import migrate, migrations_from

ROOT = Path(__file__).resolve().parents[1]
validate = run_path(str(ROOT / "scripts/check_release.py"))["validate"]


def test_prevent_reusing_beta4_or_mismatched_release(tmp_path):
    with pytest.raises(ValueError, match="fresh beta"):
        validate(ROOT, "0.1.0-beta.4", [])
    app = "0.1.0-beta.99"
    with pytest.raises(ValueError, match="fresh beta"):
        validate(tmp_path, app, [app])
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.1.0b99"')
    (tmp_path / "uv.lock").write_text('[[package]]\nname="kaleido"\nversion="0.1.0b99"')
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(json.dumps({"version": app}))
    lock = frontend / "package-lock.json"
    (tmp_path / "CHANGELOG.md").write_text(f"# Changes\n## {app}\n- Test")
    for value in ("0.1.0-beta.4", app):
        lock.write_text(
            json.dumps({"version": app, "packages": {"": {"version": value}}})
        )
        if value == app:
            validate(tmp_path, app, [])
        else:
            with pytest.raises(ValueError, match="Frontend"):
                validate(tmp_path, app, [])
    (tmp_path / "CHANGELOG.md").write_text("# Changes")
    with pytest.raises(ValueError, match="notes"):
        validate(tmp_path, app, [])


async def test_beta4_upgrade_preserves_once_and_quarantines_even_missing_evidence(
    database,
):
    current = migrations_from(ROOT / "migrations")
    beta = {k: v for k, v in current.items() if k.startswith(("001_", "002_"))}
    async with database.pool.acquire() as db:
        tx = db.transaction()
        await tx.start()
        try:
            schema = "fixture_" + uuid4().hex
            await db.execute(f"CREATE SCHEMA {schema}")
            await db.execute(f"SET LOCAL search_path TO {schema}")
            await migrate(db, beta)
            await db.execute(
                "INSERT INTO plugin_storage VALUES ('quiet',1),('unknown',1)"
            )
            await db.execute("INSERT INTO claimed_action VALUES ('unknown','reserved')")
            await db.execute("""INSERT INTO journal(kind,plugin,payload)
                        VALUES ('feedback','unknown','{"execution":"unknown_outcome"}')""")
            await migrate(db, current)
            await migrate(db, current)
            assert [
                tuple(row)
                for row in await db.fetch(
                    "SELECT plugin,resource FROM dispatch_guard ORDER BY plugin"
                )
            ] == [("quiet", "__upgrade__"), ("unknown", "__upgrade__")]
            assert (
                await db.fetchval("SELECT action_id FROM claimed_action") == "reserved"
            )
            assert (
                await db.fetchval("SELECT payload->>'execution' FROM journal")
                == "unknown_outcome"
            )
            with pytest.raises(ValueError, match="newer"):
                await migrate(db, beta)
        finally:
            await tx.rollback()
