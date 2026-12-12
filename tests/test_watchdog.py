from __future__ import annotations

import asyncio
import threading

from aiohttp import web

from kaleido.api.http import LIVENESS, STATUS, install_routes
from kaleido.host import watchdog
from kaleido.host.__main__ import app_for
from kaleido.host.options import Options


async def test_stall_thread_detects_even_blocked_main_loop(monkeypatch, caplog):
    # The intentionally blocked loop must not be required for detection.
    clock = [0.0]
    traced = threading.Event()
    real_stack = watchdog._stack_components

    def capture():
        result = real_stack()
        traced.set()
        return result

    monkeypatch.setattr(watchdog, "_stack_components", capture)
    guard = watchdog.LoopWatchdog(
        interval=0.02,
        deadline=0.5,
        clock=lambda: clock[0],
        busy_workers=lambda: ("probe",),
    )
    guard.start()
    try:
        assert guard.live() and guard.snapshot()["stall_count"] == 0
        clock[0] = 1
        assert traced.wait(2)
        assert not guard.live()
        async with asyncio.timeout(2):
            while not guard.live() or not guard.snapshot()["observed_layers"]:
                await asyncio.sleep(0.01)
        state = guard.snapshot()
        assert state["peak_loop_lag_ms"] >= 900
        assert state["last_detected_gap_s"] == 1
        assert state["stall_count"] == 1
        assert "host" in state["observed_layers"]
        assert state["busy_at_last_stall"] == ("probe",) and "probe" in caplog.text
        assert caplog.text.count("Event loop heartbeat overdue") == 1
        assert "test_watchdog" not in str(state)
    finally:
        await guard.close()
    assert not guard.live() and not guard.snapshot()["thread_alive"]


async def test_supervisor_does_not_depend_on_credentials(aiohttp_client, tmp_path):
    app = app_for(Options(), tmp_path)
    client = await aiohttp_client(app)
    assert app[STATUS]()["watchdog"]["live"]
    assert (await client.get("/api/v1/worker-metrics")).status == 403
    assert (await client.get("/health/ready")).status == 503
    assert await (await client.get("/health/live")).json() == {"status": "live"}
    await client.close()
    assert not app[STATUS]()["watchdog"]["thread_alive"]


async def test_unhealthy_liveness_only_exposes_binary_status(aiohttp_client):
    app = web.Application()
    app[LIVENESS] = lambda: False
    install_routes(app)
    client = await aiohttp_client(app)
    response = await client.get("/health/live")
    assert response.status == 503
    assert await response.json() == {"status": "stalled"}
