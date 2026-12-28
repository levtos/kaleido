"""K-E on a real worker, PostgreSQL and a loopback HA WebSocket."""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from statistics import median, quantiles
from time import monotonic
from uuid import uuid4

import pytest
from aiohttp import web
from lamps import lamp, lamps, resolver
from test_dispatch_guards import Transport
from test_e0 import ROOT, stop, until
from test_joint import database as database
from test_joint import package

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import migrate, migrations_from
from kaleido.api.http import RUNTIME, RuntimeRef, install_routes
from kaleido.core.authority import Authority
from kaleido.core.plugins import install
from kaleido.core.runtime import Runtime
from kaleido.ports.interfaces import Arrival
from kaleido_sdk import Action, Execution, PrismaEvent
from kaleido_sdk.testing import published

PROBE = ROOT / "examples/plugin-channel-probe"
NAMES = [f"fixture.r{i:02}" for i in range(20)]
TARGETS = {name: "light." + name.split(".")[1] for name in NAMES}
PINS = {target: f"entry_{i}" for i, target in enumerate(TARGETS.values())}
PINS.update({"switch.relay": "relay", "light.redirect": "wrapper"})


def fixture(levels, tick=1, observed=None, quality="healthy"):
    stamp = observed or datetime.now(UTC)
    return lamps(
        {
            r: lamp(
                r,
                False,
                at=stamp,
                origin="automatic",
                observation=f"sample{tick}",
                quality=quality,
                brightness=None,
            )
            for r in levels
        },
        tick,
        extra={
            "fixture.commands": {
                "levels": published(dict(levels)),
                "tick": published(tick),
            }
        },
    )


class Peer:
    def __init__(self):
        self.release = asyncio.Event()
        self.sent = []
        self.origins = []
        self.snapshots = 0
        self.devices = []
        self.registry = {}
        for i, (target, pin) in enumerate(PINS.items()):
            platform = (
                "shelly"
                if pin == "relay"
                else "switch_as_x"
                if pin == "wrapper"
                else "mqtt"
            )
            device = f"d{max(i, 1)}"
            if i != 0:
                self.devices.append(
                    dict(id=device, identifiers=[[platform, f"zigbee2mqtt_0x{i:016x}"]])
                )
            self.registry[target] = dict(
                platform=platform,
                device_id=device,
                entity_id=target,
                id=pin,
                unique_id=f"u{i}",
            )

    async def connect(self, request):
        ws = self.ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        await ws.receive_json()
        await ws.send_json({"type": "auth_ok"})
        async for message in ws:
            data = message.json()
            kind = data["type"]
            result = {}
            if kind == "get_services":
                result = {
                    domain: {"turn_on": {}, "turn_off": {}}
                    for domain in ["light", "switch"]
                }
                result["traber"] = {
                    "register_context": {
                        "fields": {
                            "context_id": {},
                            "producer_id": {},
                            "lifetime_s": {},
                        }
                    }
                }
            elif kind == "get_states":
                self.snapshots += 1
                result = [{"entity_id": key, "state": "off"} for key in PINS]
            elif kind == "config/device_registry/list":
                result = self.devices
            elif kind == "config/entity_registry/get":
                result = self.registry[data["entity_id"]]
            elif kind == "call_service":
                if data["domain"] == "traber":
                    self.origins.append(data["service_data"])
                    result = {"response": {"status": "accepted"}}
                else:
                    self.sent.append(
                        (data["target"]["entity_id"], data["service_data"], monotonic())
                    )
                    await self.release.wait()
                    result = {"context": {"id": "c" + str(len(self.sent))}}
            else:
                assert kind in ("subscribe_events", "get_config")
            await ws.send_json(
                dict(id=data["id"], type="result", success=True, result=result)
            )
        return ws


async def setup(tmp_path, db, ha, resources):
    opts = {
        "resources": [
            {"resource": name, "template": "adjustable"} for name in resources
        ]
    }
    spec = replace(package(tmp_path, PROBE), configuration=opts)
    plugin = install(tmp_path / "installed", spec)
    rt = Runtime(
        db,
        ha,
        resolver(TARGETS),
        lambda: True,
        Authority({target: "kaleido:" + spec.id for target in TARGETS.values()}),
        settings=db,
    )
    await rt.add(plugin, migrations_from(plugin.directory / "migrations"))
    rt.set_enabled(True)
    return rt, rt.slots[spec.id], spec.id


