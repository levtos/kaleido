"""Stateless, JSON-only Streamable HTTP for the dedicated, authenticated MCP application."""

import json
from collections.abc import Callable
from typing import Any

from aiohttp import web

from kaleido import VERSION
from kaleido.api.diagnostics import TOOLS, diagnose
from kaleido.api.mcp_dashboards import TOOLS as DASHBOARD_TOOLS
from kaleido.api.mcp_dashboards import dashboard_tool
from kaleido.api.mcp_lights import TOOLS as LIGHT_TOOLS
from kaleido.api.mcp_lights import light_tool
from kaleido.api.mcp_settings import TOOLS as SETTINGS_TOOLS
from kaleido.api.mcp_settings import settings_tool
from kaleido.core.runtime import Runtime
from kaleido.ports.interfaces import Sanitize

MODERN = "2026-07-28"
SERVER = {"name": "kaleido", "version": VERSION}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
NO_CACHE = {"Cache-Control": "no-store"}


def _response(
    identifier: int | str | None, content: dict[str, Any], status: int = 200
) -> web.Response:
    return web.json_response(
        {"jsonrpc": "2.0", "id": identifier, **content}, headers=NO_CACHE, status=status
    )


def _error(
    identifier: int | str | None, code: int, message: str, status: int = 200
) -> web.Response:
    return _response(identifier, {"error": {"code": code, "message": message}}, status)


def _catalog() -> dict[str, Any]:
    return {
        "tools": [
            {
                "name": name,
                "description": description,
                "inputSchema": model.model_json_schema(),
                "annotations": {"readOnlyHint": readonly, "openWorldHint": False},
            }
            for name, (model, description, readonly) in {
                **{
                    name: (model, description, True)
                    for name, (model, description) in TOOLS.items()
                },
                **DASHBOARD_TOOLS,
                **SETTINGS_TOOLS,
                **LIGHT_TOOLS,
            }.items()
        ]
    }


def _metadata_matches(
    request: web.Request, method: str, params: dict[str, Any]
) -> bool:
    meta = params.get("_meta")
    return (
        isinstance(meta, dict)
        and meta.get("io.modelcontextprotocol/protocolVersion") == MODERN
        and isinstance(meta.get("io.modelcontextprotocol/clientCapabilities"), dict)
        and request.headers.getall("Mcp-Method", []) == [method]
        and request.headers.getall("Mcp-Name", [])
        == ([params.get("name")] if method == "tools/call" else [])
    )


