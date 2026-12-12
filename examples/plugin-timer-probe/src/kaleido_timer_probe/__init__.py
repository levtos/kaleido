"""Measure how long a synthetic signal stays high. Never request an action."""

from datetime import UTC, datetime, timedelta

from kaleido_sdk import Document, Evaluation, Feedback, InputRef, Inputs, Reason

SIGNAL = InputRef(contract="fixture.kaleido", field="requested")


def evaluate(
    inputs: Inputs,
    configuration: Document,
    state: Document,
    now: datetime,
    feedback: tuple[Feedback, ...],
) -> Evaluation:
    signal = inputs.get(SIGNAL.contract, {}).get(SIGNAL.field)
    if (
        signal is None
        or signal.status != "valid"
        or signal.quality != "healthy"
        or type(signal.value) is not bool
        or signal.value is False
    ):
        return Evaluation(
            desired={},
            reasons=(
                Reason(
                    rule_id="idle",
                    message="Kein bestätigtes Startsignal.",
                    input=SIGNAL,
                ),
            ),
            state={},
            due_at=None,
        )

    delay = configuration.get("delay_seconds", 5)
    # JSON Schema integers include numbers such as 5.0.
    if isinstance(delay, float) and delay.is_integer():
        delay = int(delay)
    if type(delay) is not int or not 1 <= delay <= 300:
        raise ValueError("Invalid delay")
    previous = state.get("started_at")
    if previous is None:
        started = now
    elif isinstance(previous, str):
        started = datetime.fromisoformat(previous)
    else:
        raise ValueError("Invalid start time")
    if started.tzinfo is None:
        raise ValueError("Start time needs an offset")

    started = started.astimezone(UTC)
    deadline = started + timedelta(seconds=delay)
    waiting = now < deadline
    phase = "waiting" if waiting else "elapsed"
    return Evaluation(
        desired={},
        reasons=(
            Reason(
                rule_id=phase,
                message="Zeitprüfung läuft." if waiting else "Wartezeit erreicht.",
                input=SIGNAL,
                need=delay,
            ),
        ),
        state={"phase": phase, "started_at": started.isoformat()},
        due_at=deadline if waiting else None,
    )
