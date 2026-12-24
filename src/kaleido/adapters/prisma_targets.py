"""The one administrative read Kaleido needs: which entity a lamp is bound to.

The admin token allows far more in Prisma. This reader can only issue the fixed
GET below, keeps the answers in memory and never puts a target or URL in a log.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic

import aiohttp

from kaleido.adapters.prisma import ENTITY, Identity, identity
from kaleido.ports.interfaces import Publication

log = logging.getLogger(__name__)
PER_MINUTE = 60
ANSWER_LIMIT = 16 * 1024


class TargetReason(StrEnum):
    RESOLVED = "targets_resolved"
    WAITING = "targets_waiting"
    TOKEN_MISSING = "target_token_missing"
    TOKEN_REJECTED = "target_token_rejected"
    UNREACHABLE = "target_unreachable"
    LIMITED = "target_rate_limited"
    CONFLICT = "target_revision_conflict"
    REFUSED = "target_refused"
    INVALID = "target_answer_invalid"
    EXPOSED = "target_exposed"


class Window:
    """At most `limit` request starts in any minute."""

    def __init__(self, limit: int, clock: Callable[[], float] = monotonic) -> None:
        self.limit, self.clock = limit, clock
        self.starts: deque[float] = deque()

    def delay(self) -> float:
        now = self.clock()
        while self.starts and self.starts[0] <= now - 60:
            self.starts.popleft()
        if len(self.starts) < self.limit:
            return 0.0
        return self.starts[0] + 60 - now

    def take(self) -> None:
        self.starts.append(self.clock())


def retry_after(response: aiohttp.ClientResponse) -> float:
    raw = response.headers.get("Retry-After", "")
    seconds = int(raw) if raw.isascii() and raw.isdecimal() and len(raw) < 5 else 60
    return float(min(max(seconds, 1), 300))


@dataclass
class Ask:
    identity: Identity
    due: float = 0.0
    attempts: int = 0
    # A conflict is retried early once Prisma has published another revision.
    conflict: int | None = None
    refused: bool = False


class PrismaTargets:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.url = url.rstrip("/") + "/api/v1/registry/active"
        self.token = token
        self.clock = clock
        self.window = Window(PER_MINUTE, clock)
        self.wake = asyncio.Event()
        self.known: dict[str, tuple[Identity, str]] = {}
        self.asks: dict[str, Ask] = {}
        self.registry_revision: int | None = None
        self.blocked = 0.0
        self.failures = 0
        self.changed = False
        self._reason = TargetReason.WAITING

    @property
    def usable(self) -> bool:
        return bool(
            self.token
            and self.token.isascii()
            and self.token.isprintable()
            and " " not in self.token
        )

    @property
    def reason(self) -> TargetReason:
        if not self.asks:
            return TargetReason.RESOLVED
        if not self.token:
            return TargetReason.TOKEN_MISSING
        return self._reason if self.usable else TargetReason.TOKEN_REJECTED

    def status(self) -> dict[str, int | str]:
        return {
            "resolved": len(self.known),
            "waiting": len(self.asks),
            "reason": self.reason,
        }

    def get(self, resource: str, wanted: Identity) -> str | None:
        known = self.known.get(resource)
        return known[1] if known and known[0] == wanted else None

    def follow(self, publication: Publication, resources: Iterable[str]) -> None:
        """Forget every answer that no longer belongs to the published lamp."""
        self.registry_revision = publication.registry_revision
        wanted = {r: identity(publication, r) for r in resources}
        for resource in self.known.keys() | self.asks.keys():
            if (
                resource not in wanted
                or (known := self.known.get(resource))
                and known[0] != wanted[resource]
            ):
                self.known.pop(resource, None)
        for resource in self.asks.keys() - wanted.keys():
            del self.asks[resource]
        for resource, lamp in wanted.items():
            if lamp is None or resource in self.known:
                self.asks.pop(resource, None)
                continue
            ask = self.asks.get(resource)
            if ask is None or ask.identity != lamp:
                self.asks[resource] = Ask(lamp)
            elif (
                ask.conflict is not None
                and ask.conflict != publication.registry_revision
            ):
                ask.conflict, ask.attempts, ask.due = None, 0, 0.0
            else:
                continue
            self.wake.set()
        if self.asks and not self.usable:
            self._report(self.reason)

    def _report(self, reason: TargetReason) -> None:
        if self._reason != reason:
            self._reason = reason
            log.log(
                logging.INFO if reason == TargetReason.RESOLVED else logging.WARNING,
                "prisma_target_state",
                extra={"reason": reason, "attempts": self.failures},
            )

    def _next(self) -> tuple[str | None, float | None]:
        """The next lamp to ask for, or the seconds until one is due."""
        if not self.usable or self.registry_revision is None:
            return None, None
        now = self.clock()
        due = [
            (max(ask.due, self.blocked), resource)
            for resource, ask in self.asks.items()
            if not ask.refused
        ]
        if not due:
            return None, None
        at, resource = min(due)
        wait = max(at - now, self.window.delay())
        return (None, wait) if wait > 0 else (resource, None)

    async def run(self, resolved: Callable[[], None]) -> None:
        """One request at a time. Publish a round of answers together."""
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8),
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            while True:
                self.wake.clear()
                resource, wait = self._next()
                if resource is not None:
                    await self._query(session, resource)
                    continue
                if self.changed:
                    self.changed = False
                    resolved()
                    continue
                try:
                    async with asyncio.timeout(wait):
                        await self.wake.wait()
                except TimeoutError:
                    pass

    async def _query(self, session: aiohttp.ClientSession, resource: str) -> None:
        ask, revision = self.asks[resource], self.registry_revision
        self.window.take()
        try:
            async with session.get(
                self.url,
                params={"resource": resource, "binding_revision": str(revision)},
                headers={"Authorization": "Bearer " + self.token},
                allow_redirects=False,
            ) as response:
                status = response.status
                if status == 200:
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(4096):
                        body.extend(chunk)
                        if len(body) > ANSWER_LIMIT:
                            raise ValueError("Oversized answer")
                    answer = json.loads(body)
                elif status in (401, 403, 429):
                    self.failures += 1
                    self.blocked = self.clock() + retry_after(response)
                    self._report(
                        TargetReason.LIMITED
                        if status == 429
                        else TargetReason.TOKEN_REJECTED
                    )
                    return
        except aiohttp.ClientError, TimeoutError, OSError:
            self._unreachable()
            return
        except ValueError, RecursionError:
            answer = None
        if self.asks.get(resource) is not ask:
            return  # A newer publication replaced this question meanwhile.
        if status == 409:
            ask.conflict = revision
            ask.due = self.clock() + min(5 * 2**ask.attempts, 60)
            ask.attempts += 1
            # The next publication may already have arrived during the request.
            if revision != self.registry_revision:
                ask.conflict, ask.attempts, ask.due = None, 0, 0.0
            self._report(TargetReason.CONFLICT)
        elif status in (400, 404):
            ask.refused = True
            self._report(TargetReason.REFUSED)
        elif status != 200:
            self._unreachable()
        elif (
            not isinstance(answer, dict)
            or answer.get("resource") != resource
            or answer.get("binding_revision") != str(revision)
            or not isinstance(target := answer.get("entity_id"), str)
            or not ENTITY.fullmatch(target)
        ):
            ask.due = self.clock() + 60
            self._report(TargetReason.INVALID)
        else:
            self.failures = 0
            self.known[resource] = ask.identity, target
            del self.asks[resource]
            self.changed = True
            if not self.asks:
                self._report(TargetReason.RESOLVED)

    def _unreachable(self) -> None:
        self.blocked = self.clock() + min(2**self.failures, 30)
        self.failures = min(self.failures + 1, 5)
        self._report(TargetReason.UNREACHABLE)
