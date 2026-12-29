"""Persistent workers. Only validated JSON crosses the application boundary."""

from __future__ import annotations

import asyncio
import ctypes
import os
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from importlib import import_module
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path

from pydantic import AwareDatetime, Field

from kaleido.core.worker_memory import (
    DEFAULT_MEMORY_MIB,
    MAX_MEMORY_MIB,
    MIB,
    MIN_MEMORY_MIB,
    limit_memory,
    resident_bytes,
)
from kaleido_sdk import (
    ColorGrid,
    ColorSample,
    Context,
    DataRequest,
    Document,
    Evaluate,
    Evaluation,
    Feedback,
    FieldValue,
    Record,
    snapshot,
)

FRAME_LIMIT = 128 * 1024
WORKER_ENVIRONMENT = ("LANG", "LC_ALL", "TZ", "SYSTEMROOT", "TMP", "TEMP")


class Request(Record):
    context: Context | None = None
    inputs: dict[str, dict[str, FieldValue]]
    configuration: Document
    state: Document
    now: AwareDatetime
    feedback: tuple[Feedback, ...]


class SelectionRequest(Record):
    request: Request


class Measurement(Record):
    request: Request
    grids: dict[str, ColorGrid]


def _measure(module: str, job: Measurement) -> dict[str, ColorSample]:
    colors = {}
    for source, grid in job.grids.items():
        sample = grid.sample
        if grid.pixels:
            req = job.request.model_copy(deep=True)
            measure = getattr(import_module(module), "measure_colors")
            values = measure(
                source,
                grid,
                snapshot(req.inputs, req.context),
                req.configuration,
                req.state,
            )
            sample = ColorSample(
                state=sample.state,
                frame=sample.frame,
                sequence=sample.sequence,
                captured_at=sample.captured_at,
                colors=values,
            )
        colors[source] = sample
    return colors


def enter_worker(parent: int) -> None:
    # Parent-death binding follows Prisma's work process.
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
            raise SystemExit(1)
    environment = {
        key: os.environ[key] for key in WORKER_ENVIRONMENT if key in os.environ
    }
    os.environ.clear()
    os.environ.update(environment)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)


class WorkerFailure(StrEnum):
    STARTUP = "startup_error"
    TIMEOUT = "deadline_exceeded"
    MEMORY = "memory_error"
    RSS_LIMIT = "resident_limit_exceeded"
    LIMIT_SETUP = "memory_guard_unavailable"
    EXITED = "process_exited"
    IPC = "ipc_interrupted"
    INPUT_SIZE = "input_too_large"
    OUTPUT_SIZE = "output_too_large"
    RESULT = "invalid_result"
    EXCEPTION = "evaluation_exception"
    PROTOCOL = "invalid_frame"


class WorkerError(Exception):
    def __init__(self, category: WorkerFailure):
        self.category = category
        super().__init__(category.value)


class _Reply(Record):
    result: Evaluation | DataRequest | dict[str, ColorSample]
    evaluation_ns: int = Field(strict=True, ge=0)
    cpu_ns: int = Field(strict=True, ge=0)


@dataclass(frozen=True)
class WorkerMetrics:
    count: int = 0
    evaluation_ms: float = 0
    round_trip_ms: float = 0
    ipc_ms: float = 0
    rss_bytes: int | None = None
    cpu_seconds: float = 0


def _report(pipe: Connection, failure: WorkerFailure) -> None:
    try:
        pipe.send_bytes(b"!" + failure.value.encode("ascii"))
    except OSError, MemoryError:
        pass


