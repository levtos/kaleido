"""Lamps from Prisma: channel rules, target lookups and rebinding (design K-G §§2, 3)."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest
from aiohttp import web
from lamps import UNKNOWN, Bound, Lights, Store, lamp, lamps, resolver
from test_e0 import ROOT, stop, until

from kaleido.adapters.prisma import PrismaResolver
from kaleido.adapters.prisma_targets import PrismaTargets, TargetReason
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.host.options import Options
from kaleido.host.security import JsonLog, Redactor
from kaleido_sdk import (
    Action,
    Desired,
    Evaluation,
    Event,
    Execution,
    Manifest,
    PluginState,
    Template,
)
from kaleido_sdk.testing import published

LAMP = "fixture.r01"
TARGET = "light.private_target"
OTHER = "light.other_target"
PROBE = ROOT / "examples/plugin-channel-probe"
ALL = Template(
    services=("light.turn_on",),
    fields=(
        "actual",
        "origin",
        "reachable",
        "observed_at",
        "observation_id",
        "producer_id",
    ),
)
AT = datetime(2026, 1, 1, 12, tzinfo=UTC)


def channel(row, *, targets=None, template=ALL, epoch="epoch-a"):
    source = resolver(targets or {LAMP: TARGET})
    publication = lamps({LAMP: row}, epoch=epoch)
    source.follow(publication, [LAMP])
    return source.channel(publication, LAMP, template)


@pytest.mark.parametrize("power", [True, False])
def test_on_off_lamp_opens_with_unknown_origin(power):
    # This is the state after a Prisma restart and after every full activation.
    found = channel(lamp(LAMP, power, at=AT))
    seen = found.observation
    assert seen.observed_at == AT and seen.binding_ref == found.binding_ref
    assert set(seen.fields) == set(ALL.fields)
    assert seen.fields["actual"].value["power"] is power
    assert "brightness" not in seen.fields["actual"].value
    for name in ("origin", "observed_at", "observation_id", "producer_id"):
        assert seen.fields[name].status == "unknown"
    assert TARGET not in seen.model_dump_json() and TARGET not in repr(found)


def test_latest_measurement_and_repeated_report():
    row = lamp(LAMP, at=AT, brightness=80)
    late = AT + timedelta(seconds=5)
    row["snapshot"].value["fields"]["brightness"]["at"] = late.isoformat()
    first = channel(row).observation
    assert first.observed_at == late
    # A new envelope around the same measurement is no new evidence.
    assert channel(row).observation.observation_ref == first.observation_ref
    # The same value measured again is. So is a newly attributed observation.
    again = lamp(LAMP, at=late + timedelta(seconds=1), brightness=80)
    assert channel(again).observation.observation_ref != first.observation_ref
    row["observation_id"] = published("seen")
    assert channel(row).observation.observation_ref != first.observation_ref


def test_unreachable_lamp_keeps_its_binding():
    lit = channel(lamp(LAMP, at=AT))
    dark = channel(lamp(LAMP, reachable=False))
    assert dark.observation is None
    assert (dark.target, dark.binding_ref) == (lit.target, lit.binding_ref)


@pytest.mark.parametrize(
    "change",
    [
        {"resource_id": UNKNOWN},
        {"resource_id": published("fixture.r02")},
        {"binding_revision": UNKNOWN},
        {"binding_revision": published(2)},
        {"binding_revision": published("2").model_copy(update={"quality": "degraded"})},
    ],
)
def test_no_binding_without_a_confirmed_identity(change):
    assert channel(lamp(LAMP) | change) is None


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {},
        {"resource": "fixture.r02", "revision": 2},
        {"resource": LAMP, "revision": 1},
        {"resource": LAMP, "revision": 2, "fields": {}},
        {"resource": LAMP, "revision": 2, "fields": {"power": {"at": "today"}}},
        {
            "resource": LAMP,
            "revision": 2,
            "fields": {"power": {"at": "2026-01-01T12:00:00"}},
        },
    ],
)
def test_no_channel_without_a_matching_snapshot(value):
    if isinstance(value, dict) and value.get("resource") and "fields" not in value:
        value = {**value, "fields": {"power": {"at": AT.isoformat()}}}
    found = channel(lamp(LAMP) | {"snapshot": published(value)})
    assert found.target == TARGET and found.observation is None


def test_a_field_naming_the_target_closes_the_channel():
    source = resolver({LAMP: TARGET})
    row = lamp(LAMP) | {"producer_id": published(f"seen at {TARGET}.")}
    publication = lamps({LAMP: row})
    source.follow(publication, [LAMP])
    assert source.channel(publication, LAMP, ALL).observation is None
    assert source.exposed == {LAMP}
    # A logical name may contain the target's name without revealing it.
    named = "resource." + TARGET
    publication = lamps({named: lamp(named)})
    source.targets.targets[named] = TARGET
    source.follow(publication, [named])
    assert source.channel(publication, named, ALL).observation
    assert not source.exposed


def test_binding_reference_needs_the_installation_secret():
    a, b = PrismaResolver("one"), PrismaResolver("two")
    assert a.reference(LAMP, TARGET) == a.reference(LAMP, TARGET)
    assert len({a.reference(LAMP, TARGET), a.reference(LAMP, OTHER)}) == 2
    assert a.reference(LAMP, TARGET) != b.reference(LAMP, TARGET)


class Registry:
    """Prisma's `registry/active?resource=` with its documented conflicts."""

    def __init__(self, targets, revision=2):
        self.targets, self.revision = targets, revision
        self.asked = []
        self.status = None
        self.headers = {}
        self.answer = {}
        self.before = None

    async def handle(self, request):
        assert request.method == "GET" and request.path.endswith("/registry/active")
        assert request.headers["Authorization"] == "Bearer fixture-admin"
        resource = request.query["resource"]
        self.asked.append((resource, request.query["binding_revision"]))
        revision = self.revision
        if self.before:
            await self.before()
        if self.status:
            return web.json_response({}, status=self.status, headers=self.headers)
        if resource not in self.targets:
            raise web.HTTPNotFound
        if request.query["binding_revision"] != str(revision):
            raise web.HTTPConflict
        return web.json_response(
            {
                "resource": resource,
                "binding_revision": str(revision),
                "entity_id": self.targets[resource],
                **self.answer,
            }
        )


