from __future__ import annotations

import asyncio
import json
import logging
import re
import ssl
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from pathlib import Path

import asyncpg
from aiohttp import web
from pydantic import JsonValue, TypeAdapter

from kaleido.adapters.color_power import Activation, ColorPower
from kaleido.adapters.colors import ColorFeed
from kaleido.adapters.dashboard_storage import PostgresDashboards
from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import (
    PRUNE_BATCH,
    MigrationError,
    Postgres,
    migrations_from,
)
from kaleido.adapters.prisma import Prisma, PrismaResolver
from kaleido.adapters.prisma_events import PrismaEvents
from kaleido.adapters.prisma_history import PrismaHistory
from kaleido.adapters.prisma_targets import PrismaTargets, TargetReason
from kaleido.api import system_resources
from kaleido.api.http import LIVENESS, RUNTIME, STATUS, RuntimeRef, install_routes
from kaleido.core.dashboard import Dashboards
from kaleido.core.plugins import PluginSpec, install, previous, previous_producer
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import Worker
from kaleido.host.diagnostics import StartupReason, connection_reason
from kaleido.host.manager import Manager, read_choices, save_private
from kaleido.host.mcp import listener
from kaleido.host.options import InvalidPrismaCredentials, Options
from kaleido.host.prisma_ui import PrismaUI
from kaleido.host.security import JsonLog, Redactor
from kaleido.host.watchdog import LoopWatchdog
from kaleido.ports.interfaces import Publication

log = logging.getLogger("kaleido.host")
PRUNE_EVERY = 600
INGRESS_PATH = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]+/?")
SUPERVISOR_INGRESS_PEER = "172.30.32.2"


@web.middleware
async def ingress_only(request: web.Request, handler: Callable) -> web.StreamResponse:
    if request.path.startswith("/health/"):
        return await handler(request)
    peer = request.transport.get_extra_info("peername") if request.transport else None
    if not peer or peer[0] != SUPERVISOR_INGRESS_PEER:
        raise web.HTTPForbidden(text="Supervisor Ingress is required")
    if request.method not in {"GET", "HEAD"}:
        # Simple cross-origin form submissions cannot supply this header.
        if (
            request.headers.get("X-Kaleido-Request") != "1"
            or request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            raise web.HTTPForbidden(text="Missing request marker")
        if request.path.endswith("/sequences"):
            request = request.clone(client_max_size=16 * 1024 * 1024)
        if request.path.endswith("/settings"):
            request = request.clone(client_max_size=64 * 1024)
        if request.path.startswith("/api/v1/dashboards/"):
            request = request.clone(client_max_size=32 * 1024)
    return await handler(request)


def database_tls(options: Options) -> ssl.SSLContext | bool:
    if options.postgres_sslmode == "disable":
        return False
    # As in Prisma, require uses an explicit TLS context without identity verification.
    ca = options.postgres_ca if options.postgres_sslmode == "verify-full" else None
    context = ssl.create_default_context(cafile=ca or None)
    if options.postgres_sslmode == "require":
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


async def open_database(
    options: Options,
    root: Path,
    report: Callable[[StartupReason], None],
) -> Postgres | None:
    try:
        tls = database_tls(options)
    except OSError, ValueError:
        report(StartupReason.DATABASE_TLS)
        return None
    try:
        migrations = migrations_from(root / "migrations")
        if not migrations:
            raise ValueError("No core migrations found")
    except OSError, ValueError:
        report(StartupReason.DATABASE_MIGRATION)
        return None
    delay = 1
    while True:
        try:
            return await Postgres.open(
                migrations,
                Redactor(options.secrets()).clean,
                host=options.postgres_host,
                port=options.postgres_port,
                database=options.postgres_database,
                user=options.postgres_user,
                password=options.postgres_password.get_secret_value(),
                ssl=tls,
                timeout=5,
            )
        except MigrationError:
            report(StartupReason.DATABASE_MIGRATION)
            return None
        except Exception as error:
            reason = connection_reason(error)
            report(reason)
            if reason != StartupReason.DATABASE_UNREACHABLE:
                return None
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30)


