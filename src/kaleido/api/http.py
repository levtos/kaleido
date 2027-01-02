from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from aiohttp import web

from kaleido import VERSION
from kaleido.api import dashboard_ui, plugin_ui, prisma_dashboard
from kaleido.api.diagnostics import redact
from kaleido.core.runtime import Runtime
from kaleido.ports.journal import JournalFilter


@dataclass
class RuntimeRef:
    instance: Runtime | None = None


RUNTIME = web.AppKey("runtime", RuntimeRef)
LIVENESS: web.AppKey[Callable[[], bool]] = web.AppKey("liveness")
STATUS: web.AppKey[Callable[[], dict[str, Any]]] = web.AppKey("status")


def install_routes(app: web.Application) -> None:
    dashboard_ui.install(app, runtime)
    prisma_dashboard.install(app, runtime)
    app.router.add_get("/health/live", live)
    app.router.add_get("/api/v1/worker-metrics", worker_metrics)
    app.router.add_get("/health/ready", ready)
    app.router.add_get("/api/v1/status", status)
    app.router.add_get("/api/v1/plugins", plugins)
    app.router.add_get("/api/v1/plugins/{name}/settings", plugin_settings)
    app.router.add_get("/api/v1/plugins/{name}/dashboard/{element}", plugin_dashboard)
    app.router.add_put("/api/v1/plugins/{name}/settings", plugin_save)
    app.router.add_get("/api/v1/plugins/{name}/settings/history", settings_history)
    app.router.add_post("/api/v1/plugins/{name}/settings/restore", settings_restore)
    app.router.add_get("/api/v1/plugins/{name}/browse", plugin_browse)
    app.router.add_get("/api/v1/plugins/{name}/sequences", plugin_sequences)
    app.router.add_put("/api/v1/plugins/{name}/sequences", plugin_sequences)
    app.router.add_get("/api/v1/plugins/{name}/view.mjs", plugin_view)
    app.router.add_get("/api/v1/plugins/{name}/icon.png", plugin_icon)
    base = "/api/v1/plugins/{name}"
    app.router.add_post(base + "/events", plugin_event)
    app.router.add_get(base + "/events/{id}", plugin_event)
    app.router.add_get(base + "/decision", plugin_decision)
    app.router.add_get(base + "/links", plugin_links)
    app.router.add_put(base + "/links", plugin_links)
    app.router.add_get(base + "/devices", plugin_devices)
    app.router.add_post(base + "/live-color/{source}", live_color)
    app.router.add_post(base + "/guards/{resource}/release", release_guard)
    app.router.add_get("/api/v1/authority", authority)
    app.router.add_get("/api/v1/journal", journal)
    app.router.add_put("/api/v1/sending", sending)
    app.router.add_put("/api/v1/mcp-actions", mcp_permission)
    app.router.add_put("/api/v1/plugins/{name}/active", active)


def runtime(request: web.Request) -> Runtime:
    instance = request.app[RUNTIME].instance
    if instance is None:
        raise web.HTTPServiceUnavailable(text="Storage is unavailable")
    return instance


async def live(request: web.Request) -> web.Response:
    if not request.app[LIVENESS]():
        return web.json_response({"status": "stalled"}, status=503)
    return web.json_response({"status": "live"})


async def worker_metrics(request: web.Request) -> web.Response:
    instance = runtime(request)
    return web.json_response(
        {
            name: {
                "state": slot.status,
                "faults": slot.faults,
                "pending": int(slot.wakeup.is_set()),
                "memory_limit_mib": slot.plugin.memory_limit_mib,
                "busy": slot.worker is not None and slot.worker.busy_since is not None,
                "measurements": asdict(slot.worker.metrics) if slot.worker else None,
            }
            for name, slot in instance.slots.items()
        },
        headers={"Cache-Control": "no-store"},
    )


async def ready(request: web.Request) -> web.Response:
    current = request.app[STATUS]()
    connected = current["database"] and current["prisma"] and current["home_assistant"]
    return web.json_response(
        {"status": "ready" if connected else "waiting"},
        status=200 if connected else 503,
    )


