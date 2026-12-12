"""Run with uv run --locked python -m benchmarks.workers.

Only synthetic publications and memory-backed storage. No HA or Prisma client,
credentials, configuration files or outbound services are loaded.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import sys
import time
from collections import defaultdict
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.core.worker_memory import resident_bytes
from kaleido.ports.interfaces import Publication
from kaleido_sdk import SDK_VERSION, FieldValue, InputRef, Manifest


def quantiles(samples):
    ordered = sorted(samples)
    return {
        f"p{q}": round(ordered[math.ceil(q * len(ordered) / 100) - 1], 4)
        for q in (50, 95, 99)
    }


class ProbeStorage:
    atomic = nullcontext

    def __init__(self):
        self.current = {}
        self.enabled = set()
        self.delay = 0.0
        self.completed = asyncio.Event()
        self.writes = self.linear_bytes = self.transactions = self.faults = 0

    async def active(self, plugin):
        return plugin in self.enabled

    async def set_active(self, plugin, enabled):
        (self.enabled.add if enabled else self.enabled.discard)(plugin)

    async def guarded(self, plugin):
        return set()

    async def prepare(self, manifest, migrations):
        return self.current.get(manifest.id, {})

    async def append(self, kind, plugin, payload):
        if kind == "worker":
            self.faults += 1
        self.record(payload)

    def record(self, payload):
        self.writes += 1
        self.linear_bytes += len(json.dumps(payload, separators=(",", ":")).encode())

    async def evaluation(self, plugin, before, after, decision):
        if self.delay:
            await asyncio.sleep(self.delay)
        self.transactions += 1
        if before != after:
            self.record(after)
            self.current[plugin] = after
        if decision:
            self.record(decision)
        self.completed.set()


def plugin(index: int, root: Path) -> Plugin:
    name = f"probe_{index:02}"
    manifest = Manifest(
        id=name,
        version="1.0.0",
        sdk_version=SDK_VERSION,
        producer_id=name,
        entrypoint="kaleido_load:evaluate",
        inputs=(InputRef(contract="load", field="event"),),
        resources={},
        config_schema={"type": "object"},
        config_revision=1,
        storage_revision=1,
        legacy="",
    )
    directory = root / name / manifest.version
    package = directory / "src"
    package.mkdir(parents=True)
    shutil.copyfile(
        Path(__file__).with_name("worker_probe.py"), package / "kaleido_load.py"
    )
    return Plugin(manifest, directory, {"index": index})


class Scenario:
    def __init__(self, root, count):
        self.store = ProbeStorage()
        self.plugins = [plugin(i, root) for i in range(count)]
        self.count = count
        self.sequence = 0
        self.max_pending = 0
        self.runtime = self.fresh()

    def fresh(self):
        # No HA methods exist. A call to an external adapter fails this run.
        return Runtime(
            self.store,
            SimpleNamespace(generation=1, ready=False),
            SimpleNamespace(),
            lambda: True,
            Authority(),
        )

    def publish(self, *, slow=False, deadline=None, full=False):
        self.sequence += 1
        fields = {
            "load": {
                "event": FieldValue(
                    value={
                        "seq": self.sequence,
                        "blob": "x" * 3072,
                        "slow": slow,
                        "deadline": deadline,
                    },
                    status="valid",
                )
            }
        }
        self.runtime.update(
            Publication(
                fields,
                "synthetic",
                "load",
                self.sequence,
                datetime.now(UTC),
                full_snapshot=full,
            )
        )
        self.max_pending = max(
            self.max_pending,
            sum(int(slot.wakeup.is_set()) for slot in self.runtime.slots.values()),
        )

    async def wait(self, *, timers=False):
        async with asyncio.timeout(30):
            while not all(
                slot.state.get("event") == self.sequence
                and (not timers or slot.state.get("timer"))
                for slot in self.runtime.slots.values()
            ):
                self.store.completed.clear()
                await self.store.completed.wait()

    async def start(self, restart=False):
        # Start in batches so an underprovisioned laptop does not cold-spawn
        # 30 interpreters at once. They all remain active for each scenario.
        before = time.monotonic()
        self.publish(full=True)
        for i, item in enumerate(self.plugins, 1):
            await self.runtime.add(item, {})
            if restart and not await self.store.active(item.manifest.id):
                raise AssertionError("Lost activation")
            await self.runtime.set_active(item.manifest.id, True, manual=not restart)
            if i % 4 == 0:
                await self.wait()
        await self.wait()
        return (time.monotonic() - before) * 1000

    def snapshot(self):
        return {name: slot.worker.metrics for name, slot in self.runtime.slots.items()}

    async def run(self, samples):
        cold = await self.start()
        parent = time.process_time()
        wall = time.monotonic()
        by_plugin = defaultdict(lambda: defaultdict(list))
        normal = []
        initial = self.snapshot()
        for _ in range(samples):
            before = time.monotonic()
            self.publish()
            await self.wait()
            normal.append((time.monotonic() - before) * 1000)
            for name, m in self.snapshot().items():
                data = by_plugin[name]
                data["ipc_ms"].append(m.ipc_ms)
                data["evaluation_ms"].append(m.evaluation_ms)
                data["round_trip_ms"].append(m.round_trip_ms)
                if m.rss_bytes is not None:
                    data["rss_bytes"].append(m.rss_bytes)
        elapsed = time.monotonic() - wall
        parent_cpu = time.process_time() - parent
        current = self.snapshot()
        metrics = {}
        for name, data in by_plugin.items():
            m = current[name]
            metrics[name] = {
                "cpu_seconds": round(m.cpu_seconds - initial[name].cpu_seconds, 6),
                "max_sampled_rss_bytes": max(data.get("rss_bytes", []), default=None),
                **{k: quantiles(v) for k, v in data.items() if k.endswith("_ms")},
            }
        rss = [m.rss_bytes for m in current.values()]
        report = {
            "count": self.count,
            "samples": samples,
            "start_ms": round(cold, 3),
            "normal_fanout_ms": quantiles(normal),
            "normal_seconds": round(elapsed, 6),
            "parent_cpu_seconds": round(parent_cpu, 6),
            "workers_cpu_seconds": round(
                sum(v["cpu_seconds"] for v in metrics.values()), 6
            ),
            "parent_rss_bytes": resident_bytes(os.getpid()),
            "workers_rss_bytes": sum(rss) if None not in rss else None,
            "per_plugin": metrics,
            "pooled_ipc_ms": quantiles(
                [value for d in by_plugin.values() for value in d["ipc_ms"]]
            )
            if self.count
            else None,
        }
        burst_start = self.store.transactions
        before = time.monotonic()
        for _ in range(32):
            self.publish()
        await self.wait()
        report["burst_32_ms"] = (time.monotonic() - before) * 1000
        if self.store.transactions - burst_start != self.count:
            raise AssertionError("Burst was not coalesced")
        self.runtime.update(None)
        before = time.monotonic()
        self.publish(full=True)
        await self.wait()
        report["resync_ms"] = (time.monotonic() - before) * 1000
        self.store.delay = 0.01
        before = time.monotonic()
        await asyncio.sleep(0.01)
        self.publish()
        await self.wait()
        report["simulated_network_10ms_storage_10ms_ms"] = (
            time.monotonic() - before
        ) * 1000
        self.store.delay = 0.0
        if self.count:
            before = time.monotonic()
            self.publish(slow=True)
            await self.wait()
            report["single_slow_worker_ms"] = (time.monotonic() - before) * 1000
            shared = datetime.now(UTC) + timedelta(seconds=0.5)
            self.publish(deadline=shared.isoformat())
            await self.wait(timers=True)
            report["last_timer_after_due_ms"] = (
                datetime.now(UTC) - shared
            ).total_seconds() * 1000
            workers = [slot.worker for slot in self.runtime.slots.values()]
            before = time.monotonic()
            workers[0].process.kill()
            self.publish()
            await self.wait()
            recovered = [slot.worker for slot in self.runtime.slots.values()]
            if recovered[0] is workers[0] or workers[1:] != recovered[1:]:
                raise AssertionError("Restart was not isolated")
            report["single_restart_ms"] = (time.monotonic() - before) * 1000
        await self.runtime.close()
        self.runtime = self.fresh()
        report["restore_ms"] = await self.start(restart=True)
        if self.store.faults != int(bool(self.count)):
            raise AssertionError(f"Unexpected faults: {self.store.faults}")
        report.update(
            faults=self.store.faults,
            forced_kills=int(bool(self.count)),
            max_pending_plugins=self.max_pending,
            evaluation_transactions=self.store.transactions,
            memory_store_writes=self.store.writes,
            memory_store_json_bytes=self.store.linear_bytes,
        )
        return report


async def run_case(count: int, samples: int):
    with TemporaryDirectory() as temp:
        case = Scenario(Path(temp), count)
        try:
            return await case.run(samples)
        finally:
            await case.runtime.close()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--counts", nargs="+", type=int, choices=range(31), default=[0, 1, 13, 30]
    )
    parser.add_argument("--samples", type=int, default=50)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    data = {
        "profile": "synthetic, memory-backed, no HA, no real database",
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "cases": [await run_case(n, args.samples) for n in args.counts],
    }
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
