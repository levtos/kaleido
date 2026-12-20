from __future__ import annotations

import asyncio
import json
import os
import runpy
import ssl
import sys
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest
from pydantic import SecretStr

from kaleido.api.http import RUNTIME
from kaleido.host import __main__ as host
from kaleido.host.diagnostics import StartupReason
from kaleido.host.options import Options
from kaleido.host.security import JsonLog, Redactor

ROOT = Path(__file__).resolve().parents[1]


def test_connector_options_trim_copied_values():
    options = Options.model_validate(
        {
            "prisma_url": "\n http://prisma-fixture:8787 \r\n",
            "prisma_token": "\r\n [REDACTED] ",
            "prisma_installation_id": " [REDACTED]\n",
            "postgres_host": " localhost ",
            "postgres_port": " 5432\n",
            "postgres_database": " kaleido ",
            "postgres_user": " kaleido ",
            "postgres_password": " [REDACTED]\n",
            "postgres_sslmode": " require ",
            "postgres_ca": " /ssl/fixture.crt ",
        }
    )
    assert options.prisma_url == "http://prisma-fixture:8787"
    assert options.postgres_host == "localhost" and options.postgres_port == 5432
    assert options.postgres_database == options.postgres_user == "kaleido"
    assert (
        options.postgres_sslmode == "require"
        and options.postgres_ca == "/ssl/fixture.crt"
    )
    assert all(
        value.get_secret_value() == "[REDACTED]"
        for value in (
            options.prisma_token,
            options.prisma_installation_id,
            options.postgres_password,
        )
    )


@pytest.mark.parametrize(
    ("field", "separator"),
    [
        ("prisma_token", " "),
        ("prisma_token", "\n"),
        ("prisma_installation_id", "\x00"),
        ("prisma_installation_id", "\u200b"),
    ],
)
async def test_invalid_prisma_credentials_stay_local(
    aiohttp_client,
    local_ingress,
    monkeypatch,
    caplog,
    field,
    separator,
):
    invalid = f"{uuid4().hex}{separator}{uuid4().hex}"
    options = configured(**{field: SecretStr(invalid)})
    opening = AsyncMock()
    monkeypatch.setattr(host.Postgres, "open", opening)
    client = await aiohttp_client(host.app_for(options, ROOT))
    status = await status_when(
        client, lambda payload: payload["configuration_reason"] is not None
    )
    assert status["configuration_reason"] == "prisma_credentials_invalid"
    assert not status["prisma"]
    opening.assert_not_awaited()
    assert invalid not in json.dumps(status) and invalid not in caplog.text


def configured(**changes) -> Options:
    # Non-credentials for fake connectors. They never reach a real service.
    return Options(
        postgres_host="127.0.0.1",
        postgres_password=SecretStr(uuid4().hex),
        prisma_url="http://127.0.0.1:1",
        prisma_token=SecretStr(uuid4().hex),
        prisma_installation_id=SecretStr(uuid4().hex),
        ha_url="ws://127.0.0.1:1",
        ha_token=SecretStr(uuid4().hex),
    ).model_copy(update=changes)


async def status_when(client, predicate):
    async with asyncio.timeout(6):
        while True:
            response = await client.get("/api/v1/status")
            assert response.status == 200
            status = await response.json()
            if predicate(status):
                return status
            await asyncio.sleep(0.01)


@pytest.fixture
def local_ingress(monkeypatch):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")

    async def idle(*args):
        await asyncio.Future()

    monkeypatch.setattr(host.HomeAssistantSocket, "run", idle)
    monkeypatch.setattr(host.Prisma, "run", idle)


@pytest.mark.parametrize(
    ("phase", "exception_type", "reason"),
    [
        ("connect", OSError, StartupReason.DATABASE_UNREACHABLE),
        ("connect", TimeoutError, StartupReason.DATABASE_UNREACHABLE),
        ("connect", ssl.SSLCertVerificationError, StartupReason.DATABASE_TLS),
        ("connect", asyncpg.InvalidPasswordError, StartupReason.DATABASE_AUTH),
        ("connect", asyncpg.InvalidCatalogNameError, StartupReason.DATABASE_MISSING),
        ("migration", ValueError, StartupReason.DATABASE_MIGRATION),
        ("install", ValueError, StartupReason.PLUGIN_INSTALL),
        ("plugin_database", ValueError, StartupReason.PLUGIN_DATABASE),
        ("options", None, StartupReason.OPTIONS_INVALID),
        ("missing", None, StartupReason.CONNECTORS_NOT_CONFIGURED),
    ],
)
async def test_fixed_startup_reasons(
    aiohttp_client,
    local_ingress,
    monkeypatch,
    caplog,
    tmp_path,
    phase,
    exception_type,
    reason,
):
    marker = uuid4().hex
    options = configured()
    if phase == "connect":
        monkeypatch.setattr(
            host.Postgres, "open", AsyncMock(side_effect=exception_type(marker))
        )
    elif phase == "migration":

        class FailingPool:
            def acquire(self):
                raise exception_type(marker)

            async def close(self):
                pass

        monkeypatch.setattr(
            asyncpg, "create_pool", AsyncMock(return_value=FailingPool())
        )
    elif phase in {"install", "plugin_database"}:
        options = configured(
            plugin_directory=tmp_path / "plugins",
            plugins=(
                host.Options.model_validate(
                    {
                        "plugins": [
                            {
                                "id": "synthetic",
                                "source": str(ROOT / "examples/plugin-synthetic"),
                                "version": "0.1.0",
                            }
                        ]
                    }
                ).plugins[0],
            ),
        )
        store = AsyncMock()
        monkeypatch.setattr(host.Postgres, "open", AsyncMock(return_value=store))
        if phase == "install":

            def failed_install(*args):
                raise exception_type(marker)

            monkeypatch.setattr(host, "install", failed_install)
        else:
            store.prepare.side_effect = exception_type(marker)
    elif phase == "options":
        options = configured(prisma_url=f"invalid:{marker}")
    elif phase == "missing":
        options = Options()

    client = await aiohttp_client(host.app_for(options, ROOT))
    status = await status_when(
        client, lambda payload: payload["configuration_reason"] is not None
    )
    assert status["configuration_reason"] == reason
    assert status["configuration_error"]
    assert status["database"] == (phase in {"install", "plugin_database"})
    assert not status["prisma"] and not status["home_assistant"]
    if not status["database"]:
        assert (await client.get("/health/live")).status == 200
        assert (await client.get("/health/ready")).status == 503
    records = [record for record in caplog.records if record.name == "kaleido.host"]
    messages = [JsonLog(Redactor()).format(record) for record in records]
    assert any(json.loads(message).get("reason") == reason for message in messages)
    assert marker not in json.dumps(status) + "".join(messages) + caplog.text


