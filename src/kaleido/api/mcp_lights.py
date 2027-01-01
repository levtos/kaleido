"""MCP manual lamp control, through the owning module and host dispatcher."""

import asyncio
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Literal

from jsonschema import Draft202012Validator
from pydantic import field_validator

from kaleido.core.dashboard import DashboardRecord
from kaleido.core.manual_light import MCP_ACTION_PREFIX, MCP_MANUAL
from kaleido.core.runtime import OPEN_EVENTS, Runtime
from kaleido.ports.journal import Correlation, JournalFilter, PluginId, Resource
from kaleido_sdk import Document, Event, Execution, PluginState


class Lamps(DashboardRecord):
    plugin: PluginId


class LampRequest(Lamps):
    epoch: Correlation
    request_id: Correlation


class ToggleLamp(LampRequest):
    resource: Resource
    on: bool
    explicit_user_request: Literal[True]

    @field_validator("explicit_user_request", mode="before")
    @classmethod
    def require_true(cls, value: object) -> object:
        if value is not True:
            raise ValueError("An explicit request is required")
        return value


TOOLS: dict[str, tuple[type[Lamps], str, bool]] = {
    "lampen": (
        Lamps,
        "List lamps the module can operate by hand and their current request epoch.",
        True,
    ),
    "licht_schalten": (
        ToggleLamp,
        "Switch a lamp by hand on Benni's explicit request. Preserve this request ID and check the receipt before considering another action.",
        False,
    ),
    "licht_auftrag": (
        LampRequest,
        "Read the recorded receipt for a lamp request. This never repeats the action.",
        True,
    ),
}


async def light_status(runtime: Runtime, query: LampRequest) -> Document:
    key = MCP_ACTION_PREFIX + query.request_id
    receipt = await runtime.store.event_status(query.plugin, query.epoch, key)
    if not receipt or receipt[0].kind != MCP_MANUAL:
        return {
            "status": "unklar",
            "reason": "Für diesen Auftrag ist kein Ergebnis verfügbar.",
        }
    event, state, correlation = receipt
    if state == "discarded":
        return {"status": "abgelehnt", "reason": "Das Modul hat den Auftrag verworfen."}
    resource = event.payload.get("resource")
    if correlation and isinstance(resource, str):
        entries = await runtime.store.journal(
            20,
            filters=JournalFilter(
                plugin=query.plugin,
                kind="feedback",
                resource=resource,
                correlation_id=correlation,
            ),
        )
        for entry in entries:
            data = entry.get("payload")
            if (
                isinstance(data, dict)
                and data.get("action_id") == key
                and data.get("actor") == "mcp"
            ):
                outcome = data.get("execution")
                if not isinstance(outcome, str) or outcome not in Execution:
                    break
                return {
                    "status": "gesendet"
                    if outcome == Execution.SENT
                    else "unklar"
                    if outcome == Execution.UNKNOWN
                    else "abgelehnt",
                    "outcome": str(outcome),
                    "journal_id": entry["id"],
                    "correlation_id": correlation,
                }
    if state == "processed" and correlation:
        decisions = await runtime.store.journal(
            1,
            filters=JournalFilter(
                plugin=query.plugin, kind="decision", correlation_id=correlation
            ),
        )
        if decisions:
            decision = decisions[0]
            payload = decision.get("payload")
            evaluated = payload.get("result") if isinstance(payload, dict) else None
            actions = evaluated.get("once") if isinstance(evaluated, dict) else None
            if not isinstance(actions, list):
                actions = []
            if not any(
                isinstance(action, dict) and action.get("id") == key
                for action in actions
            ):
                return {
                    "status": "abgelehnt",
                    "reason": "Das Modul hat diese Handbedienung nicht freigegeben.",
                    "journal_id": decision["id"],
                    "correlation_id": correlation,
                }
    return {
        "status": "unklar",
        "correlation_id": correlation,
        "reason": "Die Ausführung ist noch nicht bestätigt. Prüfe den Auftrag anhand derselben Kennung.",
    }


