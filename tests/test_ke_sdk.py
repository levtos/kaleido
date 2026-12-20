from datetime import UTC, datetime, timedelta

import pytest

from kaleido_sdk import (
    SDK_VERSION,
    Action,
    Context,
    Desired,
    Evaluation,
    Event,
    Manifest,
    Snapshot,
    selections,
)
from kaleido_sdk.replay import Frame, replay


def test_ordered_replay_and_selection():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    manifest = Manifest(
        id="probe",
        version="1.0.0",
        sdk_version=SDK_VERSION,
        producer_id="probe",
        entrypoint="probe:evaluate",
        config_schema={},
        config_revision=1,
        storage_revision=1,
        legacy="",
        resources={},
        events={
            "toggle": {
                "ttl_seconds": 5,
                "payload_schema": {"type": "object", "additionalProperties": False},
            }
        },
        resource_templates={
            "binary": {"services": ["switch.turn_on"], "fields": ["actual"]}
        },
    )
    selection = {"resource": "fixture.a", "template": "binary"}
    assert not selections(manifest, {})
    with pytest.raises(ValueError):
        selections(manifest, {"resources": [selection, selection]})
    events = tuple(
        Event(
            source="view",
            stream="probe",
            epoch="a",
            sequence=i,
            order=i,
            event_id=str(i),
            kind="toggle",
            payload={},
            occurred_at=now,
            valid_until=now + timedelta(seconds=5),
        )
        for i in [1, 2]
    )
    desired = {
        "fixture.a": Desired(
            value=True, action=Action(service="switch.turn_on"), request_id="v1"
        )
    }

    def evaluate(inputs, configuration, state, now, feedback):
        assert isinstance(inputs, Snapshot)
        assert inputs.events == events
        return Evaluation(desired=desired, reasons=(), due_at=None, state={})

    frame = Frame(
        inputs={},
        configuration={"resources": [selection]},
        context=Context(events=events),
        now=now,
        desired=desired,
    )
    assert replay(evaluate, [frame], {}, manifest=manifest)[0].desired == desired
    with pytest.raises(ValueError, match="unordered"):
        replay(evaluate, [frame, frame], {}, manifest=manifest)
    with pytest.raises(ValueError, match="unordered"):
        replay(
            evaluate,
            [frame.model_copy(update={"context": Context(events=events[::-1])})],
            {},
            manifest=manifest,
        )