async def test_module_entrypoint_preserves_invalid_options_reason(
    aiohttp_client,
    local_ingress,
    monkeypatch,
    caplog,
    tmp_path,
):
    marker = uuid4().hex
    option_file = tmp_path / "options.json"
    option_file.write_text(json.dumps({"postgres_port": marker}), encoding="utf-8")
    load_options = Options.load
    monkeypatch.setattr(Options, "load", lambda: load_options(option_file))
    apps = []
    monkeypatch.setattr(host.web, "run_app", lambda app, **kwargs: apps.append(app))
    monkeypatch.delitem(sys.modules, "kaleido.host.__main__")
    runpy.run_module("kaleido.host", run_name="__main__")
    # runpy has its own globals, so exercise its same status provider directly.
    runner = host.web.AppRunner(apps[0])
    await runner.setup()
    try:
        status = runner.app[host.STATUS]()
        async with asyncio.timeout(2):
            while status["configuration_reason"] is None:
                await asyncio.sleep(0.01)
                status = runner.app[host.STATUS]()
    finally:
        await runner.cleanup()
    assert status["configuration_reason"] == "options_invalid"
    message = JsonLog(Redactor()).format(caplog.records[-1])
    assert json.loads(message)["event"] == "Startup needs attention"
    assert json.loads(message)["reason"] == "options_invalid"
    assert marker not in message and marker not in caplog.text


async def test_startup_recovers_after_transient_database_error(
    aiohttp_client,
    local_ingress,
    monkeypatch,
):
    store = AsyncMock()
    opening = AsyncMock(side_effect=[ConnectionRefusedError(), store])
    monkeypatch.setattr(host.Postgres, "open", opening)
    client = await aiohttp_client(host.app_for(configured(), ROOT))
    pending = await status_when(
        client, lambda status: status["configuration_reason"] is not None
    )
    assert pending["configuration_reason"] == "database_unreachable"
    assert (await client.get("/health/live")).status == 200
    ready = await status_when(client, lambda status: status["database"])
    assert ready["configuration_reason"] is None and not ready["configuration_error"]
    assert opening.await_count == 2


@pytest.mark.parametrize("mode", ["require", "verify-full"])
async def test_host_bootstraps_real_postgres_over_tls(
    aiohttp_client, local_ingress, mode
):
    dsn = os.environ["KALEIDO_TEST_DATABASE"]
    address = urlsplit(dsn)
    role = f"kaleido_it_{uuid4().hex}"
    ca = os.environ["KALEIDO_TEST_POSTGRES_CA"]
    admin = await asyncpg.connect(dsn, ssl=False)
    try:
        # Dedicated role and database, like the app deployment. The ephemeral service uses trust.
        await admin.execute(f"CREATE ROLE {role} LOGIN")
        await admin.execute(f"CREATE DATABASE {role} OWNER {role}")
        options = configured(
            postgres_host="127.0.0.1",
            postgres_port=address.port,
            postgres_user=role,
            postgres_database=role,
            postgres_sslmode=mode,
            postgres_ca=ca if mode == "verify-full" else "",
            dispatch_min_interval_ms=450,
            dispatch_max_per_second=8,
        )
        app = host.app_for(options, ROOT)
        client = await aiohttp_client(app)
        try:
            status = await status_when(
                client,
                # Database readiness precedes record_start and plugin loading.
                lambda data: (
                    (data["database"] and app[RUNTIME].instance is not None)
                    or data["configuration_reason"]
                ),
            )
            assert status["database"] and status["configuration_reason"] is None
            runtime = app[RUNTIME].instance
            assert runtime is not None
            assert runtime.rate.interval == 0.45
            assert runtime.rate.refill == 0.125
            pool = runtime.store.pool
            assert await pool.fetchval(
                "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
            )
            installed = {
                row["version"]
                for row in await pool.fetch("SELECT version FROM schema_migrations")
            }
            assert {"001_core.sql", "002_activation.sql"} <= installed
            assert installed == {
                path.name for path in (ROOT / "migrations").glob("*.sql")
            }
        finally:
            await client.close()
    finally:
        await admin.execute(f"DROP DATABASE IF EXISTS {role}")
        await admin.execute(f"DROP ROLE IF EXISTS {role}")
