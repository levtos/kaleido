"""Deterministic offline evaluation. No transport, persistence, dispatch or clock."""

import json
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy

from pydantic import ConfigDict, Field

from . import (
    ColorName,
    Context,
    Desired,
    Document,
    Evaluate,
    Evaluation,
    Event,
    Feedback,
    FieldValue,
    Identifier,
    Manifest,
    OnceActions,
    Reason,
    Record,
    ReleaseGuard,
    Revision,
    TableData,
    UtcInstant,
    selections,
    snapshot,
    validate_result,
)


class Publication(Record):
    """Provenance of the recorded input snapshot. Never use a raw installation ID."""

    installation_ref: str = Field(min_length=1)
    epoch: str = Field(min_length=1)
    publication_seq: int = Field(strict=True, ge=0)


class _HistoryRow(Record):
    model_config = ConfigDict(extra="ignore")
    contract_id: Identifier
    epoch_id: str
    publication_seq: int = Field(strict=True, ge=0)
    fields: dict[str, FieldValue]


def history_inputs(
    manifest: Manifest,
    publication: Publication,
    rows: Iterable[Mapping[str, object]],
) -> dict[str, dict[str, FieldValue]]:
    """Project complete contract rows from one source and an uninterrupted epoch.

    A row replaces all fields of that contract. Never fill gaps from older rows.
    Input pages may be in either order. The caller must split at Prisma gaps.
    """
    latest: dict[str, _HistoryRow] = {}
    conflicts: set[str] = set()
    for raw in rows:
        if (
            raw.get("installation_ref", publication.installation_ref)
            != publication.installation_ref
        ):
            raise ValueError("Mixed history sources")
        row = _HistoryRow.model_validate(raw)
        if row.epoch_id != publication.epoch:
            raise ValueError("Mixed history epochs")
        if row.publication_seq > publication.publication_seq:
            continue
        previous = latest.get(row.contract_id)
        if previous is None or row.publication_seq > previous.publication_seq:
            latest[row.contract_id] = row
            conflicts.discard(row.contract_id)
        elif row.publication_seq == previous.publication_seq and _json(
            row.model_dump(mode="json")
        ) != _json(previous.model_dump(mode="json")):
            conflicts.add(row.contract_id)
    if conflicts:
        raise ValueError("Ambiguous contract publication")

    inputs: dict[str, dict[str, FieldValue]] = {}
    for ref in manifest.inputs:
        if (source := latest.get(ref.contract)) and ref.field in source.fields:
            inputs.setdefault(ref.contract, {})[ref.field] = source.fields[ref.field]
    return inputs


class Sample(Record):
    """A complete input snapshot at a caller-supplied evaluation time."""

    inputs: dict[Identifier, dict[Identifier, FieldValue]]
    now: UtcInstant
    configuration: Document
    feedback: tuple[Feedback, ...] = ()
    config_revision: Revision = 1
    context: Context | None = None
    publication: Publication | None = None


class Checkpoint(Record):
    """Optional exact postconditions, including the absence of a deadline."""

    state: Document
    due_at: UtcInstant | None
    rule_ids: tuple[Identifier, ...] | None = None


class Frame(Sample):
    writes: TableData = Field(default_factory=dict)
    desired: dict[Identifier, Desired]
    once: OnceActions = ()
    releases: tuple[ReleaseGuard, ...] = ()
    color_demand: tuple[ColorName, ...] = ()
    reasons: tuple[Reason, ...] | None = None
    checkpoint: Checkpoint | None = None


class Scenario(Record):
    """Portable JSON test case. Timers are explicit frames, never real waits."""

    starting_state: Document
    frames: tuple[Frame, ...] = Field(min_length=1)


def _declared(manifest: Manifest, event: Event) -> bool:
    """The host only delivers declared kinds from exactly their declared source."""
    spec = manifest.events.get(event.kind)
    if spec is None:
        return False
    if spec.prisma is None:
        return (event.source, event.stream) == ("view", manifest.id)
    named = spec.payload_schema.get("properties")
    return (event.source, event.stream) == ("prisma", spec.prisma.name) and (
        event.payload.keys() <= (named.keys() if isinstance(named, dict) else set())
    )