@pytest.mark.parametrize("size", [6, 20])
async def test_progress_under_continuous_load(tmp_path, database, aiohttp_server, size):
    peer = Peer()
    app = web.Application()
    app.router.add_get("/ws", peer.connect)
    server = await aiohttp_server(app)
    ha = HomeAssistantSocket(
        str(server.make_url("/ws")).replace("http:", "ws:"),
        "fixture",
        None,
        targets=PINS,
    )
    task = asyncio.create_task(ha.run())
    names = NAMES[:size]
    rt, slot, name = await setup(tmp_path, database, ha, names)
    other_spec = package(tmp_path, ROOT / "examples/plugin-timer-probe")
    other = install(tmp_path / "installed", other_spec)
    await rt.add(other, migrations_from(other.directory / "migrations"))
    levels = {r: i + 10 for i, r in enumerate(names)}
    initial = fixture(levels)
    rt.update(initial)
    start = monotonic()
    ticks = []
    depths = []

    async def stream():
        for number in range(2, 199):
            fields = {
                **initial.fields,
                "fixture.commands": {
                    "tick": published(number),
                    "levels": published(dict(levels)),
                },
            }
            rt.update(replace(initial, fields=fields, sequence=number))
            ticks.append(len(peer.sent))
            depths.append(len(slot.outbox.queue))
            await asyncio.sleep(3 / 197)
        while True:
            rt.update(
                replace(
                    initial,
                    fields={
                        **initial.fields,
                        "fixture.commands": {
                            "tick": published(len(ticks) + 2),
                            "levels": published(dict(levels)),
                        },
                    },
                    sequence=len(ticks) + 2,
                )
            )
            ticks.append(len(peer.sent))
            await asyncio.sleep(0.01)

    feeder = None
    try:
        await until(lambda: ha.ready)
        assert ha.verified == set(TARGETS.values()) | {"switch.relay"}
        assert "Umleitung" in ha.rejections["light.redirect"]
        assert not ha.allows("light.turn_on", "light.redirect")
        assert ha.allows("switch.turn_off", "switch.relay")
        await rt.set_active(name, True)
        await until(lambda: peer.sent)
        await rt.set_active(other_spec.id, True)
        await until(lambda: rt.slots[other_spec.id].latest)
        assert (
            peer.registry[TARGETS[names[0]]]["device_id"]
            == peer.registry[TARGETS[names[1]]]["device_id"]
        )
        feeder = asyncio.create_task(stream())
        await until(lambda: len(ticks) >= 3)
        expected = {TARGETS[r]: value for r, value in levels.items()}
        if size == 20:
            levels[names[5]] = 150
            levels[names[7]] = 151
            del levels[names[8]]
            expected[TARGETS[names[5]]] = 150
            expected[TARGETS[names[7]]] = 151
            del expected[TARGETS[names[8]]]
            await until(
                lambda: (
                    slot.desired.get(names[7])
                    and slot.desired[names[7]].value == 151
                    and names[8] not in slot.desired
                )
            )
        peer.release.set()
        await until(lambda: len(peer.origins) >= len(expected))
        await until(lambda: len(ticks) >= 197)
        assert not feeder.done() and not slot.faults
        assert len(peer.sent) == len(expected) == len(peer.origins)
        for i, (entity, data, _) in enumerate(peer.sent):
            assert data == {
                "brightness": expected.pop(entity),
                "transition": 0.2,
                "xy_color": [0.31, 0.33],
            }
            assert peer.origins[i]["context_id"] == f"c{i + 1}"
            assert peer.origins[i]["producer_id"] == "fixture.channels"
        assert not expected and peer.snapshots == 1 and len(set(ticks)) >= 2
        assert not slot.outbox.queue and slot.worker.metrics.count > 2
        rows = await database.pool.fetch(
            "SELECT payload FROM journal WHERE plugin=$1 AND kind='feedback'", name
        )
        outcomes = [json.loads(x["payload"])["execution"] for x in rows]
        assert outcomes.count("sent") == len(peer.sent)
        assert outcomes.count("suppressed") == (3 if size == 20 else 0)
        times = [(t - start) * 1000 for _, _, t in peer.sent]
        print(
            "channels",
            size,
            "publications",
            len(ticks),
            "peak pending",
            max(depths),
            "dispatch ms median/p99",
            median(times),
            quantiles(times, n=100, method="inclusive")[-1],
            slot.worker.metrics,
        )
        if size == 20:
            # All twenty remain in the manifest. Rotate a hot target while its
            # nineteen peers must make progress before the stream is stopped.
            current = len(peer.sent)
            levels.update({r: 180 for r in names})

            async def hot():
                while True:
                    levels[names[-1]] = 181 if levels[names[-1]] == 182 else 182
                    await asyncio.sleep(0.018)

            changing = asyncio.create_task(hot())
            try:
                wanted = {TARGETS[r] for r in names[:-1]}
                await until(
                    lambda: wanted.issubset(
                        {
                            r
                            for r, data, _ in peer.sent[current:]
                            if data["brightness"] == 180
                        }
                    )
                )
                assert not changing.done() and not feeder.done()
                assert all(
                    sum(target == r for target, _, _ in peer.sent[current:]) == 1
                    for r in wanted
                )
            finally:
                await stop(changing)
            await stop(feeder)
            feeder = None
            await until(lambda: not slot.outbox.queue and slot.outbox.current is None)
            await flutter(rt, slot, peer, initial, len(ticks) + 10)
            rt.set_enabled(False)
            await until(lambda: not slot.outbox.queue and slot.outbox.current is None)
        receipt = await ha.call(
            Action(service="switch.turn_on"), "switch.relay", lambda: True
        )
        assert receipt.execution == Execution.SENT
        assert (
            await ha.call(
                Action(service="light.turn_on"), "light.redirect", lambda: True
            )
        ).execution == Execution.REJECTED
    finally:
        peer.release.set()
        if feeder:
            await stop(feeder)
        await rt.close()
        await stop(task)


