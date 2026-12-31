"""Home Assistant transport and action catalogue, adapted from Prisma."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import aiohttp

from kaleido.adapters.colors import ColorFeed, ColorSwitch, color_switches
from kaleido.adapters.direct import permitted, rejection
from kaleido.ports.interfaces import Receipt, Registration
from kaleido_sdk import Action, Execution, Origin

log = logging.getLogger(__name__)
PENDING_LIMIT = 16
KNOWN_REASONS = {
    "producer_not_allowed",
    "context_conflict",
    "context_epoch_conflict",
    "context_expired",
    "disconnected",
    "unsupported_protocol",
    "busy",
    "storage_unavailable",
    "timeout",
}


class Unavailable(Exception):
    pass


def display_names(states) -> dict[str, str]:
    return {
        row["entity_id"]: name
        for row in states
        if isinstance(name := (row.get("attributes") or {}).get("friendly_name"), str)
    }


def context_service(schema: object) -> bool:
    fields = schema.get("fields") if isinstance(schema, dict) else None
    expected = {"context_id": "text", "producer_id": "text", "lifetime_s": "number"}
    if not isinstance(fields, dict) or not fields.keys() >= expected.keys():
        return False
    for name, spec in fields.items():
        if not isinstance(spec, dict):
            return False
        if name not in expected and spec.get("required"):
            return False
        selector = spec.get("selector")
        if (
            name in expected
            and selector is not None
            and (not isinstance(selector, dict) or expected[name] not in selector)
        ):
            return False
    return True


class HomeAssistantSocket:
    def __init__(
        self,
        url: str,
        token: str,
        test_entity: str | None,
        *,
        targets: dict[str, str | None] | None = None,
    ) -> None:
        self.ha_connection = ""
        self.colors: ColorFeed | None = None
        self.color_targets: dict[str, ColorSwitch] = {}
        self.color_registry_dirty = True
        self.switch_states: dict[str, tuple[str, str | None] | None] = {}
        self.observed_targets: dict[str, tuple[bool, datetime] | None] = {}
        self.targets = targets or {}
        self.rejections: dict[str, str] = {}
        self.verified: set[str] = set()
        self.device_ids: set[str] = set()
        self.identities: dict[str, tuple[str, str, str]] = {}
        self.url = url
        self.token = token
        self.test_entity = test_entity
        self.socket: aiohttp.ClientWebSocketResponse | None = None
        self.pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self.sequence = 0
        self.generation = 0
        self.ready = False
        self.catalog: dict[str, str] = {}
        # Display names for the interface only; nothing is decided by them.
        self.names: dict[str, str] = {}
        self.changed: set[str] = set()
        self.removed: set[str] = set()
        self.identity: tuple[str, str] | None = None
        self.direct = False
        self.groups: dict[str, frozenset[str]] = {}
        self.catalog_dirty = asyncio.Event()
        self.on_ready: Callable[[], None] = lambda: None

    def members(self, entity: str) -> frozenset[str] | None:
        if entity in self.groups:
            return self.groups[entity]
        if entity.split(".", 1)[0] in {"group", "script", "scene", "automation"}:
            return None
        return frozenset({entity})

    def confirms(self, entity: str, power: bool, at: datetime) -> bool:
        observed = self.observed_targets.get(entity)
        return bool(
            self.ready
            and entity in self.verified
            and observed
            and observed[0] == power
            and observed[1] <= at
        )

    @staticmethod
    def _seen_target(row: Any) -> tuple[bool, datetime] | None:
        if not isinstance(row, dict) or row.get("state") not in ("on", "off"):
            return None
        try:
            at = datetime.fromisoformat(row["last_updated"])
        except KeyError, TypeError, ValueError:
            return None
        return (row["state"] == "on", at) if at.tzinfo else None

    def permits(self, action: Action, entity: str | None) -> bool:
        return bool(
            entity
            and self.targets.get(entity)
            and entity in self.verified
            and permitted(action, entity)
        )

    def allows(self, service: str, entity: str | None) -> bool:
        if not self.ready or service not in self.catalog or service in self.changed:
            return False
        if self.targets:
            return bool(
                entity
                and entity in self.verified
                and permitted(Action(service=service), entity)
            )
        # E0 sends only direct actions on the configured, registry-verified fixture.
        # The catalogue is descriptive. It cannot prove the effects of arbitrary services.
        if not self.direct or not entity or entity != self.test_entity:
            return False
        domain = entity.split(".", 1)[0]
        return service in {f"{domain}.turn_on", f"{domain}.turn_off"}

    async def run(self) -> None:
        delay = 1.0
        async with aiohttp.ClientSession() as session:
            while True:
                try:
                    async with session.ws_connect(
                        self.url, heartbeat=30, max_msg_size=16 * 1024 * 1024
                    ) as ws:
                        async with asyncio.timeout(10):
                            if (await ws.receive_json()).get("type") != "auth_required":
                                raise Unavailable
                            await ws.send_json(
                                {"type": "auth", "access_token": self.token}
                            )
                            if (await ws.receive_json()).get("type") != "auth_ok":
                                log.warning("Home Assistant authentication rejected")
                                return
                        self.socket = ws
                        reader = asyncio.create_task(self._read(ws))
                        refresh: asyncio.Task[None] | None = None
                        try:
                            await self._initialize()
                            refresh = asyncio.create_task(self._watch_catalog())
                            delay = 1
                            await reader
                        finally:
                            self._offline()
                            reader.cancel()
                            if refresh is not None:
                                refresh.cancel()
                            await asyncio.gather(
                                reader,
                                *([refresh] if refresh else []),
                                return_exceptions=True,
                            )
                except (
                    aiohttp.ClientError,
                    TimeoutError,
                    ValueError,
                    Unavailable,
                    OSError,
                ):
                    log.warning("Home Assistant connection unavailable")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    def _offline(self) -> None:
        if self.colors:
            self.colors.offline()
        self.color_targets.clear()
        self.color_registry_dirty = True
        self.switch_states.clear()
        self.observed_targets.clear()
        self.ready = False
        self.generation += 1
        self.socket = None
        for future in self.pending.values():
            if not future.done():
                future.set_exception(Unavailable())

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        try:
            async for message in ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    break
                data = message.json()
                if not isinstance(data, dict):
                    continue
                if data.get("type") == "event":
                    event = data.get("event") or {}
                    if (
                        event.get("event_type") == "device_registry_updated"
                        and self.device_ids
                        and (event.get("data") or {}).get("device_id")
                        not in self.device_ids
                    ):
                        continue
                    if event.get("event_type") in {
                        "state_changed",
                        "entity_registry_updated",
                    }:
                        details = event.get("data") or {}
                        if (
                            event["event_type"] == "state_changed"
                            and details.get("entity_id") in self.targets
                        ):
                            self.observed_targets[details["entity_id"]] = (
                                self._seen_target(details.get("new_state"))
                            )
                        if self.colors and event["event_type"] == "state_changed":
                            entity = details.get("entity_id")
                            if isinstance(entity, str) and entity.startswith("switch."):
                                self.switch_states[entity] = self._switch_state(
                                    details.get("new_state")
                                )
                        if (
                            self.colors
                            and event["event_type"] == "state_changed"
                            and str(details.get("entity_id")).startswith("sensor.")
                        ):
                            self.colors.update(
                                details["entity_id"], details.get("new_state")
                            )
                            continue
                        color_registry = self.colors and (
                            event["event_type"] == "entity_registry_updated"
                            and (details.get("entity_id") or "").startswith(
                                ("sensor.", "switch.")
                            )
                        )
                        if color_registry:
                            self.color_targets.clear()
                            self.color_registry_dirty = True
                        if not any(
                            key and (key == self.test_entity or key in self.targets)
                            for key in (
                                details.get("entity_id"),
                                details.get("old_entity_id"),
                            )
                        ):
                            continue
                        # Ordinary state transitions must not invalidate an in-flight call.
                        state = details.get("new_state")
                        if (
                            event["event_type"] == "state_changed"
                            and isinstance(state, dict)
                            and state.get("state") in {"on", "off"}
                            and (details.get("old_state") or {}).get("state")
                            in {"on", "off"}
                            and "entity_id" not in (state.get("attributes") or {})
                        ):
                            continue
                    self.verified.clear()
                    self.direct = False
                    self.ready = False
                    self.generation += 1
                    self.catalog_dirty.set()
                if data.get("type") == "result" and isinstance(
                    sequence := data.get("id"), int
                ):
                    future = self.pending.get(sequence)
                    if future is not None and not future.done():
                        future.set_result(data)
        finally:
            self._offline()

    async def _request(
        self,
        command: dict[str, Any],
        valid: Callable[[], bool] = lambda: True,
        timing: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        socket = self.socket
        if (
            socket is None
            or socket.closed
            or len(self.pending) >= PENDING_LIMIT
            or not valid()
        ):
            return None
        self.sequence += 1
        sequence = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[sequence] = future
        try:
            async with asyncio.timeout(5):
                await socket.send_json({"id": sequence, **command})
                if timing is not None:
                    timing["sent_at"] = datetime.now(UTC).isoformat()
                return await future
        finally:
            self.pending.pop(sequence, None)
            if future.done() and not future.cancelled():
                future.exception()

    async def _required(self, command: dict[str, Any]) -> Any:
        result = await self._request(command)
        if result is None or result.get("success") is not True:
            raise Unavailable
        return result.get("result")

    async def _initialize(self) -> None:
        self.catalog_dirty.clear()
        events = ["service_registered", "service_removed"]
        if self.targets:
            events.append("device_registry_updated")
        if self.test_entity or self.targets or self.colors:
            events.extend(("entity_registry_updated", "state_changed"))
        for event in events:
            await self._required({"type": "subscribe_events", "event_type": event})
        await self._required({"type": "get_config"})
        await self._refresh()

    async def _states(self) -> list[dict[str, Any]]:
        states = await self._required({"type": "get_states"})
        if self.colors:
            self.colors.seed(states)
            for row in states:
                if row["entity_id"].startswith("switch."):
                    self.switch_states.setdefault(
                        row["entity_id"], self._switch_state(row)
                    )
        return states

    @staticmethod
    def _switch_state(row: Any) -> tuple[str, str | None] | None:
        if not isinstance(row, dict) or row.get("state") not in ("on", "off"):
            return None
        context = (row.get("context") or {}).get("id")
        return row["state"], context if isinstance(context, str) else None

    async def _verify_target(self) -> bool:
        if not self.test_entity:
            # Selection lists show these names before any authority exists.
            self.names = display_names(await self._states())
            return False
        generation = self.generation
        states = await self._states()
        self.names = display_names(states)
        groups = {}
        present = False
        for state in states:
            attrs = state.get("attributes") or {}
            members = attrs.get("entity_id")
            if isinstance(members, list) and all(
                isinstance(item, str) for item in members
            ):
                groups[state["entity_id"]] = frozenset(members)
            if state.get("entity_id") == self.test_entity:
                present = "entity_id" not in attrs and state.get("state") in {
                    "on",
                    "off",
                }
        entry = await self._request(
            {"type": "config/entity_registry/get", "entity_id": self.test_entity}
        )
        if generation != self.generation:
            return False
        self.groups = groups
        registry = (
            entry.get("result") if entry and entry.get("success") is True else None
        )
        if (
            not isinstance(registry, dict)
            or not present
            or not self.test_entity.startswith("switch.")
        ):
            return False
        identity = registry.get("id"), registry.get("unique_id")
        if (
            registry.get("entity_id") != self.test_entity
            or registry.get("platform") != "mqtt"
            or registry.get("disabled_by") is not None
            or not all(isinstance(v, str) and v for v in identity)
        ):
            return False
        if self.identity is None:
            self.identity = (str(identity[0]), str(identity[1]))
        return self.identity == identity

    async def registry_pin(self, entity: str) -> str:
        """Only pin a present, verifiable physical channel."""
        generation = self.generation
        if not self.ready:
            raise Unavailable
        entry = await self._required(
            {"type": "config/entity_registry/get", "entity_id": entity}
        )
        devices = await self._required({"type": "config/device_registry/list"})
        device: dict[str, Any] = next(
            (d for d in devices if d["id"] == entry.get("device_id")), {}
        )
        state = next((s for s in await self._states() if s["entity_id"] == entity), {})
        pin = entry.get("id")
        if not isinstance(pin, str) or rejection(entity, pin, entry, device, state):
            raise Unavailable
        if not self.ready or generation != self.generation:
            raise Unavailable
        return pin

    async def update_pins(self, pins: dict[str, str | None]) -> None:
        # Invalidate outstanding calls before resubscribing to registry changes.
        self.ready = self.direct = False
        self.generation += 1
        self.verified.clear()
        self.test_entity = next(iter(pins), None) if not any(pins.values()) else None
        self.targets = pins if any(pins.values()) else {}
        if self.socket:
            await self.socket.close()

    async def _verify_channels(self) -> None:
        generation = self.generation
        self.observed_targets.clear()
        states = {row["entity_id"]: row for row in await self._states()}
        self.names = display_names(states.values())
        devices = {
            row["id"]: row
            for row in await self._required({"type": "config/device_registry/list"})
        }
        verified = set()
        device_ids = set()
        errors = {}
        groups = {}
        for entity, pin in self.targets.items():
            state = states.get(entity, {})
            self.observed_targets.setdefault(entity, self._seen_target(state))
            members = (state.get("attributes") or {}).get("entity_id")
            if isinstance(members, list) and all(isinstance(m, str) for m in members):
                groups[entity] = frozenset(members)
            reply = await self._request(
                {"type": "config/entity_registry/get", "entity_id": entity}
            )
            entry = (
                reply.get("result") if reply and reply.get("success") is True else None
            )
            if not isinstance(entry, dict):
                entry = {}
            device = devices.get(entry.get("device_id"), {})
            if entry.get("device_id"):
                device_ids.add(entry["device_id"])
            reason = rejection(entity, pin or "", entry, device, state)
            if reason:
                errors[entity] = reason
                continue
            identity = (entry["unique_id"], entry["device_id"], entry["platform"])
            if self.identities.setdefault(entity, identity) != identity:
                errors[entity] = "Die Identität des Kanals hat sich geändert."
                continue
            verified.add(entity)
        if generation == self.generation:
            self.device_ids = device_ids
            self.verified, self.groups, self.rejections = verified, groups, errors

    async def _refresh(self) -> None:
        if self.targets:
            await self._verify_channels()
        else:
            self.direct = await self._verify_target()
        services = await self._required({"type": "get_services"})
        current = {
            f"{domain}.{service}": json.dumps(schema, sort_keys=True)
            for domain, entries in services.items()
            for service, schema in entries.items()
        }
        self.changed.update(
            key
            for key in current.keys() & self.catalog.keys()
            if current[key] != self.catalog[key]
        )
        self.changed.update(self.removed & current.keys())
        self.removed.update(self.catalog.keys() - current.keys())
        self.catalog = current
        self.ready = self.socket is not None and not self.catalog_dirty.is_set()
        if self.ready:
            self.on_ready()

    async def refresh_color_targets(self) -> None:
        self.color_registry_dirty = False
        try:
            entries = await self._required({"type": "config/entity_registry/list"})
        except TimeoutError, Unavailable, aiohttp.ClientError, OSError:
            self.color_registry_dirty = True
            return
        if self.ready and not self.color_registry_dirty and isinstance(entries, list):
            self.color_targets = color_switches(entries)

    async def call_color_switch(
        self, grid: str, target: ColorSwitch, on: bool, valid: Callable[[], bool]
    ) -> Receipt:
        service = "turn_on" if on else "turn_off"
        action = f"switch.{service}"
        try:
            reply = await self._request(
                {
                    "type": "call_service",
                    "domain": "switch",
                    "service": service,
                    "target": {"entity_id": target.entity},
                },
                lambda: (
                    self.ready
                    and action in self.catalog
                    and action not in self.changed
                    and self.color_targets.get(grid) == target
                    and valid()
                ),
            )
        except TimeoutError, Unavailable, aiohttp.ClientError, OSError:
            return Receipt(Execution.UNKNOWN)
        if reply is None:
            return Receipt(Execution.SUPPRESSED)
        if reply.get("success") is not True:
            return Receipt(Execution.REJECTED)
        details = reply.get("result") or {}
        context = (details.get("context") or {}).get("id")
        return Receipt(
            Execution.SENT, context_id=context if isinstance(context, str) else None
        )

    async def _watch_catalog(self) -> None:
        while self.socket is not None:
            await self.catalog_dirty.wait()
            await asyncio.sleep(0.25)
            self.catalog_dirty.clear()
            try:
                await self._refresh()
            except TimeoutError, Unavailable, aiohttp.ClientError, OSError:
                # If the catalogue is uncertain, stop sending on this connection.
                self.ready = False
                log.warning("Home Assistant catalogue refresh unavailable")

    async def call(
        self, action: Action, entity: str | None, valid: Callable[[], bool]
    ) -> Receipt:
        # Recheck the transport's own verified effect profile even for a
        # direct caller. The core separately enforces ownership and F1.
        if (
            (action.data and not self.permits(action, entity))
            or action.service_only
            or not self.allows(action.service, entity)
        ):
            return Receipt(Execution.REJECTED, "Unverified action or recipient")
        domain, service = action.service.split(".")
        command: dict[str, Any] = {
            "type": "call_service",
            "domain": domain,
            "service": service,
            "service_data": json.loads(json.dumps(action.data, allow_nan=False)),
        }
        if entity is not None:
            command["target"] = {"entity_id": entity}
        timing: dict[str, str] = {}
        try:
            if not valid():
                return Receipt(Execution.SUPPRESSED, "Dispatch no longer current")
            if (
                not self.targets
                and self.socket is not None
                and not await self._verify_target()
            ):
                self.direct = False
                return Receipt(Execution.SUPPRESSED, "Target verification failed")
        except (
            TimeoutError,
            Unavailable,
            aiohttp.ClientError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ):
            self.direct = False
            return Receipt(Execution.SUPPRESSED, "Target verification unavailable")
        try:
            result = await self._request(
                command, lambda: valid() and self.allows(action.service, entity), timing
            )
        except TimeoutError, Unavailable, aiohttp.ClientError, OSError:
            return Receipt(
                Execution.UNKNOWN, "No Home Assistant acknowledgement", **timing
            )
        if result is None:
            return Receipt(
                Execution.SUPPRESSED, "Dispatch no longer current or available"
            )
        if isinstance(result.get("success"), bool):
            timing["acknowledged_at"] = datetime.now(UTC).isoformat()
        if result.get("success") is False:
            return Receipt(
                Execution.REJECTED, "Home Assistant rejected the action", **timing
            )
        if result.get("success") is not True:
            return Receipt(
                Execution.UNKNOWN, "Invalid Home Assistant acknowledgement", **timing
            )
        details = result.get("result")
        context_data = details.get("context") if isinstance(details, dict) else None
        context = context_data.get("id") if isinstance(context_data, dict) else None
        return Receipt(
            Execution.SENT,
            context_id=context if isinstance(context, str) else None,
            **timing,
        )

    async def register(
        self, context_id: str, producer_id: str, lifetime_s: int
    ) -> Registration:
        # Use the current HA catalogue. Never replay a registration after an
        # uncertain acknowledgement, even if the integration changes meanwhile.
        matches = [
            key.split(".")[0]
            for key, schema in self.catalog.items()
            if key.endswith(".register_context") and context_service(json.loads(schema))
        ]
        domain = (
            (self.ha_connection if self.ha_connection in matches else None)
            if self.ha_connection
            else (matches[0] if len(matches) == 1 else None)
        )
        if domain is None:
            return Registration(Origin.UNKNOWN, ("Transport unavailable",))
        try:
            result = await self._request(
                {
                    "type": "call_service",
                    "domain": domain,
                    "service": "register_context",
                    "return_response": True,
                    "service_data": {
                        "context_id": context_id,
                        "producer_id": producer_id,
                        "lifetime_s": lifetime_s,
                    },
                }
            )
        except TimeoutError, Unavailable, aiohttp.ClientError, OSError:
            return Registration(Origin.UNKNOWN, ("No acknowledgement",))
        if result is None:
            return Registration(Origin.UNKNOWN, ("Transport unavailable",))
        if result.get("success") is False:
            return Registration(
                Origin.REJECTED, ("Home Assistant rejected registration",)
            )
        if result.get("success") is not True:
            return Registration(Origin.UNKNOWN, ("Invalid acknowledgement",))
        details = result.get("result")
        response = details.get("response") if isinstance(details, dict) else None
        if not isinstance(response, dict) or response.get("status") not in set(Origin):
            return Registration(Origin.UNKNOWN, ("Unknown registration response",))
        raw = response.get("reasons", [response.get("reason")])
        reasons = (
            tuple(
                reason
                for reason in raw
                if isinstance(reason, str) and reason in KNOWN_REASONS
            )
            if isinstance(raw, list)
            else ()
        )
        return Registration(Origin(response["status"]), reasons)
