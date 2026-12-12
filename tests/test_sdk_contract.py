"""Wire format, reserved extension points and failure modes for plugin authors."""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from kaleido_sdk import (
    Action,
    Desired,
    Evaluation,
    Execution,
    Feedback,
    FieldValue,
    InputRef,
    Manifest,
    Once,
    Origin,
    PluginState,
)

EXAMPLE = Path(__file__).parents[1] / "examples/plugin-synthetic/manifest.json"
RESOURCE = "fixture.kaleido"


@pytest.mark.parametrize(
    "change",
    [
        {"id": "../probe"},
        {"entrypoint": "plugin..submodule:run"},
        {"entrypoint": "runtime.py"},
        {"version": "0.1.*"},
        {"sdk_version": ">=0.1.0"},
        {"config_revision": True},
        {"storage_revision": "1"},
        {"config_revision": 0},
        {"producer_id": ""},
        {"inputs": [{"contract": RESOURCE, "field": "status", "source": "plugin"}]},
        {"resources": {RESOURCE: ["switch.*"]}},
        {"liefert": {}},
        {"undeclared": True},
    ],
)
def test_invalid_manifest_is_rejected_by_sdk(change):
    original = Manifest.model_validate_json(EXAMPLE.read_bytes()).model_dump()
    with pytest.raises(ValidationError):
        Manifest.model_validate({**original, **change})


def test_reserved_fields_have_no_behavior():
    manifest = Manifest.model_validate_json(EXAMPLE.read_bytes())
    assert manifest.liefert is None
    assert manifest.inputs[0].source == "prisma"
    assert set(PluginState) == {"setup", "active", "paused", "faulted"}
    assert set(Execution) == {
        "sent",
        "rejected",
        "unknown_outcome",
        "no_authority",
        "paused",
        "suppressed",
    }
    assert set(Origin) == {"accepted", "rejected", "unknown_result"}
    for key in ("priority_class", "goals", "constraints", "facet"):
        with pytest.raises(ValidationError):
            Desired.model_validate({"value": True, key: "reserved"})
    with pytest.raises(ValidationError):
        Feedback(
            correlation_id="run",
            resource=RESOURCE,
            execution=Execution.SUPPRESSED,
            restricted=True,
        )


def test_diagnostics_and_field_metadata_roundtrip():
    sample = FieldValue.model_validate(
        {
            "value": None,
            "status": "unknown",
            "since_at": "2026-01-01T00:00:00Z",
            "quality": {"source": "degraded"},
            "freshness": "stale",
        }
    )
    assert sample.since == datetime(2026, 1, 1, tzinfo=UTC)
    assert sample.value is None and sample.quality == {"source": "degraded"}
    assert sample.freshness == "stale"
    assert FieldValue.model_validate_json(sample.model_dump_json()) == sample
    assert InputRef(contract=RESOURCE, field="actual").source == "prisma"


def test_action_booleans_cannot_be_coerced_and_timestamps_are_utc():
    with pytest.raises(ValidationError):
        Action(service="switch.turn_on", service_only="true")
    instant = datetime(2026, 1, 1, 2, tzinfo=timezone(timedelta(hours=2)))
    once = Once(
        id="one",
        resource=RESOURCE,
        action=Action(service="switch.turn_on"),
        valid_until=instant,
    )
    assert once.valid_until.tzinfo == UTC
    result = Evaluation(desired={}, reasons=(), due_at=instant, state={}, once=(once,))
    assert result.due_at.tzinfo == UTC
    assert result.due_at == datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValidationError, match="Duplicate one-time action ID"):
        Evaluation(desired={}, reasons=(), due_at=None, state={}, once=(once, once))
    with pytest.raises(ValidationError):
        Evaluation(
            desired={}, reasons=(), due_at=instant.replace(tzinfo=None), state={}
        )
    with pytest.raises(ValidationError):
        Once.model_validate({**once.model_dump(), "valid_until": "2026-01-01T00:00:00"})


@pytest.mark.parametrize("field", ["desired", "state", "reasons", "due_at"])
def test_partial_results_never_become_a_successful_empty_result(field):
    data = {"desired": {}, "state": {}, "reasons": [], "due_at": None}
    del data[field]
    with pytest.raises(ValidationError):
        Evaluation.model_validate(data)


@pytest.mark.parametrize(
    "invalid",
    [{"measurement": 1}, {"state": {"deep": [float("nan")]}}, {"complete": False}],
)
def test_nonportable_or_reserved_outputs_are_rejected(invalid):
    with pytest.raises(ValidationError):
        Evaluation.model_validate(
            {"desired": {}, "state": {}, "reasons": [], "due_at": None, **invalid}
        )
