"""Synthetic transport exercise. No external I/O."""

from datetime import datetime, timedelta

from kaleido_sdk import Action, Desired, Evaluation, Reason, ReleaseGuard, Snapshot


def settled(fields, exceptions, name):
    """Remember a manual change. An open or lost origin never erases it.

    Prisma publishes the origin as unknown while it is still attributing a
    change, but also after a restart and after every full activation. Only a
    later automatic change ends the exception.
    """
    origin = fields["origin"]
    if origin.status == "valid":
        if origin.value == "manual":
            exceptions.add(name)
        elif origin.value == "automatic":
            exceptions.discard(name)
    observation = fields.get("observation_id")
    pending = origin.status != "valid" and observation and observation.status == "valid"
    return name not in exceptions and not pending


def evaluate(inputs, configuration, state, now, feedback):
    assert isinstance(inputs, Snapshot)
    state = dict(state)
    for event in inputs.events:
        # The room button does the same as the button in the view.
        pressed = event.kind == "room_button" and event.payload["gesture"] == "short"
        if event.kind == "toggle" or pressed:
            state["selected"] = not state.get("selected", False)
        elif event.kind == "hall_motion":
            state["motion"] = event.payload["active"]
    desired = {}
    releases = []
    command = inputs.get("fixture.commands", {}).get("levels")
    levels = (
        command.value
        if command and command.status == "valid" and isinstance(command.value, dict)
        else {}
    )
    exceptions = set(state.get("manual", []))
    sending = False
    for item in configuration.get("resources", []):
        name = item["resource"]
        channel = inputs.resources.get(name)
        if not channel:
            continue
        actual = channel.fields["actual"]
        # Prisma publishes one snapshot per lamp. An on/off lamp has no brightness.
        lit = actual.value
        if (
            actual.status != "valid"
            or actual.quality != "healthy"
            or not isinstance(lit, dict)
        ):
            continue
        current = (lit.get("brightness") or 255) if lit.get("power") else 0
        free = settled(channel.fields, exceptions, name)
        guard = inputs.guards.get(name)
        if guard:
            if (
                channel.binding_ref == guard.binding_ref
                and guard.after < channel.observed_at <= now
                and guard.observation_ref != channel.observation_ref
            ):
                releases.append(
                    ReleaseGuard(
                        resource=name,
                        attempt_id=guard.attempt_id,
                        binding_ref=channel.binding_ref,
                        observation_ref=channel.observation_ref,
                    )
                )
            continue
        value = levels.get(name)
        if type(value) is not int or not free or value == current:
            state.pop(name, None)
            continue
        previous = state.get(name)
        key = f"{channel.binding_ref}:{value}"
        action = None
        if not previous or previous["key"] != key:
            generation = state.get("generation", 0) + 1
            state["generation"] = generation
            state[name] = {"key": key, "id": str(generation)}
            binary = item["template"] == "binary"
            service = ("switch" if binary else "light") + (
                ".turn_on" if value else ".turn_off"
            )
            action = Action(
                service=service,
                data={}
                if binary or not value
                else {"brightness": value, "xy_color": [0.31, 0.33], "transition": 0.2},
            )
            sending = True
        desired[name] = Desired(
            value=value, request_id=state[name]["id"], action=action
        )
    state["manual"] = sorted(exceptions)
    if sending or releases:
        state["due"] = (now + timedelta(seconds=2)).isoformat()

    due = datetime.fromisoformat(state["due"]) if "due" in state else None
    if due and due <= now:
        state.pop("due")
        due = None
    return Evaluation(
        desired=desired,
        releases=tuple(releases),
        state=state,
        due_at=due,
        reasons=(
            Reason(
                rule_id="confirmed" if releases else "fixture",
                message="Neue Beobachtung bestätigt."
                if releases
                else "Prüfsignal verarbeitet.",
                need=state.get("selected", False),
            ),
        ),
    )