async def submit(runtime: Runtime, query: ToggleLamp) -> Document | None:
    key = MCP_ACTION_PREFIX + query.request_id
    resource = query.resource
    payload: Document = {"resource": resource, "on": query.on}
    async with runtime.mcp_action_lock:
        if not runtime.mcp_actions or runtime.closing:
            return {
                "status": "abgelehnt",
                "reason": "Die Freigabe für KI-Aktionen ist ausgeschaltet.",
            }
        prior = await runtime.store.event_status(query.plugin, query.epoch, key)
        if prior:
            if prior[0].kind != MCP_MANUAL or prior[0].payload != payload:
                return {
                    "status": "abgelehnt",
                    "reason": "Diese Auftragskennung gehört zu einer anderen Aktion.",
                }
            return None
        slot = runtime.slots.get(query.plugin)
        if slot is None:
            return {"status": "abgelehnt", "reason": "Das zuständige Modul fehlt."}
        async with slot.evaluation_lock, slot.intake:
            publication = runtime.publication
            spec = slot.plugin.manifest.events.get(MCP_MANUAL)
            if (
                slot is not runtime.slots.get(query.plugin)
                or spec is None
                or spec.prisma is not None
                or query.epoch != slot.event_epoch
                or publication is None
                or not runtime.prisma_ready()
                or slot.status != PluginState.ACTIVE
                or not runtime.enabled
                or not runtime.ha.ready
            ):
                return {
                    "status": "abgelehnt",
                    "reason": "Das Modul oder der Sendeweg ist gerade nicht bereit. Prüfe die Lampenliste.",
                }
            entity = runtime._targets(slot, publication).get(resource)
            permission = runtime._permission(f"kaleido:{query.plugin}", entity).get(
                "permission"
            )
            service = "light.turn_on" if query.on else "light.turn_off"
            if (
                not entity
                or not entity.startswith("light.")
                or service not in slot.effective.resources.get(resource, ())
                or resource not in slot.channels
                or permission not in ("granted", "only_on")
                or (permission == "only_on" and not query.on)
                or runtime._conflicts(slot, entity)
            ):
                return {
                    "status": "abgelehnt",
                    "reason": "Für diese Lampe oder Aktion fehlt die Schaltberechtigung.",
                }
            if len(slot.events) >= OPEN_EVENTS or resource in slot.uncertain:
                return {
                    "status": "abgelehnt",
                    "reason": "Die Lampe wartet auf eine eindeutige Rückmeldung.",
                }
            if not Draft202012Validator(spec.payload_schema).is_valid(payload):
                return {
                    "status": "abgelehnt",
                    "reason": "Das Modul lehnt diese Bedienung ab.",
                }
            now = datetime.now(UTC)
            number = slot.sequence + 1
            event = Event(
                source="view",
                stream=query.plugin,
                epoch=query.epoch,
                sequence=number,
                order=number,
                event_id=key,
                kind=MCP_MANUAL,
                payload=payload,
                occurred_at=now,
                valid_until=now + timedelta(seconds=min(15, spec.ttl_seconds)),
            )
            if await runtime.store.accept_event(query.plugin, query.epoch, event):
                if slot.event_epoch != query.epoch or slot.status != PluginState.ACTIVE:
                    await runtime.store.close_events(query.plugin, slot.event_epoch)
                    return {
                        "status": "abgelehnt",
                        "reason": "Das Modul wurde während des Auftrags neu geladen.",
                    }
                slot.sequence = number
                slot.events.append(event)
                slot.offer("view_event")
    return None


async def light_tool(
    runtime: Runtime, name: str, arguments: dict[str, object]
) -> Document:
    model, _, _ = TOOLS[name]
    query = model.model_validate(arguments)
    if isinstance(query, ToggleLamp):
        denied = await submit(runtime, query)
        if denied:
            return denied
        deadline = monotonic() + 2.5
        while True:
            result = await light_status(runtime, query)
            if (
                result.get("status") != "unklar"
                or result.get("journal_id")
                or monotonic() >= deadline
            ):
                return {"request_id": query.request_id, "epoch": query.epoch, **result}
            await asyncio.sleep(0.15)
    if isinstance(query, LampRequest):
        return {
            "request_id": query.request_id,
            "epoch": query.epoch,
            **await light_status(runtime, query),
        }
    slot = runtime.slots.get(query.plugin)
    publication = runtime.publication
    if (
        slot is None
        or publication is None
        or MCP_MANUAL not in slot.plugin.manifest.events
        or not runtime.prisma_ready()
    ):
        return {"lamps": []}
    choices: list[Document] = []
    for resource, entity in runtime._targets(slot, publication).items():
        if (
            entity is None
            or not entity.startswith("light.")
            or resource not in slot.channels
        ):
            continue
        permission = runtime._permission(f"kaleido:{query.plugin}", entity).get(
            "permission"
        )
        if permission in ("granted", "only_on"):
            choices.append(
                {
                    "resource": resource,
                    "may_turn_off": permission == "granted"
                    and "light.turn_off" in slot.effective.resources.get(resource, ()),
                }
            )
    return {"epoch": slot.event_epoch, "lamps": [dict(choice) for choice in choices]}
