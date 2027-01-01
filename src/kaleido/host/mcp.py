"""Optional, isolated LAN listener. The main Ingress application has no MCP routes."""

import asyncio
import hmac
import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from ipaddress import ip_address, ip_network

from aiohttp import web

from kaleido.api.http import RuntimeRef
from kaleido.api.mcp import install_mcp
from kaleido.host.options import Options
from kaleido.host.security import Redactor

log = logging.getLogger("kaleido.host.mcp")
BIND = "0.0.0.0"
PORT = 8098
NETWORKS = tuple(
    ip_network(prefix)
    for prefix in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)


def local_peer(request: web.Request) -> bool:
    peer = request.transport.get_extra_info("peername") if request.transport else None
    if not peer:
        return False
    try:
        address = ip_address(peer[0])
    except ValueError:
        return False
    return any(address in network for network in NETWORKS)


def diagnostic_app(options: Options, runtime: RuntimeRef) -> web.Application:
    key = options.mcp_read_token.get_secret_value()
    secrets = options.secrets()
    if (
        not options.mcp_enabled
        or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key)
        or secrets.count(key) != 1
    ):
        raise ValueError("A separate read key and explicit opt-in are required")
    expected = ("Bearer " + key).encode("ascii")
    slots = asyncio.Semaphore(2)

    @web.middleware
    async def authorize(request: web.Request, handler: Callable) -> web.StreamResponse:
        if not local_peer(request) or "Origin" in request.headers:
            raise web.HTTPForbidden()
        headers = request.headers.getall("Authorization", [])
        if len(headers) != 1 or not hmac.compare_digest(
            headers[0].encode("utf-8", "replace"), expected
        ):
            raise web.HTTPUnauthorized(
                headers={"WWW-Authenticate": 'Bearer realm="kaleido"'}
            )
        if request.query_string:
            raise web.HTTPBadRequest(text="Query strings are not supported")
        if slots.locked():
            raise web.HTTPTooManyRequests()
        try:
            async with slots, asyncio.timeout(8):
                return await handler(request)
        except TimeoutError:
            raise web.HTTPServiceUnavailable(text="Diagnosis unavailable") from None

    app = web.Application(middlewares=[authorize], client_max_size=64 * 1024)
    install_mcp(app, lambda: runtime.instance, Redactor(secrets).clean)
    return app


@asynccontextmanager
async def listener(options: Options | None, runtime: RuntimeRef) -> AsyncIterator[str]:
    """A missing key or occupied diagnostics port must never prevent normal operation."""
    if options is None or not options.mcp_enabled:
        yield "disabled"
        return
    try:
        application = diagnostic_app(options, runtime)
    except ValueError:
        log.warning(
            "MCP disabled because the optional read key is missing, invalid or reused"
        )
        yield "invalid_key"
        return

    runner = web.AppRunner(
        application, access_log=None, auto_decompress=False, shutdown_timeout=2
    )
    try:
        try:
            await runner.setup()
            await web.TCPSite(runner, BIND, PORT).start()
        except OSError:
            log.warning("Cannot bind the optional MCP port")
            yield "bind_failed"
        else:
            yield "listening"
    finally:
        await runner.cleanup()
