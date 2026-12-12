"""Observe the main asyncio loop separately from the Supervisor HTTP check."""

from __future__ import annotations

import asyncio
import faulthandler
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


def _stack_components() -> tuple[str, ...]:
    """Collect module categories, never persist raw paths, source or locals."""
    memfd_create = getattr(os, "memfd_create", None)
    stream = (
        os.fdopen(memfd_create("loop-stall"), "w+b")
        if memfd_create is not None
        else tempfile.TemporaryFile()
    )
    with stream:
        faulthandler.dump_traceback(file=stream.fileno(), all_threads=True)
        stream.seek(0)
        components = re.findall(
            rb"[/\\]kaleido[/\\](core|adapters|api|host|ports)[/\\]",
            stream.read(1024 * 1024),
        )
    return tuple(sorted({part.decode("ascii") for part in components}))


class LoopWatchdog:
    """A loop heartbeat, supervised by a thread that never calls loop APIs."""

    def __init__(
        self,
        *,
        interval: float = 0.25,
        deadline: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
        busy_workers: Callable[[], tuple[str, ...]] = tuple,
    ) -> None:
        if not 0 < interval < deadline:
            raise ValueError("Invalid heartbeat interval")
        self.interval = interval
        self.deadline = deadline
        self._clock = clock
        self._busy_workers = busy_workers
        self._pulse: tuple[float, tuple[str, ...]] = (clock(), ())
        self._last_busy: tuple[str, ...] = ()
        self._lag = 0.0
        self._peak = 0.0
        self._timer: asyncio.TimerHandle | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._watch, name="loop-watchdog", daemon=True
        )
        self._stalls = 0
        self._last_stall: float | None = None
        self._layers: tuple[str, ...] = ()

    def start(self) -> None:
        self._pulse = (self._clock(), self._busy_workers())
        self._thread.start()
        self._timer = asyncio.get_running_loop().call_later(self.interval, self._beat)

    def _beat(self) -> None:
        now = self._clock()
        self._lag = max(0.0, now - self._pulse[0] - self.interval)
        self._peak = max(self._lag, self._peak)
        self._pulse = (now, self._busy_workers())
        self._timer = asyncio.get_running_loop().call_later(self.interval, self._beat)

    def _watch(self) -> None:
        reported: float | None = None
        while not self._stop.wait(self.interval):
            pulse, busy = self._pulse
            elapsed = self._clock() - pulse
            if elapsed < self.deadline or pulse == reported:
                continue
            reported = pulse
            self._last_busy = busy
            self._stalls += 1
            self._last_stall = elapsed
            self._layers = ()
            log.error("Event loop heartbeat overdue. Last busy workers %s", busy)
            try:
                self._layers = _stack_components()
            except OSError, RuntimeError, ValueError:
                log.warning("Stall stack trace unavailable")

    def live(self) -> bool:
        return (
            self._thread.is_alive() and self._clock() - self._pulse[0] < self.deadline
        )

    def snapshot(self) -> dict:
        return {
            "live": self.live(),
            "thread_alive": self._thread.is_alive(),
            "loop_lag_ms": self._lag * 1000,
            "peak_loop_lag_ms": self._peak * 1000,
            "stall_count": self._stalls,
            "last_detected_gap_s": self._last_stall,
            "observed_layers": self._layers,
            "busy_at_last_stall": self._last_busy,
        }

    async def close(self) -> None:
        self._stop.set()
        if self._timer is not None:
            self._timer.cancel()
            await asyncio.to_thread(self._thread.join)
