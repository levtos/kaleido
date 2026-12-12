from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Self

import asyncpg

from kaleido.ports.interfaces import Sanitize
from kaleido.ports.journal import JournalFilter
from kaleido_sdk import Document, Manifest


class MigrationError(Exception):
    """The database opened, but its schema could not be initialized."""


async def migrate(
    connection: asyncpg.Connection, migrations: Mapping[str, str]
) -> None:
    await connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version text PRIMARY KEY, checksum text NOT NULL)"
    )
    installed = {
        row["version"]: row["checksum"]
        for row in await connection.fetch(
            "SELECT version, checksum FROM schema_migrations"
        )
    }
    if set(installed) - migrations.keys():
        raise ValueError("Database migration is newer than the application")
    for version, sql in sorted(migrations.items()):
        checksum = hashlib.sha256(sql.encode()).hexdigest()
        if version in installed:
            if installed[version] != checksum:
                raise ValueError("Database migration checksum changed")
        else:
            await connection.execute(sql)
            await connection.execute(
                "INSERT INTO schema_migrations VALUES ($1, $2)", version, checksum
            )


def migrations_from(directory: Path) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8") for path in directory.glob("*.sql")
    }


class Postgres:
    def __init__(self, pool: asyncpg.Pool, sanitize: Sanitize) -> None:
        self.pool = pool
        self.sanitize = sanitize

    @classmethod
    async def open(
        cls, migrations: Mapping[str, str], sanitize: Sanitize, **kwargs: object
    ) -> Self:
        pool = await asyncpg.create_pool(
            min_size=1, max_size=4, command_timeout=5, **kwargs
        )
        store = cls(pool, sanitize)
        try:
            async with pool.acquire() as connection, connection.transaction():
                await connection.execute("SELECT pg_advisory_xact_lock(654739)")
                await migrate(connection, migrations)
        except Exception:
            await pool.close()
            raise MigrationError("Database schema initialization failed") from None
        except BaseException:
            await pool.close()
            raise
        return store

    @staticmethod
    def schema(plugin: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", plugin):
            raise ValueError("Invalid database schema name")
        return f"kaleido_plugin_{plugin}"

    async def prepare(
        self, manifest: Manifest, migrations: Mapping[str, str]
    ) -> Document:
        schema = self.schema(manifest.id)
        async with self.pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock(654739)")
            stored = await connection.fetchval(
                "SELECT revision FROM plugin_storage WHERE plugin=$1", manifest.id
            )
            if stored is not None and stored != manifest.storage_revision:
                raise ValueError("Plugin database revision is incompatible")
            await connection.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            await connection.execute(f"SET LOCAL search_path TO {schema}")
            await migrate(connection, migrations)
            rows = await connection.fetch("SELECT key,value FROM plugin_state")
            await connection.execute(
                "INSERT INTO public.plugin_storage VALUES ($1, $2) ON CONFLICT DO NOTHING",
                manifest.id,
                manifest.storage_revision,
            )
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def public_parameters(self, value: Document) -> bool:
        return self.sanitize(value) == value

    async def read_settings(self, plugin: str) -> tuple[int, int, Document] | None:
        row = await self.pool.fetchrow(
            "SELECT revision,schema_version,configuration FROM plugin_settings WHERE plugin=$1",
            plugin,
        )
        if row is None:
            return None
        return row["revision"], row["schema_version"], json.loads(row["configuration"])

    async def write_settings(
        self, plugin: str, expected: int, schema_version: int, configuration: Document
    ) -> int | None:
        if not self.public_parameters(configuration):
            raise ValueError("Protected parameters cannot be saved")
        async with self.pool.acquire() as connection, connection.transaction():
            # Serialize the first insert as well as updates; stale clients never upsert.
            await connection.fetchval(
                "SELECT plugin FROM plugin_storage WHERE plugin=$1 FOR UPDATE", plugin
            )
            previous = await connection.fetchrow(
                "SELECT revision,schema_version,configuration FROM plugin_settings WHERE plugin=$1",
                plugin,
            )
            if expected != (previous["revision"] if previous else 0):
                return None
            if (
                previous
                and previous["schema_version"] == schema_version
                and json.dumps(json.loads(previous["configuration"]), sort_keys=True)
                == json.dumps(configuration, sort_keys=True)
            ):
                return expected
            revision = expected + 1
            await connection.execute(
                "INSERT INTO plugin_settings(plugin,revision,schema_version,configuration) "
                "VALUES ($1,$2,$3,$4::jsonb) ON CONFLICT(plugin) DO UPDATE SET "
                "revision=excluded.revision,schema_version=excluded.schema_version,"
                "configuration=excluded.configuration",
                plugin,
                revision,
                schema_version,
                json.dumps(configuration, allow_nan=False),
            )
            await self._append(
                connection,
                "worker",
                plugin,
                {
                    "reason": "Konfiguration gespeichert",
                    "settings_revision": revision,
                    "config_revision": schema_version,
                },
            )
            return revision

    async def evaluation(
        self, plugin: str, before: Document, after: Document, decision: Document | None
    ) -> None:
        schema = self.schema(plugin)
        async with self.pool.acquire() as connection, connection.transaction():
            for key, value in after.items():
                if (
                    key not in before
                    or before[key] != value
                    or type(before[key]) is not type(value)
                ):
                    await connection.execute(
                        f"INSERT INTO {schema}.plugin_state VALUES ($1,$2::jsonb) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        key,
                        json.dumps(self.sanitize(value)),
                    )
            for key in before.keys() - after.keys():
                await connection.execute(
                    f"DELETE FROM {schema}.plugin_state WHERE key=$1", key
                )
            if decision is not None:
                await self._append(connection, "decision", plugin, decision)

    async def _append(
        self, connection: asyncpg.Connection, kind: str, plugin: str, payload: Document
    ) -> None:
        await connection.execute(
            "INSERT INTO journal(kind,plugin,payload) VALUES ($1,$2,$3::jsonb)",
            kind,
            self.sanitize(plugin),
            json.dumps(self.sanitize(payload)),
        )

    async def append(self, kind: str, plugin: str, payload: Document) -> None:
        async with self.pool.acquire() as connection:
            await self._append(connection, kind, plugin, payload)

    async def active(self, plugin: str) -> bool:
        return (
            await self.pool.fetchval(
                "SELECT active FROM plugin_activation WHERE plugin=$1", plugin
            )
            is True
        )

    async def set_active(self, plugin: str, enabled: bool) -> None:
        await self.pool.execute(
            "INSERT INTO plugin_activation VALUES ($1,$2) ON CONFLICT(plugin) "
            "DO UPDATE SET active=excluded.active "
            "WHERE plugin_activation.active IS DISTINCT FROM excluded.active",
            plugin,
            enabled,
        )

    async def guarded(self, plugin: str) -> set[str]:
        rows = await self.pool.fetch(
            "SELECT resource FROM dispatch_guard WHERE plugin=$1", plugin
        )
        return {row["resource"] for row in rows}

    async def protect(self, plugin: str, resource: str) -> bool:
        # A hard stop after this commit must not cause a blind retry on startup.
        return (
            await self.pool.fetchval(
                "INSERT INTO dispatch_guard(plugin,resource) VALUES ($1,$2) "
                "ON CONFLICT DO NOTHING RETURNING true",
                plugin,
                resource,
            )
            is True
        )

    async def release(self, plugin: str, resource: str) -> None:
        await self.pool.execute(
            "DELETE FROM dispatch_guard WHERE plugin=$1 AND resource=$2",
            plugin,
            resource,
        )

    async def reserve(self, plugin: str, action_id: str) -> bool:
        # Reserve before touching HA. A crash or uncertain receipt cannot replay it.
        return (
            await self.pool.fetchval(
                "INSERT INTO claimed_action VALUES ($1,$2) ON CONFLICT DO NOTHING RETURNING true",
                plugin,
                hashlib.sha256(action_id.encode()).hexdigest(),
            )
            is True
        )

    async def journal(
        self,
        limit: int,
        before: int | None = None,
        *,
        filters: JournalFilter | None = None,
    ) -> list[Document]:
        # Only fixed predicates reach SQL. Filter before taking the page, including
        # on correlation lookups that cross the current UI page or time window.
        query = filters or JournalFilter()
        values: list[object] = [limit]
        where = []
        for expression, value in (
            ("id < {v}", before),
            ("plugin = {v}", query.plugin),
            ("kind = {v}", query.kind),
            ("payload->>'execution' = {v}", query.execution),
            ("payload->>'correlation_id' = {v}", query.correlation_id),
            ("at >= {v}", query.since),
            ("at < {v}", query.until),
            (
                "(payload->>'entity' = {v} OR EXISTS (SELECT FROM jsonb_each_text("
                "CASE WHEN jsonb_typeof(payload->'resolved_targets') = 'object' "
                "THEN payload->'resolved_targets' END) AS target WHERE target.value = {v}))",
                query.entity,
            ),
        ):
            if value is not None:
                values.append(value)
                where.append(expression.format(v=f"${len(values)}"))
        clause = " WHERE " + " AND ".join(where) if where else ""
        rows = await self.pool.fetch(
            "SELECT id,at,kind,plugin,payload FROM journal"
            + clause
            + " ORDER BY id DESC LIMIT $1",
            *values,
        )
        return [
            {
                "id": row["id"],
                "at": row["at"].isoformat(),
                "kind": row["kind"],
                "plugin": self.sanitize(row["plugin"]),
                "payload": self.sanitize(json.loads(row["payload"])),
            }
            for row in rows
        ]