async def test_ordered_submission_and_settings(tmp_path, database, aiohttp_client):
    rt, slot, name = await setup(tmp_path, database, Transport(), [])
    rt.update(fixture({}))
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    install_routes(app)
    client = await aiohttp_client(app)
    base = f"/api/v1/plugins/{name}"
    try:
        await rt.set_active(name, True)
        await until(lambda: slot.latest)
        epoch = slot.event_epoch
        body = dict(
            event_id="one",
            epoch=epoch,
            version="0.1.0",
            revision=0,
            kind="toggle",
            payload={},
        )

        async def submit(**overrides):
            return await client.post(base + "/events", json=body | overrides)

        assert (await submit(payload={"target": "other"})).status == 400
        assert (await submit(epoch="old")).status == 409
        # Only Prisma reports a real button. A view can neither invent nor query one.
        button = {"button": "on_key", "gesture": "short"}
        forged = await submit(kind="room_button", payload=button)
        assert forged.status == 400
        results = await asyncio.gather(submit(), submit())
        assert all(r.status in (200, 202) for r in results)
        await until(lambda: slot.state.get("selected"))
        assert (await submit(event_id="two")).status == 202
        await until(lambda: slot.state.get("selected") is False)
        status = await (await client.get(base + "/events/two?epoch=" + epoch)).json()
        assert status["status"] == "processed"
        projection = await (await client.get(base + "/decision")).json()
        assert projection["lastDecision"]["correlation_id"] == status["correlation_id"]
        change = dict(
            plugin=name,
            configuration={"levels": [23, 46], "resources": []},
            revision=0,
            schema_version=1,
        )
        assert (await client.put(base + "/settings", json=change)).status == 200
        assert (await client.put(base + "/settings", json=change)).status == 409
        assert (await submit()).status == 409
        assert (
            await database.pool.fetchval(
                "SELECT count(*) FROM view_event WHERE plugin=$1 AND status='processed'",
                name,
            )
            == 2
        )
    finally:
        await rt.close()


