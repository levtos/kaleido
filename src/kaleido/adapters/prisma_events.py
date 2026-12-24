"""Buttons and motion from Prisma: one reader for all plugins.

Prisma keeps an event for 30 seconds. This reader follows its cursors with the
consumer token and hands complete batches to the runtime. A cursor only moves on
once every plugin has durably taken or refused the batch. It is never stored:
after a start nothing old is replayed.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from time import monotonic
from typing import Protocol

import aiohttp

from kaleido.adapters.prisma_targets import retry_after
from kaleido.ports.interfaces import Arrival, Publication
from kaleido_sdk import PrismaEvent

log = logging.getLogger(__name__)
# Prisma allows 120 requests a minute for one address, the target reader takes 60.
PER_MINUTE = 40
BURST = 10
INTERVAL = 20.0
# Without an active sleep contract no publication announces a pressed button.
UNANNOUNCED = 2.0
PAGE = 64
ANSWER_LIMIT = 512 * 1024


class EventReason(StrEnum):
    IDLE = "events_idle"
    READING = "events_reading"
    TOKEN_REJECTED = "events_token_rejected"
    UNREACHABLE = "events_unreachable"
    LIMITED = "events_rate_limited"
    REFUSED = "events_stream_refused"
    INVALID = "events_answer_invalid"
    NOT_STORED = "events_not_stored"


class Bucket:
    """A steady rate with a small reserve. It never pauses for long."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock, self.level, self.at = clock, float(BURST), clock()

    def delay(self) -> float:
        now = self.clock()
        self.level = min(self.level + (now - self.at) * PER_MINUTE / 60, BURST)
        self.at = now
        return max((1 - self.level) * 60 / PER_MINUTE, 0.0)

    def take(self) -> None:
        self.level -= 1


class Sink(Protocol):
    def listening(self) -> Mapping[PrismaEvent, Mapping[str, str]]: ...

    async def receive(
        self,
        stream: PrismaEvent,
        epoch: str,
        arrivals: tuple[Arrival, ...],
        members: Mapping[str, str],
        *,
        gap: bool,
        invalid: int,
    ) -> None: ...


@dataclass
class Reading:
    due: float
    after: str | None = None
    # Only plugins that were active before the cursor was drawn get its events.
    members: dict[str, str] = field(default_factory=dict)
    asked: dict[str, str] = field(default_factory=dict)
    announced: int | None = None


def arrivals(rows: Iterable[object], epoch: str) -> tuple[tuple[Arrival, ...], int]:
    """Read what can be read. A damaged row is counted, never guessed."""
    good: list[Arrival] = []
    invalid = 0
    for row in rows:
        try:
            if not isinstance(row, dict) or row["stream_epoch"] != epoch:
                raise ValueError
            sequence, key = row["seq"], row["event_id"]
            if type(sequence) is not int or sequence < 1 or not isinstance(key, str):
                raise ValueError
            if good and sequence <= good[-1].sequence:
                raise ValueError
            occurred, until = (
                datetime.fromisoformat(row[name])
                for name in ("occurred_at", "valid_until")
            )
            if occurred.tzinfo is None or until.tzinfo is None or until <= occurred:
                raise ValueError
        except KeyError, TypeError, ValueError:
            invalid += 1
            continue
        good.append(
            Arrival(sequence, key, occurred.astimezone(UTC), until.astimezone(UTC), row)
        )
    return tuple(good), invalid