def simulate(
    evaluate: Evaluate,
    sample: Sample,
    starting_state: Document,
    *,
    manifest: Manifest | None = None,
) -> Evaluation:
    """Run a trusted pure function on copies. Return inert data only."""
    if manifest is not None:
        selected = selections(manifest, sample.configuration)
        if sample.context:
            if not all(_declared(manifest, ev) for ev in sample.context.events):
                raise ValueError("Undeclared replay event")
            for name, res in sample.context.resources.items():
                if name not in selected or res.fields.keys() - set(
                    selected[name].fields
                ):
                    raise ValueError("Undeclared replay input")
        if manifest.config_revision != sample.config_revision:
            raise ValueError("Incompatible configuration revision")
        declared = {(ref.contract, ref.field) for ref in manifest.inputs}
        if any(
            (contract, field) not in declared
            for contract, fields in sample.inputs.items()
            for field in fields
        ):
            raise ValueError("Undeclared replay input")

    # A frozen record can still contain mutable JSON objects. Keep the fixture,
    # earlier results and any caller-owned state isolated even on plugin errors.
    result = evaluate(
        snapshot(deepcopy(sample.inputs), deepcopy(sample.context)),
        deepcopy(sample.configuration),
        deepcopy(starting_state),
        sample.now,
        deepcopy(sample.feedback),
    )
    validated = Evaluation.model_validate_json(result.model_dump_json())
    if manifest is not None:
        validate_result(manifest, sample.configuration, sample.context, validated)
        outputs = [(key, item.action) for key, item in validated.desired.items()]
        outputs.extend((item.resource, item.action) for item in validated.once)
        for key, action in outputs:
            allowed = (
                selected[key].services
                if key in selected
                else manifest.resources.get(key)
            )
            if allowed is None or (action and action.service not in allowed):
                raise ValueError("Undeclared replay output")
    return validated


def _json(value: object) -> str:
    # Plain Python equality conflates booleans and integers, including in data.
    return json.dumps(value, sort_keys=True, allow_nan=False)


def replay(
    evaluate: Evaluate,
    frames: Sequence[Frame],
    starting_state: Document,
    *,
    manifest: Manifest | None = None,
) -> list[Evaluation]:
    """Check all declared output facts in order, failing at the first discrepancy."""
    results = []
    seen: set[tuple[str, str, str, str]] = set()
    cursors: dict[tuple[str, str, str], int] = {}
    state = starting_state
    for index, frame in enumerate(frames, start=1):
        order = 0
        for event in frame.context.events if frame.context else ():
            stream = (event.source, event.stream, event.epoch)
            event_key = (*stream, event.event_id)
            if (
                event_key in seen
                or event.order <= order
                or (stream in cursors and event.sequence <= cursors[stream])
                or not event.occurred_at <= frame.now < event.valid_until
            ):
                raise ValueError("Duplicate, expired or unordered event")
            seen.add(event_key)
            cursors[stream] = event.sequence
            order = event.order
        result = simulate(evaluate, frame, state, manifest=manifest)
        where = f"Replay frame {index}, revision {frame.config_revision}"
        expected = frame.model_dump(
            mode="json",
            include={"desired", "once", "releases", "writes", "color_demand"},
        )
        actual = result.model_dump(
            mode="json",
            include={"desired", "once", "releases", "writes", "color_demand"},
        )
        if frame.reasons is not None and frame.reasons != result.reasons:
            raise AssertionError(f"{where}: reasons mismatch")
        for key in expected:
            if _json(actual[key]) != _json(expected[key]):
                raise AssertionError(f"{where}: {key} mismatch")
        if (check := frame.checkpoint) is not None:
            if _json(result.state) != _json(check.state):
                raise AssertionError(f"{where}: state mismatch")
            if result.due_at != check.due_at:
                raise AssertionError(f"{where}: deadline mismatch")
            if check.rule_ids is not None and check.rule_ids != tuple(
                reason.rule_id for reason in result.reasons
            ):
                raise AssertionError(f"{where}: rule IDs mismatch")
        state = result.state
        results.append(result)
    return results