def install_mcp(
    app: web.Application, runtime: Callable[[], Runtime | None], sanitize: Sanitize
) -> None:
    async def transport(request: web.Request) -> web.Response:
        if request.method != "POST":
            raise web.HTTPMethodNotAllowed(request.method, ["POST"])
        if (
            request.content_type != "application/json"
            or "Content-Encoding" in request.headers
        ):
            raise web.HTTPUnsupportedMediaType()
        accept = {
            value.split(";", 1)[0].strip().lower()
            for header in request.headers.getall("Accept", [])
            for value in header.split(",")
        }
        if not {"application/json", "text/event-stream"} <= accept:
            raise web.HTTPNotAcceptable()
        try:
            raw = await request.read()
            body = json.loads(raw.decode("utf-8"))
        except ValueError, RecursionError:
            return _error(None, -32700, "Parse error", 400)
        if len(raw) >= 8192 and not (
            isinstance(body, dict)
            and body.get("method") == "tools/call"
            and isinstance(large_params := body.get("params"), dict)
            and large_params.get("name")
            in ("einstellungen_speichern", "dashboard_speichern")
        ):
            raise web.HTTPRequestEntityTooLarge(max_size=8192, actual_size=len(raw))
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid Request", 400)
        method = body.get("method")
        identifier = body.get("id")
        params = body.get("params", {})
        if "id" in body and (
            type(identifier) not in (int, str)
            or (isinstance(identifier, str) and sanitize(identifier) != identifier)
        ):
            return _error(None, -32600, "Invalid Request", 400)
        if not isinstance(params, dict):
            return _error(identifier, -32602, "Invalid params")
        versions = request.headers.getall("MCP-Protocol-Version", [PROTOCOLS[-1]])
        version = versions[0]
        if len(versions) != 1 or sanitize(version) != version:
            return _error(identifier, -32020, "Header mismatch", 400)
        modern = version == MODERN
        if not modern and version not in PROTOCOLS:
            return _response(
                identifier,
                {
                    "error": {
                        "code": -32022,
                        "message": "Unsupported protocol version",
                        "data": {
                            "supported": [MODERN, *PROTOCOLS],
                            "requested": version,
                        },
                    }
                },
                400,
            )
        meta = params.get("_meta")
        if modern and (
            not isinstance(method, str)
            or not _metadata_matches(request, method, params)
        ):
            return _error(identifier, -32020, "Header mismatch", 400)
        if (
            not modern
            and isinstance(meta, dict)
            and "io.modelcontextprotocol/protocolVersion" in meta
        ):
            return _error(identifier, -32020, "Header mismatch", 400)
        if (
            "id" not in body
            and isinstance(method, str)
            and method.startswith("notifications/")
        ):
            return web.Response(status=202)
        if identifier is None:
            return _error(None, -32600, "Invalid Request", 400)
        if not modern and method is None and (("result" in body) != ("error" in body)):
            return web.Response(status=202)
        if not isinstance(method, str):
            return _error(identifier, -32600, "Invalid Request", 400)
        result: dict[str, Any]
        if modern and method == "server/discover":
            result = {
                "supportedVersions": [MODERN, *PROTOCOLS],
                "capabilities": {"tools": {}},
            }
        elif not modern and method == "initialize":
            offered = params.get("protocolVersion")
            if (
                not isinstance(offered, str)
                or not isinstance(params.get("clientInfo"), dict)
                or not isinstance(params.get("capabilities"), dict)
            ):
                return _error(identifier, -32602, "Invalid params")
            result = {
                "protocolVersion": offered if offered in PROTOCOLS else PROTOCOLS[0],
                "serverInfo": SERVER,
                "capabilities": {"tools": {"listChanged": False}},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = _catalog()
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments", {})
            if (
                not isinstance(name, str)
                or (
                    name not in TOOLS
                    and name not in DASHBOARD_TOOLS
                    and name not in SETTINGS_TOOLS
                    and name not in LIGHT_TOOLS
                )
                or not isinstance(arguments, dict)
            ):
                return _error(identifier, -32602, "Invalid tool or arguments")
            instance = runtime()
            try:
                if instance is None:
                    raise RuntimeError("Not ready")
                if name in LIGHT_TOOLS:
                    handler = light_tool
                elif name in DASHBOARD_TOOLS:
                    handler = dashboard_tool
                elif name in SETTINGS_TOOLS:
                    handler = settings_tool
                else:
                    handler = diagnose
                data = sanitize(await handler(instance, name, arguments))
                result = {
                    "content": [
                        {"type": "text", "text": json.dumps(data, ensure_ascii=False)}
                    ],
                    "isError": False,
                }
                if modern or version in PROTOCOLS[:2]:
                    result["structuredContent"] = data
            except ValueError:
                return _error(identifier, -32602, "Invalid tool arguments")
            except Exception:
                # Never echo storage exceptions, request parameters or host settings.
                result = {
                    "content": [{"type": "text", "text": "Diagnosis unavailable"}],
                    "isError": True,
                }
        else:
            return _error(
                identifier, -32601, "Method not found", 404 if modern else 200
            )
        if modern:
            result["resultType"] = "complete"
            result["_meta"] = {"io.modelcontextprotocol/serverInfo": SERVER}
            if method in {"tools/list", "server/discover"}:
                result.update(ttlMs=0, cacheScope="private")
        return _response(identifier, {"result": result})

    app.router.add_post("/mcp", transport)
    app.router.add_get("/mcp", transport)
