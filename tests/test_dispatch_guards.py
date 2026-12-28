"""Exercise dispatch ordering without any connection to Home Assistant."""

import asyncio
import json
import multiprocessing
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from test_e0 import EXAMPLE, RESOURCE, ROOT, TARGET, Memory, add_plugin, publication

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.ports.interfaces import Receipt, Registration
from kaleido_sdk import (
    Action,
    Desired,
    Evaluation,
    Execution,
    Manifest,
    Once,
    Origin,
    PluginState,
)

NAME = "synthetic"
ON = Action(service="switch.turn_on")


class Transport:
    generation = 1
    ready = True
    origin = Origin.ACCEPTED
    outcome = Execution.SENT

    def __init__(self):
        self.calls = []
        self.pending = asyncio.Event()
        self.pending.set()
        self.started = asyncio.Event()

    def members(self, entity):
        return frozenset({entity})

    def allows(self, service, entity):
        return entity == TARGET and service.startswith("switch.")

    async def call(self, action, entity, valid):
        if not valid():
            return Receipt(Execution.SUPPRESSED)
        self.calls.append(entity)
        self.started.set()
        await self.pending.wait()
        return Receipt(self.outcome, context_id="synthetic-context")

    async def register(self, *args):
        return Registration(self.origin)


async def create(tmp_path, memory, ha):
    rt = Runtime(
        memory,
        ha,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: "kaleido:synthetic"}),
    )
    slot = await add_plugin(rt, tmp_path)
    rt.update(publication())
    rt._bind(slot, rt.publication)
    rt.set_enabled(True)
    return rt, slot


@pytest.mark.parametrize("uncertainty", ["receipt", "origin", "crash"])
async def test_unresolved_request_survives_restart(tmp_path, uncertainty):
    memory, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, memory, ha)
    if uncertainty == "receipt":
        ha.outcome = Execution.UNKNOWN
    if uncertainty == "origin":
        ha.origin = Origin.UNKNOWN
    if uncertainty == "crash":
        ha.pending.clear()
    task = asyncio.create_task(
        rt._dispatch(slot, publication(), RESOURCE, ON, lambda: True)
    )
    await asyncio.wait_for(ha.started.wait(), 2)
    if uncertainty == "crash":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await task
    await rt.close()
    assert await memory.guarded(NAME) == {RESOURCE}
    resumed, restored = await create(tmp_path, memory, ha)
    assert restored.uncertain == {RESOURCE}
    await resumed._dispatch(restored, publication(), RESOURCE, ON, lambda: True)
    assert len(ha.calls) == 1
    assert restored.feedback[-1].execution == Execution.SUPPRESSED
    await resumed.close()


async def test_old_target_receipt_is_journal_only_even_after_a_b_a(tmp_path):
    memory, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, memory, ha)
    ha.pending.clear()
    task = asyncio.create_task(
        rt._dispatch(slot, publication(), RESOURCE, ON, lambda: True)
    )
    await asyncio.wait_for(ha.started.wait(), 2)
    rt._bind(slot, publication(2, entity="switch.other"))
    rt._bind(slot, publication(3))
    ha.pending.set()
    await task
    assert not slot.last_feedback and not slot.dispatched and not slot.feedback
    payload = memory.rows[-1]["payload"]
    assert payload["resource"] == RESOURCE
    assert payload["binding_ref"] == PrismaResolver().reference(RESOURCE, TARGET)
    assert TARGET not in json.dumps(memory.rows)
    assert memory.rows[-1]["payload"]["execution"] == "sent"
    assert not await memory.guarded(NAME)


async def test_binding_changes_discard_rest_of_inflight_evaluation(tmp_path):
    memory, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, memory, ha)
    slot.status = PluginState.ACTIVE
    ha.pending.clear()

    class Response:
        async def evaluate(self, request):
            return Evaluation(
                desired={RESOURCE: Desired(value=True, action=ON)},
                state={},
                reasons=(),
                due_at=None,
                once=(
                    Once(
                        id="old-binding",
                        resource=RESOURCE,
                        action=ON,
                        valid_until=request.now + timedelta(seconds=5),
                    ),
                ),
            )

    async def evaluate():
        await rt._evaluate(slot, Response(), publication())

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(evaluate())
        try:
            await asyncio.wait_for(ha.started.wait(), 2)
            for snapshot in (publication(2, entity="switch.other"), publication(3)):
                rt._bind(slot, snapshot)
                slot.offer("prisma_publication")
        finally:
            ha.pending.set()

    assert ha.calls == [TARGET]
    assert not slot.last_feedback and not slot.dispatched and not slot.feedback
    assert await memory.reserve(NAME, "old-binding")