def _child(
    pipe: Connection, directory: Path, entrypoint: str, parent: int, limit: int
) -> None:
    enter_worker(parent)
    stage = WorkerFailure.LIMIT_SETUP
    try:
        limit_memory(limit)
        stage = WorkerFailure.STARTUP
        sys.path.insert(0, str(directory / "src"))
        module, name = entrypoint.split(":")
        evaluate: Evaluate = getattr(import_module(module), name)
        if not callable(evaluate):
            _report(pipe, stage)
            return
        pipe.send_bytes(b"ready")
        while True:
            stage = WorkerFailure.PROTOCOL
            raw = pipe.recv_bytes(FRAME_LIMIT)
            job = (
                Measurement.model_validate_json(raw[1:])
                if raw.startswith(b"@")
                else None
            )
            query = (
                SelectionRequest.model_validate_json(raw[1:])
                if raw.startswith(b"?")
                else None
            )
            request = (
                job.request
                if job
                else query.request
                if query
                else Request.model_validate_json(raw)
            )
            stage = WorkerFailure.EXCEPTION
            started = time.monotonic_ns()
            output: Evaluation | DataRequest | dict[str, ColorSample]
            if query:
                select = getattr(import_module(module), "select_data")
                output = DataRequest.model_validate(
                    select(
                        snapshot(request.inputs, request.context),
                        request.configuration,
                        request.state,
                        request.now,
                        request.feedback,
                    )
                )
            elif job:
                output = _measure(module, job)
            else:
                result = evaluate(
                    snapshot(request.inputs, request.context),
                    request.configuration,
                    request.state,
                    request.now,
                    request.feedback,
                )
                stage = WorkerFailure.RESULT
                output = Evaluation.model_validate(result)
            elapsed = time.monotonic_ns() - started
            stage = WorkerFailure.RESULT
            reply = _Reply(
                result=output,
                evaluation_ns=elapsed,
                cpu_ns=time.process_time_ns(),
            )
            encoded = reply.model_dump_json(warnings="error").encode()
            if len(encoded) > FRAME_LIMIT:
                _report(pipe, WorkerFailure.OUTPUT_SIZE)
                return
            pipe.send_bytes(encoded)
    except MemoryError:
        _report(pipe, WorkerFailure.MEMORY)
    except Exception:
        # Never pass plugin exceptions, input values or tracebacks to the parent.
        _report(pipe, stage)
    finally:
        pipe.close()


