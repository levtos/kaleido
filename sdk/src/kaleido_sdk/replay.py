"""Replay a sequence without a runtime, transport or clock."""

from pydantic import AwareDatetime

from . import (
    Desired,
    Document,
    Evaluate,
    Evaluation,
    Feedback,
    FieldValue,
    Once,
    Record,
)


class Frame(Record):
    inputs: dict[str, dict[str, FieldValue]]
    now: AwareDatetime
    configuration: Document
    feedback: tuple[Feedback, ...] = ()
    desired: dict[str, Desired]
    once: tuple[Once, ...] = ()
    config_revision: int = 1


def replay(
    evaluate: Evaluate, frames: list[Frame], starting_state: Document
) -> list[Evaluation]:
    results = []
    state = starting_state
    for frame in frames:
        result = evaluate(
            frame.inputs, frame.configuration, state, frame.now, frame.feedback
        )
        if result.desired != frame.desired or result.once != frame.once:
            raise AssertionError("Replay output differs from expected actions")
        state = result.state
        results.append(result)
    return results
