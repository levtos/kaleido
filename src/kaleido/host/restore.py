"""Deliberate offline restore. The operator supplies libpq connection settings."""

import argparse
import asyncio
import os
from pathlib import Path

import asyncpg

from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.host.security import Redactor
from kaleido_sdk import Manifest


async def restore(directory: Path, backup: int, plugin: str) -> None:
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
    if manifest.id != plugin or backup <= 0 or not os.environ.get("PGDATABASE"):
        raise ValueError("Explicit database, matching plugin and backup required")
    pool = await asyncpg.create_pool(min_size=1, max_size=1)
    try:
        store = Postgres(pool, Redactor().clean)
        await store.prepare(
            manifest, migrations_from(directory / "migrations"), restore_backup=backup
        )
    finally:
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Restore a stopped Kaleido plugin from its database backup"
    )
    parser.add_argument("--plugin", required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--backup", type=int, required=True)
    args = parser.parse_args()
    try:
        asyncio.run(restore(args.directory, args.backup, args.plugin))
    except Exception:
        raise SystemExit(
            "Storage restore failed. Check plugin, migrations, backup and database."
        ) from None
    print("Storage restored. The previous schema remains archived.")


if __name__ == "__main__":
    main()
