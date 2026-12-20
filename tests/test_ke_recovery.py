"""Verify the recovery contract independently of HA."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kaleido_channel_probe import evaluate
from kaleido_sdk import (
    Action,
    Context,
    Desired,
    Evaluation,
    Guard,
    Manifest,
    Reason,
    ReleaseGuard,
    Resource,
    validate_result,
)
from kaleido_sdk.replay import Frame, replay
from kaleido_sdk.testing import published


def test_replay_release_requires_exact_attempt_and_observation():
    manifest = Manifest.model_validate_json(
        (
            Path(__file__).parents[1] / "examples/plugin-channel-probe/manifest.json"
        ).read_bytes()
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    r = "fixture.r01"
    config = {"resources": [{"resource": r, "template": "adjustable"}]}
    guard = Guard(
        attempt_id="v",
        binding_ref="b",
        observation_ref="old",
        after=now - timedelta(seconds=1),
    )
    observation = Resource(
        binding_ref="b",
        observation_ref="new",
        observed_at=now,
        fields={
            key: published(value).model_copy(update={"freshness": "fresh"})
            for key, value in (("actual", 42), ("origin", "known_user"))
        },
    )
    context = Context(guards={r: guard}, resources={r: observation})
    release = ReleaseGuard(
        resource=r, attempt_id="v", binding_ref="b", observation_ref="new"
    )
    frame = Frame(
        inputs={},
        context=context,
        configuration=config,
        now=now,
        desired={},
        releases=(release,),
    )
    first = replay(evaluate, [frame], {}, manifest=manifest)[0]
    assert (
        first.model_dump_json()
        == replay(evaluate, [frame], {}, manifest=manifest)[0].model_dump_json()
    )
    assert not first.desired and not first.once
    for changes in (
        {"attempt_id": "other"},
        {"resource": "fixture.r02"},
        {"observation_ref": "old"},
        {"binding_ref": "other"},
    ):
        with pytest.raises(ValueError, match="guard"):
            validate_result(
                manifest,
                config,
                context,
                first.model_copy(
                    update={"releases": (release.model_copy(update=changes),)}
                ),
            )
    with pytest.raises(ValueError, match="guard"):
        validate_result(
            manifest,
            config,
            context,
            first.model_copy(
                update={
                    "desired": {
                        r: Desired(value=1, action=Action(service="light.turn_on"))
                    }
                }
            ),
        )
    with pytest.raises(AssertionError, match="releases"):
        replay(
            evaluate, [frame.model_copy(update={"releases": ()})], {}, manifest=manifest
        )


def test_legacy_replay_accepts_only_original_contract():
    manifest = Manifest(
        id="legacy",
        producer_id="fixture",
        version="0.1.0",
        sdk_version="0.1.0",
        entrypoint="example:evaluate",
        legacy="",
        storage_revision=1,
        config_schema={},
        config_revision=1,
        resources={},
    )

    def legacy(inputs, config, state, now, feedback):
        assert isinstance(inputs, dict)
        return Evaluation(
            state=state,
            desired={},
            due_at=None,
            reasons=(Reason(rule_id="idle", message="Keine Aktion."),),
        )

    frame = Frame(
        inputs={}, configuration={}, now=datetime(2026, 1, 1, tzinfo=UTC), desired={}
    )
    assert replay(legacy, [frame], {}, manifest=manifest)[0].state == {}
    with pytest.raises(ValueError, match="Incompatible SDK"):
        validate_result(manifest, {}, Context(), legacy({}, {}, {}, None, ()))
