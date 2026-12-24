"""Buttons and motion from Prisma (design K-G §4)."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest
from aiohttp import web
from lamps import Lights, Store, lamps
from test_e0 import ROOT, stop, until

from kaleido.adapters.prisma import PrismaResolver
from kaleido.adapters.prisma_events import EventReason, PrismaEvents, arrivals
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import OPEN_EVENTS, Runtime
from kaleido.host.security import JsonLog, Redactor
from kaleido.ports.interfaces import Publication
from kaleido_sdk import (
    Evaluation,
    Manifest,
    PluginState,
    PrismaEvent,
    selections,
)

BUTTON = PrismaEvent(stream="button")
MOTION = PrismaEvent(stream="motion", contract="fixture.hallway")
EVENTS = {
    "press": {
        "ttl_seconds": 30,
        "prisma": {"stream": "button"},
        "payload_schema": {
            "type": "object",
            "required": ["button"],
            "properties": {"button": {"type": "string"}, "gesture": {}},
        },
    },
    "walk": {
        "ttl_seconds": 30,
        "prisma": {"stream": "motion", "contract": "fixture.hallway"},
        "payload_schema": {"properties": {"active": {"type": "boolean"}}},
    },
    "tap": {"ttl_seconds": 30, "payload_schema": {}},
}


def manifest(name="one", events=EVENTS, version="0.3.0"):
    return Manifest.model_validate(
        {
            "id": name,
            "version": "1.0.0",
            "sdk_version": version,
            "producer_id": f"fixture.{name}",
            "entrypoint": "fixture:evaluate",
            "resources": {},
            "config_schema": {"type": "object"},
            "config_revision": 1,
            "storage_revision": 1,
            "legacy": "Synthetic",
            "events": events,
        }
    )


class Peer:
    """Both Prisma streams with the cursor rules of version 1.3.0."""

    def __init__(self):
        self.epoch = "epoch-a"
        self.rows = {None: [], "fixture.hallway": []}
        self.heads = {None: 0, "fixture.hallway": 0}
        self.asked = []
        self.status = None
        self.headers = {}
        self.answer = None

    def add(self, contract=None, *, age=0, **fields):
        self.heads[contract] += 1
        at = datetime.now(UTC) - timedelta(seconds=age)
        row = {
            "event_id": f"{contract or 'button'}-{self.heads[contract]}",
            "stream_epoch": self.epoch,
            "seq": self.heads[contract],
            "occurred_at": at.isoformat(),
            "valid_until": (at + timedelta(seconds=30)).isoformat(),
            "button": "on_key",
            "gesture": "short",
            "source": "room",
            "active": True,
            "brand_new_field": 1,
            **fields,
        }
        self.rows[contract].append(row)
        return row

    async def handle(self, request):
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer fixture-consumer"
        contract, after = request.query.get("motion"), request.query.get("after")
        self.asked.append((contract, after))
        if self.status:
            return web.json_response({}, status=self.status, headers=self.headers)
        if self.answer is not None:
            return web.json_response(self.answer)
        if contract not in self.rows:
            raise web.HTTPNotFound
        head = self.heads[contract]
        result = {"cursor": f"{self.epoch}:{head}", "events": [], "status": "ok"}
        if after is not None:
            epoch, _, seq = after.rpartition(":")
            rows = [r for r in self.rows[contract] if r["seq"] > int(seq)]
            now = datetime.now(UTC)
            if (
                epoch != self.epoch
                or len(rows) != head - int(seq)
                or any(datetime.fromisoformat(r["valid_until"]) <= now for r in rows)
            ):
                result["status"] = "resync_required"
            elif rows:
                result["events"] = rows[:64]
                result["cursor"] = f"{epoch}:{rows[:64][-1]['seq']}"
        return web.json_response(result)


def publication(sequence=1, epoch="epoch-a", sleep=None, motion=1):
    sequences = {"fixture.hallway": motion}
    types = {"fixture.hallway": "presence.hallway"}
    if sleep is not None:
        sequences["fixture.sleep"], types["fixture.sleep"] = sleep, "sleep.flow"
    base = lamps({}, sequence, epoch=epoch)
    return Publication(
        base.fields,
        base.installation_ref,
        epoch,
        sequence,
        base.received,
        contract_sequences=sequences,
        types=types,
    )


def runtime(store=None):
    rt = Runtime(
        store or Store(),
        Lights(),
        PrismaResolver(),
        lambda: True,
        Authority({}),
    )
    return rt


async def join(rt, name="one", events=EVENTS):
    await rt.add(Plugin(manifest(name, events), ROOT, {}), {})
    slot = rt.slots[name]
    slot.status = PluginState.ACTIVE
    slot.activation = f"{name}-1"
    slot.task = asyncio.create_task(asyncio.sleep(0))
    return slot


class Seen:
    def __init__(self):
        self.events = []

    async def evaluate(self, request):
        self.events += request.context.events
        return Evaluation(desired={}, reasons=(), due_at=None, state={})


@pytest.fixture
async def setup(aiohttp_server):
    peer = Peer()
    app = web.Application()
    app.router.add_get("/api/v1/button-events", peer.handle)
    server = await aiohttp_server(app)
    now = [1000.0]
    rt = runtime()
    reader = PrismaEvents(
        str(server.make_url("/")), "fixture-consumer", rt, clock=lambda: now[0]
    )

    def publish(item):
        rt.update(item)
        reader.notice(item)

    async with aiohttp.ClientSession() as session:

        async def work():
            """Everything due now, then the delay until the next question."""
            for _ in range(20):
                stream, wait = reader._next()
                if stream is None:
                    return wait
                await reader._read(session, stream)
            raise AssertionError("The reader spins")

        yield peer, rt, reader, publish, work, now


def held(slot):
    return [(ev.kind, ev.sequence, ev.order) for ev in slot.events]


async def test_starts_without_replay_and_keeps_two_fast_presses(setup):
    peer, rt, reader, publish, work, now = setup
    peer.add()
    slot = await join(rt)
    publish(publication(sleep=1))
    assert await work() == 20
    assert not slot.events and reader.reason == EventReason.READING
    peer.add()
    peer.add(gesture="long")
    peer.add("fixture.hallway")
    assert await work() == 20  # Nothing is due until Prisma announces a change.
    publish(publication(2, sleep=2, motion=2))
    await work()
    # Both streams start with number 1 or 2 here. Neither replaces the other.
    assert sorted(held(slot), key=lambda x: x[2]) == held(slot)
    assert {x[:2] for x in held(slot)} == {("press", 2), ("press", 3), ("walk", 1)}
    # Only declared fields reach the plugin.
    press = next(ev for ev in slot.events if ev.sequence == 3)
    assert press.payload == {"button": "on_key", "gesture": "long"}
    worker = Seen()
    await rt._evaluate(slot, worker, rt.publication)
    assert len(worker.events) == 3 and not slot.events
    assert {row["status"] for row in rt.store.events.values()} == {"processed"}
    decision = next(r for r in rt.store.rows if r["kind"] == "decision")
    assert decision["payload"]["cause"] == "prisma_event"


async def test_polls_buttons_every_two_seconds_without_a_sleep_contract(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication())
    assert await work() == 2
    peer.add()
    now[0] += 2
    await work()
    assert held(slot) == [("press", 1, 1)]
    # With one plugin and this pace no request ever has to wait for the limit.
    for _ in range(60):
        now[0] += 2
        assert await work() == 2
    # As soon as the sleep contract is active, publications announce a press.
    publish(publication(2, sleep=1))
    assert await work() == 20


async def test_nothing_is_read_without_an_interested_active_plugin(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"tap": EVENTS["tap"]})
    publish(publication())
    assert await work() is None and not peer.asked
    assert reader.status() == {"streams": 0, "reason": EventReason.IDLE}
    other = await join(rt, "two")
    other.task = None
    assert await work() is None and not peer.asked
    assert not slot.events


async def test_a_new_plugin_gets_nothing_old_and_takes_nothing_from_others(setup):
    peer, rt, reader, publish, work, now = setup
    events = {"press": EVENTS["press"]}
    first = await join(rt, events=events)
    publish(publication(sleep=1))
    await work()
    for _ in range(70):
        peer.add()
    second = await join(rt, "two", events)
    await work()
    # 64 open events at most, the rest is refused with a reason.
    assert len(first.events) == OPEN_EVENTS and not second.events
    assert rt.store.rows[-1]["payload"]["discarded"] == {"overflow": 6}
    peer.add()
    publish(publication(2, sleep=2))
    await work()
    assert held(second) == [("press", 71, 1)]
    # A second activation starts again behind everything known.
    second.activation = "two-2"
    peer.add()
    second.events.clear()
    await work()
    assert not second.events


async def test_gap_takes_the_new_cursor_and_evaluates_the_present(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication(sleep=1))
    await work()
    peer.add(age=31)
    slot.wakeup.clear()
    publish(publication(2, sleep=2))
    await work()
    assert not slot.events and slot.wakeup.is_set() and slot.cause == "event_gap"
    row = rt.store.rows[-1]
    assert row["kind"] == "worker" and row["payload"]["stream"] == "button"
    peer.rows[None].clear()
    peer.add()
    publish(publication(3, sleep=3))
    await work()
    assert held(slot) == [("press", 2, 1)]
    assert peer.asked[-1] == (None, "epoch-a:1")


async def test_new_epoch_starts_over_without_replay(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication(sleep=1))
    await work()
    peer.epoch, peer.rows[None], peer.heads[None] = "epoch-b", [], 0
    peer.add()
    # The answer is ahead of the publication: wait instead of guessing.
    now[0] += 20
    assert await work() == 2
    assert not slot.events
    publish(publication(1, epoch="epoch-b", sleep=1))
    await work()
    assert not slot.events
    peer.add()
    publish(publication(2, epoch="epoch-b", sleep=2))
    await work()
    assert held(slot) == [("press", 2, 1)]


@pytest.mark.parametrize("stored", [False, True])
async def test_failed_acceptance_is_repeated_without_a_second_effect(setup, stored):
    peer, rt, reader, publish, work, now = setup
    events = {"press": EVENTS["press"]}
    one, two = await join(rt, events=events), await join(rt, "two", events)
    publish(publication(sleep=1))
    await work()
    accept = rt.store.accept_event

    async def broken(plugin, session, event):
        if plugin == "two":
            if stored:
                await accept(plugin, session, event)
            raise ConnectionError
        return await accept(plugin, session, event)

    rt.store.accept_event = broken
    peer.add()
    publish(publication(2, sleep=2))
    delay = await work()
    # The other plugin already has it. The cursor waits for both.
    assert held(one) == [("press", 1, 1)] and not two.events
    assert reader.reason == EventReason.NOT_STORED and 0 < delay <= 8
    rt.store.accept_event = accept
    now[0] += delay
    await work()
    assert held(one) == held(two) == [("press", 1, 1)]
    assert reader.reason == EventReason.READING


async def test_a_hanging_plugin_does_not_delay_the_others(setup):
    peer, rt, reader, publish, work, now = setup
    events = {"press": EVENTS["press"]}
    slow, fast = await join(rt, events=events), await join(rt, "two", events)
    publish(publication(sleep=1))
    await work()
    async with slow.evaluation_lock:
        peer.add()
        publish(publication(2, sleep=2))
        await asyncio.wait_for(work(), 1)
        assert held(fast) == held(slow) == [("press", 1, 1)]


async def test_reset_during_acceptance_discards_the_event(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication(sleep=1))
    await work()
    accept = rt.store.accept_event

    async def rebound(plugin, session, event):
        result = await accept(plugin, session, event)
        slot.reset()
        return result

    rt.store.accept_event = rebound
    peer.add()
    publish(publication(2, sleep=2))
    await work()
    assert not slot.events
    assert [r["status"] for r in rt.store.events.values()] == ["discarded"]
    rt.store.accept_event = accept
    now[0] += 20
    await work()
    assert not slot.events


async def test_refused_rows_carry_a_reason(setup):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt)
    publish(publication(sleep=1))
    await work()
    peer.add(button=7)
    peer.add(occurred_at="yesterday")
    peer.add(event_id="not an identifier")
    peer.add()
    publish(publication(2, sleep=2))
    await work()
    assert held(slot) == [("press", 4, 1)]
    assert rt.store.rows[-1]["payload"]["discarded"] == {"invalid": 3}


async def test_shorter_validity_of_the_plugin_wins(setup):
    peer, rt, reader, publish, work, now = setup
    events = {"press": {**EVENTS["press"], "ttl_seconds": 5}}
    slot = await join(rt, events=events)
    publish(publication(sleep=1))
    await work()
    peer.add(age=10)
    peer.add()
    publish(publication(2, sleep=2))
    await work()
    (event,) = slot.events
    assert event.valid_until - event.occurred_at == timedelta(seconds=5)
    assert rt.store.rows[-1]["payload"]["discarded"] == {"expired": 1}


@pytest.mark.parametrize(
    ("status", "headers", "delay", "reason"),
    [
        (401, {}, 60, EventReason.TOKEN_REJECTED),
        (403, {}, 60, EventReason.TOKEN_REJECTED),
        (429, {"Retry-After": "7"}, 7, EventReason.LIMITED),
        (500, {}, 1, EventReason.UNREACHABLE),
        (302, {"Location": "/other"}, 1, EventReason.UNREACHABLE),
    ],
)
async def test_denied_reads_wait_and_continue(setup, status, headers, delay, reason):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication(sleep=1))
    await work()
    peer.status, peer.headers = status, headers
    peer.add()
    publish(publication(2, sleep=2))
    wait = await work()
    assert reader.reason == reason and reader.blocked == now[0] + delay
    peer.status = None
    now[0] += max(wait, delay)
    await work()
    if not slot.events:
        now[0] += 20
        await work()
    assert held(slot) == [("press", 1, 1)] and reader.reason == EventReason.READING


async def test_unknown_motion_contract_is_visible_and_does_not_spin(setup):
    peer, rt, reader, publish, work, now = setup
    del peer.rows["fixture.hallway"]
    await join(rt, events={"walk": EVENTS["walk"]})
    publish(publication())
    assert await work() == 20
    assert reader.reason == EventReason.REFUSED and len(peer.asked) == 1


@pytest.mark.parametrize(
    "answer",
    [
        [],
        {},
        {"cursor": 1, "events": [], "status": "ok"},
        {"cursor": "epoch-a:1", "events": [], "status": "new"},
        {"cursor": "epoch-a:1", "events": [{}] * 65, "status": "ok"},
        {"cursor": "epoch-a:1", "events": "x" * 600_000, "status": "ok"},
    ],
)
async def test_unexpected_answers_move_no_cursor(setup, answer):
    peer, rt, reader, publish, work, now = setup
    slot = await join(rt, events={"press": EVENTS["press"]})
    publish(publication(sleep=1))
    await work()
    peer.answer = answer
    publish(publication(2, sleep=2))
    assert await work() == 20 and reader.reason == EventReason.INVALID
    peer.answer = None
    peer.add()
    now[0] += 20
    await work()
    assert held(slot) == [("press", 1, 1)]


async def test_busy_motion_stays_within_the_limit_without_long_pauses(setup):
    peer, rt, reader, publish, work, now = setup
    await join(rt)
    publish(publication())
    longest, start = 0.0, now[0]
    for step in range(2, 242):
        publish(publication(step, sleep=step, motion=step))
        wait = await work()
        if wait and reader.bucket.level < 1:
            longest = max(longest, wait)
        now[0] += 0.5
    assert now[0] - start == 120
    assert len(peer.asked) <= 2 * 40 + 10 + 1
    assert longest <= 1.5


async def test_running_reader_delivers_within_a_second(setup, caplog):
    peer, rt, _, _, _, _ = setup
    slot = await join(rt)
    reader = PrismaEvents(setup[2].url.split("/api")[0], "fixture-consumer", rt)
    rt.on_listening = reader.changed
    with caplog.at_level(logging.DEBUG):
        task = asyncio.create_task(reader.run())
        try:
            rt.update(publication(sleep=1))
            reader.notice(rt.publication)
            await until(lambda: len(peer.asked) == 2)
            peer.add()
            rt.update(publication(2, sleep=2))
            reader.notice(rt.publication)
            await until(lambda: slot.events, 1)
            # While Prisma is not confirmed nothing is asked at all.
            reader.notice(None)
            await asyncio.sleep(0.05)
            count = len(peer.asked)
            reader.changed()
            await asyncio.sleep(0.05)
            assert len(peer.asked) == count
        finally:
            await stop(task)
    text = "".join(JsonLog(Redactor()).format(r) for r in caplog.records)
    assert "events_reading" in text
    assert "fixture-consumer" not in text + caplog.text


def test_rows_from_another_epoch_or_order_are_invalid():
    row = Peer().add()
    later = {**row, "seq": 2, "event_id": "b"}
    good, invalid = arrivals(
        [row, later, later, {**row, "stream_epoch": "x"}], "epoch-a"
    )
    assert [item.sequence for item in good] == [1, 2] and invalid == 2


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0"])
def test_older_manifests_cannot_name_prisma(version):
    with pytest.raises(ValueError, match="Incompatible SDK version"):
        selections(manifest(version=version), {})


def test_one_kind_for_each_prisma_stream():
    assert BUTTON.name == "button" and MOTION.name == "motion.fixture.hallway"
    with pytest.raises(ValueError, match="Duplicate Prisma event source"):
        selections(manifest(events=EVENTS | {"again": EVENTS["press"]}), {})
    for wrong in ({"stream": "button", "contract": "a"}, {"stream": "motion"}):
        with pytest.raises(ValueError, match="Only motion"):
            PrismaEvent.model_validate(wrong)
    selections(manifest(), {})