async def status(request: web.Request) -> web.Response:
    current = request.app[STATUS]()
    instance = request.app[RUNTIME].instance
    uses: dict[str, list[str]] = {}
    affected = set(current.get("changed_actions", ())) | set(
        current.get("removed_actions", ())
    )
    if instance and affected:
        for name, slot in sorted(instance.slots.items()):
            services = set().union(*slot.effective.resources.values())
            for action in affected & services:
                uses.setdefault(action, []).append(name)
    return web.json_response(
        {
            "version": VERSION,
            "sending": instance.enabled if instance else False,
            "mcp_actions": instance.mcp_actions if instance else False,
            "action_users": uses,
            "restore_failed": [
                name for name, slot in instance.slots.items() if slot.restore_failed
            ]
            if instance
            else [],
            **current,
        }
    )


async def plugins(request: web.Request) -> web.Response:
    instance = request.app[RUNTIME].instance
    if instance is None:
        return web.json_response([])
    return web.json_response(
        [
            {
                "id": name,
                "version": slot.plugin.manifest.version,
                "state": slot.status,
                "faults": slot.faults,
                "guarded": sorted(slot.uncertain),
                "guard_labels": {
                    resource: (
                        getattr(instance.ha, "names", {}).get(
                            slot.bindings.get(resource)
                        )
                        or (
                            instance.publication.display_names.get(resource)
                            if instance.publication
                            else None
                        )
                        or f"Lampe {index}"
                    )
                    for index, resource in enumerate(
                        sorted(slot.uncertain - {"__upgrade__"}), 1
                    )
                },
                "actions": slot.effective.resources,
                "settings": instance.public_settings(slot) if instance else False,
                "link_info": bool(
                    slot.plugin.manifest.color_info
                    or any(
                        r.display_name or r.contract_type
                        for r in slot.plugin.manifest.inputs
                    )
                ),
                "icon": slot.plugin.manifest.icon is not None,
                "view": slot.plugin.manifest.view.model_dump(exclude={"entrypoint"})
                if slot.plugin.manifest.view
                else None,
                **(
                    {"activity": True}
                    if slot.plugin.manifest.mcp_reason_messages
                    else {}
                ),
                "dashboard": {
                    key: element.model_dump(mode="json")
                    for key, element in slot.plugin.manifest.dashboard.items()
                },
            }
            for name, slot in instance.slots.items()
        ]
    )


async def plugin_dashboard(request: web.Request) -> web.Response:
    instance = runtime(request)
    slot = instance.slots.get(request.match_info["name"])
    key = request.match_info["element"]
    if slot is None or key not in slot.plugin.manifest.dashboard:
        raise web.HTTPNotFound()
    value = slot.dashboard_readings.get(key)
    state = slot.status.value
    reading = None
    if instance.prisma_ready() and state == "active" and value is not None:
        candidate = value.model_dump(mode="json")
        if instance.settings and instance.settings.public_parameters(candidate):
            reading = candidate
    return web.json_response(
        {"state": state, "reading": reading}, headers={"Cache-Control": "no-store"}
    )


async def plugin_settings(request: web.Request) -> web.Response:
    return plugin_ui.settings(runtime(request), request)


async def plugin_save(request: web.Request) -> web.Response:
    return await plugin_ui.save(runtime(request), request)


async def settings_history(request: web.Request) -> web.Response:
    return await plugin_ui.settings_history(runtime(request), request)


async def settings_restore(request: web.Request) -> web.Response:
    return await plugin_ui.settings_restore(runtime(request), request)


async def plugin_browse(request: web.Request) -> web.Response:
    return await plugin_ui.browse(runtime(request), request)


async def plugin_sequences(request: web.Request) -> web.Response:
    return await plugin_ui.sequences(runtime(request), request)


async def plugin_event(request: web.Request) -> web.Response:
    return await plugin_ui.event(runtime(request), request)


async def plugin_decision(request: web.Request) -> web.Response:
    return plugin_ui.decision(runtime(request), request)


