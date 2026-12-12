from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import uuid4

from kaleido import VERSION
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin, mark_working
from kaleido.core.settings import SettingsConflict, configuration_for
from kaleido.core.work_process import Request, Worker
from kaleido.ports.interfaces import (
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
    Desired,
    Document,
    Evaluation,
    Execution,
    Feedback,
    FieldValue,
    Once,
    Origin,
    PluginState,
)

log = logging.getLogger(__name__)


@dataclass
class Slot:
    plugin: Plugin
    state: Document
    status: PluginState = PluginState.SETUP
    worker: Worker | None = None
    task: asyncio.Task[None] | None = None
    settings_revision: int = 0
    evaluation_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    generation: int = 0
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

    def offer(self, cause: str) -> None:
        self.generation += 1
        self.cause = cause
        self.wakeup.set()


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
    ) -> None:
        self.store = store
        self.settings = settings
        self.ha = ha
        self.resolver = resolver
        self.prisma_ready = prisma_ready
        self.authority = authority
        self.enabled = False
        self.slots: dict[str, Slot] = {}
        self.publication: Publication | None = None
        self.management = asyncio.Lock()
        self.send_lock = asyncio.Lock()
        self.first_snapshot = asyncio.Event()

    async def add(self, plugin: Plugin, migrations: dict[str, str]) -> None:
        name = plugin.manifest.id
        if name in self.slots:
            raise ValueError("Duplicate plugin")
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
        self.slots[name] = Slot(plugin, state)

        self.slots[name].settings_revision = revision

    def public_settings(self, slot: Slot) -> bool:
        return bool(
            self.settings
            and self.settings.public_parameters(slot.plugin.manifest.config_schema)
            and self.settings.public_parameters(slot.plugin.configuration)
        )

    async def configure(
        self, name: str, expected: int, schema_version: int, configuration: Document
    ) -> None:
        async with self.management:
            slot = self.slots[name]
            if not self.settings or not self.public_settings(slot):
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
                revision = await self.settings.write_settings(
                    name, expected, manifest.config_revision, values
                )
                if revision is None:
                    raise SettingsConflict
                if revision != slot.settings_revision:
                    slot.plugin = replace(slot.plugin, configuration=values)
                    slot.settings_revision = revision
                    slot.last_decision = None
                    if slot.task is not None:
                        slot.offer("configuration")

    async def remove(self, name: str) -> None:
        async with self.management:
            await self._pause(self.slots[name])
            await self.store.set_active(name, False)
            del self.slots[name]

    async def set_active(
        self, name: str, enabled: bool, *, manual: bool = True
    ) -> None:
        async with self.management:
            slot = self.slots[name]
            if enabled:
                if slot.task is not None:
                    return
                if self.publication is None or not self.prisma_ready():
                    raise ValueError("A confirmed Prisma snapshot is required")
                claimed = self._claims(slot)
                for other in self.slots.values():
                    if (
                        other is not slot
                        and other.task is not None
                        and claimed & self._claims(other)
                    ):
                        raise ValueError(
                            "Another plugin already claims the same target"
                        )
                await self.store.set_active(name, True)
                if manual:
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
                    slot.uncertain.clear()
                    slot.dispatched.clear()
                    slot.last_feedback.clear()
                slot.status = PluginState.ACTIVE
                slot.task = asyncio.create_task(self._run(slot), name=f"plugin:{name}")
                slot.offer("activation")
            else:
                await self._pause(slot)
                await self.store.set_active(name, False)

    async def restore_active(self) -> None:
        while True:
            await self.first_snapshot.wait()
            if self.publication is not None and self.prisma_ready():
                break
            self.first_snapshot.clear()
        for name in sorted(self.slots):
            try:
                if await self.store.active(name):
                    await self.set_active(name, True, manual=False)
            except Exception:
                log.warning("Stored plugin activation could not be restored")

    def _claims(self, slot: Slot) -> set[str]:
        if not self.publication:
            return set()
        claimed: set[str] = set()
        for resource in slot.plugin.manifest.resources:
            entity = self.resolver.resolve(self.publication.fields, resource)
            if entity is not None:
                claimed.add(entity)
                claimed.update(self.ha.members(entity) or ())
        return claimed

    async def _pause(self, slot: Slot) -> None:
        slot.status = PluginState.PAUSED
        slot.generation += 1
        slot.desired.clear()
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
        self.set_enabled(False)
        await asyncio.gather(*(self._pause(slot) for slot in self.slots.values()))

    def set_enabled(self, enabled: bool) -> None:
        if self.enabled != enabled:
            self.enabled = enabled
            self.refresh("send_permission")

    def refresh(self, cause: str) -> None:
        for slot in self.slots.values():
            if slot.task is not None:
                slot.offer(cause)

    def update(self, publication: Publication | None) -> None:
        previous, self.publication = self.publication, publication
        if publication is None:
            self.refresh("prisma_unavailable")
            return
        self.first_snapshot.set()
        for slot in self.slots.values():
            if slot.task is None:
                continue
            if (
                publication.full_snapshot
                or previous is None
                or previous.epoch != publication.epoch
                or self._inputs(slot, previous) != self._inputs(slot, publication)
                or self._targets(slot, previous) != self._targets(slot, publication)
            ):
                slot.offer("prisma_publication")

    @staticmethod
    def _inputs(
        slot: Slot, publication: Publication
    ) -> dict[str, dict[str, FieldValue]]:
        fields: dict[str, dict[str, FieldValue]] = {}
        manifest = slot.plugin.manifest
        refs = {(item.contract, item.field) for item in manifest.inputs}
        for contract, name in sorted(refs):
            if (value := publication.fields.get(contract, {}).get(name)) is not None:
                fields.setdefault(contract, {})[name] = value
        return fields

    def _targets(self, slot: Slot, publication: Publication) -> dict[str, str | None]:
        return {
            resource: self.resolver.resolve(publication.fields, resource)
            for resource in slot.plugin.manifest.resources
        }

    async def _start_worker(self, slot: Slot) -> None:
        plugin = slot.plugin
        worker = Worker(plugin.directory, plugin.manifest.entrypoint)
        slot.worker = worker
        await worker.ready()
        await asyncio.to_thread(mark_working, plugin)
        slot.status = PluginState.ACTIVE

    async def _run(self, slot: Slot) -> None:
        restart = True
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
                publication = self.publication
                if publication is None or not self.prisma_ready():
                    continue
                async with slot.evaluation_lock:
                    if publication is self.publication and self.prisma_ready():
                        await self._evaluate(slot, worker, publication)
                    elif self.publication is not None and self.prisma_ready():
                        slot.offer("prisma_publication")
                restart = True
            except asyncio.CancelledError:
                raise
            except Exception:
                slot.status = PluginState.FAULTED
                slot.faults += 1
                slot.generation += 1
                if slot.worker is not None:
                    await slot.worker.close()
                    slot.worker = None
                log.warning("Plugin evaluation stopped")
                try:
                    await self.store.append(
                        "worker",
                        slot.plugin.manifest.id,
                        {
                            "reason": "Worker or evaluation failed",
                            "faults": slot.faults,
                        },
                    )
                except Exception:
                    log.warning("Worker fault journal unavailable")
                if not restart:
                    await asyncio.sleep(5)
                restart = False
                slot.offer("worker_restart")

    async def _evaluate(
        self, slot: Slot, worker: Worker, publication: Publication
    ) -> None:
        generation, ha_generation = slot.generation, self.ha.generation
        feedback = tuple(slot.feedback)
        request = Request(
            inputs=self._inputs(slot, publication),
            state=slot.state,
            configuration=slot.plugin.configuration,
            now=datetime.now(UTC),
            feedback=feedback,
        )
        result = await worker.evaluate(request)
        if generation != slot.generation or not self.prisma_ready():
            return
        finished = datetime.now(UTC)
        decision, signature = self._decision(
            slot, publication, request, result, finished
        )
        name = slot.plugin.manifest.id
        await self.store.evaluation(name, slot.state, result.state, decision)
        if decision is not None:
            slot.last_decision = signature
            slot.correlation = str(decision["correlation_id"])
        slot.state = result.state
        del slot.feedback[: len(feedback)]
        if generation != slot.generation or not self.prisma_ready():
            return
        slot.desired = result.desired
        current = {
            resource for resource, desired in result.desired.items() if desired.action
        }
        for resource in slot.dispatched.keys() - current:
            del slot.dispatched[resource]
        if slot.timer is not None:
            slot.timer.cancel()
            slot.timer = None
        if result.due_at is not None and result.due_at > finished:
            slot.timer = asyncio.get_running_loop().call_later(
                (result.due_at - finished).total_seconds(),
                slot.offer,
                "deadline",
            )

        def valid() -> bool:
            return (
                slot.generation == generation
                and self.enabled
                and self.prisma_ready()
                and self.ha.ready
                and self.ha.generation == ha_generation
                and slot.status == PluginState.ACTIVE
            )

        for resource, desired in result.desired.items():
            if desired.action is not None:
                await self._dispatch(slot, publication, resource, desired.action, valid)
        for once in result.once:
            await self._dispatch(
                slot, publication, once.resource, once.action, valid, once
            )

    def _decision(
        self,
        slot: Slot,
        publication: Publication,
        request: Request,
        result: Evaluation,
        finished: datetime,
    ) -> tuple[Document | None, str]:
        inputs = request.model_dump(mode="json")["inputs"]
        output = result.model_dump(mode="json", exclude={"state"})
        targets = self._targets(slot, publication)
        signature = json.dumps(
            [inputs, targets, output, result.state, self.enabled], sort_keys=True
        )
        if signature == slot.last_decision:
            return None, signature
        manifest = slot.plugin.manifest
        event_at = max(
            (
                stamp
                for contract, stamp in publication.published_at.items()
                if contract in request.inputs
            ),
            default=None,
        )
        return {
            "correlation_id": uuid4().hex,
            "producer_id": manifest.producer_id,
            "plugin_version": manifest.version,
            "core_version": VERSION,
            "sdk_version": SDK_VERSION,
            "kernel": manifest.entrypoint,
            "config_revision": manifest.config_revision,
            "settings_revision": slot.settings_revision,
            "configuration": request.configuration,
            "cause": slot.cause,
            "inputs": inputs,
            "resolved_targets": targets,
            "prior_state": request.state,
            "feedback": [item.model_dump(mode="json") for item in request.feedback],
            "installation_ref": publication.installation_ref,
            "epoch": publication.epoch,
            "publication_seq": publication.sequence,
            "result": output,
            "prisma_at": event_at.isoformat() if event_at else None,
            "received_at": publication.received.isoformat(),
            "evaluated_at": request.now.isoformat(),
            "finished_at": finished.isoformat(),
            "sending_enabled": self.enabled,
        }, signature

    async def _dispatch(
        self,
        slot: Slot,
        publication: Publication,
        resource: str,
        action: Action,
        valid: Callable[[], bool],
        once: Once | None = None,
    ) -> None:
        manifest = slot.plugin.manifest
        name = manifest.id
        entity = (
            None
            if action.service_only
            else self.resolver.resolve(publication.fields, resource)
        )
        key = json.dumps([entity, action.model_dump(mode="json")], sort_keys=True)
        last = slot.last_feedback.get(resource)
        if (
            once is None
            and slot.dispatched.get(resource) == key
            and (last is None or last.execution != Execution.UNKNOWN)
        ):
            return
        metadata: Document = {
            "correlation_id": slot.correlation,
            "resource": resource,
            "entity": entity,
            "action": action.model_dump(mode="json"),
            "action_id": once.id if once else None,
        }
        attempted = None
        registered = None
        async with self.send_lock:
            if slot.status == PluginState.PAUSED or not self.enabled:
                receipt = Receipt(Execution.PAUSED, "Sending is disabled")
            elif not valid():
                receipt = Receipt(
                    Execution.SUPPRESSED, "Publication or transport changed"
                )
            elif resource in slot.uncertain:
                receipt = Receipt(
                    Execution.SUPPRESSED, "Prior outcome or origin is uncertain"
                )
            else:
                checked = self.authority.check(
                    manifest, resource, action, entity, self.ha
                )
                conflicts = any(
                    other is not slot
                    and other.task is not None
                    and entity in self._claims(other)
                    for other in self.slots.values()
                )
                if conflicts:
                    receipt = Receipt(
                        Execution.NO_AUTHORITY, "Another plugin claims this target"
                    )
                elif checked is not None:
                    receipt = checked
                elif once and (
                    once.valid_until <= datetime.now(UTC)
                    or not await self.store.reserve(name, once.id)
                ):
                    return
                else:

                    def still_valid() -> bool:
                        return valid() and (
                            once is None or once.valid_until > datetime.now(UTC)
                        )

                    attempted = datetime.now(UTC).isoformat()
                    receipt = await self.ha.call(action, entity, still_valid)
                    acknowledged = datetime.now(UTC).isoformat()
                    if receipt.execution in {
                        Execution.SENT,
                        Execution.UNKNOWN,
                        Execution.REJECTED,
                    }:
                        slot.dispatched[resource] = key
                    if receipt.execution == Execution.UNKNOWN:
                        slot.uncertain.add(resource)
                    if receipt.execution == Execution.SENT:
                        if receipt.context_id:
                            registered = await self.ha.register(
                                receipt.context_id, manifest.producer_id, 60
                            )
                            if registered.status == Origin.UNKNOWN:
                                slot.uncertain.add(resource)
                        else:
                            slot.uncertain.add(resource)
                    await self.store.append(
                        "execution",
                        name,
                        {
                            **metadata,
                            "sent_at": attempted,
                            "acknowledged_at": acknowledged,
                            "context_id": receipt.context_id,
                        },
                    )
            origin = (
                registered.status
                if registered
                else (Origin.UNKNOWN if receipt.execution == Execution.SENT else None)
            )
            feedback = Feedback(
                correlation_id=slot.correlation,
                resource=resource,
                execution=receipt.execution,
                reason=receipt.reason,
                origin=origin,
            )
            # Consecutive unchanged non-sends neither accumulate nor flood the journal.
            if attempted is None and slot.last_feedback.get(resource) == feedback:
                return
            slot.last_feedback[resource] = feedback
            slot.feedback.append(feedback)
            del slot.feedback[:-32]
            await self.store.append(
                "feedback",
                name,
                {
                    **metadata,
                    **feedback.model_dump(mode="json"),
                    "origin_reasons": list(registered.reasons) if registered else [],
                },
            )
