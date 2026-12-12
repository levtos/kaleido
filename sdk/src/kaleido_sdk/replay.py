"""Deterministic offline evaluation. No transport, persistence, dispatch or clock."""

import json
from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy

from pydantic import ConfigDict, Field

from . import (
    SDK_VERSION,
    Desired,
    Document,
    Evaluate,
    Evaluation,
    Feedback,
    FieldValue,
    Identifier,
    Manifest,
    OnceActions,
    Record,
    Revision,
    UtcInstant,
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
    publication: Publication | None = None


class Checkpoint(Record):
    """Optional exact postconditions, including the absence of a deadline."""

    state: Document
    due_at: UtcInstant | None
    rule_ids: tuple[Identifier, ...] | None = None


class Frame(Sample):
    desired: dict[Identifier, Desired]
    once: OnceActions = ()
    checkpoint: Checkpoint | None = None


class Scenario(Record):
    """Portable JSON test case. Timers are explicit frames, never real waits."""

    starting_state: Document
    frames: tuple[Frame, ...] = Field(min_length=1)


def simulate(
    evaluate: Evaluate,
    sample: Sample,
    starting_state: Document,
    *,
    manifest: Manifest | None = None,
) -> Evaluation:
    """Run a trusted pure function on copies. Return inert data only."""
    if manifest is not None:
        if manifest.sdk_version != SDK_VERSION:
            raise ValueError("Incompatible SDK version")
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
        deepcopy(sample.inputs),
        deepcopy(sample.configuration),
        deepcopy(starting_state),
        sample.now,
        deepcopy(sample.feedback),
    )
    validated = Evaluation.model_validate_json(result.model_dump_json())
    if manifest is not None:
        outputs = [(key, item.action) for key, item in validated.desired.items()]
        outputs.extend((item.resource, item.action) for item in validated.once)
        for key, action in outputs:
            allowed = manifest.resources.get(key)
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
    state = starting_state
    for index, frame in enumerate(frames, start=1):
        result = simulate(evaluate, frame, state, manifest=manifest)
        where = f"Replay frame {index}, revision {frame.config_revision}"
        expected = frame.model_dump(mode="json", include={"desired", "once"})
        actual = result.model_dump(mode="json", include={"desired", "once"})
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
