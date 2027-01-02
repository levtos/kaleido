"""Dashboard revisions live outside beta.22's core migration register."""

import json

import asyncpg

from kaleido.core.dashboard import Actor
from kaleido_sdk import Document


async def initialize_dashboard_storage(connection: asyncpg.Connection) -> None:
    await connection.execute("CREATE SCHEMA IF NOT EXISTS kaleido_dashboards")
    await connection.execute(
        "CREATE TABLE IF NOT EXISTS kaleido_dashboards.revisions ("
        "scope text NOT NULL, revision bigint NOT NULL CHECK (revision > 0), "
        "configuration jsonb, PRIMARY KEY (scope, revision))"
    )


class PostgresDashboards:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def activity(self, plugin: str) -> list[Document]:
        rows = await self.pool.fetch(
            "SELECT id,at,payload->'public_reasons' AS reasons FROM journal "
            "WHERE plugin=$1 AND kind='decision' ORDER BY id DESC LIMIT 64",
            plugin,
        )
        return [
            {
                "id": row["id"],
                "at": row["at"].isoformat(),
                "reasons": json.loads(row["reasons"]) if row["reasons"] else None,
            }
            for row in rows
        ]

    async def read_dashboard(
        self, scope: str, revision: int | None = None
    ) -> tuple[int, Document | None] | None:
        row = await self.pool.fetchrow(
            "SELECT revision,configuration FROM kaleido_dashboards.revisions "
            "WHERE scope=$1 AND ($2::bigint IS NULL OR revision=$2) "
            "ORDER BY revision DESC LIMIT 1",
            scope,
            revision,
        )
        if row is None:
            return None
        return row["revision"], (
            json.loads(row["configuration"])
            if row["configuration"] is not None
            else None
        )

    async def dashboard_revisions(self, scope: str, before: int) -> list[int]:
        rows = await self.pool.fetch(
            "SELECT revision FROM kaleido_dashboards.revisions "
            "WHERE scope=$1 AND revision<$2 ORDER BY revision DESC LIMIT 25",
            scope,
            before,
        )
        return [row["revision"] for row in rows]

    async def write_dashboard(
        self, scope: str, expected: int, config: Document | None, actor: Actor
    ) -> tuple[int, int] | None:
        # Two writers starting from the same head contend on the new primary key.
        # The loser sees a revision conflict even if its statement started first.
        async with self.pool.acquire() as connection, connection.transaction():
            revision = await connection.fetchval(
                "INSERT INTO kaleido_dashboards.revisions(scope,revision,configuration) "
                "SELECT $1,$2::bigint+1,$3::jsonb WHERE $2 = COALESCE(("
                "SELECT max(revision) FROM kaleido_dashboards.revisions WHERE scope=$1),0) "
                "ON CONFLICT DO NOTHING RETURNING revision",
                scope,
                expected,
                json.dumps(config, allow_nan=False) if config is not None else None,
            )
            if revision is None:
                return None
            entry = await connection.fetchval(
                "INSERT INTO journal(kind,plugin,payload) VALUES ('worker','host',$1::jsonb) RETURNING id",
                json.dumps(
                    {
                        "reason": "Dashboard über MCP gespeichert"
                        if actor == "mcp"
                        else "Dashboard gespeichert",
                        "dashboard": scope,
                        "dashboard_revision": revision,
                        "actor": actor,
                    }
                ),
            )
            return revision, entry
