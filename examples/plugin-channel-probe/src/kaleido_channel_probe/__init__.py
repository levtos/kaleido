"""Synthetic transport exercise. No external I/O."""

from datetime import datetime, timedelta

from kaleido_sdk import Action, Desired, Evaluation, Reason, ReleaseGuard, Snapshot


def evaluate(inputs, configuration, state, now, feedback):
    assert isinstance(inputs, Snapshot)
    state = dict(state)
    for event in inputs.events:
        if event.kind == "toggle":
            state["selected"] = not state.get("selected", False)
    desired = {}
    releases = []
    command = inputs.get("fixture.commands", {}).get("levels")
    levels = (
        command.value
        if command and command.status == "valid" and isinstance(command.value, dict)
        else {}
    )
    sending = False
    for item in configuration.get("resources", []):
        name = item["resource"]
        channel = inputs.resources.get(name)
        if not channel:
            continue
        actual = channel.fields["actual"]
        origin = channel.fields["origin"]
        if (
            any(
                f.status != "valid" or f.quality != "healthy" or f.freshness != "fresh"
                for f in (actual, origin)
            )
            or origin.value not in ("known_user", "known_automatic")
            or actual.value is None
        ):
            continue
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
        if (
            type(value) is not int
            or origin.value != "known_automatic"
            or value == actual.value
        ):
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
