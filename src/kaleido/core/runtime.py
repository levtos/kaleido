from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import uuid4

from jsonschema import Draft202012Validator

from kaleido import VERSION
from kaleido.core import links
from kaleido.core.authority import Authority
from kaleido.core.dashboard import Dashboards
from kaleido.core.manual_light import MCP_ACTION_PREFIX, MCP_MANUAL
from kaleido.core.outbox import DispatchRate, Order, Outbox
from kaleido.core.plugins import Plugin, mark_working
from kaleido.core.settings import SettingsConflict, configuration_for
from kaleido.core.work_process import FRAME_LIMIT, Request, Worker
from kaleido.ports.interfaces import (
    Arrival,
    Channel,
    Device,
    HomeAssistant,
    Publication,
    Receipt,
    Resolver,
    SettingsStore,
    Storage,
)
from kaleido_sdk import (
    SDK_VERSION,
    Action,
    ColorGrid,
    ColorSample,
    Context,
    DashboardReading,
    Desired,
    Document,
    Evaluation,
    Event,
    Execution,
    Feedback,
    FieldValue,
    Guard,
    Manifest,
    Once,
    Origin,
    PluginState,
    PrismaEvent,
    Resource,
    selections,
    validate_result,
)

log = logging.getLogger(__name__)
OPEN_EVENTS = 64


class ActivationChanged(ValueError):
    """The activation transaction lost its confirmed inputs."""


class ClaimConflict(ValueError):
    """An effect overlaps another target."""


@dataclass
class Slot:
    plugin: Plugin
    state: Document
    status: PluginState = PluginState.SETUP
    worker: Worker | None = None
    task: asyncio.Task[None] | None = None
    auto_task: asyncio.Task[None] | None = None
    link_revision: int = 0
    choices: dict[str, str] = field(default_factory=dict, repr=False)
    settings_revision: int = 0
    evaluation_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    generation: int = 0
    operator_revision: int = 0
    restore_failed: bool = False
    cause: str = "startup"
    desired: dict[str, Desired] = field(default_factory=dict)
    feedback: list[Feedback] = field(default_factory=list)
    dispatched: dict[str, str] = field(default_factory=dict)
    last_feedback: dict[str, Feedback] = field(default_factory=dict)
    uncertain: set[str] = field(default_factory=set)
    last_decision: str | None = None
    correlation: str = ""
    timer: asyncio.TimerHandle | None = None
    faults: int = 0
    startup_fallback: tuple[Plugin, dict[str, str]] | None = None
    started: asyncio.Event = field(default_factory=asyncio.Event)
    # Compare against the last confirmed mapping, even across a resync gap.
    bindings: dict[str, str | None] = field(default_factory=dict)
    # Prisma's lamp revision and the last known binding of every channel. The
    # reference survives a closed channel, so an unchanged target keeps its events.
    revisions: dict[str, str] = field(default_factory=dict)
    references: dict[str, str] = field(default_factory=dict)
    outbox: Outbox = field(default_factory=Outbox)
    guards: dict[str, Guard] = field(default_factory=dict)
    restart_actions: dict[str, Action] = field(default_factory=dict)
    restart_protected: set[str] = field(default_factory=set)
    baselines: dict[str, str] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    event_epoch: str = field(default_factory=lambda: uuid4().hex)
    sequence: int = 0
    closed_epoch: str = ""
    grids: dict[str, ColorGrid] = field(default_factory=dict, repr=False)
    color_demand: tuple[str, ...] = ()
    latest: Document | None = None
    dashboard_readings: dict[str, DashboardReading] = field(default_factory=dict)
    # Views and Prisma share one order. The lock keeps it free of gaps and races.
    intake: asyncio.Lock = field(default_factory=asyncio.Lock)
    activation: str = ""
    received: dict[tuple[str, str], int] = field(default_factory=dict)

    def reset(self) -> None:
        self.outbox.invalidate()
        self.event_epoch = uuid4().hex
        self.sequence = 0
        self.events.clear()
        self.desired = {}
        self.color_demand = ()
        self.dispatched.clear()
        self.latest = None
        self.dashboard_readings.clear()
        self.last_decision = None

    channels: dict[str, Resource] = field(default_factory=dict)

    @property
    def effective(self) -> Manifest:
        m = self.plugin.manifest
        rights = {
            **m.resources,
            **{
                r: t.services
                for r, t in selections(m, self.plugin.configuration).items()
            },
        }
        return m.model_copy(update={"resources": rights})

    binding_epoch: dict[str, int] = field(default_factory=dict)

    def offer(self, cause: str) -> None:
        if cause not in {
            "color",
            "prisma_publication",
            "deadline",
            "view_event",
            "prisma_event",
            "event_gap",
        }:
            self.generation += 1
        self.cause = cause
        self.wakeup.set()


def public_reasons(manifest: Manifest, result: Evaluation) -> list[Document]:
    """Only publish exact catalog matches, restricted to current target names."""
    grouped: dict[tuple[str, str], set[str]] = {}
    catalog = manifest.mcp_reason_messages
    for reason in result.reasons:
        need = reason.need if isinstance(reason.need, dict) else {}
        if reason.message in catalog.get(reason.rule_id, ()):
            names = need.get("lamps")
            group = grouped.setdefault((reason.rule_id, reason.message), set())
            if isinstance(names, list):
                group.update(key for key in result.desired if key in names)
        links = need.get("resource_reasons")
        if not isinstance(links, dict):
            continue
        for key in result.desired:
            row = links.get(key)
            if not isinstance(row, dict):
                continue
            rule, message = row.get("rule"), row.get("message")
            if (
                isinstance(rule, str)
                and isinstance(message, str)
                and message in catalog.get(rule, ())
            ):
                grouped.setdefault((rule, message), set()).add(key)
    return [
        {"rule_id": rule, "message": message, "resources": [*sorted(names)]}
        for (rule, message), names in grouped.items()
    ]


def _valid(schema: Document, payloads: list[Document]) -> list[bool]:
    try:
        validator = Draft202012Validator(schema)
        return [validator.is_valid(payload) for payload in payloads]
    except Exception:
        # An unusable schema is this plugin's problem and must not stop the others.
        return [False] * len(payloads)


class StaleEvaluation(Exception):
    """Rollback only the superseded evaluation, without restarting a healthy worker."""


