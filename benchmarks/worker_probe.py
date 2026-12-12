"""Synthetic load probe. It declares no resources and never asks to send."""

from datetime import datetime

from kaleido_sdk import Evaluation


def evaluate(inputs, configuration, state, now, feedback):
    current = inputs["load"]["event"].value
    deadline = current["deadline"]
    due = datetime.fromisoformat(deadline) if deadline else None
    fired = due is not None and now >= due
    # Deliberately skew a single worker without adding a clock or IO.
    iterations = 1_000_000 if current["slow"] and configuration["index"] == 0 else 2000
    return Evaluation(
        state={
            "event": current["seq"],
            "timer": fired,
            "checksum": sum(range(iterations)),
        },
        reasons=(),
        desired={},
        due_at=None if fired else due,
    )