async def test_no_send_after_permission_changes_during_database_write(tmp_path):
    class PauseDuringWrite(Memory):
        async def protect(self, plugin, resource):
            rt.set_enabled(False)
            return await super().protect(plugin, resource)

    memory, ha = PauseDuringWrite(), Transport()
    rt, slot = await create(tmp_path, memory, ha)
    await rt._dispatch(slot, publication(), RESOURCE, ON, lambda: True)
    assert ha.calls == [] and not slot.uncertain
    assert slot.feedback[-1].execution == Execution.SUPPRESSED
    assert not await memory.guarded(NAME)


async def test_more_than_32_receipts_delivered_together_and_once_not_replayed(tmp_path):
    memory, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, memory, ha)
    for index in range(40):
        item = Once(
            id=f"action-{index}",
            action=ON,
            resource=RESOURCE,
            valid_until=datetime.now(UTC) + timedelta(seconds=5),
        )
        await rt._dispatch(slot, publication(), RESOURCE, ON, lambda: True, item)
    assert len(ha.calls) == 40
    await rt._dispatch(slot, publication(), RESOURCE, ON, lambda: True, item)
    assert len(ha.calls) == 40 and slot.feedback[-1].execution == Execution.SUPPRESSED

    class Result:
        async def evaluate(self, request):
            assert len(request.feedback) == 41
            return Evaluation(desired={}, state={}, reasons=(), due_at=None)

    await rt._evaluate(slot, Result(), publication())
    assert not slot.feedback


async def test_invalid_result_never_revokes_and_deadline_during_evaluation_is_kept(
    tmp_path,
):
    rt, slot = await create(tmp_path, Memory(), Transport())
    slot.desired = {RESOURCE: Desired(value=True)}

    class Response:
        async def evaluate(self, request):
            await asyncio.sleep(0.01)
            return Evaluation(
                desired=self.desired,
                state={},
                reasons=(),
                due_at=request.now + timedelta(milliseconds=1),
            )

    worker = Response()
    worker.desired = {"unregistered": Desired(value=False)}
    with pytest.raises(ValueError, match="Undeclared"):
        await rt._evaluate(slot, worker, publication())
    assert slot.desired[RESOURCE].value
    worker.desired = {}
    await rt._evaluate(slot, worker, publication())
    await asyncio.wait_for(slot.wakeup.wait(), 1)
    assert slot.cause == "deadline" and slot.desired == {}
    await rt.close()


async def test_unverified_transport_effects_never_reach_websocket():
    ha = HomeAssistantSocket("ws://localhost", "", TARGET)
    ha.direct = ha.ready = True
    ha.catalog = {ON.service: "{}"}

    async def unexpected(*args):
        pytest.fail("unverified dispatch")

    ha._request = unexpected
    for entity, action in (
        (TARGET, Action(service=ON.service, data={"entity_id": "switch.other"})),
        (TARGET, Action(service=ON.service, service_only=True)),
        (TARGET, Action(service="script.turn_on")),
        ("scene.fixture", ON),
        ("group.fixture", ON),
        ("switch.other", ON),
        (None, ON),
    ):
        result = await ha.call(action, entity, lambda: True)
        assert result.execution == Execution.REJECTED


@pytest.mark.parametrize(
    ("acknowledgement", "execution", "origin"),
    [
        ({"success": False}, Execution.REJECTED, Origin.REJECTED),
        ({}, Execution.UNKNOWN, Origin.UNKNOWN),
        ({"success": 0}, Execution.UNKNOWN, Origin.UNKNOWN),
    ],
)
async def test_confirmed_rejection_is_distinct_from_invalid_acknowledgement(
    acknowledgement, execution, origin
):
    ha = HomeAssistantSocket("ws://localhost", "", TARGET)
    ha.direct = ha.ready = True
    ha.catalog = {
        ON.service: "{}",
        "traber.register_context": '{"fields":{"context_id":{},"producer_id":{},"lifetime_s":{}}}',
    }

    async def request(*args):
        return acknowledgement

    ha._request = request
    assert (await ha.call(ON, TARGET, lambda: True)).execution == execution
    assert (await ha.register("synthetic-context", NAME, 60)).status == origin


async def postgres_runtime(store, transport, name):
    manifest = Manifest.model_validate_json((EXAMPLE / "manifest.json").read_bytes())
    plugin = Plugin(manifest.model_copy(update={"id": name}), EXAMPLE, {})
    runtime = Runtime(
        store,
        transport,
        PrismaResolver(),
        lambda: True,
        Authority({TARGET: f"kaleido:{name}"}),
    )
    await runtime.add(plugin, migrations_from(EXAMPLE / "migrations"))
    snapshot = publication()
    runtime.update(snapshot)
    slot = runtime.slots[name]
    runtime._bind(slot, snapshot)
    runtime.set_enabled(True)
    return runtime, slot, snapshot


