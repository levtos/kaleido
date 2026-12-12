"""Exercise dispatch ordering without any connection to Home Assistant."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from test_e0 import RESOURCE, TARGET, Memory, add_plugin, publication

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.runtime import Runtime
from kaleido.ports.interfaces import Receipt, Registration
from kaleido_sdk import Action, Desired, Evaluation, Execution, Once, Origin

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
    assert memory.rows[-1]["payload"]["entity"] == TARGET
    assert memory.rows[-1]["payload"]["execution"] == "sent"
    assert not await memory.guarded(NAME)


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
