"""Persistent workers. Only validated JSON crosses the application boundary."""

from __future__ import annotations

import asyncio
import ctypes
import os
import signal
import sys
from importlib import import_module
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path

from pydantic import AwareDatetime

from kaleido_sdk import Document, Evaluate, Evaluation, Feedback, FieldValue, Record

FRAME_LIMIT = 128 * 1024
WORKER_ENVIRONMENT = ("LANG", "LC_ALL", "TZ", "SYSTEMROOT", "TMP", "TEMP")


class Request(Record):
    inputs: dict[str, dict[str, FieldValue]]
    configuration: Document
    state: Document
    now: AwareDatetime
    feedback: tuple[Feedback, ...]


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


def _child(pipe: Connection, directory: Path, entrypoint: str, parent: int) -> None:
    enter_worker(parent)
    try:
        sys.path.insert(0, str(directory / "src"))
        module, name = entrypoint.split(":")
        evaluate: Evaluate = getattr(import_module(module), name)
        if not callable(evaluate):
            return
        pipe.send_bytes(b"ready")
        while True:
            request = Request.model_validate_json(pipe.recv_bytes(FRAME_LIMIT))
            result = Evaluation.model_validate(
                evaluate(
                    request.inputs,
                    request.configuration,
                    request.state,
                    request.now,
                    request.feedback,
                )
            )
            encoded = result.model_dump_json().encode()
            if len(encoded) > FRAME_LIMIT:
                return
            pipe.send_bytes(encoded)
    except Exception:
        return
    finally:
        pipe.close()


class Worker:
    def __init__(self, directory: Path, entrypoint: str, timeout: float = 2) -> None:
        context = get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(
            target=_child, args=(child, directory, entrypoint, os.getpid()), daemon=True
        )
        self.timeout = timeout
        try:
            self.process.start()
        finally:
            child.close()

    async def ready(self) -> None:
        if (
            await asyncio.to_thread(self._exchange, None, max(self.timeout, 5))
            != b"ready"
        ):
            raise ValueError("Plugin did not start")

    @property
    def alive(self) -> bool:
        return self.process.is_alive()

    def _exchange(self, request: bytes | None, timeout: float) -> bytes:
        if request is not None:
            if len(request) > FRAME_LIMIT:
                raise ValueError("Plugin input too large")
            self.pipe.send_bytes(request)
        if not self.pipe.poll(timeout):
            raise TimeoutError("Plugin deadline exceeded")
        return self.pipe.recv_bytes(FRAME_LIMIT)

    async def evaluate(self, request: Request) -> Evaluation:
        async with asyncio.timeout(self.timeout):
            reply = await asyncio.to_thread(
                self._exchange, request.model_dump_json().encode(), self.timeout
            )
        return Evaluation.model_validate_json(reply)

    async def close(self) -> None:
        if self.process.is_alive():
            self.process.kill()
        await asyncio.to_thread(self.process.join)
        self.pipe.close()
        self.process.close()