async def load_plugins(
    runtime: Runtime,
    store: Postgres,
    directory: Path,
    specs: list[PluginSpec],
    report: Callable[[StartupReason], None],
) -> None:
    for spec in specs:
        try:
            plugin = await asyncio.to_thread(install, directory, spec)
            fallback = await asyncio.to_thread(previous, directory, spec)
            identity = await asyncio.to_thread(previous_producer, directory, spec)
            if identity is not None:
                if plugin.manifest.producer_id != identity:
                    raise ValueError("Producer identity changed")
                # Test import and IPC in a disposable process before any migration.
                # This never invokes the evaluator or grants control to a plugin.
                probe = Worker(
                    plugin.directory,
                    plugin.manifest.entrypoint,
                    memory_limit_mib=plugin.memory_limit_mib,
                )
                try:
                    await probe.ready()
                finally:
                    await probe.close()
        except Exception:
            reason = StartupReason.PLUGIN_INSTALL
        else:
            try:
                recovery = (
                    (fallback, migrations_from(fallback.directory / "migrations"))
                    if fallback is not None
                    else None
                )
                await runtime.add(
                    plugin, migrations_from(plugin.directory / "migrations")
                )
                runtime.slots[spec.id].startup_fallback = recovery
                continue
            except Exception:
                reason = StartupReason.PLUGIN_DATABASE
        try:
            rollback = await asyncio.to_thread(previous, directory, spec)
            if rollback is not None:
                await runtime.add(
                    rollback, migrations_from(rollback.directory / "migrations")
                )
                try:
                    await store.append(
                        "worker",
                        rollback.manifest.id,
                        {
                            "reason": "Restored compatible previous plugin version",
                            "version": rollback.manifest.version,
                        },
                    )
                except Exception:
                    # No activation may be restored for an unjournaled rollback.
                    del runtime.slots[spec.id]
                    raise
                log.info("Restored compatible previous plugin version")
                continue
        except Exception:
            pass
        report(reason)


async def monitor_database(store: Postgres, current: dict[str, JsonValue]) -> None:
    while True:
        try:
            async with asyncio.timeout(3):
                await store.pool.fetchval("SELECT 1")
            current["database"] = True
        except Exception:
            current["database"] = False
        await asyncio.sleep(5)


async def prune_events(store: Postgres) -> None:
    """Keep the event table small. A failed round is repeated by the next one."""
    while True:
        try:
            removed = await store.prune_events()
        except Exception:
            removed = 0
            log.warning("event_cleanup_failed")
        # A full round means there is more: continue soon, otherwise rest.
        await asyncio.sleep(5 if removed >= PRUNE_BATCH else PRUNE_EVERY)