async def test_prisma_events_reach_the_worker_once(tmp_path, database, aiohttp_client):
    rt, slot, name = await setup(tmp_path, database, Transport(), [])
    rt.update(fixture({}))
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    install_routes(app)
    client = await aiohttp_client(app)
    epoch = rt.publication.epoch
    button = PrismaEvent(stream="button")
    motion = PrismaEvent(stream="motion", contract="fixture.hallway")
    now = datetime.now(UTC)

    def row(sequence, **fields):
        end = now + timedelta(seconds=30)
        return Arrival(sequence, f"key-{sequence}", now, end, fields)

    async def deliver(stream, *rows):
        await rt.receive(
            stream, epoch, rows, rt.listening()[stream], gap=False, invalid=0
        )

    press = row(1, button="on_key", gesture="short", unknown_to_the_plugin=1)
    try:
        await rt.set_active(name, True)
        await until(lambda: slot.latest)
        await asyncio.gather(
            deliver(button, press), deliver(motion, row(1, active=True))
        )
        await until(lambda: slot.state.get("selected") and slot.state.get("motion"))
        # The same row again, even after Kaleido forgot its position, does nothing.
        slot.received.clear()
        await deliver(button, press)
        assert not slot.events
        await deliver(button, press, row(2, button="on_key", gesture="short"))
        await until(lambda: slot.state.get("selected") is False)
        rows = await database.pool.fetch(
            "SELECT source,stream,sequence,status,session FROM view_event "
            "WHERE plugin=$1 ORDER BY stream,sequence",
            name,
        )
        assert [tuple(r) for r in rows] == [
            ("prisma", "button", 1, "processed", slot.event_epoch),
            ("prisma", "button", 2, "processed", slot.event_epoch),
            ("prisma", "motion.fixture.hallway", 1, "processed", slot.event_epoch),
        ]
        receipt = f"/api/v1/plugins/{name}/events/key-1?epoch="
        assert (await client.get(receipt + epoch)).status == 404
        journal = await database.journal(50)
        causes = {r["payload"].get("cause") for r in journal if r["plugin"] == name}
        assert "prisma_event" in causes
        assert "unknown_to_the_plugin" not in json.dumps(journal, default=str)

        # A crash after acceptance: the row is closed at the next start, not replayed.
        await stop(slot.task)
        await deliver(button, row(3, button="on_key", gesture="short"))
        assert slot.events
        await database.close_events(name, "next-start")
        assert (
            await database.pool.fetchval(
                "SELECT status FROM view_event WHERE plugin=$1 AND sequence=3", name
            )
            == "discarded"
        )
    finally:
        await rt.close()


async def test_only_old_closed_events_are_pruned(database):
    name = "prune_" + uuid4().hex
    now = datetime.now(UTC)
    rows = {
        "old_done": ("processed", now - timedelta(days=2)),
        "old_dropped": ("discarded", now - timedelta(days=2)),
        "old_open": ("pending", now - timedelta(days=2)),
        "new_done": ("processed", now - timedelta(hours=1)),
    }
    for number, (key, (status, until_at)) in enumerate(rows.items(), 1):
        await database.pool.execute(
            "INSERT INTO view_event(plugin,source,stream,epoch,event_id,sequence,session,body,status) "
            "VALUES($1,'view',$1,'e',$2,$3,'s',$4::jsonb,$5)",
            name,
            key,
            number,
            json.dumps({"valid_until": until_at.isoformat()}),
            status,
        )
    assert await database.prune_events() >= 2
    left = await database.pool.fetch(
        "SELECT event_id FROM view_event WHERE plugin=$1 ORDER BY sequence", name
    )
    assert [row["event_id"] for row in left] == ["old_open", "new_done"]


async def test_beta6_events_become_view_events(database):
    current = migrations_from(ROOT / "migrations")
    beta = {k: v for k, v in current.items() if k < "018"}
    # Pin the beta 6 -> 7 boundary even after later additive migrations.
    beta7 = {k: v for k, v in current.items() if k < "019"}
    assert beta7.keys() - beta.keys() == {"018_prisma_events.sql"}
    async with database.pool.acquire() as db:
        tx = db.transaction()
        await tx.start()
        try:
            schema = "fixture_" + uuid4().hex
            await db.execute(f"CREATE SCHEMA {schema}")
            await db.execute(f"SET LOCAL search_path TO {schema}")
            await migrate(db, beta)
            await db.execute(
                """INSERT INTO view_event(plugin,epoch,event_id,sequence,body,status)
                VALUES ('one','e','a',1,'{}','processed'),('one','e','b',2,'{}','pending')"""
            )
            await db.execute("INSERT INTO plugin_storage VALUES ('one',1)")
            await db.execute(
                "INSERT INTO dispatch_guard(plugin,resource) VALUES ('one','fixture.r00')"
            )
            await migrate(db, beta7)
            await migrate(db, current)
            await migrate(db, current)
            rows = await db.fetch(
                "SELECT source,stream,session,event_id,status FROM view_event ORDER BY 4"
            )
            assert [tuple(r) for r in rows] == [
                ("view", "one", "e", "a", "processed"),
                ("view", "one", "e", "b", "pending"),
            ]
            assert await db.fetchval("SELECT count(*) FROM dispatch_guard") == 1
            # Two Prisma streams may use the same epoch, number and key.
            for stream in ("button", "motion.fixture.hallway"):
                await db.execute(
                    """INSERT INTO view_event
                    (plugin,source,stream,epoch,event_id,sequence,session,body)
                    VALUES ('one','prisma',$1,'e','a',1,'s','{}')""",
                    stream,
                )
            with pytest.raises(ValueError, match="newer"):
                await migrate(db, beta)
        finally:
            await tx.rollback()