class Runtime:
    def __init__(
        self,
        store: Storage,
        ha: HomeAssistant,
        resolver: Resolver,
        prisma_ready: Callable[[], bool],
        authority: Authority,
        *,
        settings: SettingsStore | None = None,
        dashboards: Dashboards | None = None,
        dispatch_min_interval_ms: int = 300,
        dispatch_max_per_second: int = 20,
    ) -> None:
        self.store = store
        self.settings = settings
        self.dashboards = dashboards
        self.ha = ha
        self.resolver = resolver
        self.prisma_ready = prisma_ready
        self.authority = authority
        self.enabled = False
        self.closing = False
        self.started_at = datetime.now(UTC)
        self.previews: dict[tuple[str, str], float] = {}
        self.slots: dict[str, Slot] = {}
        self.publication: Publication | None = None
        self.management = asyncio.Lock()
        self.send_lock = asyncio.Lock()
        self.rate = DispatchRate(dispatch_min_interval_ms, dispatch_max_per_second)
        self.first_snapshot = asyncio.Event()
        self.on_listening: Callable[[], None] = lambda: None
        self.on_color_demand: Callable[[], None] = lambda: None
        self.on_rollback: Callable[[str, str], Awaitable[None]] | None = None
        self.persist_sending: Callable[[bool], Awaitable[None]] | None = None
        self.mcp_actions = False
        self.mcp_revoked_at: datetime | None = None
        self.mcp_action_lock = asyncio.Lock()
        self.prisma_history: (
            Callable[[str], Awaitable[list[Document] | None]] | None
        ) = None
        self.persist_mcp_actions: Callable[[bool], Awaitable[None]] | None = None

    def set_mcp_actions(self, enabled: bool) -> None:
        if not enabled and self.mcp_actions:
            self.mcp_revoked_at = datetime.now(UTC)
            for slot in self.slots.values():
                slot.offer("view_event")
                slot.outbox.changed.set()
        self.mcp_actions = enabled

    def mcp_event_allowed(self, at: datetime) -> bool:
        return self.mcp_actions and (
            self.mcp_revoked_at is None or at > self.mcp_revoked_at
        )

    async def add(self, plugin: Plugin, migrations: dict[str, str]) -> None:
        name = plugin.manifest.id
        if name in self.slots:
            raise ValueError("Duplicate plugin")
        self.slots[name] = await self._prepare(plugin, migrations)
        self._auto_links(self.slots[name])
        self._follow()

    async def _prepare(self, plugin: Plugin, migrations: dict[str, str]) -> Slot:
        name = plugin.manifest.id
        stored = await self.settings.read_settings(name) if self.settings else None
        revision = 0
        if stored is not None:
            revision, schema_version, persisted = stored
            plugin = replace(
                plugin,
                configuration=configuration_for(
                    plugin.manifest, persisted, schema_version=schema_version
                ),
            )
        state = await self.store.prepare(plugin.manifest, migrations)
        slot = Slot(
            plugin,
            state,
            settings_revision=revision,
            uncertain=await self.store.guarded(name),
        )

        if self.settings:
            slot.link_revision, slot.choices = await self.settings.read_links(name)
        if plugin.manifest.resource_templates:
            slot.guards = await self.store.evidence(name)
            if slot.guards:
                slot.restart_actions = await self.store.restart_actions(name)
                slot.restart_protected = set(slot.guards)
        if plugin.manifest.events:
            await self.store.close_events(name, slot.event_epoch)
        return slot

    def bind_colors(self, slot: Slot) -> None:
        feed = getattr(self.ha, "colors", None)
        if feed:
            for source in slot.plugin.manifest.color_sources:
                slot.grids[source] = feed.bind(
                    slot.plugin.manifest.id, source, slot.choices.get("color:" + source)
                )

    def color_requests(self) -> set[tuple[str, str]]:
        now = monotonic()
        self.previews = {key: end for key, end in self.previews.items() if end > now}
        return {
            (name, source)
            for name, slot in self.slots.items()
            for source in slot.color_demand
        } | self.previews.keys()

    def preview_color(self, slot: Slot, source: str) -> ColorGrid | None:
        feed = getattr(self.ha, "colors", None)
        key = slot.plugin.manifest.id, source
        if self.closing or not feed or not feed.demand({key}):
            return None
        self.previews[key] = monotonic() + 4
        return slot.grids.get(source) or ColorGrid(sample=ColorSample(), pixels=b"")

    def link_page(self, slot: Slot) -> Document:
        manifest = slot.plugin.manifest
        pub = self.publication if self.prisma_ready() else None
        rows = links.rows(manifest, slot.choices, pub)
        feed = getattr(self.ha, "colors", None)
        for source in manifest.color_sources:
            key = "color:" + source
            info = manifest.color_info.get(source)
            choice = slot.choices.get(key)
            selected = choice or (
                feed.defaults.get((manifest.id, source)) if feed else None
            )
            grid = slot.grids.get(source)
            state = grid.sample.state if grid else "error"
            names = feed.names if feed else {}
            rows.append(
                dict(
                    key=key,
                    label=(info.display_name if info else None) or source,
                    required=info.required if info else False,
                    kind="image_colors",
                    choice=choice,
                    selected=selected,
                    options=[{"id": e, "name": names[e]} for e in sorted(names)],
                    suggestion=None,
                    value=None,
                    status="unassigned"
                    if not selected
                    else "connected"
                    if state in ("ready", "black")
                    else state,
                )
            )
        return {
            "revision": slot.link_revision,
            "rows": [*rows],
            "ready": pub is not None,
        }

    def _auto_links(self, slot: Slot) -> None:
        if (
            not self.settings
            or not self.publication
            or not self.prisma_ready()
            or (slot.auto_task and not slot.auto_task.done())
        ):
            return
        manifest = slot.plugin.manifest
        picks = links.automatic(manifest, slot.choices, self.publication)
        if not picks:
            return
        revision = slot.link_revision

        async def persist() -> None:
            try:
                await self.set_links(
                    manifest.id, revision, dict(picks), automatic_slot=slot
                )
            except SettingsConflict, KeyError, ValueError:
                return
            except Exception:
                logging.getLogger(__name__).exception("Could not save automatic links")

        slot.auto_task = asyncio.create_task(persist())

    async def set_links(
        self,
        name: str,
        expected: int,
        changes: dict[str, str | None],
        *,
        automatic_slot: Slot | None = None,
        group_only: bool = False,
    ) -> None:
        async with self.management:
            slot = self.slots[name]
            if not self.settings or not changes:
                raise ValueError("Links unavailable")
            async with (
                slot.evaluation_lock,
                slot.intake,
                slot.outbox.commit,
                self.send_lock,
            ):
                if expected != slot.link_revision:
                    raise SettingsConflict
                choices = slot.choices.copy()
                manifest = slot.plugin.manifest
                groups = links.declarations(manifest)
                feed = getattr(self.ha, "colors", None)
                pub = self.publication
                if automatic_slot is not None and (
                    slot is not automatic_slot or not pub or not self.prisma_ready()
                ):
                    raise SettingsConflict
                for key, target in changes.items():
                    if group_only and (
                        key not in groups
                        or key not in {f"lightgroup.slot_{i:02}" for i in range(1, 13)}
                        or not any(
                            r.contract_type == "light.group" for r in groups[key]
                        )
                    ):
                        raise ValueError("Not a light group")
                    if automatic_slot is not None:
                        choices["auto:" + key] = "1"
                    else:
                        choices.pop("auto:" + key, None)
                    if key in groups:
                        if target is not None and (
                            not pub
                            or not self.prisma_ready()
                            or not links.matches(pub, target, groups[key])
                        ):
                            raise ValueError("Incompatible contract")
                    elif key.startswith("color:") and key[6:] in manifest.color_sources:
                        if target is not None and (
                            not feed or target not in feed.names
                        ):
                            raise ValueError("Unknown grid")
                    else:
                        raise ValueError("Unknown input")
                    if target is None:
                        choices.pop(key, None)
                    else:
                        choices[key] = target
                streams = [
                    links.stream_for(e.prisma, choices).name
                    for e in manifest.events.values()
                    if e.prisma
                ]
                if len(set(streams)) != len(streams):
                    raise ValueError("Ambiguous event stream")
                if choices == slot.choices:
                    return
                revision = await self.settings.write_links(name, expected, choices)
                if revision is None:
                    raise SettingsConflict
                slot.choices, slot.link_revision = choices, revision
                if automatic_slot is not None and all(
                    k == v for k, v in changes.items()
                ):
                    # Only the origin changed. Preserve pending work and the first snapshot.
                    return
                slot.generation += 1
                slot.reset()
                slot.activation = uuid4().hex
                slot.wakeup.clear()
                self.bind_colors(slot)
                self.on_listening()
                if automatic_slot is None:
                    self._auto_links(slot)
                # Saving a link is not a trigger. The next real event uses the new snapshot.
                if manifest.events:
                    await self.store.close_events(name, slot.event_epoch)

    def public_settings(self, slot: Slot) -> bool:
        return bool(
            self.settings
            and self.settings.public_parameters(slot.plugin.manifest.config_schema)
            and self.settings.public_parameters(slot.plugin.configuration)
        )

    def devices(self, name: str, kind: str) -> Document:
        """Prisma contracts of one type for a selection list of this plugin.

        The physical target stays here. Only the name and the permission leave.
        """
        if name not in self.slots:
            raise KeyError(name)
        publication = self.publication
        if publication is None or not self.prisma_ready():
            return {"ready": False, "pending": 0, "devices": []}
        contracts = [c for c, t in publication.types.items() if t == kind]
        found, pending = self.resolver.describe(publication, contracts)
        names = getattr(self.ha, "names", {})
        rows: list[Document] = []
        for contract in contracts:
            device = found.get(contract, Device())
            fallback = names.get(device.target) if device.target else None
            rows.append(
                {
                    "resource": contract,
                    "name": device.name or fallback,
                    # Only for the sentence that says what to enter in the options.
                    "device": fallback,
                    **self._permission(f"kaleido:{name}", device.target),
                }
            )
        rows.sort(key=lambda row: (str(row["name"] or "~").casefold(), row["resource"]))
        return {"ready": True, "pending": pending, "devices": [*rows]}

    def _permission(self, owner: str, entity: str | None) -> Document:
        if entity is None:
            return {"permission": "unknown"}
        members = self.ha.members(entity)
        if members is None or not self.authority.covers(owner, entity, members):
            return {"permission": "missing"}
        if reason := getattr(self.ha, "rejections", {}).get(entity):
            return {"permission": "rejected", "reason": reason}
        if (members | {entity}) & self.authority.only_on:
            return {"permission": "only_on"}
        return {"permission": "granted"}

    async def configure(
        self,
        name: str,
        expected: int,
        schema_version: int,
        configuration: Document,
        *,
        actor: str = "ui",
    ) -> int:
        async with self.management:
            slot = self.slots[name]
            if self.closing or not self.settings or not self.public_settings(slot):
                raise ValueError("Settings unavailable")
            if expected != slot.settings_revision:
                raise SettingsConflict
            manifest = slot.plugin.manifest
            values = await asyncio.to_thread(
                configuration_for,
                manifest,
                configuration,
                schema_version=schema_version,
            )
            if not self.settings.public_parameters(values):
                raise ValueError("Protected parameters")
            async with slot.evaluation_lock:
                candidate = Slot(replace(slot.plugin, configuration=values), {})
                self._validate_claims(candidate, slot)
                revision = await self.settings.write_settings(
                    name,
                    expected,
                    manifest.config_revision,
                    values,
                    baseline=slot.plugin.configuration,
                    actor=actor,
                )
                if revision is None:
                    raise SettingsConflict
                if revision != slot.settings_revision:
                    slot.plugin = replace(slot.plugin, configuration=values)
                    slot.reset()
                    if manifest.events:
                        await self.store.close_events(name, slot.event_epoch)
                    slot.settings_revision = revision
                    self._follow()
                    if self.publication:
                        self._bind(slot, self.publication)
                    slot.last_decision = None
                    if slot.task is not None:
                        slot.offer("configuration")
                return revision

    async def restore_configuration(
        self, name: str, expected: int, restore_revision: int, *, actor: str = "ui"
    ) -> int:
        slot = self.slots[name]
        if not self.settings or not self.public_settings(slot):
            raise ValueError("Settings unavailable")
        previous = await self.settings.read_settings_revision(name, restore_revision)
        if previous is None:
            raise LookupError("Unknown settings revision")
        version, values = previous
        return await self.configure(name, expected, version, values, actor=actor)

    async def remove(self, name: str) -> None:
        async with self.management:
            await self._pause(self.slots[name])
            await self.store.set_active(name, False)
            del self.slots[name]
            self._follow()
            self.on_listening()

    async def set_active(
        self,
        name: str,
        enabled: bool,
        *,
        manual: bool = True,
        restore: tuple[Slot, int] | None = None,
    ) -> None:
        async with self.management:
            slot = self.slots[name]
            if restore is not None and (
                slot is not restore[0] or slot.operator_revision != restore[1]
            ):
                return
            if manual:
                slot.operator_revision += 1
            if enabled:
                if slot.task is not None:
                    return
                if self.publication is None or not self.prisma_ready():
                    raise ActivationChanged("A confirmed Prisma snapshot is required")
                self._validate_claims(slot, slot)
                claimed = self._claims(slot)
                for other in self.slots.values():
                    if (
                        other is not slot
                        and other.task is not None
                        and claimed & self._claims(other)
                    ):
                        raise ClaimConflict(
                            "Another plugin already claims the same target"
                        )
                snapshot = self.publication
                async with self.store.atomic():
                    if manual:
                        if await self.store.guarded(name) != slot.uncertain:
                            slot.uncertain.update(await self.store.guarded(name))
                            raise ValueError("Dispatch guards changed")
                        if slot.uncertain:
                            await self.store.append(
                                "worker",
                                name,
                                {
                                    "reason": "Sperre durch Aktivierung aufgehoben",
                                    "resources": [
                                        resource for resource in sorted(slot.uncertain)
                                    ],
                                },
                            )
                            for resource in sorted(slot.uncertain):
                                await self.store.release(name, resource)
                        await self.store.set_active(name, True)
                    # Reject inside the same transaction, including journal and unlock.
                    if (
                        self.publication is not snapshot
                        or not self.prisma_ready()
                        or claimed != self._claims(slot)
                    ):
                        raise ActivationChanged("Activation snapshot changed")
                    if any(self._conflicts(slot, entity) for entity in claimed):
                        raise ClaimConflict(
                            "Another plugin already claims the same target"
                        )
                if manual:
                    slot.uncertain.clear()
                    slot.guards.clear()
                    slot.restart_actions.clear()
                    slot.restart_protected.clear()
                    slot.dispatched.clear()
                    slot.last_feedback.clear()
                if self.publication is not None:
                    self._bind(slot, self.publication)
                slot.outbox.failed = False
                slot.status = PluginState.ACTIVE
                slot.activation = uuid4().hex
                slot.task = asyncio.create_task(self._run(slot), name=f"plugin:{name}")
                slot.offer("activation")
            else:
                await self._pause(slot)
                await self.store.set_active(name, False)
            slot.restore_failed = False
            self.on_listening()

    async def restore_active(self) -> None:
        while True:
            await self.first_snapshot.wait()
            if self.publication is not None and self.prisma_ready():
                break
            self.first_snapshot.clear()
        for name in sorted(self.slots):
            slot = self.slots.get(name)
            if slot is None or slot.operator_revision:
                continue
            restore = (slot, slot.operator_revision)
            reason = "activation storage unavailable"
            for delay in (0, 0.1, 0.5):
                if delay:
                    await asyncio.sleep(delay)
                if self.slots.get(name) is not slot or slot.operator_revision:
                    break
                try:
                    if not await self.store.active(name):
                        break
                    await self.set_active(name, True, manual=False, restore=restore)
                    break
                except ActivationChanged:
                    reason = "snapshot or targets changed or unavailable"
                except ClaimConflict:
                    reason = "overlapping targets"
                except Exception as error:
                    # Driver messages may contain private data.
                    reason = f"activation failed ({type(error).__name__})"
            else:
                if (
                    self.slots.get(name) is slot
                    and not slot.operator_revision
                    and slot.task is None
                ):
                    slot.restore_failed = True
                    log.warning(
                        "Stored plugin activation could not be restored after 3 attempts: %s",
                        reason,
                    )

    def _validate_claims(self, candidate: Slot, slot: Slot) -> None:
        if not self.publication:
            return
        seen: set[str] = set()
        for target in self._targets(candidate, self.publication).values():
            if target:
                effects = {target} | set(self.ha.members(target) or ())
                if effects & seen or self._conflicts(slot, target):
                    raise ClaimConflict("Another plugin already claims the same target")
                seen.update(effects)

    def _claims(self, slot: Slot) -> set[str]:
        if not self.publication:
            return set()
        claimed: set[str] = set()
        for entity in self._targets(slot, self.publication).values():
            if entity is not None:
                claimed.add(entity)
                claimed.update(self.ha.members(entity) or ())
        return claimed

    def _conflicts(self, slot: Slot, entity: str | None) -> bool:
        if entity is None:
            return False
        effects = {entity} | (self.ha.members(entity) or frozenset())
        return any(
            other is not slot
            and other.task is not None
            and effects & self._claims(other)
            for other in self.slots.values()
        )

    async def _pause(self, slot: Slot) -> None:
        slot.status = PluginState.PAUSED
        slot.reset()
        slot.outbox.start(self, slot)
        if slot.outbox.task:
            await slot.outbox.task
        if slot.plugin.manifest.events:
            await self.store.close_events(slot.plugin.manifest.id, slot.event_epoch)
        slot.generation += 1
        slot.desired = {}
        slot.feedback.clear()
        slot.last_feedback.clear()
        slot.last_decision = None
        for key in slot.bindings:
            slot.binding_epoch[key] = slot.binding_epoch.get(key, 0) + 1
        if slot.task is not None:
            async with self.send_lock:
                pass
            slot.task.cancel()
            await asyncio.gather(slot.task, return_exceptions=True)
            slot.task = None
        if slot.timer is not None:
            slot.timer.cancel()
            slot.timer = None
        if slot.worker is not None:
            await slot.worker.close()
            slot.worker = None

    async def close(self) -> None:
        await self.stop_sending()
        await asyncio.gather(*(self._pause(slot) for slot in self.slots.values()))

    async def stop_sending(self) -> None:
        if self.closing:
            return
        self.closing = True
        self.enabled = False
        senders = {
            slot.outbox.task
            for slot in self.slots.values()
            if slot.outbox.task is not None and not slot.outbox.task.done()
        }
        if senders:
            _, remaining = await asyncio.wait(senders, timeout=2)
            for sender in remaining:
                sender.cancel()
            await asyncio.gather(*remaining, return_exceptions=True)
            for slot in self.slots.values():
                if slot.outbox.task in remaining:
                    slot.outbox.task = None

    def set_enabled(self, enabled: bool) -> None:
        if not self.closing and self.enabled != enabled:
            self.enabled = enabled
            self.refresh("send_permission")

    async def release_guard(self, name: str, resource: str) -> None:
        async with self.management:
            slot = self.slots[name]
            async with slot.evaluation_lock, slot.outbox.commit, self.send_lock:
                if self.closing or resource not in slot.uncertain:
                    raise ValueError("Guard changed")
                async with self.store.atomic():
                    await self.store.append(
                        "worker",
                        name,
                        {
                            "reason": "Sperre von Hand aufgehoben",
                            "resource": resource,
                        },
                    )
                    await self.store.release(name, resource)
                slot.uncertain.discard(resource)
                slot.guards.pop(resource, None)
                slot.restart_actions.pop(resource, None)
                slot.restart_protected.discard(resource)
                slot.reset()
                slot.offer("operator_release")

    def refresh(self, cause: str) -> None:
        for slot in self.slots.values():
            if slot.task is not None:
                if cause in {
                    "send_permission",
                    "prisma_unavailable",
                    "resync",
                    "ha_catalogue_ready",
                }:
                    slot.reset()
                    slot.outbox.start(self, slot)
                slot.offer(cause)

    def _follow(self) -> None:
        """Tell the resolver which lamps need a target, across all plugins."""
        if self.publication is not None:
            self.resolver.follow(
                self.publication,
                {
                    resource
                    for slot in self.slots.values()
                    for resource in selections(
                        slot.plugin.manifest, slot.plugin.configuration
                    )
                },
            )

    def _bind(self, slot: Slot, publication: Publication) -> bool:
        """Adopt the current mapping. Report whether the plugin can notice it."""
        links = self._links(slot, publication)
        targets = self._targets(slot, publication, links)
        channels = {r: c.observation for r, c in links.items() if c and c.observation}
        revisions = {r: c.revision for r, c in links.items() if c}
        previous, bound = slot.channels, slot.bindings
        slot.channels = channels
        slot.outbox.review.update(r for r in channels if channels[r] != previous.get(r))
        changed = {
            key
            for key in bound
            if bound[key] != targets.get(key)
            or slot.revisions.get(key) != revisions.get(key)
        }
        # The lamp became unreachable. Its binding, guard and events stay valid,
        # but nothing decided before may reach it later.
        lost = {key for key in previous if key not in channels and key not in changed}
        # A first or repeated resolution of the same target is no rebinding.
        moved = {key for key in changed if key not in links} | {
            key
            for key, channel in links.items()
            if channel
            and slot.references.get(key, channel.binding_ref) != channel.binding_ref
        }
        slot.references.update({r: c.binding_ref for r, c in links.items() if c})
        for key in changed | lost:
            slot.outbox.cancel(key)
            slot.desired.pop(key, None)
            slot.dispatched.pop(key, None)
        for key in changed:
            slot.binding_epoch[key] = slot.binding_epoch.get(key, 0) + 1
            slot.last_feedback.pop(key, None)
        if changed or lost:
            slot.generation += 1
            slot.last_decision = None
            slot.latest = None
            if slot.timer is not None:
                slot.timer.cancel()
                slot.timer = None
            slot.feedback[:] = [
                item for item in slot.feedback if item.resource not in changed
            ]
        if moved and slot.plugin.manifest.events:
            slot.event_epoch = uuid4().hex
            slot.sequence = 0
            slot.events.clear()
        slot.bindings, slot.revisions = targets, revisions
        return bool(changed or lost or channels != previous or targets != bound)

    def update(self, publication: Publication | None) -> None:
        previous, self.publication = self.publication, publication
        if publication is None:
            self.refresh("prisma_unavailable")
            return
        if previous and (
            previous.epoch != publication.epoch
            or previous.installation_ref != publication.installation_ref
        ):
            self.refresh("resync")
        self.first_snapshot.set()
        self._follow()
        for slot in self.slots.values():
            if previous and any(
                slot.choices.get(k, k) in previous.fields
                and slot.choices.get(k, k) not in publication.fields
                for k in links.declarations(slot.plugin.manifest)
            ):
                slot.generation += 1
                slot.reset()
                slot.activation = uuid4().hex
                self.on_listening()
            self._auto_links(slot)
            noticed = self._bind(slot, publication)
            if slot.task is None:
                continue
            if (
                publication.full_snapshot
                or noticed
                or previous is None
                or previous.epoch != publication.epoch
                or self._inputs(slot, previous) != self._inputs(slot, publication)
            ):
                slot.offer("prisma_publication")

    def color(self, plugin: str, source: str, grid: ColorGrid) -> None:
        slot = self.slots.get(plugin)
        if slot is None or source not in slot.plugin.manifest.color_sources:
            return
        if slot.grids.get(source) != grid:
            slot.grids[source] = grid
            # One wakeup, even during a burst. Preserve in-flight evaluations and sends.
            if slot.task is not None:
                slot.offer("color")

    def targets_resolved(self) -> None:
        """Targets arrive after their publication. Bind them to the current one."""
        if self.publication is None:
            return
        for slot in self.slots.values():
            if self._bind(slot, self.publication) and slot.task is not None:
                slot.offer("prisma_publication")

    def listening(self) -> dict[PrismaEvent, dict[str, str]]:
        """The Prisma streams active plugins declare, with each activation."""
        wanted: dict[PrismaEvent, dict[str, str]] = {}
        for name, slot in self.slots.items():
            if slot.task is not None:
                for spec in slot.plugin.manifest.events.values():
                    if spec.prisma:
                        stream = links.stream_for(spec.prisma, slot.choices)
                        if (
                            stream.contract
                            and spec.prisma.contract in slot.choices
                            and (
                                not self.publication
                                or stream.contract not in self.publication.fields
                            )
                        ):
                            continue
                        wanted.setdefault(stream, {})[name] = slot.activation
        return wanted

    async def receive(
        self,
        stream: PrismaEvent,
        epoch: str,
        arrivals: tuple[Arrival, ...],
        members: Mapping[str, str],
        *,
        gap: bool,
        invalid: int,
    ) -> None:
        """Take one batch durably for every member, or raise to get it again."""
        results = await asyncio.gather(
            *(
                self._take(slot, stream, epoch, arrivals, gap, invalid, activation)
                for name, activation in members.items()
                if (slot := self.slots.get(name)) and slot.activation == activation
            ),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def _take(
        self,
        slot: Slot,
        stream: PrismaEvent,
        epoch: str,
        arrivals: tuple[Arrival, ...],
        gap: bool,
        invalid: int,
        activation: str,
    ) -> None:
        manifest = slot.plugin.manifest
        name = manifest.id
        kind, spec = next(
            (
                (k, s)
                for k, s in manifest.events.items()
                if s.prisma and links.stream_for(s.prisma, slot.choices) == stream
            ),
            (None, None),
        )
        async with slot.intake:
            session = slot.event_epoch
            position = stream.name, epoch
            known = slot.received.get(position, 0)
            arrivals = tuple(item for item in arrivals if item.sequence > known)
            if (
                activation != slot.activation
                or kind is None
                or spec is None
                or spec.prisma is None
                or (
                    spec.prisma.contract in slot.choices
                    and name not in self.listening().get(stream, {})
                )
                or slot.task is None
                or self.publication is None
                or self.publication.epoch != epoch
                or not (arrivals or gap or invalid)
            ):
                return
            fields = spec.payload_schema.get("properties")
            names = fields.keys() if isinstance(fields, dict) else set()
            payloads = [
                {key: item.row[key] for key in names if key in item.row}
                for item in arrivals
            ]
            sound = await asyncio.to_thread(_valid, spec.payload_schema, payloads)
            now = datetime.now(UTC)
            refused: Counter[str] = Counter(invalid=invalid)
            fresh: list[Event] = []
            order = slot.sequence
            for item, payload, valid in zip(arrivals, payloads, sound, strict=True):
                until = min(
                    item.valid_until,
                    item.occurred_at + timedelta(seconds=spec.ttl_seconds),
                )
                try:
                    if not valid or item.occurred_at > now + timedelta(seconds=5):
                        raise ValueError
                    event = Event(
                        source="prisma",
                        stream=spec.prisma.name,
                        epoch=epoch,
                        sequence=item.sequence,
                        order=order + 1,
                        event_id=item.event_id,
                        kind=kind,
                        payload=payload,
                        occurred_at=item.occurred_at,
                        valid_until=until,
                    )
                except ValueError:
                    refused["invalid"] += 1
                    continue
                if until <= now:
                    refused["expired"] += 1
                elif len(slot.events) + len(fresh) >= OPEN_EVENTS:
                    refused["overflow"] += 1
                else:
                    order += 1
                    fresh.append(event)
            accepted: list[Event] = []
            async with self.store.atomic():
                for event in fresh:
                    if await self.store.accept_event(name, session, event):
                        accepted.append(event)
                if gap:
                    await self.store.append(
                        "worker",
                        name,
                        {
                            "reason": "Ereignisse von Prisma verpasst, der aktuelle Stand gilt",
                            "stream": stream.name,
                            "epoch": epoch,
                        },
                    )
                if discarded := +refused:
                    await self.store.append(
                        "worker",
                        name,
                        {
                            "reason": "Ereignisse von Prisma verworfen",
                            "stream": stream.name,
                            "epoch": epoch,
                            "discarded": dict(discarded),
                        },
                    )
            if arrivals:
                slot.received[position] = arrivals[-1].sequence
            if slot.event_epoch != session:
                # Paused, rebound or restarted meanwhile. Nothing is caught up.
                await self.store.close_events(name, slot.event_epoch)
                return
            slot.sequence = order
            slot.events.extend(accepted)
            if accepted or gap:
                slot.offer("event_gap" if gap else "prisma_event")

    @staticmethod
    def _inputs(
        slot: Slot, publication: Publication
    ) -> dict[str, dict[str, FieldValue]]:
        fields: dict[str, dict[str, FieldValue]] = {}
        manifest = slot.plugin.manifest
        for contract, refs in links.declarations(manifest).items():
            actual = slot.choices.get(contract, contract)
            if contract in slot.choices and not links.matches(
                publication, actual, refs
            ):
                continue
            for ref in refs:
                if (
                    ref.contract_type
                    and actual in publication.types
                    and publication.types[actual] != ref.contract_type
                ):
                    continue
                if (
                    value := publication.fields.get(actual, {}).get(ref.field)
                ) is not None:
                    fields.setdefault(contract, {})[ref.field] = value
        return fields

    def _links(self, slot: Slot, publication: Publication) -> dict[str, Channel | None]:
        plugin = slot.plugin
        return {
            r: self.resolver.channel(publication, r, template)
            for r, template in selections(plugin.manifest, plugin.configuration).items()
        }

    def _targets(
        self,
        slot: Slot,
        publication: Publication,
        links: dict[str, Channel | None] | None = None,
    ) -> dict[str, str | None]:
        if links is None:
            links = self._links(slot, publication)
        return {
            r: self.resolver.resolve(publication.fields, r)
            for r in slot.plugin.manifest.resources
        } | {r: channel.target if channel else None for r, channel in links.items()}

    async def _start_worker(self, slot: Slot) -> None:
        plugin = slot.plugin
        worker = Worker(
            plugin.directory,
            plugin.manifest.entrypoint,
            memory_limit_mib=plugin.memory_limit_mib,
        )
        slot.worker = worker
        await worker.ready()
        await asyncio.to_thread(mark_working, plugin)
        slot.startup_fallback = None
        slot.status = PluginState.ACTIVE
        slot.started.set()

    async def _rollback_start(self, slot: Slot) -> None:
        # Only the first real start of an update can roll back. After the first
        # successful handshake a worker crash follows normal K16 recovery.
        async with self.management:
            fallback = slot.startup_fallback
            if fallback is None:
                return
            candidate = await self._prepare(*fallback)
            if any(self._conflicts(slot, entity) for entity in self._claims(candidate)):
                raise ValueError("Rollback conflicts with another plugin")
            await self.store.append(
                "worker",
                candidate.plugin.manifest.id,
                {
                    "reason": "Selected compatible previous plugin version for startup",
                    "version": candidate.plugin.manifest.version,
                },
            )
            # Publications can change while the journal is being committed.
            if any(self._conflicts(slot, entity) for entity in self._claims(candidate)):
                raise ValueError("Rollback target changed")
            if self.on_rollback:
                await self.on_rollback(
                    candidate.plugin.manifest.id, candidate.plugin.manifest.version
                )
            slot.plugin = candidate.plugin
            slot.state = candidate.state
            slot.settings_revision = candidate.settings_revision
            slot.uncertain.update(candidate.uncertain)
            slot.guards = candidate.guards
            slot.restart_actions = candidate.restart_actions
            slot.restart_protected = candidate.restart_protected
            slot.link_revision, slot.choices = (
                candidate.link_revision,
                candidate.choices,
            )
            slot.grids.clear()
            self.bind_colors(slot)
            self._follow()
            slot.startup_fallback = None
            if self.publication is not None:
                self._bind(slot, self.publication)
            self.on_listening()

    async def _run(self, slot: Slot) -> None:
        failures = 0
        while True:
            try:
                if slot.worker is None:
                    await self._start_worker(slot)
                worker = slot.worker
                assert worker is not None
                if not worker.alive:
                    raise EOFError("Worker exited")
                try:
                    async with asyncio.timeout(0.5):
                        await slot.wakeup.wait()
                except TimeoutError:
                    continue
                slot.wakeup.clear()
                if slot.outbox.failed:
                    raise RuntimeError("Sender failed")
                publication = self.publication
                if publication is None or not self.prisma_ready():
                    continue
                revision = slot.link_revision
                async with slot.evaluation_lock:
                    if revision != slot.link_revision:
                        continue
                    if publication is self.publication and self.prisma_ready():
                        await self._evaluate(slot, worker, publication)
                        failures = 0
                    elif self.publication is not None and self.prisma_ready():
                        slot.offer("prisma_publication")
            except asyncio.CancelledError:
                raise
            except Exception:
                slot.status = PluginState.FAULTED
                slot.reset()
                slot.faults += 1
                slot.generation += 1
                category: str = "evaluation_failed"
                if slot.worker is not None:
                    if slot.worker.failure is not None:
                        category = slot.worker.failure
                    elif not slot.worker.alive:
                        category = "process_exited"
                    await slot.worker.close()
                    slot.worker = None
                log.warning("Plugin evaluation stopped")
                try:
                    await self.store.append(
                        "worker",
                        slot.plugin.manifest.id,
                        {
                            "reason": "Worker or evaluation failed",
                            "category": category,
                            "frozen": True,
                            "faults": slot.faults,
                        },
                    )
                except Exception:
                    log.warning("Worker fault journal unavailable")
                if slot.startup_fallback is not None:
                    try:
                        await self._rollback_start(slot)
                    except Exception:
                        log.warning("Compatible worker rollback unavailable")
                failures = min(failures + 1, 7)
                if failures > 1:
                    await asyncio.sleep(min(2 ** (failures - 2), 30))
                if slot.outbox.failed:
                    return
                slot.offer("worker_restart")

    @staticmethod
    def _confirmed_origin(observation: Resource) -> str | None:
        field = observation.fields.get("origin")
        if field and field.status in {"valid", "held"}:
            if field.value == "manual":
                return "manual"
            if field.value == "automatic":
                return "automatic"
        return None

    async def _recover_guards(self, slot: Slot, publication: Publication) -> None:
        if not slot.restart_actions or publication.received < self.started_at:
            return
        recovered: dict[str, Resource] = {}
        name = slot.plugin.manifest.id

        def current(resource: str, observation: Resource) -> bool:
            entity = slot.bindings.get(resource)
            actual = observation.fields.get("actual")
            reachable = (
                self.publication.fields.get(resource, {}).get("reachable")
                if self.publication
                else None
            )
            return bool(
                not self.closing
                and self.prisma_ready()
                and slot.channels.get(resource) == observation
                and entity
                and entity.startswith("light.")
                and actual
                and actual.status == "valid"
                and isinstance(actual.value, dict)
                and isinstance(power := actual.value.get("power"), bool)
                and reachable
                and reachable.status == "valid"
                and reachable.value is True
                and self.ha.confirms(entity, power, observation.observed_at)
            )

        async with slot.outbox.commit:
            try:
                async with self.store.atomic():
                    for resource, action in slot.restart_actions.items():
                        guard = slot.guards.get(resource)
                        observation = slot.channels.get(resource)
                        if (
                            guard is None
                            or observation is None
                            or guard.binding_ref != observation.binding_ref
                            or action.service_only
                            or action.service not in {"light.turn_on", "light.turn_off"}
                            or action.data.keys()
                            - (
                                {
                                    "transition",
                                    "brightness",
                                    "xy_color",
                                    "color_temp_kelvin",
                                }
                                if action.service == "light.turn_on"
                                else {"transition"}
                            )
                            or not current(resource, observation)
                        ):
                            continue
                        await self.store.reconcile(name, resource, guard.attempt_id)
                        await self.store.append(
                            "worker",
                            name,
                            {
                                "reason": "Sperre nach Neustart aufgehoben",
                                "resource": resource,
                                "attempt_id": guard.attempt_id,
                                "observation_ref": observation.observation_ref,
                                "origin": self._confirmed_origin(observation)
                                or "baseline",
                            },
                        )
                        recovered[resource] = observation
                    if not all(current(key, value) for key, value in recovered.items()):
                        raise StaleEvaluation
            except StaleEvaluation:
                return
            for resource, observation in recovered.items():
                slot.uncertain.discard(resource)
                slot.guards.pop(resource, None)
                slot.restart_actions.pop(resource, None)
                slot.restart_protected.discard(resource)
                slot.baselines[resource] = observation.observation_ref

    async def _evaluate(
        self, slot: Slot, worker: Worker, publication: Publication
    ) -> None:
        if self.closing:
            return
        await self._recover_guards(slot, publication)
        generation, ha_generation = slot.generation, self.ha.generation
        # Acknowledge only what this invocation actually received. A rebind
        # can remove old-target feedback while the DB transaction is in flight.
        feedback = tuple(slot.feedback)
        manifest = slot.plugin.manifest
        name = manifest.id
        channels = dict(slot.channels)
        observed = {
            resource: observation.model_copy(
                update={
                    "fields": {
                        key: value
                        for key, value in observation.fields.items()
                        if key != "observation_id"
                    }
                }
            )
            if slot.baselines.get(resource) == observation.observation_ref
            and not self._confirmed_origin(observation)
            else observation
            for resource, observation in channels.items()
        }
        epoch = slot.event_epoch
        now = datetime.now(UTC)
        if manifest.events:
            if slot.closed_epoch != epoch:
                await self.store.close_events(name, epoch)
                slot.closed_epoch = epoch
            revoked = tuple(
                event
                for event in slot.events
                if event.kind == MCP_MANUAL
                and not self.mcp_event_allowed(event.occurred_at)
            )
            if revoked:
                await self.store.finish_events(name, revoked, "discarded", None)
                slot.events[:] = [
                    event for event in slot.events if event not in revoked
                ]
            expired = tuple(ev for ev in slot.events if ev.valid_until <= now)
            if expired:
                await self.store.finish_events(name, expired, "expired", None)
                slot.events[:] = [ev for ev in slot.events if ev not in expired]
        context = (
            Context(
                activation=(slot.activation or None)
                if manifest.sequence_sources
                else None,
                resources=observed,
                guards=dict(slot.guards),
                events=tuple(slot.events[:8]),
            )
            if manifest.resource_templates
            or manifest.events
            or manifest.color_sources
            or manifest.sequence_sources
            or manifest.data_tables
            else None
        )
        request = Request(
            context=context,
            inputs=self._inputs(slot, publication),
            state=slot.state,
            configuration=slot.plugin.configuration,
            now=now,
            feedback=feedback,
        )
        if context:
            while (
                len(request.model_dump_json().encode()) > FRAME_LIMIT
                and len(context.events) > 1
            ):
                context = context.model_copy(update={"events": context.events[:-1]})
                request = request.model_copy(update={"context": context})
        if generation != slot.generation:
            return
        if slot.status == PluginState.PAUSED or slot.outbox.failed:
            return
        if manifest.data_tables or manifest.sequence_sources:
            assert context is not None
            query = await worker.select_data(request)
            data = await self.store.read_data(manifest, query)
            context = context.model_copy(update={"data": data})
            request = request.model_copy(update={"context": context})
        if manifest.color_sources or manifest.sequence_sources:
            assert context is not None
            missing = ColorGrid(sample=ColorSample(), pixels=b"")
            grids = {
                source: slot.grids.get(source, missing)
                for source in manifest.color_sources
            }
            if manifest.sequence_sources:
                loaded = await self.store.sequence_grids(manifest, query)
                grids.update(
                    {key: loaded.get(key, missing) for key in manifest.sequence_sources}
                )
            colors = await worker.measure(request, grids)
            context = context.model_copy(update={"colors": colors})
            request = request.model_copy(update={"context": context})
        result = await worker.evaluate(request)
        if generation != slot.generation or not self.prisma_ready():
            return
        if slot.status == PluginState.PAUSED or slot.outbox.failed:
            return
        validate_result(manifest, slot.plugin.configuration, context, result)
        if result.releases and slot.restart_protected:
            result = result.model_copy(
                update={
                    "releases": tuple(
                        item
                        for item in result.releases
                        if item.resource not in slot.restart_protected
                    )
                }
            )
        finished = datetime.now(UTC)
        if any(channels[x.resource].observed_at > now for x in result.releases):
            raise ValueError("Future observation")
        events = context.events if context else ()
        manual = {event.event_id: event for event in events if event.kind == MCP_MANUAL}
        for action in result.once:
            if not action.id.startswith(MCP_ACTION_PREFIX):
                continue
            command = manual.get(action.id)
            if (
                command is None
                or action.resource != command.payload.get("resource")
                or action.valid_until > command.valid_until
                or action.action.service
                != (
                    "light.turn_on"
                    if command.payload.get("on") is True
                    else "light.turn_off"
                )
                or action.action.service_only
                or action.action.data
            ):
                raise ValueError("Invalid manual lamp action")
        if any(ev.valid_until <= finished for ev in events):
            slot.offer("view_event")
            return
        decision, signature = self._decision(
            slot, publication, request, result, finished
        )
        name = slot.plugin.manifest.id
        next_request = request.model_copy(
            update={"state": result.state, "feedback": ()}
        )
        # Reserve a bounded feedback record per potential action (ASCII resource
        # <=128, UUID, closed result codes and the transport's fixed reasons).
        actions = len(result.once) + sum(
            d.action is not None for d in result.desired.values()
        )
        if (
            len(next_request.model_dump_json(warnings="error").encode())
            + 768 * (actions + len(slot.outbox.queue) + len(slot.feedback) + 1)
            > FRAME_LIMIT
        ):
            raise ValueError("State would overflow the next worker request")
        correlation = str(decision["correlation_id"]) if decision else slot.correlation

        def stale() -> bool:
            return (
                generation != slot.generation
                or self.closing
                or not self.prisma_ready()
                or epoch != slot.event_epoch
                or any(
                    slot.channels.get(x.resource) != channels[x.resource]
                    for x in result.releases
                )
                or any(ev.valid_until <= datetime.now(UTC) for ev in events)
                or any(
                    not self.mcp_event_allowed(event.occurred_at)
                    for event in manual.values()
                )
            )

        previous = slot.desired
        async with slot.outbox.commit:
            try:
                async with self.store.atomic():
                    orders = await slot.outbox.plan(
                        self, slot, result, publication, correlation, ha_generation
                    )
                    for order in orders:
                        if order.once and order.once.id in manual:
                            order.mcp_event_at = manual[order.once.id].occurred_at
                            order.request_id = order.once.id
                    await self.store.evaluation(
                        name, slot.state, result.state, decision
                    )
                    if result.writes:
                        await self.store.write_data(manifest, result.writes)
                    if events:
                        try:
                            await self.store.finish_events(
                                name, events, "processed", correlation
                            )
                        except ValueError:
                            # A reset closes open events. That is no plugin fault.
                            if stale():
                                raise StaleEvaluation from None
                            raise
                    for release in result.releases:
                        await self.store.reconcile(
                            name, release.resource, release.attempt_id
                        )
                        await self.store.append(
                            "worker",
                            name,
                            {
                                "reason": "Sperre nach bestätigter Beobachtung aufgehoben",
                                "correlation_id": correlation,
                                **release.model_dump(mode="json"),
                            },
                        )
                    if stale():
                        raise StaleEvaluation
            except StaleEvaluation:
                if events or result.releases:
                    slot.offer("view_event")
                return
            slot.state = result.state
            for release in result.releases:
                slot.guards.pop(release.resource, None)
                slot.uncertain.discard(release.resource)
                slot.restart_actions.pop(release.resource, None)
            if epoch == slot.event_epoch:
                del slot.events[: len(events)]
                if slot.events:
                    slot.offer("view_event")
            consumed = {id(item) for item in feedback}
            slot.feedback[:] = [
                item for item in slot.feedback if id(item) not in consumed
            ]
            if (
                generation != slot.generation
                or epoch != slot.event_epoch
                or not self.prisma_ready()
            ):
                for order in orders:
                    await slot.outbox.suppress(self, slot, order)
                return
            if decision is not None:
                slot.last_decision = signature
                slot.correlation = correlation
                slot.latest = {
                    "correlation_id": correlation,
                    "evaluated_at": now.isoformat(),
                    "revision": slot.settings_revision,
                    "desired": {r: d.value for r, d in result.desired.items()},
                    "reasons": [
                        reason.model_dump(mode="json") for reason in result.reasons
                    ],
                }
            slot.dashboard_readings = result.dashboard
            slot.desired = result.desired
            if slot.color_demand != result.color_demand:
                slot.color_demand = result.color_demand
                self.on_color_demand()
            slot.outbox.review.difference_update(
                r for r, c in channels.items() if slot.channels.get(r) == c
            )
            slot.outbox.review.intersection_update(slot.channels)
        current = {
            resource for resource, desired in result.desired.items() if desired.action
        }
        for resource in slot.dispatched.keys() - current:
            del slot.dispatched[resource]
        if slot.timer is not None:
            slot.timer.cancel()
            slot.timer = None
        if result.due_at is not None and result.due_at > request.now:
            slot.timer = asyncio.get_running_loop().call_later(
                max(0, (result.due_at - datetime.now(UTC)).total_seconds()),
                slot.offer,
                "deadline",
            )

        await slot.outbox.publish(self, slot, result, orders, previous)
        if slot.task is None and slot.outbox.task:
            await slot.outbox.task

    def _decision(
        self,
        slot: Slot,
        publication: Publication,
        request: Request,
        result: Evaluation,
        finished: datetime,
    ) -> tuple[Document | None, str]:
        inputs = request.model_dump(mode="json")["inputs"]
        output = result.model_dump(mode="json", exclude={"state", "dashboard"})
        bindings: Document = {
            resource: self.resolver.reference(resource, target) if target else None
            for resource, target in self._targets(slot, publication).items()
        }
        context = request.context.model_dump(mode="json") if request.context else None
        signature = json.dumps(
            [
                context,
                slot.settings_revision,
                publication.installation_ref,
                publication.epoch,
                inputs,
                bindings,
                output,
                result.state,
                self.enabled,
            ],
            sort_keys=True,
        )
        if signature == slot.last_decision:
            return None, signature
        manifest = slot.plugin.manifest
        actual_inputs = {slot.choices.get(k, k) for k in request.inputs}
        event_at = max(
            (
                stamp
                for contract, stamp in publication.published_at.items()
                if contract in actual_inputs
                or (request.context and contract in request.context.resources)
            ),
            default=None,
        )
        return {
            "correlation_id": uuid4().hex,
            "producer_id": manifest.producer_id,
            "plugin_version": manifest.version,
            "core_version": VERSION,
            "sdk_version": SDK_VERSION,
            "plugin_sdk_version": manifest.sdk_version,
            "kernel": manifest.entrypoint,
            "config_revision": manifest.config_revision,
            "settings_revision": slot.settings_revision,
            "configuration": request.configuration,
            "cause": (
                "mcp"
                if any(event.kind == MCP_MANUAL for event in request.context.events)
                else "view_event"
                if any(event.source == "view" for event in request.context.events)
                else "prisma_event"
            )
            if request.context and request.context.events
            else slot.cause,
            "link_revision": slot.link_revision,
            "input_contracts": {
                k: slot.choices.get(k, k) for k in links.declarations(manifest)
            },
            "inputs": inputs,
            "context": context,
            "bindings": bindings,
            "registry_revision": publication.registry_revision,
            "prior_state": request.state,
            "feedback": [item.model_dump(mode="json") for item in request.feedback],
            "installation_ref": publication.installation_ref,
            "epoch": publication.epoch,
            "publication_seq": publication.sequence,
            "contract_sequences": {
                k: publication.contract_sequences.get(k)
                for k in sorted(
                    actual_inputs
                    | set(request.context.resources if request.context else {})
                )
            },
            "withdrawn": sorted(slot.desired.keys() - result.desired.keys()),
            "result": output,
            "public_reasons": public_reasons(manifest, result),
            "prisma_at": event_at.isoformat() if event_at else None,
            "received_at": publication.received.isoformat(),
            "evaluated_at": request.now.isoformat(),
            "finished_at": finished.isoformat(),
            "sending_enabled": self.enabled,
        }, signature

    async def _protect(
        self, name: str, resource: str, metadata: Document, guard: Guard | None = None
    ) -> bool:
        async with self.store.atomic():
            if not await self.store.protect(name, resource):
                return False
            if guard:
                await self.store.set_evidence(name, resource, guard)
            metadata["attempted_at"] = datetime.now(UTC).isoformat()
            await self.store.append("attempt", name, metadata)
        return True

    async def _dispatch(
        self,
        slot: Slot,
        publication: Publication,
        resource: str,
        action: Action,
        valid: Callable[[], bool],
        once: Once | None = None,
        *,
        order: Order | None = None,
        release_barrier: Callable[[], None] = lambda: None,
    ) -> None:
        manifest = slot.effective
        manifest_resources = slot.plugin.manifest.resources
        name = manifest.id
        entity = (
            None
            if action.service_only
            else self._targets(slot, publication).get(resource)
        )
        request_id = order.request_id if order else None
        correlation = order.correlation if order else slot.correlation
        key = json.dumps(
            [entity, request_id, action.model_dump(mode="json")], sort_keys=True
        )
        binding = slot.binding_epoch.get(resource, 0)
        last = slot.last_feedback.get(resource)
        if (
            once is None
            and slot.dispatched.get(resource) == key
            and last is not None
            and last.execution != Execution.UNKNOWN
        ):
            return
        metadata: Document = {
            "correlation_id": correlation,
            "request_id": request_id,
            "resource": resource,
            "attempt_id": uuid4().hex,
            "binding_ref": self.resolver.reference(resource, entity)
            if entity
            else None,
            "registry_revision": publication.registry_revision,
            "action": action.model_dump(mode="json"),
            "action_id": once.id if once else None,
        }
        if order and order.mcp_event_at is not None:
            metadata["actor"] = "mcp"
        channel = slot.channels.get(resource)
        guard = (
            Guard(
                attempt_id=str(metadata["attempt_id"]),
                binding_ref=channel.binding_ref,
                observation_ref=channel.observation_ref,
                after=datetime.now(UTC),
            )
            if channel
            else None
        )
        attempted = None
        registered = None
        protected = False
        async with self.send_lock:
            if slot.status == PluginState.PAUSED or not self.enabled:
                receipt = Receipt(Execution.PAUSED, "Sending is disabled")
            elif (
                order
                and self.prisma_ready()
                and slot.outbox.valid(self, slot, order)
                and resource in slot.outbox.review
            ):
                slot.outbox.queue.append(order)
                return
            elif not valid():
                receipt = Receipt(
                    Execution.SUPPRESSED, "Publication or transport changed"
                )
            elif resource in slot.uncertain or "__upgrade__" in slot.uncertain:
                receipt = Receipt(
                    Execution.SUPPRESSED, "Prior outcome or origin is uncertain"
                )
            else:
                checked = self.authority.check(
                    manifest, resource, action, entity, self.ha
                )
                if not channel and (
                    resource not in manifest_resources
                    or (entity and getattr(self.ha, "targets", {}).get(entity))
                ):
                    receipt = Receipt(Execution.REJECTED, "Lamp channel is closed")
                elif self._conflicts(slot, entity) or (
                    entity and list(slot.bindings.values()).count(entity) > 1
                ):
                    receipt = Receipt(
                        Execution.NO_AUTHORITY, "Another plugin claims this target"
                    )
                elif checked is not None:
                    receipt = checked
                elif once and once.valid_until <= datetime.now(UTC):
                    receipt = Receipt(Execution.SUPPRESSED, "Once action expired")
                elif once and not await self.store.reserve(name, once.id):
                    receipt = Receipt(
                        Execution.SUPPRESSED, "Once action already reserved"
                    )
                elif not await self._protect(name, resource, metadata, guard):
                    slot.uncertain.add(resource)
                    receipt = Receipt(
                        Execution.SUPPRESSED, "Unresolved previous attempt"
                    )
                else:
                    protected = True
                    slot.uncertain.add(resource)

                    def still_valid() -> bool:
                        return (
                            valid()
                            and self.enabled
                            and binding == slot.binding_epoch.get(resource, 0)
                            and (once is None or once.valid_until > datetime.now(UTC))
                            and self.authority.check(
                                manifest, resource, action, entity, self.ha
                            )
                            is None
                            and not self._conflicts(slot, entity)
                            and (
                                not entity
                                or list(slot.bindings.values()).count(entity) <= 1
                            )
                        )

                    attempted = metadata["attempted_at"]

                    def handoff() -> bool:
                        # Release before waiting for the HA response.
                        release_barrier()
                        if not still_valid():
                            return False
                        # A transport may recheck after target verification. Anchor
                        # the same token to the final check immediately before I/O.
                        self.rate.sent(entity or resource)
                        return True

                    try:
                        receipt = await self.ha.call(action, entity, handoff)
                    finally:
                        release_barrier()
                    if (
                        receipt.execution == Execution.SUPPRESSED
                        and order
                        and not once
                        and slot.outbox.valid(self, slot, order)
                        and resource in slot.outbox.review
                    ):
                        async with self.store.atomic():
                            await self.store.append(
                                "worker",
                                name,
                                {**metadata, "reason": "Neue Beobachtung vor Übergabe"},
                            )
                            await self.store.release(name, resource)
                        slot.uncertain.discard(resource)
                        slot.outbox.queue.append(order)
                        return
                    if receipt.execution == Execution.SENT:
                        if receipt.context_id:
                            registered = await self.ha.register(
                                receipt.context_id, manifest.producer_id, 60
                            )

            release_barrier()
            origin = (
                registered.status
                if registered
                else (Origin.UNKNOWN if receipt.execution == Execution.SENT else None)
            )
            feedback = Feedback(
                correlation_id=correlation,
                request_id=request_id,
                resource=resource,
                execution=receipt.execution,
                reason=receipt.reason,
                origin=origin,
            )
            # Consecutive unchanged non-sends neither accumulate nor flood the journal.
            if (
                attempted is None
                and once is None
                and slot.last_feedback.get(resource) == feedback
            ):
                return
            resolved = (
                protected
                and receipt.execution != Execution.UNKNOWN
                and origin != Origin.UNKNOWN
            )
            async with self.store.atomic():
                if protected and receipt.execution != Execution.SUPPRESSED:
                    await self.store.append(
                        "execution",
                        name,
                        {
                            **metadata,
                            "sent_at": receipt.sent_at,
                            "acknowledged_at": receipt.acknowledged_at,
                            "context_id": receipt.context_id,
                        },
                    )
                await self.store.append(
                    "feedback",
                    name,
                    {
                        **metadata,
                        **feedback.model_dump(mode="json"),
                        "origin_reasons": list(registered.reasons)
                        if registered
                        else [],
                    },
                )
                if protected and not resolved and guard:
                    guard = guard.model_copy(update={"after": datetime.now(UTC)})
                    await self.store.set_evidence(name, resource, guard)
                if resolved:
                    await self.store.release(name, resource)
            if protected and not resolved:
                slot.outbox.cancel(resource)
                if guard:
                    slot.guards[resource] = guard
            if resolved:
                slot.uncertain.discard(resource)
            if binding == slot.binding_epoch.get(resource, 0) and (
                not order or binding == order.binding
            ):
                # The worker protocol bounds each evaluation. Do not silently drop
                # feedback from a successful multi-resource evaluation.
                if (
                    once is None
                    and protected
                    and receipt.execution
                    in {Execution.SENT, Execution.REJECTED, Execution.UNKNOWN}
                ):
                    slot.dispatched[resource] = key
                slot.last_feedback[resource] = feedback
                slot.feedback.append(feedback)
