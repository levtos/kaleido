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
from kaleido.ports.interfaces import Device, Publication

log = logging.getLogger(__name__)
PER_MINUTE = 60
# Names for a selection list only use the first half of each minute's budget.
# The rest stays free for the targets that plugins need to send.
BROWSE_PER_MINUTE = PER_MINUTE // 2
ANSWER_LIMIT = 16 * 1024
NAME_LIMIT = 120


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

    def delay(self, limit: int | None = None) -> float:
        """Seconds until a start fits, optionally under a smaller limit."""
        limit = self.limit if limit is None else limit
        now = self.clock()
        while self.starts and self.starts[0] <= now - 60:
            self.starts.popleft()
        if len(self.starts) < limit:
            return 0.0
        return self.starts[len(self.starts) - limit] + 60 - now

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


@dataclass(frozen=True)
class Described:
    """A kept answer for selection lists."""

    identity: Identity
    # The registry revision it was asked in. A rename only changes that one.
    registry_revision: int | None
    device: Device = Device()


def display_name(answer: dict, target: str) -> str | None:
    """Prisma 2.0.0b3 adds the contract's name. A name must not leak the target."""
    name = answer.get("display_name")
    if not isinstance(name, str) or target in name:
        return None
    return name.strip()[:NAME_LIMIT] or None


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
        self.described: dict[str, Described] = {}
        # Lamps someone wants to see in a list, asked after all `asks`.
        self.browse: dict[str, Ask] = {}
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
        # A lamp waits in one queue only, and a plugin's question comes first.
        for resource, lamp in wanted.items():
            if lamp is not None:
                self.browse.pop(resource, None)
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

    def describe(
        self, publication: Publication, resources: Iterable[str]
    ) -> tuple[dict[str, Device], int]:
        """Known names and targets, and how many are still being asked for."""
        self.registry_revision = publication.registry_revision
        found: dict[str, Device] = {}
        wanted = {r: identity(publication, r) for r in resources}
        for resource, lamp in wanted.items():
            known = self.described.get(resource)
            if lamp is None:
                self.browse.pop(resource, None)
                continue
            if known and known.identity == lamp:
                # An older name stays visible while the new one is fetched.
                found[resource] = known.device
                if known.registry_revision == publication.registry_revision:
                    continue
            if resource in self.asks:
                continue
            ask = self.browse.get(resource)
            if ask is None or ask.identity != lamp:
                self.browse[resource] = Ask(lamp)
                self.wake.set()
        pending = sum(
            r not in found
            and (r in self.browse or (r in self.asks and not self.asks[r].refused))
            for r in wanted
        )
        # With a rejected key nothing is loading, so a list must not say so.
        rejected = self.failures and self._reason == TargetReason.TOKEN_REJECTED
        return found, pending if self.usable and not rejected else 0

    def _report(self, reason: TargetReason) -> None:
        if self._reason != reason:
            self._reason = reason
            log.log(
                logging.INFO if reason == TargetReason.RESOLVED else logging.WARNING,
                "prisma_target_state",
                extra={"reason": reason, "attempts": self.failures},
            )

    def _next(self) -> tuple[str | None, float | None]:
        """The next lamp to ask for, or the seconds until one is due.

        Plugin targets go first. A list only asks while the window has room left.
        """
        if not self.usable or self.registry_revision is None:
            return None, None
        now = self.clock()
        waits = []
        for queue, limit in (
            (self.asks, PER_MINUTE),
            (self.browse, BROWSE_PER_MINUTE),
        ):
            due = [
                (max(ask.due, self.blocked), resource)
                for resource, ask in queue.items()
                if not ask.refused
            ]
            if not due:
                continue
            at, resource = min(due)
            wait = max(at - now, self.window.delay(limit))
            if wait <= 0:
                return resource, None
            waits.append(wait)
        return None, min(waits, default=None)

    async def run(self, resolved: Callable[[], None]) -> None:
        """One request at a time. Publish a round of answers together."""
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8),
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            while True:
                self.wake.clear()
                resource, wait = self._next()
                # Resolved plugin targets never wait for the names of a list.
                if self.changed and (resource is None or resource in self.browse):
                    self.changed = False
                    resolved()
                    continue
                if resource is not None:
                    await self._query(session, resource)
                    continue
                try:
                    async with asyncio.timeout(wait):
                        await self.wake.wait()
                except TimeoutError:
                    pass

    async def _query(self, session: aiohttp.ClientSession, resource: str) -> None:
        queue = self.asks if resource in self.asks else self.browse
        ask, revision = queue[resource], self.registry_revision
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
        if queue.get(resource) is not ask:
            return  # A newer publication replaced this question meanwhile.
        target = None
        if (
            status == 200
            and isinstance(answer, dict)
            and answer.get("resource") == resource
            and answer.get("binding_revision") == str(revision)
            and isinstance(found := answer.get("entity_id"), str)
            and ENTITY.fullmatch(found)
        ):
            target = found
            self.failures = 0
            device = Device(target, display_name(answer, target))
            self.described[resource] = Described(ask.identity, revision, device)
        if queue is self.browse:
            self._browsed(resource, ask, status, revision, target)
        elif status == 409:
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
        elif target is None:
            ask.due = self.clock() + 60
            self._report(TargetReason.INVALID)
        else:
            self.known[resource] = ask.identity, target
            del self.asks[resource]
            self.changed = True
            if not self.asks:
                self._report(TargetReason.RESOLVED)

    def _browsed(
        self,
        resource: str,
        ask: Ask,
        status: int,
        revision: int | None,
        target: str | None,
    ) -> None:
        """A lamp for a list. It never changes the state of plugin targets."""
        if target is None:
            if status == 409 and ask.attempts < 4:
                ask.due = self.clock() + min(5 * 2**ask.attempts, 60)
                ask.attempts += 1
                return
            if status != 409 and status >= 500:
                self._unreachable()
                return
            # Ask again only after the next activation in Prisma.
            self.described[resource] = Described(ask.identity, revision)
        del self.browse[resource]

    def _unreachable(self) -> None:
        self.blocked = self.clock() + min(2**self.failures, 30)
        self.failures = min(self.failures + 1, 5)
        self._report(TargetReason.UNREACHABLE)
