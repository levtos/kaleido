from typing import Any

from pydantic import BaseModel

from kaleido.api.mcp_consent import ExplicitRequest
from kaleido.core.dashboard import (
    DashboardConflict,
    DashboardRecord,
    DashboardScope,
    RestoreDashboard,
    SaveDashboard,
)
from kaleido.core.runtime import Runtime


class ReadDashboard(DashboardRecord):
    scope: DashboardScope


class WriteDashboard(ReadDashboard):
    explicit_user_request: ExplicitRequest
    change: SaveDashboard


class RevertDashboard(ReadDashboard):
    explicit_user_request: ExplicitRequest
    change: RestoreDashboard


TOOLS: dict[str, tuple[type[BaseModel], str, bool]] = {
    "dashboard_lesen": (
        ReadDashboard,
        "Read the dashboard configuration and revision.",
        True,
    ),
    "dashboard_speichern": (
        WriteDashboard,
        "Save a dashboard only on Benni's explicit request. Requires the current revision.",
        False,
    ),
    "dashboard_wiederherstellen": (
        RevertDashboard,
        "Restore a revision only on Benni's explicit request. Revision 0 restores defaults.",
        False,
    ),
}


async def dashboard_tool(
    runtime: Runtime, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    model, _, _ = TOOLS[name]
    query = model.model_validate(arguments)
    if not isinstance(query, ReadDashboard):
        raise ValueError("Invalid dashboard request")
    dashboards = runtime.dashboards
    if dashboards is None:
        return {"status": "abgelehnt", "reason": "dashboard_unavailable"}
    if name == "dashboard_lesen":
        revision, configuration = await dashboards.read(query.scope)
        return {"revision": revision, "configuration": configuration}
    async with runtime.mcp_action_lock:
        if not runtime.mcp_actions or runtime.closing:
            return {"status": "abgelehnt", "reason": "mcp_actions_disabled"}
        try:
            if isinstance(query, WriteDashboard):
                revision, journal_id = await dashboards.save(
                    query.scope, query.change, actor="mcp"
                )
            elif isinstance(query, RevertDashboard):
                revision, journal_id = await dashboards.restore(
                    query.scope, query.change, actor="mcp"
                )
            else:
                raise ValueError("Invalid dashboard request")
        except DashboardConflict:
            return {"status": "abgelehnt", "reason": "revision_conflict"}
        except LookupError:
            return {"status": "abgelehnt", "reason": "revision_not_found"}
        except Exception:
            return {"status": "unklar", "reason": "read_current_revision_before_retry"}
    return {"status": "gespeichert", "revision": revision, "journal_id": journal_id}
