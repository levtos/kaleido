from __future__ import annotations

import asyncio
import logging
import re
import ssl
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from aiohttp import web

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import Prisma, PrismaResolver
from kaleido.api.http import RUNTIME, STATUS, install_routes
from kaleido.core.plugins import install, previous
from kaleido.core.runtime import Runtime
from kaleido.host.options import Options
from kaleido.host.security import JsonLog, Redactor

log = logging.getLogger(__name__)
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
        if request.headers.get("X-Kaleido-Request") != "1":
            raise web.HTTPForbidden(text="Missing request marker")
    return await handler(request)


def database_tls(options: Options) -> ssl.SSLContext | bool | str:
    if options.postgres_sslmode == "disable":
        return False
    if options.postgres_sslmode == "require":
        return "require"
    return ssl.create_default_context(cafile=options.postgres_ca or None)


def app_for(options: Options, root: Path) -> web.Application:
    app = web.Application(middlewares=[ingress_only], client_max_size=8 * 1024)
    install_routes(app)
    frontend = root / "frontend"
    if (frontend / "assets").is_dir():
        app.router.add_static("/assets/", frontend / "assets", follow_symlinks=False)

    async def index(request: web.Request) -> web.StreamResponse:
        index_file = frontend / "index.html"
        if index_file.is_file():
            path = request.headers.get("X-Ingress-Path", "")
            if INGRESS_PATH.fullmatch(path):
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

    current = {
        "database": False,
        "prisma": False,
        "home_assistant": False,
        "catalog": [],
        "changed_actions": [],
        "removed_actions": [],
        "configuration_error": False,
    }
    app[STATUS] = lambda: dict(current)

    async def initialize(app: web.Application) -> AsyncIterator[None]:
        store = None
        runtime = None
        tasks: list[asyncio.Task] = []
        try:
            if options.connectors_configured():
                owners = options.ownership()
                entity = next(
                    (
                        key
                        for key, owner in owners.owners.items()
                        if owner.startswith("kaleido:")
                    ),
                    None,
                )
                ha = HomeAssistantSocket(
                    options.ha_url, options.ha_token.get_secret_value(), entity
                )
                prisma = Prisma(
                    options.prisma_url,
                    options.prisma_token.get_secret_value(),
                    options.prisma_installation_id.get_secret_value(),
                )
                try:
                    store = await Postgres.open(
                        migrations_from(root / "migrations"),
                        Redactor(options.secrets()).clean,
                        host=options.postgres_host,
                        port=options.postgres_port,
                        database=options.postgres_database,
                        user=options.postgres_user,
                        password=options.postgres_password.get_secret_value(),
                        ssl=database_tls(options),
                        timeout=5,
                    )
                    runtime = Runtime(
                        store, ha, PrismaResolver(), lambda: prisma.ready, owners
                    )
                    for spec in options.plugin_specs():
                        try:
                            plugin = await asyncio.to_thread(
                                install, options.plugin_directory, spec
                            )
                            await runtime.add(
                                plugin, migrations_from(plugin.directory / "migrations")
                            )
                        except Exception:
                            rollback = await asyncio.to_thread(
                                previous, options.plugin_directory, spec
                            )
                            if rollback is None:
                                log.warning(
                                    "Plugin installation or database verification failed"
                                )
                                current["configuration_error"] = True
                                continue
                            try:
                                await runtime.add(
                                    rollback,
                                    migrations_from(rollback.directory / "migrations"),
                                )
                                await store.append(
                                    "worker",
                                    rollback.manifest.id,
                                    {
                                        "reason": "Restored compatible previous plugin version",
                                        "version": rollback.manifest.version,
                                    },
                                )
                            except Exception:
                                log.warning("Plugin rollback refused")
                                current["configuration_error"] = True
                    app[RUNTIME] = runtime
                    active_runtime = runtime
                    app[STATUS] = lambda: {
                        **current,
                        "database": True,
                        "prisma": prisma.ready,
                        "home_assistant": ha.ready,
                        "catalog": sorted(ha.catalog),
                        "changed_actions": sorted(ha.changed),
                        "removed_actions": sorted(ha.removed),
                    }
                    ha.on_ready = lambda: active_runtime.refresh("ha_catalogue_ready")
                    tasks = [
                        asyncio.create_task(ha.run()),
                        asyncio.create_task(prisma.run(active_runtime.update)),
                        asyncio.create_task(active_runtime.restore_active()),
                    ]
                except Exception:
                    log.warning("Database or plugin configuration unavailable")
                    current["configuration_error"] = True
        except ValueError:
            log.warning("App configuration rejected")
            current["configuration_error"] = True
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if runtime is not None:
                await runtime.close()
            if store is not None:
                await store.pool.close()

    app.cleanup_ctx.append(initialize)
    return app


def main() -> None:
    try:
        options = Options.load()
    except ValueError:
        options = Options()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLog(Redactor(options.secrets())))
    logging.basicConfig(handlers=[handler], level=options.log_level)
    web.run_app(
        app_for(options, Path.cwd()),
        host="0.0.0.0",
        port=8099,
        print=None,
        access_log=None,
    )


if __name__ == "__main__":
    main()
