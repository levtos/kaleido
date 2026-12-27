"""Where Prisma's own interface is, so Kaleido can show it in its area (#38).

Kaleido asks Prisma with the reading key and hands the browser only the ingress
path. Nothing of Prisma is stored here, and the path is never logged: it opens
Prisma's interface for whoever holds it.
"""

from __future__ import annotations

import json
import re

import aiohttp
from aiohttp import web

from kaleido.host.options import Options

ROOT = "/api/v1/prisma-ui"
INGRESS_PATH = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]+/")
LIMIT = 64 * 1024


def answer(state: str, path: str | None = None) -> dict[str, str]:
    return {"state": state} if path is None else {"state": state, "path": path}


async def locate(options: Options) -> dict[str, str]:
    url = options.prisma_url.rstrip("/") + "/api/v1/info"
    headers = {"Authorization": "Bearer " + options.prisma_token.get_secret_value()}
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8), cookie_jar=aiohttp.DummyCookieJar()
        ) as session:
            async with session.get(
                url, headers=headers, allow_redirects=False
            ) as response:
                if response.status in (401, 403):
                    return answer("denied")
                if response.status != 200:
                    return answer("unavailable")
                body = await response.content.read(LIMIT + 1)
        if len(body) > LIMIT:
            return answer("unavailable")
        info = json.loads(body)
    except aiohttp.ClientError, TimeoutError, ValueError, RecursionError:
        return answer("unavailable")
    if not isinstance(info, dict):
        return answer("unavailable")
    if info.get("installation_id") != options.prisma_installation_id.get_secret_value():
        return answer("installation")
    # Prisma 2.0.0b2 and older do not name an address at all.
    if "ui_path" not in info:
        return answer("update")
    path = info["ui_path"]
    if not isinstance(path, str) or not INGRESS_PATH.fullmatch(path):
        return answer("unknown")
    return answer("ok", path)


class PrismaUI:
    def __init__(self, options: Options | None):
        self.options = options

    def install(self, app: web.Application) -> None:
        app.router.add_get(ROOT, self.handle)

    async def handle(self, request: web.Request) -> web.Response:
        options = self.options
        if not options or not options.prisma_configured():
            raise web.HTTPNotFound()
        return web.json_response(
            await locate(options), headers={"Cache-Control": "no-store"}
        )
