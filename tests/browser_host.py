"""Run the production host against the disposable database used by Playwright."""

import asyncio
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web

from kaleido.host import __main__ as host
from kaleido.host.options import Options, PluginOption

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "/api/hassio_ingress/kaleido-browser"
REFERENCES = {"timer_probe": "plugin-timer-probe", "synthetic": "plugin-synthetic"}


async def serve(root: Path, plugins: list[str]) -> None:
    options = Options(
        postgres_host="127.0.0.1",
        postgres_port=int(os.environ["KALEIDO_BROWSER_DB_PORT"]),
        postgres_database="kaleido_browser",
        postgres_user="postgres",
        postgres_password="browser-fixture",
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
    ingress.add_subapp(PREFIX, host.app_for(options, root))
    runner = web.AppRunner(ingress)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        print(f"http://127.0.0.1:{runner.addresses[0][1]}{PREFIX}/", flush=True)
        await asyncio.to_thread(sys.stdin.readline)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="kaleido-browser-") as directory:
        root = Path(directory)
        shutil.copytree(ROOT / "frontend" / "dist", root / "frontend")
        shutil.copytree(ROOT / "migrations", root / "migrations")
        asyncio.run(serve(root, sys.argv[1:]))
