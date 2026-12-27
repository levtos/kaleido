"""Versioned plugin schemas. All operations run under the host migration lock."""

import hashlib
import re
from collections.abc import Mapping
from uuid import uuid4

import asyncpg


async def revision(db: asyncpg.Connection, plugin: str) -> int | None:
    return await db.fetchval(
        """
        SELECT COALESCE((SELECT revision FROM public.plugin_storage_change
            WHERE plugin=$1 ORDER BY id DESC LIMIT 1),revision)
        FROM public.plugin_storage WHERE plugin=$1 FOR UPDATE""",
        plugin,
    )


async def source_schema(
    db: asyncpg.Connection, plugin: str, backup: int, target: int
) -> str:
    row = await db.fetchrow(
        """SELECT previous_revision,backup_schema
        FROM public.plugin_storage_change WHERE plugin=$1 AND id=$2""",
        plugin,
        backup,
    )
    if (
        row is None
        or row["previous_revision"] != target
        or not re.fullmatch(r"kaleido_backup_[0-9a-f]{32}", row["backup_schema"])
    ):
        raise ValueError("Incompatible storage backup")
    return row["backup_schema"]


async def prefix(
    db: asyncpg.Connection, schema: str, migrations: Mapping[str, str]
) -> dict[str, str]:
    applied = await db.fetch(f"SELECT version,checksum FROM {schema}.schema_migrations")
    names = {row["version"] for row in applied}
    if set(sorted(migrations)[: len(names)]) != names:
        raise ValueError("Plugin migrations must extend the installed history")
    for row in applied:
        if (
            hashlib.sha256(migrations[row["version"]].encode()).hexdigest()
            != row["checksum"]
        ):
            raise ValueError("Database migration checksum changed")
    return {name: migrations[name] for name in names}


async def archive(
    db: asyncpg.Connection,
    schema: str,
    plugin: str,
    previous: int,
    target: int,
    restore: int | None,
) -> str:
    backup = "kaleido_backup_" + uuid4().hex
    # Retain the original schema, including constraints, migration checksums
    # and indexes. Work only on a fresh copy. A rollback undoes the rename.
    await db.execute(f"ALTER SCHEMA {schema} RENAME TO {backup}")
    await db.execute(
        """INSERT INTO public.plugin_storage_change
        (plugin,previous_revision,revision,backup_schema,restored_from,settings)
        VALUES ($1,$2,$3,$4,$5,(SELECT to_jsonb(s) FROM public.plugin_settings s WHERE plugin=$1))""",
        plugin,
        previous,
        target,
        backup,
        restore,
    )
    return backup


async def copy_rows(db: asyncpg.Connection, source: str, target: str) -> None:
    # Plugin migrations supply the exact table definitions and indexes.
    # A missing table or a conflicting seed aborts the whole switch.
    tables = await db.fetch(
        """SELECT quote_ident(tablename) AS name FROM pg_catalog.pg_tables
        WHERE schemaname=$1 AND tablename<>'schema_migrations' ORDER BY tablename""",
        source,
    )
    for row in tables:
        name = row["name"]
        await db.execute(f"INSERT INTO {target}.{name} SELECT * FROM {source}.{name}")
