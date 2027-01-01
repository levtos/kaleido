from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

import asyncpg

from kaleido.adapters import storage_changes
from kaleido.adapters.dashboard_storage import initialize_dashboard_storage
from kaleido.adapters.journal_parts import append_decision, complete
from kaleido.core.settings import SettingsConflict
from kaleido.ports.interfaces import Sanitize
from kaleido.ports.journal import JournalFilter
from kaleido_sdk import (
    Action,
    ColorGrid,
    ColorSample,
    DataRequest,
    Document,
    Event,
    Guard,
    Manifest,
    SequenceInfo,
    TableData,
)

PRUNE_BATCH = 1000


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


def _without_target(payload: Document) -> Document:
    """Rows up to beta 6 name the physical target. It never leaves storage again."""
    return {
        key: value
        for key, value in payload.items()
        if key not in {"entity", "resolved_targets"}
    }


class Postgres:
    def __init__(self, pool: asyncpg.Pool, sanitize: Sanitize) -> None:
        self.pool = pool
        self.sanitize = sanitize
        self._tx: ContextVar[asyncpg.Connection | None] = ContextVar(
            "transaction", default=None
        )

    @property
    def _db(self) -> asyncpg.Connection | asyncpg.Pool:
        return self._tx.get() or self.pool

    @asynccontextmanager
    async def atomic(self) -> AsyncIterator[None]:
        # Only the current operation shares this connection. Never hold it over HA I/O.
        if self._tx.get() is not None:
            yield
            return
        async with self.pool.acquire() as connection, connection.transaction():
            token = self._tx.set(connection)
            try:
                yield
            finally:
                self._tx.reset(token)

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
                await initialize_dashboard_storage(connection)
                await connection.execute("CREATE SCHEMA IF NOT EXISTS kaleido_settings")
                await connection.execute(
                    "CREATE TABLE IF NOT EXISTS kaleido_settings.revisions ("
                    "plugin text NOT NULL, revision bigint NOT NULL, schema_version integer NOT NULL, "
                    "configuration jsonb NOT NULL, journal_id bigint, PRIMARY KEY (plugin,revision))"
                )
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
        self,
        manifest: Manifest,
        migrations: Mapping[str, str],
        *,
        restore_backup: int | None = None,
    ) -> Document:
        schema = self.schema(manifest.id)
        target = manifest.storage_revision
        async with self.pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock(654739)")
            stored = await storage_changes.revision(connection, manifest.id)
            source = None
            if restore_backup is not None:
                if stored is None:
                    raise ValueError("Unknown plugin")
                source = await storage_changes.source_schema(
                    connection, manifest.id, restore_backup, target
                )
            elif stored is not None and target < stored:
                raise ValueError("Downgrade requires an explicit backup restore")
            if stored is not None:
                installed = await storage_changes.prefix(
                    connection, source or schema, migrations
                )
                if source and installed.keys() != migrations.keys():
                    raise ValueError("Restore requires the original migrations")
                if source or stored != target or installed.keys() != migrations.keys():
                    retained = await storage_changes.archive(
                        connection, schema, manifest.id, stored, target, restore_backup
                    )
                    source = source or retained
            await connection.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            await connection.execute(f"SET LOCAL search_path TO {schema}")
            if source:
                await migrate(connection, installed)
                await storage_changes.copy_rows(connection, source, schema)
            await migrate(connection, migrations)
            if manifest.sequence_sources:
                await connection.execute(
                    f"SELECT key,revision,name,interval_ms,fade_ms,total FROM {schema}.sequence_index LIMIT 0"
                )
                await connection.execute(
                    f"SELECT key,position,pixels FROM {schema}.sequence_frames LIMIT 0"
                )
            for name in manifest.data_tables:
                table = self._table(manifest, name)
                await connection.execute(f"SELECT key,value FROM {table} LIMIT 0")
            rows = await connection.fetch("SELECT key,value FROM plugin_state")
            await connection.execute(
                "INSERT INTO public.plugin_storage VALUES ($1, $2) ON CONFLICT DO NOTHING",
                manifest.id,
                manifest.storage_revision,
            )
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def public_parameters(self, value: Document) -> bool:
        return self.sanitize(value) == value

    async def read_links(self, plugin: str) -> tuple[int, dict[str, str]]:
        row = await self.pool.fetchrow(
            "SELECT revision,choices FROM plugin_links WHERE plugin=$1", plugin
        )
        return (row["revision"], json.loads(row["choices"])) if row else (0, {})

    async def write_links(
        self, plugin: str, expected: int, choices: dict[str, str]
    ) -> int | None:
        query = (
            "UPDATE plugin_links SET revision=revision+1,choices=$2 WHERE plugin=$1 AND revision=$3 RETURNING revision"
            if expected
            else "INSERT INTO plugin_links VALUES ($1,1,$2) ON CONFLICT DO NOTHING RETURNING revision"
        )
        result: int | None = await self.pool.fetchval(
            query, plugin, json.dumps(choices), *([expected] if expected else [])
        )
        return result

    async def read_settings(self, plugin: str) -> tuple[int, int, Document] | None:
        row = await self.pool.fetchrow(
            "SELECT revision,schema_version,configuration FROM plugin_settings WHERE plugin=$1",
            plugin,
        )
        if row is None:
            return None
        return row["revision"], row["schema_version"], json.loads(row["configuration"])

    async def write_settings(
        self,
        plugin: str,
        expected: int,
        schema_version: int,
        configuration: Document,
        *,
        baseline: Document | None = None,
        actor: str = "ui",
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
            archived = (
                previous["configuration"]
                if previous
                else (
                    json.dumps(baseline, allow_nan=False)
                    if baseline is not None
                    else None
                )
            )
            if archived is not None:
                await connection.execute(
                    "INSERT INTO kaleido_settings.revisions(plugin,revision,schema_version,configuration) "
                    "VALUES ($1,$2,$3,$4::jsonb) ON CONFLICT DO NOTHING",
                    plugin,
                    expected,
                    previous["schema_version"] if previous else schema_version,
                    archived,
                )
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
            journal_id = await self._append(
                connection,
                "worker",
                plugin,
                {
                    "reason": "Konfiguration über MCP gespeichert"
                    if actor == "mcp"
                    else "Konfiguration gespeichert",
                    "actor": actor,
                    "settings_revision": revision,
                    "config_revision": schema_version,
                },
            )
            await connection.execute(
                "INSERT INTO kaleido_settings.revisions VALUES ($1,$2,$3,$4::jsonb,$5)",
                plugin,
                revision,
                schema_version,
                json.dumps(configuration, allow_nan=False),
                journal_id,
            )
            return revision

    async def settings_revisions(self, plugin: str) -> list[int]:
        rows = await self.pool.fetch(
            "SELECT revision FROM kaleido_settings.revisions WHERE plugin=$1 ORDER BY revision DESC LIMIT 25",
            plugin,
        )
        return [row["revision"] for row in rows]

    async def read_settings_revision(
        self, plugin: str, revision: int
    ) -> tuple[int, Document] | None:
        row = await self.pool.fetchrow(
            "SELECT schema_version,configuration FROM kaleido_settings.revisions WHERE plugin=$1 AND revision=$2",
            plugin,
            revision,
        )
        return (
            (row["schema_version"], json.loads(row["configuration"])) if row else None
        )

    async def settings_receipt(self, plugin: str, revision: int) -> int | None:
        result: int | None = await self.pool.fetchval(
            "SELECT journal_id FROM kaleido_settings.revisions WHERE plugin=$1 AND revision=$2",
            plugin,
            revision,
        )
        return result

    def _validate_state(self, state: Document) -> None:
        # Journal redaction must never mutate durable state. Allow numeric counters
        # under e.g. token_count, but reject protected strings and keys before writing.
        def check(value: object) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if self.sanitize(key) != key or (
                        self.sanitize({key: None}) != {key: None}
                        and not (key.endswith("_count") and type(item) is int)
                    ):
                        raise ValueError("Protected state key")
                    check(item)
            elif isinstance(value, list):
                for element in value:
                    check(element)
            elif isinstance(value, str) and self.sanitize(value) != value:
                raise ValueError("Protected state value")

        check(state)

    @classmethod
    def _table(cls, manifest: Manifest, table: str) -> str:
        if (
            table not in manifest.data_tables
            or table in {"plugin_state", "schema_migrations"}
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", table)
        ):
            raise ValueError("Undeclared data table")
        return f'{cls.schema(manifest.id)}."{table}"'

    async def preview(
        self, manifest: Manifest, key: str, revision: int, position: int
    ) -> str:
        if not manifest.sequence_sources:
            raise ValueError("No sequences")
        schema = self.schema(manifest.id)
        pixels = await self.pool.fetchval(
            f"""SELECT f.pixels FROM {schema}.sequence_frames f JOIN {schema}.sequence_index i USING (key)
            WHERE f.key=$1 AND i.revision=$2 AND f.position=$3""",
            key,
            revision,
            position,
        )
        if not pixels or len(pixels) != 1728:
            raise SettingsConflict
        return base64.b64encode(pixels).decode()

    async def data_page(
        self, manifest: Manifest, table: str, after: str, prefix: str, limit: int
    ) -> Document:
        name = self._table(manifest, table)
        if not 1 <= limit <= 50:
            raise ValueError("Page size")
        result: Document = {}
        used = 0
        async with self.pool.acquire() as db, db.transaction(readonly=True):
            query = f"SELECT key,value FROM {name} WHERE key>$1 AND starts_with(key,$2) ORDER BY key LIMIT $3"
            async for row in db.cursor(query, after, prefix, limit + 1, prefetch=1):
                used += len(row["value"].encode()) + len(row["key"]) + 8
                if len(result) == limit or used > 128 * 1024:
                    if not result:
                        raise ValueError("Row too large")
                    return {"rows": result, "next": next(reversed(result))}
                pair = {row["key"]: json.loads(row["value"])}
                if not self.public_parameters(pair):
                    raise ValueError("Protected row")
                result.update(pair)
        return {"rows": result, "next": None}

    async def sequences(
        self, manifest: Manifest, change: Document | None = None
    ) -> list[Document]:
        """Only metadata leaves this endpoint. Replacement is one DB transaction."""
        if not manifest.sequence_sources:
            raise ValueError("Sequences not enabled")
        schema = self.schema(manifest.id)
        index = f"{schema}.sequence_index"
        frames = f"{schema}.sequence_frames"
        async with self.pool.acquire() as db, db.transaction():
            previews = await db.fetchval(
                "SELECT EXISTS(SELECT FROM pg_attribute WHERE attrelid=$1::text::regclass AND attname='thumbnail' AND NOT attisdropped)",
                index,
            )
            if change and "thumbnail" in change and not previews:
                raise ValueError("Thumbnail migration required")
            if change is not None:
                key = change["key"]
                await db.execute(f"LOCK TABLE {index} IN SHARE ROW EXCLUSIVE MODE")
                row = await db.fetchrow(f"SELECT * FROM {index} WHERE key=$1", key)
                if (row["revision"] if row else 0) != change["revision"]:
                    raise SettingsConflict
                if change.get("delete"):
                    if not row or key in manifest.retained_sequences:
                        raise ValueError("Cannot remove sequence")
                    await db.execute(f"DELETE FROM {frames} WHERE key=$1", key)
                    await db.execute(f"DELETE FROM {index} WHERE key=$1", key)
                else:
                    values = dict(row or {}) | change
                    items = change.get("frames")
                    if not row and not items:
                        raise ValueError("Frames required")
                    name = values.get("name")
                    interval = values.get("interval_ms", 15000)
                    fade = values.get("fade_ms", min(interval, 5000))
                    if (
                        not name
                        or not self.public_parameters({"name": name})
                        or interval < 1000
                        or fade > interval
                    ):
                        raise ValueError("Invalid metadata")
                    total = len(items) if isinstance(items, list) else values["total"]
                    await db.execute(
                        f"""INSERT INTO {index}(key,name,interval_ms,fade_ms,total)
                     VALUES($1,$2,$3,$4,$5) ON CONFLICT(key) DO UPDATE SET revision=GREATEST(sequence_index.revision+1,EXCLUDED.revision),
                     name=EXCLUDED.name,interval_ms=EXCLUDED.interval_ms,fade_ms=EXCLUDED.fade_ms,total=EXCLUDED.total""",
                        key,
                        name,
                        interval,
                        fade,
                        total,
                    )
                    if isinstance(items, list):
                        if previews:
                            await db.execute(
                                f"UPDATE {index} SET thumbnail=$2 WHERE key=$1",
                                key,
                                change.get("thumbnail"),
                            )
                        await db.execute(f"DELETE FROM {frames} WHERE key=$1", key)
                        batch = []
                        for pos, encoded in enumerate(items):
                            if not isinstance(encoded, str):
                                raise ValueError("Invalid grid")
                            pixels = base64.b64decode(encoded, validate=True)
                            if len(pixels) != 1728:
                                raise ValueError("Invalid grid")
                            batch.append((key, pos, pixels))
                            if len(batch) == 128 or pos + 1 == total:
                                await db.executemany(
                                    f"INSERT INTO {frames}(key,position,pixels) VALUES($1,$2,$3)",
                                    batch,
                                )
                                batch.clear()
            return [
                dict(row)
                for row in await db.fetch(
                    f"SELECT key,revision,name,interval_ms,fade_ms,total{',thumbnail' if previews else ''} FROM {index} ORDER BY key"
                )
            ]

    async def sequence_grids(
        self, manifest: Manifest, query: DataRequest
    ) -> dict[str, ColorGrid]:
        if set(query.sequences) - set(manifest.sequence_sources):
            raise ValueError("Undeclared sequence")
        schema = self.schema(manifest.id)
        result = {}
        async with (
            self.pool.acquire() as db,
            db.transaction(isolation="repeatable_read", readonly=True),
        ):
            for source, pick in query.sequences.items():
                meta = await db.fetchrow(
                    f"SELECT revision,interval_ms,fade_ms,total FROM {schema}.sequence_index WHERE key=$1",
                    pick.key,
                )
                if not meta:
                    continue
                total = meta["total"]
                interval = max(
                    1000,
                    pick.duration_ms // max(total - 1, 1)
                    if pick.duration_ms
                    else meta["interval_ms"],
                )
                pos, offset = divmod(pick.elapsed_ms, interval)
                position = pos % total if pick.loop else min(pos, total - 1)
                pixels = await db.fetchval(
                    f"SELECT pixels FROM {schema}.sequence_frames WHERE key=$1 AND position=$2",
                    pick.key,
                    position,
                )
                if not pixels or len(pixels) != 1728:
                    raise ValueError("Missing sequence frame")
                info = SequenceInfo(
                    revision=meta["revision"],
                    index=position,
                    count=total,
                    interval_ms=interval,
                    fade_ms=min(interval, meta["fade_ms"]),
                    remaining_ms=interval - offset
                    if total > 1 and (pick.loop or position < total - 1)
                    else 0,
                )
                result[source] = ColorGrid(
                    sample=ColorSample(state="ready", sequence=position, frame=info),
                    pixels=pixels,
                )
        return result

    async def read_data(self, manifest: Manifest, query: DataRequest) -> TableData:
        result: TableData = {}
        # Bound materialization before IPC. The worker enforces the final
        # whole-frame limit including configuration, events and feedback.
        remaining = 128 * 1024
        async with (
            self.pool.acquire() as db,
            db.transaction(isolation="repeatable_read", readonly=True),
        ):
            for name, keys in query.tables.items():
                table = self._table(manifest, name)
                rows = result[name] = {}
                if not keys:
                    continue
                async for row in db.cursor(
                    f"SELECT key,value FROM {table} WHERE key=ANY($1::text[]) ORDER BY key",
                    list(keys),
                    prefetch=8,
                ):
                    remaining -= len(row["value"].encode())
                    if remaining < 0:
                        raise ValueError("Data selection exceeds worker frame")
                    value = json.loads(row["value"])
                    if not isinstance(value, dict) or not self.public_parameters(
                        {row["key"]: value}
                    ):
                        raise ValueError("Invalid plugin data")
                    rows[row["key"]] = value
        return result

    async def write_data(self, manifest: Manifest, writes: TableData) -> None:
        connection = self._tx.get()
        if connection is None:
            raise RuntimeError("Plugin writes require an evaluation transaction")
        for name, rows in writes.items():
            table = self._table(manifest, name)
            if not self.public_parameters({key: value for key, value in rows.items()}):
                raise ValueError("Protected plugin data")
            for key, value in rows.items():
                encoded = json.dumps(value, sort_keys=True, allow_nan=False)
                written = await connection.fetchval(
                    f"INSERT INTO {table}(key,value) VALUES ($1,$2::jsonb) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value RETURNING value",
                    key,
                    encoded,
                )
                if json.dumps(json.loads(written), sort_keys=True) != encoded:
                    raise ValueError("Plugin data cannot round-trip through jsonb")

    async def evaluation(
        self, plugin: str, before: Document, after: Document, decision: Document | None
    ) -> None:
        schema = self.schema(plugin)
        async with self.atomic():
            connection = self._tx.get()
            assert connection is not None
            self._validate_state(after)
            for key, value in after.items():
                if key not in before or json.dumps(
                    before[key], sort_keys=True
                ) != json.dumps(value, sort_keys=True, allow_nan=False):
                    encoded = json.dumps(value, sort_keys=True, allow_nan=False)
                    written = await connection.fetchval(
                        f"INSERT INTO {schema}.plugin_state VALUES ($1,$2::jsonb) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value RETURNING value",
                        key,
                        encoded,
                    )
                    # jsonb normalizes e.g. 1e20 into an integer. Reject a lossy
                    # write in this transaction instead of changing type on reload.
                    if json.dumps(json.loads(written), sort_keys=True) != encoded:
                        raise ValueError("Plugin state cannot round-trip through jsonb")
            for key in before.keys() - after.keys():
                await connection.execute(
                    f"DELETE FROM {schema}.plugin_state WHERE key=$1", key
                )
            if decision is not None:
                await self._append(connection, "decision", plugin, decision)

    async def _append(
        self, connection: asyncpg.Connection, kind: str, plugin: str, payload: Document
    ) -> int | None:
        if kind == "decision":
            clean_plugin = self.sanitize(plugin)
            clean_payload = self.sanitize(payload)
            if not isinstance(clean_plugin, str) or not isinstance(clean_payload, dict):
                raise ValueError("Invalid sanitized decision")
            await append_decision(connection, clean_plugin, clean_payload)
            return None
        row: int | None = await connection.fetchval(
            "INSERT INTO journal(kind,plugin,payload) VALUES ($1,$2,$3::jsonb) RETURNING id",
            kind,
            self.sanitize(plugin),
            json.dumps(self.sanitize(payload)),
        )
        return row

    async def append(self, kind: str, plugin: str, payload: Document) -> None:
        async with self.atomic():
            connection = self._tx.get()
            assert connection is not None
            await self._append(connection, kind, plugin, payload)

    async def record_start(self) -> None:
        await self.pool.execute("""
            INSERT INTO journal(kind,plugin,payload)
            SELECT 'worker', 'host', jsonb_build_object(
                'reason','host_start','restart_reason','unknown',
                'last_decision_at', last_at, 'gap_since_last_decision_s',
                extract(epoch FROM clock_timestamp()-last_at))
            FROM (SELECT max(at) AS last_at FROM journal WHERE kind='decision') last_decision
        """)

    async def active(self, plugin: str) -> bool:
        return (
            await self._db.fetchval(
                "SELECT active FROM plugin_activation WHERE plugin=$1", plugin
            )
            is True
        )

    async def set_active(self, plugin: str, enabled: bool) -> None:
        await self._db.execute(
            "INSERT INTO plugin_activation VALUES ($1,$2) ON CONFLICT(plugin) "
            "DO UPDATE SET active=excluded.active "
            "WHERE plugin_activation.active IS DISTINCT FROM excluded.active",
            plugin,
            enabled,
        )

    async def claim_request(
        self, plugin: str, resource: str, key: str, correlation: str
    ) -> bool:
        return bool(
            await self._db.fetchval(
                "INSERT INTO desired_request VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING RETURNING true",
                plugin,
                resource,
                key,
                correlation,
            )
        )

    async def evidence(self, plugin: str) -> dict[str, Guard]:
        rows = await self._db.fetch(
            "SELECT resource,evidence FROM dispatch_guard WHERE plugin=$1 AND evidence IS NOT NULL",
            plugin,
        )
        # A recovered process cannot know when a previous unacknowledged call ended.
        now = datetime.now(UTC)
        return {
            row["resource"]: Guard.model_validate_json(row["evidence"]).model_copy(
                update={"after": now}
            )
            for row in rows
        }

    async def restart_actions(self, plugin: str) -> dict[str, Action]:
        rows = await self._db.fetch(
            """SELECT g.resource, j.payload->'action' AS action
               FROM dispatch_guard g
               JOIN journal j ON j.plugin=g.plugin AND j.kind='attempt'
                 AND j.payload->>'resource'=g.resource
                 AND j.payload->>'attempt_id'=g.evidence->>'attempt_id'
               WHERE g.plugin=$1 AND j.payload->'action_id'='null'::jsonb""",
            plugin,
        )
        return {
            row["resource"]: Action.model_validate_json(row["action"])
            for row in rows
            if row["action"]
        }

    async def set_evidence(self, plugin: str, resource: str, guard: Guard) -> None:
        if not await self._db.fetchval(
            "UPDATE dispatch_guard SET evidence=$3::jsonb WHERE plugin=$1 AND resource=$2 RETURNING true",
            plugin,
            resource,
            guard.model_dump_json(),
        ):
            raise ValueError("Missing guard")

    async def reconcile(self, plugin: str, resource: str, attempt: str) -> None:
        if not await self._db.fetchval(
            "DELETE FROM dispatch_guard WHERE plugin=$1 AND resource=$2 AND evidence->>'attempt_id'=$3 RETURNING true",
            plugin,
            resource,
            attempt,
        ):
            raise ValueError("Guard changed")

    async def close_events(self, plugin: str, session: str) -> None:
        await self._db.execute(
            "UPDATE view_event SET status='discarded' WHERE plugin=$1 AND session<>$2 AND status='pending'",
            plugin,
            session,
        )

    async def event_status(
        self, plugin: str, epoch: str, key: str
    ) -> tuple[Event, str, str | None] | None:
        """Receipts exist for the plugin's own view only, never for Prisma events."""
        row = await self._db.fetchrow(
            "SELECT body,status,correlation FROM view_event WHERE plugin=$1 AND source='view' AND epoch=$2 AND event_id=$3",
            plugin,
            epoch,
            key,
        )
        if row:
            return (
                Event.model_validate_json(row["body"]),
                row["status"],
                row["correlation"],
            )
        return None

    async def accept_event(self, plugin: str, session: str, event: Event) -> bool:
        """Report whether the event is new. A known one keeps its first outcome."""
        return bool(
            await self._db.fetchval(
                "INSERT INTO view_event(plugin,source,stream,epoch,event_id,sequence,session,body) "
                "VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb) ON CONFLICT DO NOTHING RETURNING true",
                plugin,
                event.source,
                event.stream,
                event.epoch,
                event.event_id,
                event.sequence,
                session,
                event.model_dump_json(),
            )
        )

    async def finish_events(
        self,
        plugin: str,
        events: tuple[Event, ...],
        status: str,
        correlation: str | None,
    ) -> None:
        if not events:
            return
        rows = await self._db.fetch(
            "UPDATE view_event v SET status=$6,correlation=$7 "
            "FROM unnest($2::text[],$3::text[],$4::text[],$5::text[]) AS k(source,stream,epoch,event_id) "
            "WHERE v.plugin=$1 AND v.source=k.source AND v.stream=k.stream AND v.epoch=k.epoch "
            "AND v.event_id=k.event_id AND v.status='pending' RETURNING v.event_id",
            plugin,
            [ev.source for ev in events],
            [ev.stream for ev in events],
            [ev.epoch for ev in events],
            [ev.event_id for ev in events],
            status,
            correlation,
        )
        if len(rows) != len(events):
            raise ValueError("Event already closed")

    async def prune_events(self) -> int:
        """Drop one batch of closed events that expired more than a day ago.

        Prisma offers an event for 30 seconds and a view asks for its receipt
        right away, so a day is far beyond any repeated delivery. Open events
        stay, whatever their age.
        """
        return len(
            await self._db.fetch(
                "DELETE FROM view_event WHERE ctid IN ("
                "SELECT ctid FROM view_event WHERE status<>'pending' "
                "AND (body->>'valid_until')::timestamptz < now() - interval '24 hours' "
                "LIMIT $1) RETURNING 1",
                PRUNE_BATCH,
            )
        )

    async def guarded(self, plugin: str) -> set[str]:
        rows = await self._db.fetch(
            "SELECT resource FROM dispatch_guard WHERE plugin=$1", plugin
        )
        return {row["resource"] for row in rows}

    async def protect(self, plugin: str, resource: str) -> bool:
        # A hard stop after this commit must not cause a blind retry on startup.
        return (
            await self._db.fetchval(
                "INSERT INTO dispatch_guard(plugin,resource) VALUES ($1,$2) "
                "ON CONFLICT DO NOTHING RETURNING true",
                plugin,
                resource,
            )
            is True
        )

    async def release(self, plugin: str, resource: str) -> None:
        await self._db.execute(
            "DELETE FROM dispatch_guard WHERE plugin=$1 AND resource=$2",
            plugin,
            resource,
        )

    async def reserve(self, plugin: str, action_id: str) -> bool:
        # Reserve before touching HA. A crash or uncertain receipt cannot replay it.
        return (
            await self._db.fetchval(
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
                # Decisions name every bound resource, all other rows exactly one.
                "(payload->>'resource' = {v} OR payload->'bindings' ? {v} "
                "OR payload->'resolved_targets' ? {v} OR payload->'resources' ? {v})",
                query.resource,
            ),
        ):
            if value is not None:
                values.append(value)
                where.append(expression.format(v=f"${len(values)}"))
        clause = " WHERE " + " AND ".join(where) if where else ""
        rows = await self._db.fetch(
            "SELECT id,at,kind,plugin,payload,part_refs FROM journal"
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
                "payload": self.sanitize(_without_target(payload)),
            }
            for row, payload in zip(rows, await complete(self._db, rows), strict=True)
        ]
