"""Rate contracts at the host and shared outbox boundary."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from pydantic import ValidationError
from test_dispatch_guards import ON, Transport, create
from test_e0 import RESOURCE, ROOT, TARGET, Memory, publication

from kaleido.core.outbox import DispatchRate, Order
from kaleido.core.runtime import Slot
from kaleido.host.options import Options
from kaleido_sdk import Once, PluginState


@pytest.mark.parametrize(
    ("field", "low", "default", "high"),
    [
        ("dispatch_min_interval_ms", 100, 300, 10000),
        ("dispatch_max_per_second", 1, 20, 50),
    ],
)
def test_dispatch_options(field, low, default, high):
    config = yaml.safe_load((ROOT / "kaleido/config.yaml").read_text(encoding="utf8"))
    assert getattr(Options(), field) == config["options"][field] == default
    assert config["schema"][field] == f"int({low},{high})"
    for value in (low, high):
        assert getattr(Options.model_validate({field: value}), field) == value
    for value in (low - 1, high + 1, True, str(default), low + 0.5):
        with pytest.raises(ValidationError):
            Options.model_validate({field: value})


async def test_once_and_desired_share_tokens_across_plugins(tmp_path):
    times = []
    second = "switch.fixture_second"

    class Timed(Transport):
        def allows(self, service, entity):
            return entity in {TARGET, second} and service == ON.service

        async def call(self, action, entity, valid):
            result = await super().call(action, entity, valid)
            times.append(rt.rate.available - rt.rate.refill)
            return result

    ha = Timed()
    rt, first = await create(tmp_path, Memory(), ha)
    rt.rate = DispatchRate(100, 4)
    rt.authority.owners[second] = "kaleido:other"
    manifest = first.plugin.manifest.model_copy(update={"id": "other"})
    other = Slot(replace(first.plugin, manifest=manifest), {})
    rt.slots["other"] = other
    ha.pending.clear()
    for slot, entity in [(first, TARGET), (other, second)]:
        slot.status = PluginState.ACTIVE
        snapshot = publication(entity=entity)
        rt._bind(slot, snapshot)
        once = Once(
            id="single",
            resource=RESOURCE,
            action=ON,
            valid_until=datetime.now(UTC) + timedelta(seconds=5),
        )
        box = slot.outbox
        for item in (once, None):
            box.queue.append(
                Order(
                    RESOURCE,
                    ON,
                    snapshot,
                    "probe",
                    slot.binding_epoch.get(RESOURCE, 0),
                    box.generation,
                    ha.generation,
                    once=item,
                    request_id=None if item else "next",
                )
            )
        box.start(rt, slot)
    await asyncio.wait_for(ha.started.wait(), 2)
    ha.pending.set()
    await asyncio.wait_for(asyncio.gather(first.outbox.task, other.outbox.task), 3)
    assert ha.calls == [TARGET, second, TARGET, second]
    assert all(b >= a + 0.25 for a, b in zip(times, times[1:]))