@pytest.fixture
async def prisma(aiohttp_server):
    app = web.Application()
    registry = Registry({LAMP: TARGET})
    app.router.add_get("/api/v1/registry/active", registry.handle)
    server = await aiohttp_server(app)
    now = [1000.0]
    reader = PrismaTargets(
        str(server.make_url("/")), "fixture-admin", clock=lambda: now[0]
    )
    async with aiohttp.ClientSession() as session:

        async def work():
            """Everything due now, then the delay until the next question."""
            while True:
                resource, wait = reader._next()
                if resource is None:
                    return wait
                await reader._query(session, resource)

        yield registry, reader, now, work


def wanted(reader, publication):
    from kaleido.adapters.prisma import identity

    return reader.get(LAMP, identity(publication, LAMP))


async def test_partial_save_and_restart_use_the_registry_revision(prisma):
    registry, reader, _, work = prisma
    registry.revision = 7
    # The lamp still names revision 2, the registry has moved on to 7.
    publication = lamps({LAMP: lamp(LAMP, revision=2)}, registry=7)
    reader.follow(publication, [LAMP])
    assert wanted(reader, publication) is None
    assert await work() is None
    assert registry.asked == [(LAMP, "7")]
    assert wanted(reader, publication) == TARGET
    assert reader.reason == TargetReason.RESOLVED
    # Another partial save elsewhere asks nothing again.
    later = lamps({LAMP: lamp(LAMP, revision=2)}, 2, registry=8)
    reader.follow(later, [LAMP])
    assert await work() is None and len(registry.asked) == 1
    assert wanted(reader, later) == TARGET
    # A new lamp revision or epoch closes at once, even for the same target.
    for changed in (
        lamps({LAMP: lamp(LAMP, revision=9)}, 3, registry=9),
        lamps({LAMP: lamp(LAMP, revision=9)}, 1, registry=9, epoch="epoch-b"),
    ):
        reader.follow(changed, [LAMP])
        assert wanted(reader, changed) is None and wanted(reader, later) is None
        registry.revision = 9
        await work()
        assert wanted(reader, changed) == TARGET