def crash_during_dispatch(name, phase, marker):
    class CrashTransport(Transport):
        async def call(self, action, entity, valid):
            assert valid()
            if phase == "before":
                os._exit(73)
            marker.write_text(entity, encoding="utf-8")
            if phase == "during":
                os._exit(73)
            return Receipt(Execution.SENT, context_id="synthetic-context")

    async def send():
        class CrashStore(Postgres):
            async def append(self, kind, plugin, payload):
                await super().append(kind, plugin, payload)
                if phase == "after" and kind == "feedback":
                    os._exit(73)

        store = await CrashStore.open(
            migrations_from(ROOT / "migrations"),
            lambda value: value,
            dsn=os.environ["KALEIDO_TEST_DATABASE"],
        )
        runtime, slot, snapshot = await postgres_runtime(store, CrashTransport(), name)
        await runtime._dispatch(
            slot,
            snapshot,
            RESOURCE,
            ON,
            lambda: True,
            Once(
                id="crash-once",
                resource=RESOURCE,
                action=ON,
                valid_until=datetime.now(UTC) + timedelta(seconds=30),
            ),
        )
        # A committed receipt may release the guard. An already claimed action
        # must still never be executed twice.
        if phase == "finalized":
            os._exit(73)

    asyncio.run(send())


@pytest.mark.skipif(
    not os.environ.get("KALEIDO_TEST_DATABASE"), reason="Isolated PostgreSQL required"
)
@pytest.mark.parametrize("phase", ["before", "during", "after", "finalized"])
async def test_postgres_guards_and_once_survive_process_exit(tmp_path: Path, phase):
    name = f"crash_{uuid4().hex}"
    marker = tmp_path / "synthetic-send"
    process = multiprocessing.get_context("spawn").Process(
        target=crash_during_dispatch, args=(name, phase, marker)
    )
    process.start()
    try:
        await asyncio.to_thread(process.join, 15)
        assert process.exitcode == 73
    finally:
        if process.is_alive():
            process.kill()
            await asyncio.to_thread(process.join, 5)
        process.close()

    assert marker.exists() == (phase != "before")
    if marker.exists():
        assert marker.read_text(encoding="utf-8") == TARGET
    store = await Postgres.open(
        migrations_from(ROOT / "migrations"),
        lambda value: value,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )
    try:
        transport = Transport()
        runtime, slot, snapshot = await postgres_runtime(store, transport, name)
        try:
            assert slot.uncertain == (set() if phase == "finalized" else {RESOURCE})
            if phase != "finalized":
                await runtime._dispatch(slot, snapshot, RESOURCE, ON, lambda: True)
                assert slot.feedback[-1].execution == Execution.SUPPRESSED
            assert not await store.reserve(name, "crash-once")
            await runtime._dispatch(
                slot,
                snapshot,
                RESOURCE,
                ON,
                lambda: True,
                Once(
                    id="crash-once",
                    resource=RESOURCE,
                    action=ON,
                    valid_until=datetime.now(UTC) + timedelta(seconds=30),
                ),
            )
            assert transport.calls == []
        finally:
            await runtime.close()
    finally:
        await store.pool.close()


@pytest.mark.parametrize("reply", [{"success": False}, {}, None])
async def test_context_switches_with_catalogue_without_replaying(reply):
    ha = HomeAssistantSocket("ws://localhost", "", TARGET)
    sent = []

    async def request(command):
        sent.append(command)
        return reply

    ha._request = request
    assert (await ha.register("example", NAME, 60)).status == Origin.UNKNOWN
    assert not sent
    for domains in [("traber",), ("orbis",), ("traber", "orbis"), ("traber",)]:
        ha.catalog = {
            f"{name}.register_context": '{"fields":{"context_id":{},"producer_id":{},"lifetime_s":{}}}'
            for name in domains
        }
        if len(domains) > 1:
            count = len(sent)
            assert (await ha.register("example", NAME, 60)).status == Origin.UNKNOWN
            assert len(sent) == count
            ha.ha_connection = "orbis"
        await ha.register("example", NAME, 60)
        ha.ha_connection = ""
    assert [row["domain"] for row in sent] == ["traber", "orbis", "orbis", "traber"]
    for row in sent:
        assert row["service"] == "register_context"
        assert row["return_response"] is True
        assert row["service_data"] == {
            "context_id": "example",
            "producer_id": NAME,
            "lifetime_s": 60,
        }


async def test_context_discovery_rejects_wrong_schema_and_wrong_override():
    ha = HomeAssistantSocket("ws://localhost", "", None)
    sent = []

    async def request(cmd):
        sent.append(cmd)

    ha._request = request
    ha.catalog = {
        "other.register_context": "{}",
        "fixture.register_context": '{"fields":{"context_id":{},"producer_id":{},"lifetime_s":{}}}',
    }
    ha.ha_connection = "other"
    await ha.register("fixture", NAME, 60)
    assert not sent
    ha.ha_connection = ""
    await ha.register("fixture", NAME, 60)
    assert [row["domain"] for row in sent] == ["fixture"]