class PrismaEvents:
    def __init__(
        self,
        url: str,
        token: str,
        sink: Sink,
        *,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.url = url.rstrip("/") + "/api/v1/button-events"
        self.token = token
        self.sink = sink
        self.clock = clock
        self.bucket = Bucket(clock)
        self.wake = asyncio.Event()
        self.streams: dict[PrismaEvent, Reading] = {}
        self.publication: Publication | None = None
        self.epoch = ""
        self.blocked = 0.0
        self.failures = 0
        self._reason = EventReason.IDLE

    @property
    def reason(self) -> EventReason:
        return self._reason if self.streams else EventReason.IDLE

    def status(self) -> dict[str, int | str]:
        return {"streams": len(self.streams), "reason": self.reason}

    def _report(self, reason: EventReason) -> None:
        if self._reason != reason:
            self._reason = reason
            log.log(
                logging.INFO if reason == EventReason.READING else logging.WARNING,
                "prisma_event_state",
                extra={"reason": reason, "attempts": self.failures},
            )

    def _sources(self, stream: PrismaEvent) -> list[str]:
        """The published contracts that announce new rows of this stream."""
        if self.publication is None:
            return []
        if stream.contract:
            return [stream.contract]
        return [c for c, t in self.publication.types.items() if t == "sleep.flow"]

    def _announced(self, stream: PrismaEvent) -> int | None:
        if self.publication is None:
            return None
        sequences = self.publication.contract_sequences
        return max(
            (sequences[c] for c in self._sources(stream) if c in sequences),
            default=None,
        )

    def _interval(self, stream: PrismaEvent) -> float:
        silent = stream.contract is None and not self._sources(stream)
        return UNANNOUNCED if silent else INTERVAL

    def notice(self, publication: Publication | None) -> None:
        self.publication = publication
        if publication is not None:
            if publication.epoch != self.epoch:
                self.epoch = publication.epoch
                self.streams.clear()
            for stream, reading in self.streams.items():
                announced = self._announced(stream)
                if announced != reading.announced:
                    reading.announced, reading.due = announced, self.clock()
        self.wake.set()

    def changed(self) -> None:
        """A plugin was activated, paused or replaced."""
        self.wake.set()

    def _next(self) -> tuple[PrismaEvent | None, float | None]:
        if self.publication is None:
            return None, None
        now = self.clock()
        wanted = self.sink.listening()
        for stream in self.streams.keys() - wanted.keys():
            del self.streams[stream]
        for stream, members in wanted.items():
            reading = self.streams.get(stream)
            if reading is None:
                self.streams[stream] = Reading(now, announced=self._announced(stream))
            elif any(reading.asked.get(m) != a for m, a in members.items()):
                reading.due = min(reading.due, now)
        if not self.streams:
            return None, None
        stream = min(self.streams, key=lambda s: self.streams[s].due)
        wait = max(self.streams[stream].due, self.blocked) - now
        wait = max(wait, self.bucket.delay())
        return (None, wait) if wait > 0 else (stream, None)

    async def run(self) -> None:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8),
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            while True:
                self.wake.clear()
                stream, wait = self._next()
                if stream is not None:
                    await self._read(session, stream)
                    continue
                try:
                    async with asyncio.timeout(wait):
                        await self.wake.wait()
                except TimeoutError:
                    pass

    async def _read(self, session: aiohttp.ClientSession, stream: PrismaEvent) -> None:
        reading, epoch = self.streams[stream], self.epoch
        wanted = dict(self.sink.listening().get(stream, {}))
        joined = {m: a for m, a in wanted.items() if reading.members.get(m) == a}
        after = reading.after if joined else None
        reading.asked = wanted
        params = {"motion": stream.contract} if stream.contract else {}
        if after is not None:
            params["after"] = after
        reading.due = self.clock() + self._interval(stream)
        self.bucket.take()
        try:
            async with session.get(
                self.url,
                params=params,
                headers={"Authorization": "Bearer " + self.token},
                allow_redirects=False,
            ) as response:
                status = response.status
                if status in (401, 403, 429):
                    self.failures += 1
                    self.blocked = self.clock() + retry_after(response)
                    self._report(
                        EventReason.LIMITED
                        if status == 429
                        else EventReason.TOKEN_REJECTED
                    )
                    return
                if status == 404:
                    # Not an enabled motion contract. Its head is unknown from now on.
                    reading.after = None
                    reading.members.clear()
                    self._report(EventReason.REFUSED)
                    return
                if status != 200:
                    raise aiohttp.ClientError
                body = bytearray()
                async for chunk in response.content.iter_chunked(16 * 1024):
                    body.extend(chunk)
                    if len(body) > ANSWER_LIMIT:
                        raise ValueError("Oversized answer")
            answer = json.loads(body)
            cursor, rows = answer["cursor"], answer["events"]
            gap = {"ok": False, "resync_required": True}[answer["status"]]
            if not isinstance(cursor, str) or len(cursor) > 256:
                raise ValueError("Invalid cursor")
            if not isinstance(rows, list) or len(rows) > PAGE:
                raise ValueError("Invalid page")
        except aiohttp.ClientError, TimeoutError, OSError:
            self.blocked = self.clock() + min(2**self.failures, 30)
            self.failures = min(self.failures + 1, 5)
            self._report(EventReason.UNREACHABLE)
            return
        except ValueError, KeyError, TypeError, RecursionError:
            reading.due = self.clock() + INTERVAL
            self._report(EventReason.INVALID)
            return
        if self.epoch != epoch or self.streams.get(stream) is not reading:
            return
        if cursor.rpartition(":")[0] != epoch:
            # Prisma restarted. Its new publication will reset every cursor.
            reading.after = None
            reading.members.clear()
            reading.due = self.clock() + UNANNOUNCED
            return
        if after is not None and (rows or gap):
            batch, invalid = arrivals(rows, epoch)
            try:
                await self.sink.receive(
                    stream, epoch, batch, joined, gap=gap, invalid=invalid
                )
            except Exception:
                # Read the same rows again. Every plugin knows what it already has.
                self.failures = min(self.failures + 1, 5)
                reading.due = self.clock() + min(2**self.failures, 8)
                self._report(EventReason.NOT_STORED)
                return
        self.failures = 0
        reading.after = cursor
        if len(rows) == PAGE:
            # Drain first. A plugin that just joined must not see older rows.
            reading.members = joined
            reading.due = self.clock()
        else:
            reading.members = wanted
        self._report(EventReason.READING)
