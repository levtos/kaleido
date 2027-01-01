"""One sender per active slot, sharing the host's fair serial HA lock."""

from __future__ import annotations

import asyncio
import json
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic
from typing import TYPE_CHECKING

from kaleido.ports.interfaces import Publication
from kaleido_sdk import (
    Action,
    Desired,
    Document,
    Evaluation,
    Execution,
    Feedback,
    Once,
    PluginState,
)

if TYPE_CHECKING:
    from kaleido.core.runtime import Runtime, Slot


class DispatchRate:
    """One host-wide token, replenished continuously, with no burst credit."""

    def __init__(self, interval_ms: int, per_second: int) -> None:
        self.interval = interval_ms / 1000
        self.refill = 1 / per_second
        self.available = 0.0
        self.channels: dict[str, float] = {}
        self.turn = asyncio.Lock()

    def sent(self, channel: str) -> None:
        now = monotonic()
        self.available = now + self.refill
        self.channels[channel] = now + self.interval

    async def wait_token(self) -> None:
        while (delay := self.available - monotonic()) > 0:
            await asyncio.sleep(delay)


@dataclass(eq=False)
class Order:
    resource: str
    action: Action
    publication: Publication
    correlation: str
    binding: int
    generation: int
    transport: int
    request_id: str | None = None
    once: Once | None = None
    obsolete: bool = False
    mcp_event_at: datetime | None = None


def retained(prior: Desired | None, current: Desired | None) -> bool:
    if prior is None or current is None:
        return False
    if current.request_id:
        if prior.request_id != current.request_id:
            return False
        if json.dumps(prior.value, sort_keys=True) != json.dumps(
            current.value, sort_keys=True
        ) or (
            current.action
            and prior.action
            and current.action.model_dump_json() != prior.action.model_dump_json()
        ):
            raise ValueError("Request ID reused with different data")
        return True
    return (
        prior.request_id is None
        and current.action is not None
        and current.action == prior.action
    )


