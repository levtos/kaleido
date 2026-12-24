"""Determinism and isolation at the portable SDK boundary."""

import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from kaleido_channel_probe import evaluate as channels
from kaleido_sdk import (
    Action,
    Desired,
    Evaluation,
    Execution,
    Feedback,
    FieldValue,
    Manifest,
    Once,
    Origin,
)
from kaleido_sdk.replay import (
    Checkpoint,
    Frame,
    Publication,
    Sample,
    Scenario,
    history_inputs,
    replay,
    simulate,
)
from kaleido_sdk.testing import published
from kaleido_synthetic import evaluate as switch
from kaleido_timer_probe import evaluate as timer

EXAMPLES = Path(__file__).parents[1] / "examples"
TIMER = EXAMPLES / "plugin-timer-probe"
RESOURCE = "fixture.kaleido"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
LATER = NOW + timedelta(seconds=5)
ON = Action(service="switch.turn_on")
ONCE = Once(id="once", resource=RESOURCE, action=ON, valid_until=LATER)
PUBLICATION = Publication(installation_ref="fixture", epoch="e", publication_seq=2)


def scenario():
    return Scenario.model_validate_json((TIMER / "replay.json").read_bytes())


def manifest():
    return Manifest.model_validate_json((TIMER / "manifest.json").read_bytes())


def test_json_scenario_replays_twice_without_a_transport(monkeypatch):
    def no_connection(*args, **kwargs):
        pytest.fail("A transport was used")

    monkeypatch.setattr(socket.socket, "connect", no_connection)
    data = scenario()
    config = manifest()
    first = replay(timer, data.frames, data.starting_state, manifest=config)
    second = replay(timer, data.frames, data.starting_state, manifest=config)
    assert first == second
    assert data == scenario()
    assert first[0].due_at == data.frames[1].now
    assert first[1].state["phase"] == "elapsed"
    assert first[2].state == {}
    assert Scenario.model_validate_json(data.model_dump_json()) == data


def history_row(seq, **fields):
    return {
        "contract_id": RESOURCE,
        "epoch_id": "e",
        "publication_seq": seq,
        "fields": fields,
    }


def test_history_projection_uses_sequence_not_input_order_and_preserves_metadata():
    rows = [
        history_row(1, requested=published(False), actual=published(True)),
        history_row(
            2,
            requested={
                "status": "held",
                "value": True,
                "quality": "degraded",
                "since_at": NOW.isoformat(),
            },
            entity_id=published("switch.fixture"),
        ),
        history_row(3, requested=published(False)),
    ]
    config = Manifest.model_validate_json(
        (EXAMPLES / "plugin-synthetic/manifest.json").read_bytes()
    )
    inputs = history_inputs(config, PUBLICATION, rows)
    assert inputs == history_inputs(config, PUBLICATION, reversed(rows))
    assert inputs == {
        RESOURCE: {
            "requested": FieldValue(
                status="held", value=True, quality="degraded", since=NOW
            )
        }
    }


def test_history_rejects_mixed_sources_epochs_gaps_and_conflicting_publications():
    row = history_row(2, requested=published(True))
    for other in (
        {**row, "epoch_id": "b"},
        {**row, "installation_ref": "another-source"},
        {"reason": "history_gap"},
        history_row(2, requested=published(1)),
    ):
        with pytest.raises(ValueError):
            history_inputs(manifest(), PUBLICATION, [row, other])


@pytest.mark.parametrize(
    "status", ["held", "stale", "unknown", "unresolved", "not_applicable"]
)
def test_unconfirmed_switch_value_never_becomes_a_verified_signal(status):
    fields = {
        "requested": FieldValue(status=status, quality="healthy", value=True),
        "actual": published(False),
        "manual": published(False),
    }
    frame = Frame(inputs={RESOURCE: fields}, configuration={}, desired={}, now=NOW)
    assert replay(switch, [frame], {})[0].reasons[0].rule_id == "input_unusable"
    assert replay(timer, [frame], {"phase": "waiting"})[0].state == {}


def test_snapshot_actions_are_inert_and_can_be_withdrawn():
    fields = {
        "requested": published(True),
        "actual": published(False),
        "manual": published(False),
    }
    config = Manifest.model_validate_json(
        (EXAMPLES / "plugin-synthetic/manifest.json").read_bytes()
    )
    frame = Frame(
        inputs={RESOURCE: fields},
        configuration={},
        desired={RESOURCE: Desired(value=True, action=ON)},
        now=NOW,
        checkpoint=Checkpoint(
            state={"last_requested": True}, due_at=None, rule_ids=("synthetic_switch",)
        ),
    )
    withdrawn = Frame(inputs={}, configuration={}, desired={}, now=LATER)
    first, second = replay(switch, [frame, withdrawn], {}, manifest=config)
    assert first.desired[RESOURCE].action == ON
    assert second.desired == {} and second.state == first.state