async def test_conflict_waits_for_the_next_publication_or_backs_off(prisma):
    registry, reader, now, work = prisma
    registry.revision = 3
    publication = lamps({LAMP: lamp(LAMP)}, registry=2)
    reader.follow(publication, [LAMP])
    waits = []
    for _ in range(6):
        waits.append(await work())
        now[0] += waits[-1]
    assert waits == [5, 10, 20, 40, 60, 60]
    assert reader.reason == TargetReason.CONFLICT
    # The same registry revision changes nothing, the next one asks at once.
    reader.follow(publication, [LAMP])
    count = len(registry.asked)
    now[0] -= 1
    assert await work() == 1 and len(registry.asked) == count
    current = lamps({LAMP: lamp(LAMP, revision=3)}, 2, registry=3)
    reader.follow(current, [LAMP])
    assert await work() is None
    assert wanted(reader, current) == TARGET


async def test_answer_for_a_replaced_lamp_is_dropped(prisma):
    registry, reader, _, work = prisma
    new = lamps({LAMP: lamp(LAMP, revision=3)}, 2, registry=3)

    async def rebind():
        registry.before = None
        registry.targets[LAMP] = OTHER
        registry.revision = 3
        reader.follow(new, [LAMP])

    registry.before = rebind
    old = lamps({LAMP: lamp(LAMP)})
    reader.follow(old, [LAMP])
    await work()
    assert registry.asked == [(LAMP, "2"), (LAMP, "3")]
    assert wanted(reader, new) == OTHER and wanted(reader, old) is None


@pytest.mark.parametrize("status", [400, 404])
async def test_refused_until_the_lamp_changes(prisma, status):
    registry, reader, now, work = prisma
    registry.status = status
    reader.follow(lamps({LAMP: lamp(LAMP)}), [LAMP])
    assert await work() is None
    assert reader.reason == TargetReason.REFUSED
    now[0] += 3600
    reader.follow(lamps({LAMP: lamp(LAMP)}, 2, registry=5), [LAMP])
    assert await work() is None and len(registry.asked) == 1
    registry.status = None
    registry.revision = 6
    current = lamps({LAMP: lamp(LAMP, revision=6)}, 3, registry=6)
    reader.follow(current, [LAMP])
    await work()
    assert wanted(reader, current) == TARGET


@pytest.mark.parametrize(
    ("status", "header", "delay", "reason"),
    [
        (401, None, 60, TargetReason.TOKEN_REJECTED),
        (403, None, 60, TargetReason.TOKEN_REJECTED),
        (429, None, 60, TargetReason.LIMITED),
        (429, "17", 17, TargetReason.LIMITED),
        (429, "never", 60, TargetReason.LIMITED),
        (500, None, 1, TargetReason.UNREACHABLE),
        (302, None, 1, TargetReason.UNREACHABLE),
    ],
)
async def test_denied_reads_wait_and_recover(prisma, status, header, delay, reason):
    registry, reader, now, work = prisma
    registry.status = status
    registry.headers = {"Retry-After": header} if header else {"Location": "/other"}
    publication = lamps({LAMP: lamp(LAMP)})
    reader.follow(publication, [LAMP])
    assert await work() == delay and reader.reason == reason
    # Further publications must not shorten the pause.
    reader.follow(lamps({LAMP: lamp(LAMP)}, 2, registry=3), [LAMP])
    assert await work() == delay and len(registry.asked) == 1
    registry.status = None
    reader.follow(publication, [LAMP])
    now[0] += delay
    assert await work() is None
    assert wanted(reader, publication) == TARGET


