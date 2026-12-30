"""Run the production host against the disposable database used by Playwright."""

import asyncio
import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

from aiohttp import web

from kaleido.host import __main__ as host
from kaleido.host.options import Options, PluginOption

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "/api/hassio_ingress/kaleido-browser"
REFERENCES = {"timer_probe": "plugin-timer-probe", "synthetic": "plugin-synthetic"}


async def serve(root: Path, plugins: list[str]) -> None:
    package = plugins == ["--package"]
    if package:
        plugins = []
    dsn = urlsplit(os.environ.get("KALEIDO_TEST_DATABASE", ""))
    options = Options(
        postgres_host="127.0.0.1",
        postgres_port=dsn.port or int(os.environ["KALEIDO_BROWSER_DB_PORT"]),
        postgres_database=dsn.path.lstrip("/") or "kaleido_browser",
        postgres_user=dsn.username or "postgres",
        postgres_password=dsn.password or "browser-fixture",
        postgres_sslmode="disable",
        prisma_url="http://127.0.0.1:1",
        prisma_token="browser-fixture",
        prisma_installation_id="browser-fixture",
        ha_url="ws://127.0.0.1:1",
        ha_token="browser-fixture",
        plugin_directory=root / "plugins",
        plugins=tuple(
            PluginOption(
                id=name,
                source=str(ROOT / "examples" / REFERENCES[name]),
                version="0.1.0",
            )
            for name in plugins
        ),
    )
    # The loopback peer and prefix stand in for Supervisor only in this test process.
    host.SUPERVISOR_INGRESS_PEER = "127.0.0.1"
    ingress = web.Application()
    inbox = root / "inbox"
    inbox.mkdir()
    if package:
        from test_ke_integration import Peer

        from kaleido.host import manager

        manager.published = AsyncMock(side_effect=OSError)

        # This fixture supplies exactly one publication. A real retry on the
        # deliberately unreachable Prisma endpoint would withdraw it.
        async def hold(self, publish):
            await asyncio.Future()

        host.Prisma.run = hold
        peer = Peer()
        fake = web.Application()
        fake.router.add_get("/ws", peer.connect)
        fake_runner = web.AppRunner(fake)
        await fake_runner.setup()
        await web.TCPSite(fake_runner, "127.0.0.1", 0).start()
        options.ha_url = f"ws://127.0.0.1:{fake_runner.addresses[0][1]}/ws"
    app = host.app_for(options, root, inbox=inbox)
    ingress.add_subapp(PREFIX, app)
    runner = web.AppRunner(ingress)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        if package:
            from lamps import lamp, lamps
            from test_e0 import until

            from kaleido.ports.interfaces import Device

            await until(
                lambda: (
                    app[host.RUNTIME].instance is not None
                    and app[host.RUNTIME].instance.ha.ready
                )
            )
            runtime = app[host.RUNTIME].instance
            runtime.prisma_ready = lambda: True
            runtime.resolver.describe = lambda pub, resources: (
                {"fixture.r01": Device("light.r01", "Beispiellampe")},
                0,
            )
            runtime.update(
                replace(
                    lamps({"fixture.r01": lamp("fixture.r01")}),
                    types={"fixture.r01": "resource.light"},
                )
            )
            print(inbox, flush=True)
        print(f"http://127.0.0.1:{runner.addresses[0][1]}{PREFIX}/", flush=True)
        if package:
            # Spawned workers close inherited stdin. A blocking Windows read on
            # that pipe can hold the child before its handshake. Stop by file.
            while not (inbox / "stop").exists():
                await asyncio.sleep(0.1)
        else:
            await asyncio.to_thread(sys.stdin.readline)
    finally:
        await runner.cleanup()
        if package:
            await fake_runner.cleanup()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="kaleido-browser-") as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "frontend" / "dist", root / "frontend")
        shutil.copytree(ROOT / "migrations", root / "migrations")
        asyncio.run(serve(root, sys.argv[1:]))
