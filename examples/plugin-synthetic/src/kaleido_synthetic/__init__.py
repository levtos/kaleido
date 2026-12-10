"""A synthetic switch evaluation driven entirely by a Prisma fixture."""

from kaleido_sdk import (
    Action,
    AwareDatetime,
    Desired,
    Document,
    Evaluation,
    Feedback,
    FieldValue,
    InputRef,
    Inputs,
    Reason,
)

RESOURCE = "fixture.kaleido"


def valid(field: FieldValue | None) -> bool:
    return field is not None and field.status == "valid" and field.quality == "healthy"


def evaluate(
    inputs: Inputs,
    configuration: Document,
    state: Document,
    now: AwareDatetime,
    feedback: tuple[Feedback, ...],
) -> Evaluation:
    fields = inputs.get(RESOURCE, {})
    request, actual, manual = (
        fields.get(key) for key in ("requested", "actual", "manual")
    )
    if (
        request is None
        or actual is None
        or manual is None
        or not all(map(valid, (request, actual, manual)))
        or type(request.value) is not bool
        or type(actual.value) is not bool
        or (manual.value is not False and manual.value != "no")
    ):
        return Evaluation(
            desired={},
            reasons=(
                Reason(rule_id="input_unusable", message="Waiting for usable inputs"),
            ),
            due_at=None,
            state=state,
        )
    target = not request.value if configuration.get("invert") else request.value
    action = None
    if actual.value != target:
        action = Action(service="switch.turn_on" if target else "switch.turn_off")
    return Evaluation(
        desired={RESOURCE: Desired(value=target, action=action)},
        reasons=(
            Reason(
                rule_id="synthetic_switch",
                message="Use requested fixture state",
                input=InputRef(contract=RESOURCE, field="requested"),
            ),
        ),
        due_at=None,
        state={"last_requested": target},
    )