@pytest.mark.parametrize(
    "answer",
    [
        {"resource": "fixture.r02"},
        {"binding_revision": "3"},
        {"binding_revision": 2},
        {"entity_id": None},
        {"entity_id": "not an entity"},
        {"padding": "x" * 20_000},
    ],
)
async def test_unexpected_answer_is_no_target(prisma, answer):
    registry, reader, now, work = prisma
    registry.answer = answer
    publication = lamps({LAMP: lamp(LAMP)})
    reader.follow(publication, [LAMP])
    assert await work() == 60
    assert wanted(reader, publication) is None
    assert reader.reason == TargetReason.INVALID


async def test_sixty_four_lamps_stay_within_the_limit(prisma):
    registry, reader, now, work = prisma
    names = [f"fixture.lamp{i:02}" for i in range(64)]
    registry.targets = {name: f"light.l{i}" for i, name in enumerate(names)}
    reader.follow(lamps({name: lamp(name) for name in names}), names)
    assert await work() == 60 and len(registry.asked) == 60
    assert reader.changed and len(reader.known) == 60
    now[0] += 60
    assert await work() is None
    assert len(set(registry.asked)) == 64 and reader.reason == TargetReason.RESOLVED


@pytest.mark.parametrize(
    ("token", "reason"),
    [("", TargetReason.TOKEN_MISSING), ("a b", TargetReason.TOKEN_REJECTED)],
)
async def test_without_a_usable_token_nothing_is_asked(token, reason, caplog):
    reader = PrismaTargets("http://localhost:1", token)
    assert reader.reason == TargetReason.RESOLVED
    with caplog.at_level(logging.INFO):
        reader.follow(lamps({LAMP: lamp(LAMP)}), [LAMP])
    assert reader._next() == (None, None)
    assert reader.status() == {"resolved": 0, "waiting": 1, "reason": reason}
    assert json.loads(JsonLog(Redactor()).format(caplog.records[-1]))["reason"] == (
        reason
    )


class Wish:
    """Stands in for the worker and wants every open lamp switched on once."""

    def __init__(self):
        self.seen = []
        self.request = 1

    async def evaluate(self, request):
        self.seen.append(request)
        assert TARGET not in request.model_dump_json()
        return Evaluation(
            desired={
                r: Desired(
                    value=True,
                    request_id=str(self.request),
                    action=Action(service="light.turn_on"),
                )
                for r in request.context.resources
            },
            reasons=(),
            due_at=None,
            state={},
        )


async def running(store=None, ha=None, targets=None, names=(LAMP,)):
    manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
    plugin = Plugin(
        manifest,
        PROBE,
        {"resources": [{"resource": r, "template": "adjustable"} for r in names]},
    )
    source = resolver(targets if targets is not None else {LAMP: TARGET})
    rt = Runtime(
        store or Store(),
        ha or Lights(),
        source,
        lambda: True,
        Authority({TARGET: f"kaleido:{manifest.id}", OTHER: "keiner"}),
        dispatch_min_interval_ms=1,
        dispatch_max_per_second=1000,
    )
    await rt.add(plugin, {})
    slot = rt.slots[manifest.id]
    slot.status = PluginState.ACTIVE
    # Without a running task an evaluation would wait for its own sender.
    slot.task = asyncio.create_task(asyncio.sleep(0))
    rt.set_enabled(True)
    return rt, slot, source.targets


async def settle(slot):
    if slot.outbox.task:
        await asyncio.wait_for(slot.outbox.task, 2)


def held(slot, key="one"):
    now = datetime.now(UTC)
    item = Event(
        source="view",
        stream="probe",
        epoch=slot.event_epoch,
        sequence=1,
        order=1,
        event_id=key,
        kind="toggle",
        payload={},
        occurred_at=now,
        valid_until=now + timedelta(seconds=30),
    )
    slot.events.append(item)
    return item