async def test_timeout_and_release_after_confirmed_observation(tmp_path, database):
    class Timeout(Transport):
        outcome = Execution.UNKNOWN

        def allows(self, service, entity):
            return True

        def permits(self, action, entity):
            return True

    ha = Timeout()
    r = NAMES[0]
    rt, slot, name = await setup(tmp_path, database, ha, [r])
    initial = fixture({r: 42})
    rt.update(initial)
    try:
        await rt.set_active(name, True)
        await until(lambda: r in slot.guards)
        guard = slot.guards[r]
        assert await database.guarded(name) == {r}
        assert (await database.evidence(name))[r].attempt_id == guard.attempt_id
        rt.update(fixture({r: 42}, 2, quality="degraded"))
        await until(lambda: slot.worker.metrics.count >= 2)
        assert r in slot.uncertain
        rt.update(fixture({r: 42}, 3))
        await until(lambda: r not in slot.uncertain)
        assert len(ha.calls) == 1 and not await database.guarded(name)
        assert (
            await database.pool.fetchval(
                "SELECT count(*) FROM journal WHERE plugin=$1 AND kind='worker' AND payload->>'attempt_id'=$2",
                name,
                guard.attempt_id,
            )
            == 1
        )
        ha.outcome = Execution.SENT
        rt.update(fixture({r: 66}, 4))
        await until(lambda: len(ha.calls) == 2)
        assert not slot.faults
    finally:
        await rt.close()


async def flutter(rt, slot, peer, initial, sequence):
    """Drive 1000 distinct changes on an absolute 5 ms schedule."""
    current = len(peer.sent)
    starts = {}
    handoffs = {}
    sent = rt.rate.sent
    hot = TARGETS[NAMES[-1]]

    def record(channel):
        sent(channel)
        order = slot.outbox.current
        # The transport rechecks the same order at the socket boundary.
        handoffs[order.correlation, channel] = (
            channel,
            rt.rate.channels[channel] - rt.rate.interval,
            order.publication.sequence,
        )

    rt.rate.sent = record
    levels = dict.fromkeys(NAMES, 120)
    start = monotonic()
    try:
        for i in range(1000):
            await asyncio.sleep(max(0, start + i / 200 - monotonic()))
            levels[NAMES[-1]] = 250 if i == 999 else 1 + i % 100
            fields = {
                **initial.fields,
                "fixture.commands": {
                    "tick": published(sequence + i),
                    "levels": published(dict(levels)),
                },
            }
            starts[sequence + i] = monotonic()
            rt.update(replace(initial, fields=fields, sequence=sequence + i))
        end = monotonic()
        await until(
            lambda: any(
                r == hot and data["brightness"] == 250
                for r, data, _ in peer.sent[current:]
            )
        )
        await until(lambda: len(peer.origins) == len(peer.sent))
    finally:
        rt.rate.sent = sent
    calls = peer.sent[current:]
    assert calls[-1][0] == hot and calls[-1][1]["brightness"] == 250
    assert calls[-1][2] - end <= 1
    assert {r for r, data, t in calls if t < end and data["brightness"] == 120} == set(
        TARGETS.values()
    ) - {hot}
    assert [r for r, _, _ in calls] == [r for r, _, _ in handoffs.values()]
    times = [t for _, t, _ in handoffs.values()]
    changes = [t for r, t, _ in handoffs.values() if r == hot]
    assert len(changes) >= 2
    assert all(b >= a + 0.300 for a, b in zip(changes, changes[1:]))
    assert all(t >= times[i] + 1 for i, t in enumerate(times[20:]))
    latency = [
        (t - (starts[n] if r == hot else starts[sequence])) * 1000
        for r, t, n in handoffs.values()
    ]
    duration = max(start + 5, calls[-1][2]) - start
    peak = max(sum(t <= u < t + 1 for u in times) for t in times)
    print(
        "B1 sends",
        len(calls),
        "seconds",
        duration,
        "rate",
        len(calls) / duration,
        "peak",
        peak,
        "hot",
        len(changes),
        "min gap",
        min(b - a for a, b in zip(changes, changes[1:])),
        "tail ms",
        (calls[-1][2] - end) * 1000,
        "median/p99 ms",
        median(latency),
        quantiles(latency, n=100, method="inclusive")[-1],
    )