async def plugin_view(request: web.Request) -> web.Response:
    return await plugin_ui.view(runtime(request), request)


async def plugin_icon(request: web.Request) -> web.Response:
    return await plugin_ui.icon(runtime(request), request)


async def plugin_links(request: web.Request) -> web.Response:
    return await plugin_ui.links(runtime(request), request)


async def plugin_devices(request: web.Request) -> web.Response:
    instance = runtime(request)
    kind = request.query.get("type", "resource.light")
    # The two contract types whose target Prisma can name.
    if kind not in {"resource.light", "resource.cover", "resource.switch"}:
        raise web.HTTPBadRequest(text="Unknown device type")
    try:
        answer = instance.devices(request.match_info["name"], kind)
    except KeyError:
        raise web.HTTPNotFound(text="Plugin not found") from None
    return web.json_response(answer, headers={"Cache-Control": "no-store"})


async def authority(request: web.Request) -> web.Response:
    instance = request.app[RUNTIME].instance
    return web.json_response(
        [
            {
                "entity": entity,
                "name": getattr(instance.ha, "names", {}).get(entity),
                "owner": owner,
                "only_on": entity in instance.authority.only_on,
            }
            for entity, owner in (instance.authority.owners.items() if instance else ())
            if instance is not None
        ]
    )


async def journal(request: web.Request) -> web.Response:
    instance = runtime(request)
    values = dict(request.query)
    if len(values) != len(request.query):
        raise web.HTTPBadRequest(text="Duplicate journal filter")
    raw = values.pop("before", None)
    if raw is not None and (not raw.isascii() or not raw.isdecimal() or len(raw) > 18):
        raise web.HTTPBadRequest(text="Invalid journal cursor")
    before = int(raw) if raw else None
    if values:
        try:
            filters = JournalFilter.model_validate(values)
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid journal filter") from None
        rows = await instance.store.journal(50, before, filters=filters)
    else:
        rows = await instance.store.journal(50, before)
    return web.json_response(redact(rows), headers={"Cache-Control": "no-store"})


async def flag(request: web.Request) -> bool:
    try:
        body = await request.json()
        enabled = body["enabled"]
        if type(enabled) is not bool:
            raise ValueError
        return enabled
    except ValueError, KeyError, TypeError:
        raise web.HTTPBadRequest(text="Expected a boolean enabled field") from None


async def sending(request: web.Request) -> web.Response:
    instance = runtime(request)
    enabled = await flag(request)
    async with instance.management:
        if instance.closing:
            raise web.HTTPServiceUnavailable()
        if instance.persist_sending is not None:
            await instance.persist_sending(enabled)
        instance.set_enabled(enabled)
    return web.json_response({"enabled": enabled})


async def mcp_permission(request: web.Request) -> web.Response:
    instance = runtime(request)
    enabled = await flag(request)
    async with instance.mcp_action_lock:
        if instance.closing or instance.persist_mcp_actions is None:
            raise web.HTTPServiceUnavailable()
        await instance.persist_mcp_actions(enabled)
        instance.set_mcp_actions(enabled)
    return web.json_response(
        {"enabled": enabled}, headers={"Cache-Control": "no-store"}
    )


async def live_color(request: web.Request) -> web.Response:
    return plugin_ui.live_color(runtime(request), request)


async def release_guard(request: web.Request) -> web.Response:
    try:
        await runtime(request).release_guard(
            request.match_info["name"], request.match_info["resource"]
        )
    except KeyError:
        raise web.HTTPNotFound() from None
    except ValueError:
        raise web.HTTPConflict() from None
    return web.json_response({"released": True}, headers={"Cache-Control": "no-store"})


async def active(request: web.Request) -> web.Response:
    instance = runtime(request)
    enabled = await flag(request)
    try:
        await instance.set_active(request.match_info["name"], enabled)
    except KeyError:
        raise web.HTTPNotFound(text="Plugin not found") from None
    except ValueError as error:
        raise web.HTTPConflict(text=str(error)) from None
    return web.json_response({"enabled": enabled})