class Worker:
    """One bounded exchange per worker, no shared queue or concurrent pipe reads."""

    def __init__(
        self,
        directory: Path,
        entrypoint: str,
        timeout: float = 2,
        *,
        memory_limit_mib: int = DEFAULT_MEMORY_MIB,
    ) -> None:
        if (
            type(memory_limit_mib) is not int
            or not MIN_MEMORY_MIB <= memory_limit_mib <= MAX_MEMORY_MIB
        ):
            raise ValueError("Invalid worker memory limit")
        self.memory_limit_bytes = memory_limit_mib * MIB
        context = get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(
            target=_child,
            args=(child, directory, entrypoint, os.getpid(), self.memory_limit_bytes),
            daemon=True,
        )
        self.timeout = timeout
        self.metrics = WorkerMetrics()
        self.failure: WorkerFailure | None = None
        self.busy_since: float | None = None
        self._closed: asyncio.Task[None] | None = None
        self._started = False
        # A non-reading plugin must not occupy the default executor used by other
        # workers, the storage adapter or DNS. The producer permits one request only.
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="worker-ipc"
        )
        try:
            self.process.start()
        except BaseException:
            self.pipe.close()
            self._executor.shutdown(wait=False)
            raise
        finally:
            child.close()

    async def ready(self) -> None:
        await self._run(None, max(self.timeout, 5))
        self._started = True

    @property
    def alive(self) -> bool:
        return self._closed is None and self.process.is_alive()

    def _memory(self) -> int | None:
        pid = self.process.pid
        rss = resident_bytes(pid) if pid is not None else None
        if rss is not None and rss > self.memory_limit_bytes:
            raise WorkerError(WorkerFailure.RSS_LIMIT)
        return rss

    def _exchange(
        self, request: Request | Measurement | SelectionRequest | None, timeout: float
    ) -> tuple[_Reply | None, int | None]:
        deadline = time.monotonic() + timeout
        if request is not None:
            data = request.model_dump_json(warnings="error").encode()
            if isinstance(request, Measurement):
                data = b"@" + data
            elif isinstance(request, SelectionRequest):
                data = b"?" + data
            if len(data) > FRAME_LIMIT:
                raise WorkerError(WorkerFailure.INPUT_SIZE)
            self.pipe.send_bytes(data)
        while not self.pipe.poll(0.1):
            if time.monotonic() >= deadline:
                raise TimeoutError("Plugin deadline exceeded")
            self._memory()
        raw = self.pipe.recv_bytes(FRAME_LIMIT)
        if raw.startswith(b"!"):
            try:
                category = WorkerFailure(raw[1:].decode("ascii"))
            except ValueError:
                category = WorkerFailure.PROTOCOL
            raise WorkerError(category)
        if request is None:
            if raw != b"ready":
                raise WorkerError(WorkerFailure.PROTOCOL)
            return None, self._memory()
        try:
            reply = _Reply.model_validate_json(raw)
        except ValueError:
            raise WorkerError(WorkerFailure.PROTOCOL) from None
        return reply, self._memory()

    async def _run(
        self, request: Request | Measurement | SelectionRequest | None, timeout: float
    ) -> Evaluation | DataRequest | dict[str, ColorSample] | None:
        if self.busy_since is not None:
            raise RuntimeError("Worker is busy")
        if self._closed is not None or self.failure is not None:
            raise RuntimeError("Worker no longer available")
        if (request is None) == self._started:
            raise RuntimeError("Invalid worker startup sequence")
        started = self.busy_since = time.monotonic()
        try:
            loop = asyncio.get_running_loop()
            async with asyncio.timeout(timeout):
                reply, rss = await loop.run_in_executor(
                    self._executor, self._exchange, request, timeout
                )
            elapsed = time.monotonic() - started
            # A ready future and its timeout can both be queued after an event
            # loop stall. Never accept a reply past the deadline in either order.
            if elapsed >= timeout:
                raise TimeoutError("Plugin deadline exceeded")
            if reply is None:
                self.metrics = WorkerMetrics(rss_bytes=rss)
                return None
            elapsed_ms = elapsed * 1000
            evaluation = reply.evaluation_ns / 1e6
            self.metrics = WorkerMetrics(
                count=self.metrics.count + 1,
                evaluation_ms=evaluation,
                round_trip_ms=elapsed_ms,
                ipc_ms=max(0.0, elapsed_ms - evaluation),
                rss_bytes=rss,
                cpu_seconds=reply.cpu_ns / 1e9,
            )
            return reply.result
        except WorkerError as error:
            self.failure = error.category
            raise
        except TimeoutError:
            self.failure = WorkerFailure.TIMEOUT
            raise
        except EOFError, OSError:
            self.failure = WorkerFailure.IPC
            raise WorkerError(self.failure) from None
        except asyncio.CancelledError:
            # There is no request id in flight after cancellation. Discard the
            # connection so a late reply can never satisfy another request.
            self.failure = WorkerFailure.IPC
            raise
        except Exception:
            self.failure = WorkerFailure.PROTOCOL
            raise WorkerError(self.failure) from None
        finally:
            self.busy_since = None
            if self.failure is not None and self.alive:
                self.process.kill()

    async def select_data(self, request: Request) -> DataRequest:
        result = await self._run(SelectionRequest(request=request), self.timeout)
        if not isinstance(result, DataRequest):
            raise WorkerError(WorkerFailure.PROTOCOL)
        return result

    async def measure(
        self, request: Request, grids: dict[str, ColorGrid]
    ) -> dict[str, ColorSample]:
        result = await self._run(
            Measurement(request=request, grids=grids), self.timeout
        )
        if not isinstance(result, dict) or result.keys() != grids.keys():
            raise WorkerError(WorkerFailure.PROTOCOL)
        return result

    async def evaluate(self, request: Request) -> Evaluation:
        result = await self._run(request, self.timeout)
        assert isinstance(result, Evaluation)
        return result

    def _release(self) -> None:
        if self.process.is_alive():
            self.process.kill()
        self.process.join()
        # Terminating the child unblocks a pending read or write before we close
        # the parent's handle. This also covers cancellation during startup.
        self._executor.shutdown(wait=True, cancel_futures=True)
        self.pipe.close()
        self.process.close()

    async def close(self) -> None:
        if self._closed is None:
            self._closed = asyncio.create_task(asyncio.to_thread(self._release))
        await asyncio.shield(self._closed)
