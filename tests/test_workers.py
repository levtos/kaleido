from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from aiohttp import web
from pydantic import ValidationError
from test_e0 import EXAMPLE, ROOT, Memory, MemoryResolver, publication, until

from kaleido.api.http import RUNTIME, RuntimeRef, install_routes
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import (
    FRAME_LIMIT,
    Request,
    Worker,
    WorkerError,
    WorkerFailure,
)
from kaleido.core.worker_memory import DEFAULT_MEMORY_MIB, MIB
from kaleido.host.options import Options
from kaleido_sdk import Evaluation, Manifest

ENTRY = "probe:evaluate"
PROGRAM = """
import os
import time
from kaleido_sdk import Evaluation

def evaluate(inputs, configuration, state, now, feedback):
    test = configuration.get("test")
    if test == "loop":
        while True:
            pass
    if test == "block":
        time.sleep(120)
    if test == "memory":
        _ = bytearray(160 * 1024 * 1024)
    if test == "crash":
        os._exit(79)
    if test == "exception":
        raise RuntimeError("contents of plugin config must be private")
    if test == "malformed":
        return {"desired": {}}
    if test == "output_size":
        return Evaluation(state={"oversize": "x"*150000},desired={},reasons=(),due_at=None)
    return Evaluation(
        state={"ticks": state.get("ticks", 0) + 1, "worker": os.getpid()},
        desired={},reasons=(),due_at=None
    )
"""


@pytest.fixture
def package(tmp_path: Path) -> Path:
    directory = tmp_path / "plugin" / "1.0.0"
    (directory / "src").mkdir(parents=True)
    (directory / "src" / "probe.py").write_text(PROGRAM, encoding="utf-8")
    return directory


def request(test=None, state=None):
    return Request(
        inputs={},
        configuration={"test": test},
        state=state or {},
        now=datetime.now(UTC),
        feedback=(),
    )


def test_plugin_worker_limit_contract():
    defaults = {"id": "example", "version": "0.1.0", "source": "example"}
    options = Options.model_validate({"plugins": [defaults]})
    assert options.plugin_specs()[0].memory_limit_mib == DEFAULT_MEMORY_MIB
    options = Options.model_validate(
        {"plugins": [{**defaults, "memory_limit_mib": 128}]}
    )
    assert options.plugin_specs()[0].memory_limit_mib == 128
    schema = yaml.safe_load((ROOT / "kaleido/config.yaml").read_text())["schema"]
    assert schema["plugins"][0]["memory_limit_mib"] == "int(64,4096)?"
    for limit in [True, 63, 4097, 64.5]:
        with pytest.raises(ValidationError):
            Options.model_validate(
                {"plugins": [{**defaults, "memory_limit_mib": limit}]}
            )
        with pytest.raises(ValueError):
            Worker(Path(), ENTRY, memory_limit_mib=limit)


async def test_real_worker_faults_are_local(package):
    healthy = Worker(package, ENTRY)
    cases = {
        "exception": WorkerFailure.EXCEPTION,
        "malformed": WorkerFailure.RESULT,
        "block": WorkerFailure.TIMEOUT,
        "loop": WorkerFailure.TIMEOUT,
        "output_size": WorkerFailure.OUTPUT_SIZE,
        "memory": WorkerFailure.MEMORY,
        "crash": WorkerFailure.IPC,
    }
    try:
        await healthy.ready()
        state = {}
        for i, (case, expected) in enumerate(cases.items(), 1):
            faulty = Worker(package, ENTRY, timeout=0.5, memory_limit_mib=128)
            try:
                await faulty.ready()
                broken, ok = await asyncio.gather(
                    faulty.evaluate(request(case)),
                    healthy.evaluate(request(state=state)),
                    return_exceptions=True,
                )
                assert isinstance(broken, WorkerError | TimeoutError), (case, broken)
                assert "contents of plugin" not in str(broken)
                assert faulty.failure == expected, case
                assert not isinstance(ok, BaseException)
                state = ok.state
                assert state == {"ticks": i, "worker": healthy.process.pid}
                assert healthy.alive
                assert healthy.metrics.count == i
                assert (
                    healthy.metrics.round_trip_ms >= healthy.metrics.evaluation_ms > 0
                )
                assert healthy.metrics.ipc_ms > 0
                assert healthy.metrics.cpu_seconds > 0
                assert 0 < healthy.metrics.rss_bytes <= DEFAULT_MEMORY_MIB * MIB
                with pytest.raises(RuntimeError, match="no longer available"):
                    await faulty.evaluate(request())
            finally:
                await faulty.close()
    finally:
        await healthy.close()
    assert not healthy.alive


