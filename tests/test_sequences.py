"""Luma LH T2, R34, T6: one grid per requested position, no pixels in decisions."""

import base64
import json
from datetime import UTC, datetime

import pytest
from test_e0 import ROOT
from test_joint import database as database

from kaleido.adapters.postgres import migrations_from
from kaleido.api.plugin_ui import parse_sequence
from kaleido.core.settings import SettingsConflict
from kaleido.core.work_process import Measurement, Request, _measure
from kaleido_sdk import (
    SDK_VERSION,
    Context,
    DataRequest,
    Manifest,
    SequencePick,
    selections,
)


def manifest():
    base = ROOT / "examples/plugin-data-probe/manifest.json"
    return Manifest.model_validate(
        json.loads(base.read_text())
        | {
            "id": "sequence_probe",
            "sequence_sources": ["selected"],
            "sdk_version": SDK_VERSION,
        }
    )


def change(**more):
    return parse_sequence(
        json.dumps(
            {"plugin": "sequence_probe", "key": "demo", "revision": 0, **more}
        ).encode()
    )


def test_undeclared_and_invalid():
    m = manifest()
    selections(m, {})
    for update in (
        {"sdk_version": "0.6.0"},
        {"data_tables": ["sequence_frames"]},
        {"color_sources": ["selected"]},
    ):
        with pytest.raises(ValueError):
            selections(m.model_copy(update=update), {})
    for bad in (
        {"frames": ["short"]},
        {"frames": []},
        {"interval_ms": 0},
        {"delete": True, "name": "x"},
    ):
        with pytest.raises(ValueError):
            change(**bad)


def measure_colors(source, grid, inputs, configuration, state):
    assert source == "selected" and len(grid.pixels) == 1728
    return {"value": tuple(grid.pixels[:3])}


async def test_atomic_sequence(database):
    m = manifest()
    mig = migrations_from(ROOT / "examples/plugin-data-probe/migrations")
    await database.prepare(
        m, {**mig, "099_sequence.sql": (ROOT / "docs/sequence-tables.sql").read_text()}
    )
    frames = [base64.b64encode(bytes((i, 3, 7)) * 576).decode() for i in range(140)]
    meta = await database.sequences(m, change(name="Demo", frames=frames))
    revision = meta[0]["revision"]
    assert meta[0]["total"] == 140 and "frames" not in meta[0]
    with pytest.raises(SettingsConflict):
        await database.sequences(m, change(name="Wrong"))
    with pytest.raises(ValueError):
        await database.sequences(
            m, change(revision=revision, frames=[*frames, "!" * 2304])
        )
    assert await database.sequences(m) == meta
    query = DataRequest(
        tables={},
        sequences={"selected": SequencePick(key="demo", elapsed_ms=141 * 15000)},
    )
    grids = await database.sequence_grids(m, query)
    assert grids["selected"].sample.frame.index == 1
    request = Request(
        inputs={}, configuration={}, state={}, now=datetime.now(UTC), feedback=()
    )
    job = Measurement(request=request, grids=grids)
    assert len(job.model_dump_json()) < 4096
    context = Context(colors=_measure(__name__, job))
    assert context.colors["selected"].colors == {"value": (1, 3, 7)}
    assert "pixels" not in context.model_dump_json()
    changed = await database.sequences(
        m, change(revision=revision, name="Second", interval_ms=5000, fade_ms=1000)
    )
    assert changed[0]["total"] == 140 and changed[0]["name"] == "Second"
    assert (
        await database.sequences(
            m, change(revision=changed[0]["revision"], delete=True)
        )
        == []
    )
    assert await database.sequence_grids(m, query) == {}
