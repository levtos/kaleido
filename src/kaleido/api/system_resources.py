"""On-demand operating system measurements for the dashboard."""

import asyncio
import shutil
from pathlib import Path
from time import monotonic

from aiohttp import web


def cpu_times(proc: Path) -> tuple[int, int] | None:
    try:
        with (proc / "stat").open(encoding="ascii") as stats:
            fields = stats.readline(512).split()
        if len(fields) >= 9 and fields[0] == "cpu":
            ticks = [int(field) for field in fields[1:9]]
            return sum(ticks), ticks[3] + ticks[4]
    except OSError, ValueError:
        pass
    return None


def memory_load(proc: Path) -> int | None:
    try:
        with (proc / "meminfo").open(encoding="ascii") as memory:
            fields = {
                name: int(line.split()[1])
                for line in memory
                if (name := line.partition(":")[0]) in ("MemTotal", "MemAvailable")
            }
        total, available = fields["MemTotal"], fields["MemAvailable"]
        if 0 <= available <= total and total:
            return round(100 * (1 - available / total))
    except OSError, ValueError, LookupError:
        pass
    return None


class Resources:
    def __init__(self, path: Path, proc: Path = Path("/proc")) -> None:
        self.path = path
        self.proc = proc
        self.previous: tuple[int, int] | None = None
        self.values: dict[str, int | None] = {}
        self.measured = -10.0
        self.lock = asyncio.Lock()

    def sample(self) -> dict[str, int | None]:
        current = cpu_times(self.proc)
        cpu = None
        if current and self.previous:
            elapsed = current[0] - self.previous[0]
            idle = current[1] - self.previous[1]
            if 0 <= idle <= elapsed and elapsed:
                cpu = round(100 * (1 - idle / elapsed))
        self.previous = current
        free = total = None
        try:
            storage = shutil.disk_usage(self.path)
            free, total = storage.free, storage.total
        except OSError:
            pass
        return {
            "cpu": cpu,
            "memory": memory_load(self.proc),
            "free": free,
            "total": total,
        }

    async def read(self, request: web.Request) -> web.Response:
        async with self.lock:
            if monotonic() - self.measured >= 10:
                self.values = await asyncio.to_thread(self.sample)
                self.measured = monotonic()
        return web.json_response(self.values, headers={"Cache-Control": "no-store"})


def install(app: web.Application, path: Path) -> None:
    metrics = Resources(path)
    app.router.add_get("/api/v1/system-resources", metrics.read)