@pytest.mark.parametrize(
    ("execution", "origin"),
    [(Execution.SENT, origin) for origin in Origin]
    + [(case, None) for case in Execution if case != Execution.SENT],
)
def test_feedback_and_one_time_action_roundtrip(execution, origin):
    feedback = Feedback(
        resource=RESOURCE,
        correlation_id="run-a",
        execution=execution,
        reason="test" if execution == Execution.REJECTED else None,
        origin=origin,
    )
    frame = Frame(
        inputs={},
        configuration={"value": 2},
        config_revision=2,
        now=NOW,
        feedback=(feedback,),
        desired={},
        once=(ONCE,),
        checkpoint=Checkpoint(state={"previous": 3}, due_at=LATER),
    )

    def evaluate(inputs, configuration, state, now, observed):
        assert observed == (feedback,)
        assert observed[0].correlation_id == "run-a" and now == NOW
        return Evaluation(
            state={"previous": state["previous"] + configuration["value"]},
            desired={},
            reasons=(),
            due_at=LATER,
            once=(ONCE,),
        )

    restored = Frame.model_validate_json(frame.model_dump_json())
    assert replay(evaluate, [restored], {"previous": 1})[0].once == (ONCE,)


@pytest.mark.parametrize(
    ("change", "label"),
    [
        ({"desired": {RESOURCE: Desired(value=1)}}, "desired"),
        ({"once": (ONCE,)}, "once"),
        ({"checkpoint": Checkpoint(state={"previous": 1}, due_at=LATER)}, "state"),
        ({"checkpoint": Checkpoint(state={"previous": True}, due_at=None)}, "deadline"),
        (
            {
                "checkpoint": Checkpoint(
                    state={"previous": True}, due_at=LATER, rule_ids=("missing",)
                )
            },
            "rule IDs",
        ),
    ],
)
def test_mismatch_includes_frame_and_revision_but_no_payload(change, label):
    def evaluate(*_):
        return Evaluation(
            state={"previous": True},
            desired={RESOURCE: Desired(value=True)},
            reasons=(),
            due_at=LATER,
        )

    expected = Frame(
        inputs={},
        configuration={},
        config_revision=3,
        now=NOW,
        desired={RESOURCE: Desired(value=True)},
    )
    with pytest.raises(
        AssertionError, match=f"Replay frame 1, revision 3: {label} mismatch"
    ):
        replay(evaluate, [expected.model_copy(update=change)], {})


def test_manifest_guards_inputs_revisions_and_actions():
    frame = scenario().frames[0]
    with pytest.raises(ValidationError):
        Sample(now=NOW, inputs={}, configuration={}, config_revision=0)
    with pytest.raises(ValueError, match="configuration revision"):
        simulate(
            timer,
            frame.model_copy(update={"config_revision": 2}),
            {},
            manifest=manifest(),
        )
    with pytest.raises(ValueError, match="Incompatible SDK"):
        simulate(
            timer,
            frame,
            {},
            manifest=manifest().model_copy(update={"sdk_version": "9.0.0"}),
        )
    with pytest.raises(ValueError, match="Undeclared replay input"):
        simulate(
            timer,
            Sample(
                now=NOW,
                inputs={RESOURCE: {"entity_id": published("switch.fixture")}},
                configuration={},
            ),
            {},
            manifest=manifest(),
        )
    with pytest.raises(ValueError, match="Undeclared replay output"):
        simulate(
            lambda *_: Evaluation(
                state={}, desired={}, reasons=(), due_at=None, once=(ONCE,)
            ),
            frame,
            {},
            manifest=manifest(),
        )


def test_legacy_replay_signature_and_mutable_state_are_isolated():
    def mutate(inputs, configuration, state, now, feedback):
        inputs[RESOURCE]["requested"].value["nested"].append(1)
        configuration["nested"].append(2)
        state["nested"].append(3)
        return Evaluation(state=state, desired={}, reasons=(), due_at=None)

    frame = Frame(
        inputs={RESOURCE: {"requested": published({"nested": []})}},
        now=NOW,
        configuration={"nested": []},
        desired={},
    )
    original = frame.model_dump_json()
    initial = {"nested": []}
    first, second = replay(mutate, [frame, frame], initial)
    assert first.state == {"nested": [3]} and second.state == {"nested": [3, 3]}
    assert initial == {"nested": []}
    assert frame.model_dump_json() == original


def test_prisma_events_replay_only_from_their_declared_source():
    config = Manifest.model_validate_json(
        (EXAMPLES / "plugin-channel-probe/manifest.json").read_bytes()
    )

    def frame(**changes):
        event = {
            "source": "prisma",
            "stream": "button",
            "epoch": "e",
            "sequence": 1,
            "order": 1,
            "event_id": "one",
            "kind": "room_button",
            "payload": {"button": "on_key", "gesture": "short"},
            "occurred_at": NOW,
            "valid_until": LATER,
        }
        return Frame(
            inputs={},
            configuration={},
            desired={},
            now=NOW,
            context={"events": [event | changes]},
        )

    (result,) = replay(channels, [frame()], {}, manifest=config)
    assert result.state["selected"] is True
    motion = {
        "stream": "motion.fixture.hallway",
        "kind": "hall_motion",
        "payload": {"active": True},
    }
    # Both streams may use the same number and key in one epoch.
    results = replay(channels, [frame(), frame(**motion)], {}, manifest=config)
    assert results[1].state["motion"] is True
    for wrong in (
        {"source": "view", "stream": "channel_probe"},
        {"stream": "motion.fixture.hallway"},
        {"kind": "hall_motion", "payload": {"active": True}},
        {"kind": "toggle", "payload": {}},
        {"kind": "unknown"},
        {"payload": {"button": "on_key", "gesture": "short", "extra": 1}},
    ):
        with pytest.raises(ValueError, match="Undeclared replay event"):
            replay(channels, [frame(**wrong)], {}, manifest=config)
    with pytest.raises(ValueError, match="Duplicate"):
        replay(channels, [frame(), frame()], {}, manifest=config)
