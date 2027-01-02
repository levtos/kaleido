from typing import Any

from pydantic import BaseModel

from kaleido.api.mcp_consent import ExplicitRequest
from kaleido.api.plugin_ui import SettingsChange, SettingsRestore
from kaleido.core.dashboard import DashboardRecord
from kaleido.core.runtime import Runtime
from kaleido.core.settings import SettingsConflict
from kaleido.ports.journal import PluginId


class ReadSettingsHistory(DashboardRecord):
    plugin: PluginId


class WriteSettings(DashboardRecord):
    explicit_user_request: ExplicitRequest
    change: SettingsChange


class RevertSettings(ReadSettingsHistory):
    explicit_user_request: ExplicitRequest
    change: SettingsRestore


TOOLS: dict[str, tuple[type[BaseModel], str, bool]] = {
    "einstellungen_stand": (
        ReadSettingsHistory,
        "Read the current and available earlier settings revisions.",
        True,
    ),
    "einstellungen_speichern": (
        WriteSettings,
        "Save module settings only on Benni's explicit request.",
        False,
    ),
    "einstellungen_wiederherstellen": (
        RevertSettings,
        "Restore module settings only on Benni's explicit request.",
        False,
    ),
}


async def settings_tool(
    runtime: Runtime, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    model, _, _ = TOOLS[name]
    query = model.model_validate(arguments)
    if isinstance(query, WriteSettings):
        plugin = query.change.plugin
    elif isinstance(query, ReadSettingsHistory):
        plugin = query.plugin
    else:
        raise ValueError("Invalid settings request")
    store = runtime.settings
    slot = runtime.slots.get(plugin)
    if slot is None or store is None or not runtime.public_settings(slot):
        return {"status": "abgelehnt", "reason": "settings_unavailable"}
    if type(query) is ReadSettingsHistory:
        revisions = await store.settings_revisions(plugin)
        return {
            "revision": slot.settings_revision,
            "revisions": [r for r in revisions if r < slot.settings_revision],
        }
    async with runtime.mcp_action_lock:
        if not runtime.mcp_actions or runtime.closing:
            return {"status": "abgelehnt", "reason": "mcp_actions_disabled"}
        try:
            if isinstance(query, WriteSettings):
                change = query.change
                revision = await runtime.configure(
                    plugin,
                    change.revision,
                    change.schema_version,
                    change.configuration,
                    actor="mcp",
                )
            elif isinstance(query, RevertSettings):
                revision = await runtime.restore_configuration(
                    plugin,
                    query.change.revision,
                    query.change.restore_revision,
                    actor="mcp",
                )
            else:
                raise ValueError("Unknown settings tool")
            if revision == query.change.revision:
                return {
                    "status": "unverändert",
                    "revision": revision,
                    "journal_id": None,
                }
            entry = await store.settings_receipt(plugin, revision)
        except SettingsConflict:
            return {"status": "abgelehnt", "reason": "revision_conflict"}
        except LookupError:
            return {"status": "abgelehnt", "reason": "revision_not_found"}
        except ValueError:
            return {"status": "abgelehnt", "reason": "invalid_settings"}
        except Exception:
            return {"status": "unklar", "reason": "read_current_revision_before_retry"}
    return {"status": "gespeichert", "revision": revision, "journal_id": entry}