async def test_same_target_after_a_full_activation_keeps_events_and_guard():
    ha = Lights()
    ha.outcome = Execution.UNKNOWN
    rt, slot, targets = await running(ha=ha)
    rt.update(lamps({LAMP: lamp(LAMP, False)}))
    wish = Wish()
    await rt._evaluate(slot, wish, rt.publication)
    await settle(slot)
    guard, epoch = slot.guards[LAMP], slot.event_epoch
    item = held(slot)
    first = slot.channels[LAMP]
    # Prisma raises every lamp's revision. The target is unknown until re-read.
    targets.targets = {}
    rt.update(lamps({LAMP: lamp(LAMP, False, revision=3)}, 2, registry=3))
    assert not slot.channels and slot.bindings == {LAMP: None}
    targets.targets = {LAMP: TARGET}
    rt.targets_resolved()
    assert slot.channels[LAMP].binding_ref == first.binding_ref == guard.binding_ref
    assert slot.event_epoch == epoch and slot.events == [item]
    assert slot.guards == {LAMP: guard} and slot.uncertain == {LAMP}
    assert len(ha.calls) == 1


async def test_other_target_starts_over_and_checks_authority():
    ha = Lights()
    rt, slot, targets = await running(ha=ha)
    rt.update(lamps({LAMP: lamp(LAMP, False)}))
    epoch = slot.event_epoch
    held(slot)
    targets.targets = {LAMP: OTHER}
    rt.update(lamps({LAMP: lamp(LAMP, False, revision=3)}, 2, registry=3))
    assert slot.event_epoch != epoch and not slot.events
    await rt._evaluate(slot, Wish(), rt.publication)
    await settle(slot)
    assert not ha.calls  # The new target's owner is still `keiner`.
    assert slot.feedback[-1].execution == Execution.NO_AUTHORITY
    assert OTHER not in json.dumps(rt.store.rows)


async def test_guard_of_another_target_is_never_released_by_the_new_one():
    ha = Lights()
    ha.outcome = Execution.UNKNOWN
    rt, slot, targets = await running(ha=ha)
    rt.update(lamps({LAMP: lamp(LAMP, False)}))
    await rt._evaluate(slot, Wish(), rt.publication)
    await settle(slot)
    guard = slot.guards[LAMP]
    targets.targets = {LAMP: OTHER}
    rt.update(lamps({LAMP: lamp(LAMP, revision=3)}, 2, registry=3))
    assert slot.guards[LAMP] == guard and slot.uncertain == {LAMP}
    assert slot.channels[LAMP].binding_ref != guard.binding_ref


@pytest.mark.parametrize("moment", ["queued", "sending"])
async def test_a_b_a_never_catches_up(moment):
    ha = Lights()
    rt, slot, targets = await running(ha=ha)
    rt.update(lamps({LAMP: lamp(LAMP, False)}))
    if moment == "queued":
        # Hold the order back before it can be handed over.
        await rt.rate.turn.acquire()
    else:
        ha.release.clear()
    await rt._evaluate(slot, Wish(), rt.publication)
    if moment == "sending":
        await until(lambda: ha.calls)
    for sequence, target in ((2, OTHER), (3, TARGET)):
        targets.targets = {LAMP: target}
        rt.update(
            lamps(
                {LAMP: lamp(LAMP, False, revision=sequence + 1)},
                sequence,
                registry=sequence + 1,
            )
        )
    if moment == "queued":
        rt.rate.turn.release()
    ha.release.set()
    await settle(slot)
    assert ha.calls == ([] if moment == "queued" else [(TARGET, "light.turn_on")])
    # Nothing about the old binding is reported to the plugin as news of the new one.
    assert not slot.last_feedback and not slot.dispatched


