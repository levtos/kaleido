import re
from collections.abc import Callable

from aiohttp import web
from pydantic import ValidationError

from kaleido.core.dashboard import (
    DashboardConflict,
    RestoreDashboard,
    SaveDashboard,
    changes,
)
from kaleido.core.runtime import Runtime


def install(app: web.Application, runtime: Callable[[web.Request], Runtime]) -> None:
    def service(request: web.Request):
        scope = request.match_info["scope"]
        if not re.fullmatch(r"home|module:[a-z][a-z0-9_]{0,40}", scope):
            raise web.HTTPNotFound(text="Unknown dashboard")
        dashboards = runtime(request).dashboards
        if dashboards is None:
            raise web.HTTPServiceUnavailable(text="Dashboard storage is unavailable")
        return dashboards, scope

    def answer(value: object) -> web.Response:
        return web.json_response(value, headers={"Cache-Control": "no-store"})

    async def current(request: web.Request) -> web.Response:
        dashboards, scope = service(request)
        revision, configuration = await dashboards.read(scope)
        return answer({"revision": revision, "configuration": configuration})

    async def history(request: web.Request) -> web.Response:
        dashboards, scope = service(request)
        before = request.query.get("before", str(2**53))
        if not re.fullmatch(r"[0-9]{1,16}", before) or not 1 <= int(before) <= 2**53:
            raise web.HTTPBadRequest(text="Invalid revision cursor")
        return answer(
            {
                "revisions": await dashboards.store.dashboard_revisions(
                    scope, int(before)
                )
            }
        )

    async def change(request: web.Request) -> web.Response:
        dashboards, scope = service(request)
        try:
            payload = await request.read()
            if request.method == "PUT":
                revision, journal_id = await dashboards.save(
                    scope, SaveDashboard.model_validate_json(payload)
                )
            else:
                revision, journal_id = await dashboards.restore(
                    scope, RestoreDashboard.model_validate_json(payload)
                )
        except ValidationError:
            raise web.HTTPBadRequest(text="Invalid dashboard configuration") from None
        except DashboardConflict:
            raise web.HTTPConflict(text="Dashboard revision changed") from None
        except LookupError:
            raise web.HTTPNotFound(text="Unknown dashboard revision") from None
        return answer({"revision": revision, "journal_id": journal_id})

    async def activity(request: web.Request) -> web.Response:
        instance = runtime(request)
        name = request.match_info["plugin"]
        slot = instance.slots.get(name)
        if slot is None or instance.dashboards is None:
            raise web.HTTPNotFound()
        state = slot.status.value
        reading = None
        if state == "active" and instance.prisma_ready():
            rows = await instance.dashboards.store.activity(name)
            events = changes(rows, slot.plugin.manifest.mcp_reason_messages)
            if instance.settings and instance.settings.public_parameters(
                {"events": [*events]}
            ):
                reading = {
                    "headline": "Zuletzt geänderte Regeln"
                    if events
                    else "Keine Änderungen im Journalausschnitt",
                    "events": events,
                }
        return answer({"state": state, "reading": reading})

    app.router.add_get("/api/v1/dashboard-activity/{plugin}", activity)
    base = "/api/v1/dashboards/{scope}"
    app.router.add_get(base, current)
    app.router.add_put(base, change)
    app.router.add_get(base + "/history", history)
    app.router.add_post(base + "/restore", change)