@dataclass
class Outbox:
    generation: int = 0
    queue: list[Order] = field(default_factory=list)
    current: Order | None = None
    task: asyncio.Task[None] | None = None
    review: set[str] = field(default_factory=set)
    commit: asyncio.Lock = field(default_factory=asyncio.Lock)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    failed: bool = False
    original: dict[str, Action] = field(default_factory=dict)

    def invalidate(self) -> None:
        self.changed.set()
        self.generation += 1
        self.review.clear()
        self.original.clear()

    def cancel(self, resource: str) -> None:
        self.changed.set()
        for item in self.queue:
            if item.resource == resource:
                item.obsolete = True
        if self.current and self.current.resource == resource:
            self.current.obsolete = True

    def valid(self, rt: Runtime, slot: Slot, order: Order) -> bool:
        return (
            not order.obsolete
            and order.generation == self.generation
            and order.binding == slot.binding_epoch.get(order.resource, 0)
            and rt.enabled
            and (order.mcp_event_at is None or rt.mcp_event_allowed(order.mcp_event_at))
            and rt.prisma_ready()
            and rt.ha.ready
            and rt.ha.generation == order.transport
            and slot.status == PluginState.ACTIVE
            and not self.failed
        )

    async def plan(
        self,
        rt: Runtime,
        slot: Slot,
        result: Evaluation,
        publication: Publication,
        correlation: str,
        transport: int,
    ) -> list[Order]:
        orders = []
        for r, d in result.desired.items():
            same = retained(slot.desired.get(r), d)
            if same and d.request_id and d.action and self.original.get(r) != d.action:
                raise ValueError("Request ID reused with different action")
            if not d.action or (
                same
                and (
                    d.request_id
                    or any(x.resource == r and not x.obsolete for x in self.queue)
                )
            ):
                continue
            if d.request_id and not await rt.store.claim_request(
                slot.plugin.manifest.id, r, d.request_id, correlation
            ):
                raise ValueError("Request already closed")
            orders.append(
                Order(
                    r,
                    d.action,
                    publication,
                    correlation,
                    slot.binding_epoch.get(r, 0),
                    self.generation,
                    transport,
                    d.request_id,
                )
            )
        for once in result.once:
            orders.append(
                Order(
                    once.resource,
                    once.action,
                    publication,
                    correlation,
                    slot.binding_epoch.get(once.resource, 0),
                    self.generation,
                    transport,
                    once=once,
                )
            )
        return orders

    async def publish(
        self,
        rt: Runtime,
        slot: Slot,
        result: Evaluation,
        orders: list[Order],
        previous: dict[str, Desired],
    ) -> None:
        self.original = {
            r: action
            for r, action in self.original.items()
            if r in result.desired
            and r in previous
            and result.desired[r].request_id == previous[r].request_id
        }
        self.original.update({o.resource: o.action for o in orders if o.request_id})
        for order in [*self.queue, *([self.current] if self.current else [])]:
            if not order.once and not retained(
                previous.get(order.resource), result.desired.get(order.resource)
            ):
                order.obsolete = True
        removed = [
            x for x in self.queue if x.obsolete or x.generation != self.generation
        ]
        self.queue = [x for x in self.queue if x not in removed]
        self.queue.extend(orders)
        for discarded in removed:
            await self.suppress(rt, slot, discarded)
        self.start(rt, slot)

    async def suppress(self, rt: Runtime, slot: Slot, order: Order) -> None:
        reply = Feedback(
            resource=order.resource,
            correlation_id=order.correlation,
            request_id=order.request_id,
            execution=Execution.PAUSED
            if not rt.enabled or slot.status == PluginState.PAUSED
            else Execution.SUPPRESSED,
            reason="Order withdrawn or superseded",
        )
        data: Document = reply.model_dump(mode="json")
        data["action_id"] = order.once.id if order.once else None
        if order.mcp_event_at is not None:
            data["actor"] = "mcp"
        await rt.store.append("feedback", slot.plugin.manifest.id, data)
        if (
            slot.status != PluginState.PAUSED
            and order.binding == slot.binding_epoch.get(order.resource, 0)
        ):
            slot.feedback.append(reply)

    def start(self, rt: Runtime, slot: Slot) -> None:
        self.changed.set()
        if self.queue and (not self.task or self.task.done()) and not self.failed:
            self.task = asyncio.create_task(self.drain(rt, slot))

    def ready(self, rt: Runtime, slot: Slot) -> tuple[Order | None, float | None]:
        now = monotonic()
        earliest = None
        for order in self.queue:
            if not self.valid(rt, slot, order):
                return order, None
            if order.resource in self.review:
                continue
            channel = slot.bindings.get(order.resource) or order.resource
            due = rt.rate.channels.get(channel, 0.0)
            if due <= now:
                return order, None
            if earliest is None or due < earliest:
                earliest = due
        return None, earliest

    async def drain(self, rt: Runtime, slot: Slot) -> None:
        try:
            while self.queue:
                self.changed.clear()
                order, due = self.ready(rt, slot)
                if order is None:
                    if due is None:
                        return
                    # Never hold the global turn for a cooling channel.
                    try:
                        async with asyncio.timeout(due - monotonic()):
                            await self.changed.wait()
                    except TimeoutError:
                        pass
                    continue
                if not self.valid(rt, slot, order):
                    self.queue.remove(order)
                    await self.suppress(rt, slot, order)
                    continue
                # One FIFO contender per plugin. Leave orders replaceable
                # while waiting and select again after the token refills.
                async with rt.rate.turn:
                    await rt.rate.wait_token()
                    # Select after the latest committed decision. Keep it
                    # stable through the durable attempt, never the HA reply.
                    with ExitStack() as barrier:
                        await self.commit.acquire()
                        barrier.callback(self.commit.release)
                        order, _ = self.ready(rt, slot)
                        if order is None or not self.valid(rt, slot, order):
                            continue
                        self.queue.remove(order)
                        self.current = order
                        await rt._dispatch(
                            slot,
                            order.publication,
                            order.resource,
                            order.action,
                            lambda: (
                                self.valid(rt, slot, order)
                                and order.resource not in self.review
                            ),
                            order.once,
                            order=order,
                            release_barrier=barrier.close,
                        )
                        self.current = None
        except Exception:
            self.failed = True
            self.invalidate()
            slot.status = PluginState.FAULTED
            slot.offer("sender_failed")
        finally:
            self.current = None