async def test_unreachable_lamp_drops_waiting_orders_but_keeps_events():
    ha = Lights()
    rt, slot, _ = await running(ha=ha)
    rt.update(lamps({LAMP: lamp(LAMP, False)}))
    epoch = slot.event_epoch
    await rt.rate.turn.acquire()
    wish = Wish()
    await rt._evaluate(slot, wish, rt.publication)
    item = held(slot)
    rt.update(lamps({LAMP: lamp(LAMP, reachable=False)}, 2))
    assert not slot.channels and slot.bindings == {LAMP: TARGET}
    rt.rate.turn.release()
    await settle(slot)
    assert not ha.calls and slot.feedback[-1].execution == Execution.SUPPRESSED
    assert slot.event_epoch == epoch and slot.events == [item]
    # While it is dark no action can be sent, even if the plugin asks for one.
    await rt._dispatch(
        slot, rt.publication, LAMP, Action(service="light.turn_on"), lambda: True
    )
    assert not ha.calls and slot.feedback[-1].execution == Execution.REJECTED
    # Back again: the same binding, a fresh decision with a new request.
    rt.update(lamps({LAMP: lamp(LAMP, False)}, 3))
    slot.events.clear()
    wish.request = 2
    await rt._evaluate(slot, wish, rt.publication)
    await settle(slot)
    assert ha.calls == [(TARGET, "light.turn_on")]


async def test_journal_names_the_binding_and_never_the_target():
    rt, slot, _ = await running()
    rt.update(lamps({LAMP: lamp(LAMP, False)}, registry=4))
    await rt._evaluate(slot, Wish(), rt.publication)
    await settle(slot)
    rows = rt.store.rows
    assert [row["kind"] for row in rows] == [
        "decision",
        "attempt",
        "execution",
        "feedback",
    ]
    ref = slot.channels[LAMP].binding_ref
    assert rows[0]["payload"]["bindings"] == {LAMP: ref}
    for row in rows:
        assert row["payload"]["registry_revision"] == 4
        assert "entity" not in row["payload"]
        assert "resolved_targets" not in row["payload"]
    for row in rows[1:]:
        assert row["payload"]["binding_ref"] == ref
        assert row["payload"]["resource"] == LAMP
    assert TARGET not in json.dumps(rows)


async def test_two_lamps_on_one_target_are_refused():
    names = (LAMP, "fixture.r02")
    ha = Lights()
    rt, slot, _ = await running(
        ha=ha, targets=dict.fromkeys(names, TARGET), names=names
    )
    rt.update(lamps({name: lamp(name, False) for name in names}))
    with pytest.raises(ValueError, match="already claims"):
        rt._validate_claims(slot, slot)
    await rt._evaluate(slot, Wish(), rt.publication)
    await settle(slot)
    assert not ha.calls


async def test_reader_and_runtime_open_the_lamp_together(prisma, caplog):
    registry, reader, _, _ = prisma
    rt, slot, _ = await running()
    rt.resolver = PrismaResolver("synthetic-installation", reader)
    with caplog.at_level(logging.DEBUG):
        task = asyncio.create_task(reader.run(rt.targets_resolved))
        try:
            rt.update(lamps({LAMP: lamp(LAMP, False)}))
            assert not slot.channels
            await until(lambda: LAMP in slot.channels)
        finally:
            await stop(task)
    assert registry.asked == [(LAMP, "2")]
    text = "".join(JsonLog(Redactor()).format(r) for r in caplog.records)
    assert TARGET not in text and TARGET not in caplog.text
    assert "fixture-admin" not in caplog.text


async def test_installed_but_inactive_plugins_also_get_their_targets():
    rt, slot, targets = await running()
    assert isinstance(targets, Bound)
    slot.status = PluginState.SETUP
    rt.update(lamps({LAMP: lamp(LAMP)}))
    assert rt._claims(slot) == {TARGET}


def test_narrow_target_key_wins_over_the_admin_key():
    admin = Options(prisma_admin_token="admin-key")
    assert admin.target_token() == "admin-key"
    both = Options(prisma_admin_token="admin-key", prisma_target_read_token=" narrow ")
    assert both.target_token() == "narrow"
    assert "narrow" in both.secrets() and "narrow" not in both.connector_secrets()
    assert Options().target_token() == ""