async def test_guard_detects_resident_limit_and_invalid_ipc(package, monkeypatch):
    worker = Worker(package, ENTRY)
    try:
        await worker.ready()
        monkeypatch.setattr(
            "kaleido.core.work_process.resident_bytes",
            lambda pid: worker.memory_limit_bytes + 1,
        )
        with pytest.raises(WorkerError, match="resident_limit_exceeded"):
            await worker.evaluate(request())
        assert worker.failure == WorkerFailure.RSS_LIMIT
    finally:
        await worker.close()
    monkeypatch.undo()
    worker = Worker(package, ENTRY)
    try:
        await worker.ready()
        monkeypatch.setattr(
            worker.pipe, "recv_bytes", lambda maximum: b'{"result":"private"}'
        )
        with pytest.raises(WorkerError, match="invalid_frame"):
            await worker.evaluate(request())
        assert worker.failure == WorkerFailure.PROTOCOL
    finally:
        await worker.close()


async def test_large_request_and_startup_failure(package):
    for entry, category in [
        ("probe:missing", WorkerFailure.STARTUP),
        (ENTRY, WorkerFailure.INPUT_SIZE),
    ]:
        worker = Worker(package, entry)
        try:
            with pytest.raises(WorkerError, match=category.value):
                await worker.ready()
                await worker.evaluate(request(state={"large": "z" * FRAME_LIMIT}))
            assert worker.failure == category
        finally:
            await worker.close()


async def test_single_flight_and_cancellation_quarantines_late_replies(package):
    worker = Worker(package, ENTRY)
    try:
        await worker.ready()
        inflight = asyncio.create_task(worker.evaluate(request("block")))
        await until(lambda: worker.busy_since is not None)
        with pytest.raises(RuntimeError, match="busy"):
            await worker.evaluate(request())
        inflight.cancel()
        with pytest.raises(asyncio.CancelledError):
            await inflight
        with pytest.raises(RuntimeError, match="no longer available"):
            await worker.evaluate(request())
    finally:
        await asyncio.gather(worker.close(), worker.close())


async def test_worker_discards_reply_processed_past_deadline(package, monkeypatch):
    worker = Worker(package, ENTRY)
    try:
        await worker.ready()
        clock = [0.0]
        exchange = worker._exchange

        def delayed_exchange(*args):
            reply = exchange(*args)
            clock[0] = worker.timeout + 1
            return reply

        monkeypatch.setattr(
            "kaleido.core.work_process.time",
            SimpleNamespace(monotonic=lambda: clock[0]),
        )
        monkeypatch.setattr(worker, "_exchange", delayed_exchange)
        with pytest.raises(TimeoutError):
            await worker.evaluate(request())
        assert worker.failure == WorkerFailure.TIMEOUT
        assert worker.metrics.count == 0
    finally:
        await worker.close()


async def test_runtime_recalculates_deadline_that_passes_during_evaluation(package):
    store = Memory()
    runtime = Runtime(
        store,
        SimpleNamespace(generation=1),
        MemoryResolver({}),
        lambda: True,
        Authority(),
    )
    manifest = Manifest.model_validate_json((EXAMPLE / "manifest.json").read_bytes())
    await runtime.add(Plugin(manifest, package, {}, 128), {})
    slot = runtime.slots[manifest.id]
    snapshot = publication()

    class Response:
        async def evaluate(self, request):
            await asyncio.sleep(0.01)
            return Evaluation(
                desired={},
                state={},
                reasons=(),
                due_at=request.now + timedelta(milliseconds=1),
            )

    try:
        await runtime._evaluate(slot, Response(), snapshot)
        await asyncio.wait_for(slot.wakeup.wait(), 1)
        assert slot.cause == "deadline"
    finally:
        await runtime.close()


async def test_runtime_journals_crash_without_guessing_oom(package, aiohttp_client):
    store = Memory()
    runtime = Runtime(
        store,
        SimpleNamespace(generation=1),
        MemoryResolver({}),
        lambda: True,
        Authority(),
    )
    manifest = Manifest.model_validate_json(
        (EXAMPLE / "manifest.json").read_bytes()
    ).model_copy(update={"entrypoint": ENTRY})
    await runtime.add(Plugin(manifest, package, {"test": "crash"}, 128), {})
    app = web.Application()
    app[RUNTIME] = RuntimeRef(runtime)
    install_routes(app)
    client = await aiohttp_client(app)
    try:
        runtime.update(publication())
        await runtime.set_active(manifest.id, True)
        slot = runtime.slots[manifest.id]
        await until(lambda: slot.faults >= 2 and len(store.rows) >= 2)
        assert [row["payload"]["faults"] for row in store.rows] == [1, 2]
        assert all(
            row["payload"]["category"] in {"ipc_interrupted", "process_exited"}
            for row in store.rows
        )
        assert "memory_error" not in json.dumps(store.rows)
        metrics = (await (await client.get("/api/v1/worker-metrics")).json())[
            manifest.id
        ]
        assert metrics["memory_limit_mib"] == 128 and metrics["faults"] == 2
        assert metrics["state"] == "faulted"
        assert not metrics["busy"] and metrics["pending"] in (0, 1)
    finally:
        await runtime.close()
