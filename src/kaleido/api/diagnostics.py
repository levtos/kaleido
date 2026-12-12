"""Read-only projections for the Ingress journal and the MCP adapter."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict

from kaleido import VERSION
from kaleido.core.runtime import Runtime
from kaleido.ports.journal import Correlation, Cursor, JournalFilter, PluginId
from kaleido_sdk import SDK_VERSION

# Host redaction runs before persistence and again when reading. Also cover
# plugin-specific credentials and old rows without exporting their raw values.
PRIVATE = re.compile(
    r"password|passwd|secret|token|authorization|credential|cookie|api[_-]?key|"
    r"private[_-]?key|installation[_-]?id|session[_-]?id",
    re.I,
)
EMBEDDED = re.compile(
    r"\b(?:bearer|basic)\s+\S+|://[^/\s]+@|"
    r"(?:password|secret|token|api[_-]?key)\s*[=:]|/api/hassio_ingress/",
    re.I,
)
MASK = "[REDACTED]"


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: MASK if PRIVATE.search(key) else redact(item)
            for key, item in value.items()
            if not EMBEDDED.search(key)
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and EMBEDDED.search(value):
        return MASK
    return value


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plugin: PluginId | None = None


class History(JournalFilter):
    before: Cursor | None = None


class Decision(Selection):
    correlation_id: Correlation
    before: Cursor | None = None


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    "zustand": (
        Selection,
        "Read runtime, plugin versions, timers, errors and blocked resources.",
    ),
    "konfiguration": (
        Selection,
        "Read configuration revisions and public numeric or boolean settings.",
    ),
    "hoheit": (
        Selection,
        "Read ownership, restrictions and declared service permissions.",
    ),
    "warum": (
        History,
        "Find decisions by entity, plugin, correlation ID or time. No device-effect inference.",
    ),
    "entscheidungen": (
        History,
        "Read decisions with causes, rule IDs and versions for comparisons.",
    ),
    "eingaenge": (
        Decision,
        "Read the recorded inputs and Prisma publication of a decision.",
    ),
    "ausfuehrungen": (
        History,
        "Read execution attempts or filter by feedback outcome.",
    ),
    "rueckmeldungen": (
        History,
        "Read results and origin registration for dispatched or withheld actions.",
    ),
    "fehler": (History, "Read worker events including failures and recovery."),
    "metriken": (
        History,
        "Read per-decision evaluation and queue times in milliseconds.",
    ),
    "uebersteuerungen": (
        History,
        "Inspect evidence on possible overrides. Feedback alone is not proof.",
    ),
}


def _status(runtime: Runtime, name: str, selection: Selection) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    plugins: dict[str, Any] = {}
    for plugin_id, slot in runtime.slots.items():
        if selection.plugin and selection.plugin != plugin_id:
            continue
        plugin = slot.plugin
        manifest = plugin.manifest
        if name == "konfiguration":
            # Never expose free-text or nested values from a live configuration.
            plugins[plugin_id] = {
                "schema_revision": manifest.config_revision,
                "configuration": {
                    key: value if type(value) in (bool, float, int) else MASK
                    for key, value in plugin.configuration.items()
                },
            }
        elif name == "hoheit":
            plugins[plugin_id] = {"permissions": manifest.resources}
        else:
            timer = slot.timer
            due = None
            if timer and not timer.cancelled():
                due = (
                    datetime.now(UTC) + timedelta(seconds=timer.when() - loop.time())
                ).isoformat()
            plugins[plugin_id] = {
                "state": slot.status,
                "version": manifest.version,
                "faults": slot.faults,
                "blocked": sorted(slot.uncertain),
                "scheduled_at": due,
            }
    if name == "hoheit":
        authority = runtime.authority
        return {
            "plugins": plugins,
            "ownership": [
                {
                    "entity": entity,
                    "owner": owner,
                    "only_on": entity in authority.only_on,
                }
                for entity, owner in authority.owners.items()
                if not selection.plugin or owner == f"kaleido:{selection.plugin}"
            ],
        }
    return {
        "core_version": VERSION,
        "sdk_version": SDK_VERSION,
        "sending": runtime.enabled,
        "prisma": runtime.prisma_ready(),
        "home_assistant": runtime.ha.ready,
        "plugins": plugins,
    }


def _elapsed(payload: dict[str, Any], start: str, stop: str) -> float | None:
    try:
        duration = datetime.fromisoformat(payload[stop]) - datetime.fromisoformat(
            payload[start]
        )
    except KeyError, TypeError, ValueError:
        return None
    return (
        round(duration.total_seconds() * 1000, 3) if duration >= timedelta(0) else None
    )


def _project(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    payload = entry["payload"]
    if name == "metriken":
        result = {
            "correlation_id": payload.get("correlation_id"),
            "received_to_evaluation_ms": _elapsed(
                payload, "received_at", "evaluated_at"
            ),
            "evaluation_ms": _elapsed(payload, "evaluated_at", "finished_at"),
        }
    else:
        keys = {
            "correlation_id",
            "plugin_version",
            "core_version",
            "sdk_version",
            "config_revision",
            "settings_revision",
            "kernel",
            "producer_id",
            "cause",
        }
        if name == "eingaenge":
            keys.update(
                (
                    "inputs",
                    "installation_ref",
                    "epoch",
                    "publication_seq",
                    "prisma_at",
                    "received_at",
                )
            )
        elif name == "uebersteuerungen":
            keys.update(
                (
                    "resolved_targets",
                    "feedback",
                    "origin_evidence",
                    "observed_difference",
                )
            )
        elif entry["kind"] == "decision":
            keys.update(
                ("result", "resolved_targets", "evaluated_at", "sending_enabled")
            )
        else:
            keys.update(
                (
                    "action",
                    "action_id",
                    "resource",
                    "entity",
                    "execution",
                    "context_id",
                    "sent_at",
                    "acknowledged_at",
                    "origin",
                    "reason",
                    "origin_reasons",
                    "faults",
                )
            )
        result = {key: value for key, value in payload.items() if key in keys}
    return {**entry, "payload": result}


async def diagnose(
    runtime: Runtime, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Closed tool registry. Never derive a method, attribute or SQL expression from a request."""
    model, _ = TOOLS[name]
    query = model.model_validate(arguments)
    if type(query) is Selection:
        return redact(_status(runtime, name, query))
    if not isinstance(query, (History, Decision)):
        raise ValueError("Invalid selection")
    kind = {
        "fehler": "worker",
        "rueckmeldungen": "feedback",
        "ausfuehrungen": "feedback" if arguments.get("execution") else "execution",
    }.get(name, "decision")
    if arguments.get("kind") not in (None, kind) or (
        arguments.get("execution") and kind != "feedback"
    ):
        raise ValueError("Contradictory filters")
    filters = JournalFilter.model_validate(
        query.model_dump(mode="json", exclude={"before"}) | {"kind": kind}
    )
    if name == "warum":
        decisions = await runtime.store.journal(1, query.before, filters=filters)
        if not decisions:
            return {"decision": None, "trace": [], "device_effect": "not_verified"}
        decision = _project(name, decisions[0])
        correlation = decision["payload"].get("correlation_id")
        related = []
        if correlation:
            related = await runtime.store.journal(
                11,
                filters=JournalFilter(
                    plugin=decision["plugin"], correlation_id=correlation
                ),
            )
        return redact(
            {
                "decision": decision,
                "trace": [
                    _project(name, item)
                    for item in related[:10]
                    if item["kind"] != "decision"
                ],
                "next_before": related[9]["id"] if len(related) > 10 else None,
                "device_effect": "not_verified",
            }
        )
    rows = await runtime.store.journal(11, query.before, filters=filters)
    return redact(
        {
            "entries": [_project(name, row) for row in rows[:10]],
            "next_before": rows[9]["id"] if len(rows) > 10 else None,
            "device_effect": "not_verified",
        }
    )
