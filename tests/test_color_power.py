from unittest.mock import AsyncMock

from kaleido.adapters.color_power import Activation, ColorPower
from kaleido.adapters.colors import ColorFeed, ColorSwitch, color_switches
from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.ports.interfaces import Receipt
from kaleido_sdk import Execution

GRID = "sensor.fixture_grid"
TARGET = ColorSwitch("switch.fixture_active", "fixture-pin")


def test_registry_identity_is_the_source_boundary():
    def row(entity, kind, entry="fixture"):
        return {
            "entity_id": entity,
            "translation_key": kind,
            "unique_id": f"{entry}_{kind}",
            "platform": "image_colors",
            "config_entry_id": entry,
            "device_id": "fixture-device",
            "id": TARGET.registry_id,
        }

    grid = row(GRID, "grid")
    switch = row(TARGET.entity, "active")
    wrong = row("switch.other", "active", "other")
    assert color_switches([grid, wrong]) == {}
    assert color_switches([grid, switch, wrong]) == {GRID: TARGET}
    assert color_switches([grid, {**switch, "disabled_by": "user"}]) == {}
    assert color_switches([grid, {**switch, "platform": "mqtt"}]) == {}


async def test_shared_demand_restart_and_manual_ownership(monkeypatch):
    ha = HomeAssistantSocket("unused", "unused", None)
    colors = ColorFeed({("one", "tv"): GRID, ("two", "tv"): GRID}, lambda *_: None)
    colors.names[GRID] = "Example"
    ha.color_targets = {GRID: TARGET}
    ha.switch_states[TARGET.entity] = ("off", "initial")
    ha.ready = True
    store = AsyncMock()
    journal = []
    store.append.side_effect = lambda *event: journal.append(event)
    calls = []

    async def call(grid, target, on, valid):
        assert grid == GRID and target == TARGET and valid()
        calls.append(on)
        activated = "auto-" + str(len(calls))
        ha.switch_states[target.entity] = ("on" if on else "off", activated)
        return Receipt(Execution.SENT, context_id=activated)

    monkeypatch.setattr(ha, "call_color_switch", call)
    enabled = False
    demand = {("one", "tv"), ("two", "tv"), ("one", "other")}
    saved: dict[str, Activation] = {}

    async def persist(owned):
        saved.clear()
        saved.update(owned)

    def controller():
        return ColorPower(
            ha, colors, store, lambda: enabled, lambda: demand, saved.copy(), persist
        )

    power = controller()
    await power.reconcile(0)
    assert calls == []
    enabled = True
    await power.reconcile(1)
    assert calls == [True]
    demand.remove(("one", "tv"))
    await power.reconcile(32)
    assert calls == [True]

    # HA boots with Bildfarben off. Kaleido restores current demand.
    ha.switch_states[TARGET.entity] = ("off", "after-restart")
    await power.reconcile(33)
    assert calls == [True, True]

    # After Kaleido boots it recognizes its own activation and observes the grace period.
    power = controller()
    demand.clear()
    await power.reconcile(34)
    demand.add(("two", "tv"))
    power.notice()
    demand.clear()
    await power.reconcile(35)
    await power.reconcile(64)
    assert calls == [True, True]
    await power.reconcile(65)
    assert calls == [True, True, False]

    # A source already started by hand stays outside Kaleido's ownership.
    ha.switch_states[TARGET.entity] = ("on", "manual")
    demand.add(("one", "tv"))
    await power.reconcile(70)
    demand.clear()
    await power.reconcile(110)
    assert calls == [True, True, False]
    assert [entry[2]["result"] for entry in journal] == ["requested", "sent"] * 3
