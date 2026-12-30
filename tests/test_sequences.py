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
    # LH R22/R23/R34
    assert change(interval_ms=1000)["interval_ms"] == 1000
    from kaleido_sdk import snapshot

    assert getattr(snapshot({}, Context(activation="second")), "activation") == "second"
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
        {"interval_ms": 1},
        {"interval_ms": 999},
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
    assert await database.preview(m, "demo", revision, 139) == frames[139]
    with pytest.raises(SettingsConflict):
        await database.preview(m, "demo", revision + 1, 0)
    with pytest.raises(ValueError):
        await database.data_page(m, "plugin_state", "", "", 1)
    async with database.atomic():
        await database.write_data(
            m, {"samples": {f"a{i}": {"n": i} for i in range(3)} | {"b": {}}}
        )
    page = await database.data_page(m, "samples", "", "a", 2)
    assert list(page["rows"]) == ["a0", "a1"] and page["next"] == "a1"
    assert await database.data_page(m, "samples", page["next"], "a", 2) == {
        "rows": {"a2": {"n": 2}},
        "next": None,
    }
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
    # LH R7/R23: Duration to the final frame, no faster than 1 Hz.
    for duration, period in ((139 * 2000, 2000), (1000, 1000)):
        query = DataRequest(
            tables={},
            sequences={
                "selected": SequencePick(
                    key="demo",
                    elapsed_ms=139 * period,
                    loop=False,
                    duration_ms=duration,
                )
            },
        )
        sample = (await database.sequence_grids(m, query))["selected"].sample
        assert sample.frame.interval_ms == period and sample.frame.index == 139
        assert sample.frame.remaining_ms == 0 and sample.frame.fade_ms <= period
    with pytest.raises(ValueError):
        await database.sequences(
            m, change(revision=revision) | {"interval_ms": 999, "fade_ms": 0}
        )
    assert await database.sequences(m) == meta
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


def test_thumbnail_requires_frames_and_bounded_jpeg():
    for value in (b"text", b"\xff\xd8\xff" + bytes(65536) + b"\xff\xd9"):
        with pytest.raises(ValueError):
            change(frames=["A" * 2304], thumbnail=base64.b64encode(value).decode())
    with pytest.raises(ValueError):
        change(thumbnail="invalid")


async def test_thumbnail_kept_with_sequence(database):
    m = manifest().model_copy(update={"id": "thumb_probe"})
    mig = migrations_from(ROOT / "examples/plugin-data-probe/migrations")
    await database.prepare(
        m,
        {
            **mig,
            "099_sequence.sql": (ROOT / "docs/sequence-tables.sql").read_text(),
            "100_thumb.sql": "ALTER TABLE sequence_index ADD COLUMN thumbnail text;",
        },
    )
    frames = ["A" * 2304]
    thumbnail = base64.b64encode(b"\xff\xd8\xff\xe0\xff\xd9").decode()
    meta = await database.sequences(
        m, change(name="Demo", frames=frames, thumbnail=thumbnail)
    )
    assert meta[0]["thumbnail"] == thumbnail
    updated = await database.sequences(
        m, change(revision=meta[0]["revision"], name="Test")
    )
    assert updated[0]["thumbnail"] == thumbnail
    updated = await database.sequences(
        m, change(revision=updated[0]["revision"], frames=frames)
    )
    assert updated[0]["thumbnail"] is None