def app_for(
    options: Options | None, root: Path, *, inbox: Path = Path("/share/Kaleido")
) -> web.Application:
    app = web.Application(middlewares=[ingress_only], client_max_size=8 * 1024)

    def busy_workers() -> tuple[str, ...]:
        runtime = app[RUNTIME].instance
        if runtime is None:
            return ()
        return tuple(
            name
            for name, slot in runtime.slots.items()
            if slot.worker is not None and slot.worker.busy_since is not None
        )

    watchdog = LoopWatchdog(busy_workers=busy_workers)
    app[LIVENESS] = watchdog.live
    app[RUNTIME] = RuntimeRef()
    install_routes(app)
    system_resources.install(app, options.plugin_directory if options else root)
    PrismaUI(options).install(app)
    manager = Manager(options or Options(), app[RUNTIME], inbox)
    manager.routes(app)
    database_file = manager.directory / "connection.json"
    sending_file = manager.directory / "sending.json"
    mcp_actions_file = manager.directory / "mcp-actions.json"
    color_file = manager.directory / "color-power.json"
    changed = asyncio.Event()
    database_lock = asyncio.Lock()

    async def persist_sending(enabled: bool) -> None:
        await asyncio.to_thread(
            save_private, sending_file, json.dumps(enabled).encode()
        )

    def init_mcp_actions(runtime: Runtime) -> None:
        async def persist(enabled: bool) -> None:
            await asyncio.to_thread(
                save_private, mcp_actions_file, json.dumps(enabled).encode()
            )

        runtime.persist_mcp_actions = persist
        try:
            runtime.mcp_actions = json.loads(mcp_actions_file.read_bytes()) is True
        except FileNotFoundError:
            pass
        except OSError, ValueError:
            log.warning("Saved MCP action permission unavailable")

    async def persist_color(owned: dict[str, Activation]) -> None:
        data = {key: asdict(value) for key, value in owned.items()}
        await asyncio.to_thread(save_private, color_file, json.dumps(data).encode())

    async def database(request: web.Request) -> web.Response:
        if not options or app[RUNTIME].instance is not None:
            raise web.HTTPConflict()
        async with database_lock:
            try:
                fields = await request.json()
                if not isinstance(fields, dict) or set(fields) != {
                    "host",
                    "port",
                    "database",
                    "user",
                    "password",
                    "tls",
                    "save",
                }:
                    raise ValueError
                values = {
                    "postgres_" + k: fields[k]
                    for k in ("host", "port", "database", "user", "password")
                }
                values["postgres_sslmode"] = "require" if fields["tls"] else "disable"
                check = Options.model_validate(values)
                if not all(
                    (
                        check.postgres_host,
                        check.postgres_database,
                        check.postgres_user,
                        check.postgres_password,
                    )
                ):
                    raise ValueError
                if any(c in check.postgres_host for c in "/,\\@?# "):
                    raise ValueError
                db = await asyncpg.connect(
                    host=check.postgres_host,
                    port=check.postgres_port,
                    database=check.postgres_database,
                    user=check.postgres_user,
                    password=check.postgres_password.get_secret_value(),
                    ssl=database_tls(check),
                    timeout=5,
                )
                await db.close(timeout=3)
                if fields["save"] is True:
                    if app[RUNTIME].instance is not None:
                        raise web.HTTPConflict()
                    await asyncio.to_thread(
                        save_private, database_file, json.dumps(values).encode()
                    )
                    changed.set()
            except Exception:
                raise web.HTTPBadRequest(text="Verbindung fehlgeschlagen") from None
        return web.json_response({"connected": True})

    app.router.add_put("/api/v1/database", database)
    frontend = root / "frontend"
    if (frontend / "assets").is_dir():
        app.router.add_static("/assets/", frontend / "assets", follow_symlinks=False)

    async def index(request: web.Request) -> web.StreamResponse:
        index_file = frontend / "index.html"
        if index_file.is_file():
            path = request.headers.get("X-Forwarded-Prefix") or request.headers.get(
                "X-Ingress-Path", ""
            )
            if path and INGRESS_PATH.fullmatch(path):
                content = index_file.read_text(encoding="utf-8")
                return web.Response(
                    text=content.replace(
                        "<head>", f'<head><base href="{path.rstrip("/")}/">', 1
                    ),
                    content_type="text/html",
                    headers={"Cache-Control": "no-store"},
                )
            return web.FileResponse(index_file)
        raise web.HTTPServiceUnavailable(text="Frontend build unavailable")

    app.router.add_get("/", index)

    current: dict[str, JsonValue] = {
        "database": False,
        "prisma": False,
        "prisma_configured": bool(options and options.prisma_configured()),
        "prisma_reason": None,
        "prisma_targets": None,
        "prisma_events": None,
        "home_assistant": False,
        "catalog": [],
        "changed_actions": [],
        "removed_actions": [],
        "configuration_error": False,
        "configuration_reason": None,
    }
    connectors: (
        tuple[HomeAssistantSocket, Prisma, PrismaTargets, PrismaResolver, PrismaEvents]
        | None
    ) = None

    def status() -> dict:
        base = {**current, "watchdog": watchdog.snapshot()}
        if connectors is None:
            return base
        ha, prisma, targets, resolver, events = connectors
        lamps = targets.status()
        if resolver.exposed and lamps["reason"] == TargetReason.RESOLVED:
            lamps["reason"] = TargetReason.EXPOSED
        return {
            **base,
            "prisma": prisma.ready,
            "prisma_reason": prisma.reason,
            "prisma_targets": lamps,
            "prisma_events": events.status(),
            "home_assistant": ha.ready,
            "catalog": sorted(ha.catalog),
            "changed_actions": sorted(ha.changed),
            "removed_actions": sorted(ha.removed),
        }

    app[STATUS] = status

    def report(reason: StartupReason) -> None:
        if current["configuration_reason"] != reason:
            log.warning("Startup needs attention", extra={"reason": reason})
        current["configuration_error"] = True
        current["configuration_reason"] = reason

    async def start(options: Options | None) -> None:
        nonlocal connectors
        if options is None:
            report(StartupReason.OPTIONS_INVALID)
            return
        try:
            if database_file.exists():
                saved = json.loads(database_file.read_bytes())
                options = Options.model_validate(
                    {
                        **options.model_dump(),
                        **{k: v for k, v in saved.items() if k.startswith("postgres_")},
                    }
                )
            manager.choices = await asyncio.to_thread(read_choices, manager.path)
            options = manager.effective(manager.choices).model_copy(
                update={
                    k: v
                    for k, v in options.__dict__.items()
                    if k.startswith("postgres_")
                }
            )
            configured = options.connectors_configured()
            owners = options.ownership()
            specs = manager.specs()
        except InvalidPrismaCredentials:
            report(StartupReason.PRISMA_CREDENTIALS_INVALID)
            return
        except ValueError, OSError, AttributeError:
            report(StartupReason.OPTIONS_INVALID)
            return
        if not configured and not (
            options.postgres_host
            and options.postgres_user
            and options.postgres_password
        ):
            report(StartupReason.CONNECTORS_NOT_CONFIGURED)
            return

        store = await open_database(options, root, report)
        if store is None:
            return

        runtime = None
        tasks: list[asyncio.Task] = []
        current.update(
            database=True, configuration_error=False, configuration_reason=None
        )
        try:
            pins = {
                entry.entity: entry.registry_id
                for entry in options.authority
                if entry.owner.startswith("kaleido:")
            }
            ha = HomeAssistantSocket(
                options.ha_url,
                options.ha_token.get_secret_value(),
                next(iter(pins), None) if not any(pins.values()) else None,
                **({"targets": pins} if any(pins.values()) else {}),
            )
            if not configured:
                # The plugin setup works before Prisma is paired. No sending or input simulation.
                runtime = Runtime(
                    store,
                    ha,
                    PrismaResolver(),
                    lambda: False,
                    owners,
                    settings=store,
                    dashboards=Dashboards(PostgresDashboards(store.pool)),
                )
                init_mcp_actions(runtime)
                await store.record_start()
                await load_plugins(
                    runtime, store, options.plugin_directory, specs, report
                )
                await manager.loaded(runtime)
                app[RUNTIME].instance = runtime
                tasks = [
                    asyncio.create_task(manager.updates()),
                    asyncio.create_task(monitor_database(store, current)),
                    asyncio.create_task(prune_events(store)),
                ]
                await asyncio.Future()
                return
            prisma = Prisma(
                options.prisma_url,
                options.prisma_token.get_secret_value(),
                options.prisma_installation_id.get_secret_value(),
            )
            targets = PrismaTargets(options.prisma_url, options.target_token())
            resolver = PrismaResolver(
                options.prisma_installation_id.get_secret_value(), targets
            )
            runtime = Runtime(
                store,
                ha,
                resolver,
                lambda: prisma.ready,
                owners,
                settings=store,
                dashboards=Dashboards(PostgresDashboards(store.pool)),
                dispatch_min_interval_ms=options.dispatch_min_interval_ms,
                dispatch_max_per_second=options.dispatch_max_per_second,
            )
            if token := options.prisma_admin_token.get_secret_value():
                runtime.prisma_history = PrismaHistory(
                    options.prisma_url,
                    token,
                    options.prisma_installation_id.get_secret_value(),
                ).read
            init_mcp_actions(runtime)
            await store.record_start()
            await load_plugins(runtime, store, options.plugin_directory, specs, report)
            await manager.loaded(runtime)
            app[RUNTIME].instance = runtime
            active_runtime = runtime
            bindings = {
                (name, source): entity
                for (name, source), entity in options.color_bindings().items()
                if name in runtime.slots
                and source in runtime.slots[name].plugin.manifest.color_sources
            }
            ha.ha_connection = options.ha_connection
            ha.colors = ColorFeed(bindings, runtime.color)
            runtime.persist_sending = persist_sending
            try:
                saved_sending = (
                    sending_file.read_bytes() if sending_file.exists() else b"false"
                )
                runtime.set_enabled(json.loads(saved_sending) is True)
            except OSError, ValueError:
                log.warning("Saved switching permission unavailable")
            try:
                owned = (
                    TypeAdapter(dict[str, Activation]).validate_json(
                        color_file.read_bytes()
                    )
                    if color_file.exists()
                    else {}
                )
            except OSError, ValueError:
                log.warning("Saved colour source ownership unavailable")
                owned = {}

            power = ColorPower(
                ha,
                ha.colors,
                store,
                lambda: active_runtime.enabled,
                active_runtime.color_requests,
                owned,
                persist_color,
            )
            runtime.on_color_demand = power.notice
            for slot in runtime.slots.values():
                runtime.bind_colors(slot)
            events = PrismaEvents(
                options.prisma_url,
                options.prisma_token.get_secret_value(),
                active_runtime,
            )
            active_runtime.on_listening = events.changed
            connectors = ha, prisma, targets, resolver, events

            def publish(publication: Publication | None) -> None:
                active_runtime.update(publication)
                events.notice(publication)

            ha.on_ready = lambda: active_runtime.refresh("ha_catalogue_ready")
            tasks = [
                asyncio.create_task(manager.updates()),
                asyncio.create_task(monitor_database(store, current)),
                asyncio.create_task(prune_events(store)),
                asyncio.create_task(ha.run()),
                asyncio.create_task(power.run()),
                asyncio.create_task(prisma.run(publish)),
                asyncio.create_task(targets.run(active_runtime.targets_resolved)),
                asyncio.create_task(events.run()),
                asyncio.create_task(active_runtime.restore_active()),
            ]
            await asyncio.Future()
        finally:
            if runtime is not None:
                await runtime.stop_sending()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if runtime is not None:
                await runtime.close()
            await store.pool.close()

    async def supervise() -> None:
        while True:
            task = asyncio.create_task(start(options))
            try:
                await changed.wait()
                changed.clear()
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def initialize(app: web.Application) -> AsyncIterator[None]:
        watchdog.start()
        task = asyncio.create_task(supervise())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await watchdog.close()

    async def diagnostics(app: web.Application) -> AsyncIterator[None]:
        async with listener(options, app[RUNTIME]) as state:
            current["mcp_status"] = state
            yield

    async def drain_sends(app: web.Application) -> None:
        if runtime := app[RUNTIME].instance:
            await runtime.stop_sending()

    app.on_shutdown.append(drain_sends)
    app.cleanup_ctx.append(initialize)
    app.cleanup_ctx.append(diagnostics)
    return app


def main() -> None:
    try:
        options = Options.load()
    except ValueError:
        options = None
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLog(Redactor(options.secrets() if options else ())))
    logging.basicConfig(
        handlers=[handler], level=options.log_level if options else "INFO"
    )
    web.run_app(
        app_for(options, Path.cwd()),
        host="0.0.0.0",
        port=8099,
        print=None,
        access_log=None,
    )


if __name__ == "__main__":
    main()
