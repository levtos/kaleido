"""Read-only projections for the Ingress journal and the MCP adapter."""

import asyncio
import math
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import islice
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from kaleido import VERSION
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import WorkerFailure
from kaleido.ports.journal import Correlation, Cursor, JournalFilter, PluginId
from kaleido_sdk import SDK_VERSION, Execution, Origin

# Host redaction runs before persistence and again when reading. Also cover
# plugin-specific credentials and old rows without exporting their raw values.
PRIVATE = re.compile(
    r"password|passwd|secret|token|authorization|credential|cookie|api[_-]?key|"
    r"private[_-]?key|installation[_-]?id|session[_-]?id|user[_-]?id|latitude|longitude",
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
    limit: int = Field(default=10, ge=1, le=50, strict=True)
    only_changes: bool = Field(default=False, strict=True)
    include_ids: bool = Field(default=False, strict=True)


class Decision(Selection):
    correlation_id: Correlation
    before: Cursor | None = None
    limit: int = Field(default=10, ge=1, le=50, strict=True)
    include_ids: bool = Field(default=False, strict=True)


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
        "Find decisions by logical resource, plugin, correlation ID or time. No device-effect inference.",
    ),
    "entscheidungen": (
        History,
        "Read decisions and targets. Set only_changes to skip repeated results and include_ids for technical identifiers.",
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
            plugins[plugin_id] = {
                "schema_revision": manifest.config_revision,
                "settings_revision": slot.settings_revision,
                "configuration": _configuration(
                    plugin.configuration, getattr(manifest, "config_schema", {})
                ),
            }
        elif name == "hoheit":
            plugins[plugin_id] = {
                "permissions": getattr(slot, "effective", manifest).resources
            }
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


def _scalar(value: Any) -> Any:
    if value is None or type(value) in (bool, int):
        return value
    return value if type(value) is float and math.isfinite(value) else MASK


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _configuration(
    data: dict[str, Any], schema: dict[str, Any], depth: int = 0
) -> dict[str, Any]:
    properties = _record(schema.get("properties"))
    result: dict[str, Any] = {}
    for key, value in islice(data.items(), 64):
        if EMBEDDED.search(key) or (depth and key not in properties):
            continue
        if PRIVATE.search(key):
            result[key] = MASK
            continue
        if isinstance(value, dict) and depth < 4 and key in properties:
            nested = _configuration(value, _record(properties[key]), depth + 1)
            result[key] = nested or MASK
        else:
            result[key] = _scalar(value)
    return result


def _input(data: Any) -> dict[str, Any]:
    field = _record(data)
    result = {}
    if "value" in field:
        result["value"] = _scalar(field["value"])
    for key, choices in (
        ("status", {"valid", "held", "unknown", "not_applicable", "unresolved"}),
        ("quality", {"healthy", "degraded", "stale", "unknown"}),
        ("freshness", {"fresh", "stale", "expired", "unknown"}),
    ):
        value = field.get(key)
        if isinstance(value, str) and value in choices:
            result[key] = value
    since = field.get("since")
    if isinstance(since, str):
        try:
            stamp = datetime.fromisoformat(since)
        except ValueError:
            pass
        else:
            if stamp.tzinfo is not None:
                result["since"] = stamp.isoformat()
    return result


def _inputs(value: Any) -> dict[str, Any]:
    return {
        contract: {
            field: _input(data) for field, data in islice(_record(fields).items(), 32)
        }
        for contract, fields in islice(_record(value).items(), 32)
    }


def _feedback(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [
        {
            "correlation_id": item["correlation_id"],
            "execution": item["execution"],
            "origin": item.get("origin") if item.get("origin") in Origin else None,
        }
        for item in value[:32]
        if isinstance(item, dict)
        and isinstance(item.get("correlation_id"), str)
        and re.fullmatch(r"[0-9a-f]{32}", item["correlation_id"])
        and item.get("execution") in Execution
    ]


def _result(value: Any) -> dict[str, Any]:
    result = _record(value)
    reasons = result.get("reasons")
    return {
        "reasons": [
            {"rule_id": item["rule_id"]}
            for item in (reasons[:32] if isinstance(reasons, list) else [])
            if isinstance(item, dict) and isinstance(item.get("rule_id"), str)
        ],
        "desired": {
            resource: {"value": _target(_record(desired).get("value"))}
            for resource, desired in islice(_record(result.get("desired")).items(), 32)
        },
    }


def _target(value: Any) -> Any:
    if not isinstance(value, dict):
        return _scalar(value)
    result: dict[str, Any] = {}
    if type(value.get("on")) is bool:
        result["on"] = value["on"]
    for key in ("brightness_percent", "kelvin"):
        number = _scalar(value.get(key))
        if type(number) in (float, int):
            result[key] = number
    xy = value.get("xy")
    if (
        isinstance(xy, list)
        and len(xy) == 2
        and all(type(item) in (int, float) and 0 <= item <= 1 for item in xy)
    ):
        result["xy"] = xy
    return result or MASK


def _project(name: str, entry: dict[str, Any], include_ids: bool) -> dict[str, Any]:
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
                    "publication_seq",
                    "prisma_at",
                    "received_at",
                )
            )
        elif name == "uebersteuerungen":
            keys.update(
                (
                    "bindings",
                    "registry_revision",
                    "feedback",
                )
            )
        elif entry["kind"] == "decision":
            keys.update(
                (
                    "result",
                    "bindings",
                    "registry_revision",
                    "evaluated_at",
                    "sending_enabled",
                )
            )
        else:
            keys.update(
                (
                    "action",
                    "resource",
                    "binding_ref",
                    "registry_revision",
                    "execution",
                    "context_id",
                    "attempt_id",
                    "attempted_at",
                    "sent_at",
                    "acknowledged_at",
                    "origin",
                    "origin_reasons",
                    "faults",
                )
            )
        result = {key: value for key, value in payload.items() if key in keys}
        if name == "fehler" and payload.get("category") in {
            *WorkerFailure,
            "evaluation_failed",
        }:
            result["category"] = payload["category"]
        if name == "eingaenge":
            result["contract_sequences"] = {
                k: v
                for k, v in _record(payload.get("contract_sequences")).items()
                if k in _record(payload.get("inputs")) and type(v) is int
            }
            epoch = payload.get("epoch")
            try:
                result["epoch_ref"] = (
                    sha256(UUID(epoch).bytes).hexdigest()
                    if isinstance(epoch, str)
                    else None
                )
            except ValueError:
                result["epoch_ref"] = None
        if "feedback" in result:
            result["feedback"] = _feedback(result["feedback"])
        if "inputs" in result:
            result["inputs"] = _inputs(result["inputs"])
        if "result" in result:
            result["result"] = _result(result["result"])
            public = payload.get("public_reasons")
            if isinstance(public, list) and public:
                result["result"]["explanations"] = [
                    {
                        "rule_id": row["rule_id"],
                        "message": row["message"],
                        "resources": [
                            resource
                            for resource in row.get("resources", [])
                            if isinstance(resource, str)
                            and resource in result["result"]["desired"]
                        ],
                    }
                    for row in public[:32]
                    if isinstance(row, dict)
                    and isinstance(row.get("rule_id"), str)
                    and isinstance(row.get("message"), str)
                    and len(row["message"]) <= 400
                    and isinstance(row.get("resources", []), list)
                ]
        if "action" in result:
            result["action"] = {"service": _record(result["action"]).get("service")}
        if isinstance(result.get("origin_reasons"), list):
            result["origin_reasons"] = [
                code
                for code in result["origin_reasons"][:8]
                if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code)
            ]
    if not include_ids:
        for key in (
            "bindings",
            "binding_ref",
            "context_id",
            "attempt_id",
            "registry_revision",
        ):
            result.pop(key, None)
    elif "bindings" in result:
        result["bindings"] = {
            key: value
            for key, value in _record(result["bindings"]).items()
            if value is None
            or (isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value))
        }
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
    only_changes = isinstance(query, History) and query.only_changes
    if only_changes and name != "entscheidungen":
        raise ValueError("Change filtering applies to decisions")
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
        query.model_dump(
            mode="json", exclude={"before", "limit", "only_changes", "include_ids"}
        )
        | {"kind": kind}
    )
    if name == "warum":
        decisions = await runtime.store.journal(1, filters=filters)
        if not decisions:
            return {"decision": None, "trace": [], "device_effect": "not_verified"}
        decision = _project(name, decisions[0], query.include_ids)
        correlation = decision["payload"].get("correlation_id")
        related = []
        if correlation:
            related = await runtime.store.journal(
                query.limit + 1,
                query.before,
                filters=JournalFilter(
                    plugin=decision["plugin"], correlation_id=correlation
                ),
            )
        return redact(
            {
                "decision": decision,
                "trace": [
                    _project(name, item, query.include_ids)
                    for item in related[: query.limit]
                    if item["kind"] != "decision"
                ],
                "next_before": related[query.limit - 1]["id"]
                if len(related) > query.limit
                else None,
                "device_effect": "not_verified",
            }
        )
    size = min(50, query.limit * 4) if only_changes else query.limit
    rows = await runtime.store.journal(size + 1, query.before, filters=filters)
    entries: list[dict[str, Any]] = []
    previous: dict[str, Any] = {}
    scanned = 0
    for row in rows[:size]:
        if len(entries) >= query.limit:
            break
        scanned += 1
        item = _project(name, row, query.include_ids)
        summary = item["payload"].get("result")
        if only_changes and summary is not None:
            if previous.get(item["plugin"]) == summary:
                continue
            previous[item["plugin"]] = summary
        entries.append(item)
    return redact(
        {
            "entries": entries,
            "next_before": rows[scanned - 1]["id"] if len(rows) > scanned else None,
            "device_effect": "not_verified",
        }
    )
