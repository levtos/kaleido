import json
from pathlib import Path
from runpy import run_path
from uuid import uuid4

import pytest
from test_joint import database as database

from kaleido import display_version
from kaleido.adapters.postgres import migrate, migrations_from

ROOT = Path(__file__).resolve().parents[1]
release = run_path(str(ROOT / "scripts/check_release.py"))
validate, check_app_folder = release["validate"], release["check_app_folder"]


def app_folder(root, version, notes):
    folder = root / "kaleido"
    folder.mkdir(exist_ok=True)
    for name in ("DOCS.md", "icon.png", "logo.png"):
        (folder / name).write_bytes(b"x")
    (folder / "config.yaml").write_text(f"name: Kaleido\nversion: {version}\n")
    (folder / "CHANGELOG.md").write_text(notes)
    return folder


def test_app_folder_of_this_commit_is_current():
    # Runs in the normal CI, long before anything is published.
    validate(ROOT, check_app_folder(ROOT), [])


def test_missing_or_outdated_app_changelog_turns_ci_red(tmp_path):
    old, new = "0.1.0-beta.98", "0.1.0-beta.99"
    notes = f"# Changes\n\n## {new}\n\n- New\n\n## {old}\n\n- Old\n"
    (tmp_path / "CHANGELOG.md").write_text(notes)
    folder = app_folder(tmp_path, new, notes)
    assert check_app_folder(tmp_path) == new

    (folder / "CHANGELOG.md").unlink()
    with pytest.raises(ValueError, match="missing or outdated"):
        check_app_folder(tmp_path)
    (folder / "CHANGELOG.md").write_text(f"# Changes\n\n## {old}\n\n- Old\n")
    with pytest.raises(ValueError, match="missing or outdated"):
        check_app_folder(tmp_path)
    for wrong in (
        notes.replace("- New", "- Something else"),
        notes + "\n## Unveröffentlicht\n\n- Later\n",
    ):
        (folder / "CHANGELOG.md").write_text(wrong, encoding="utf-8")
        with pytest.raises(ValueError, match="differs"):
            check_app_folder(tmp_path)
    (folder / "CHANGELOG.md").write_text(notes)
    (folder / "DOCS.md").unlink()
    with pytest.raises(ValueError, match="documentation"):
        check_app_folder(tmp_path)


def test_prevent_reusing_beta4():
    with pytest.raises(ValueError, match="fresh beta"):
        validate(ROOT, "0.1.0-beta.4", [])


@pytest.mark.parametrize(
    ("app", "python", "kind"),
    [
        ("0.1.0-beta.99", "0.1.0b99", "prerelease"),
        ("1.2.3-beta.1", "1.2.3b1", "prerelease"),
        ("1.2.3-rc.2", "1.2.3rc2", "prerelease"),
        ("1.2.3", "1.2.3", "stable"),
    ],
)
def test_release_versions_agree_and_assess_prerelease(tmp_path, app, python, kind):
    assert display_version(python) == app
    with pytest.raises(ValueError, match="fresh release"):
        validate(tmp_path, app, [app])
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion = "{python}"')
    (tmp_path / "uv.lock").write_text(
        f'[[package]]\nname="kaleido"\nversion="{python}"'
    )
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text(json.dumps({"version": app}))
    lock = frontend / "package-lock.json"
    (tmp_path / "CHANGELOG.md").write_text(f"# Changes\n## {app}\n- Test")
    app_folder(tmp_path, app, f"# Changes\n## {app}\n- Test")
    for value in ("0.1.0-beta.4", app):
        lock.write_text(
            json.dumps({"version": app, "packages": {"": {"version": value}}})
        )
        if value == app:
            assert validate(tmp_path, app, []) == kind
        else:
            with pytest.raises(ValueError, match="Frontend"):
                validate(tmp_path, app, [])
    (tmp_path / "CHANGELOG.md").write_text("# Changes")
    with pytest.raises(ValueError, match="notes"):
        validate(tmp_path, app, [])


@pytest.mark.parametrize(
    "version", ["1.2", "1.2.3-rc.0", "1.2.3-rc", "1.2.3-alpha.1", "v1.2.3"]
)
def test_release_rejects_unsupported_versions(tmp_path, version):
    with pytest.raises(ValueError, match="Expected X.Y.Z"):
        validate(tmp_path, version, [])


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
