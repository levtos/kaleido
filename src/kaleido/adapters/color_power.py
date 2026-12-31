"""Reconcile live colour demand with verified Bildfarben switches."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from kaleido.adapters.colors import ColorFeed
from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.ports.interfaces import Storage
from kaleido_sdk import Execution

log = logging.getLogger(__name__)
OWNER = "host"


@dataclass(frozen=True)
class Activation:
    context: str
    plugins: tuple[str, ...]


class ColorPower:
    def __init__(
        self,
        ha: HomeAssistantSocket,
        colors: ColorFeed,
        store: Storage,
        enabled: Callable[[], bool],
        demand: Callable[[], set[tuple[str, str]]],
        owned: dict[str, Activation],
        persist: Callable[[dict[str, Activation]], Awaitable[None]],
        grace: float = 30,
    ) -> None:
        self.ha = ha
        self.colors = colors
        self.store = store
        self.enabled = enabled
        self.demand = demand
        self.owned = owned
        self.persist = persist
        self.grace = grace
        self.idle_since: dict[str, float] = {}
        self.retry_after: dict[str, float] = {}
        self.registry_retry_after = 0.0

    def notice(self) -> None:
        # A short demand can start and end between two reconciliation ticks.
        for grid in self.colors.demand(self.demand()):
            if target := self.ha.color_targets.get(grid):
                self.idle_since.pop(target.registry_id, None)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                now = loop.time()
                if (
                    self.ha.ready
                    and self.ha.color_registry_dirty
                    and now >= self.registry_retry_after
                    and (
                        self.owned
                        or (self.enabled() and self.colors.demand(self.demand()))
                    )
                ):
                    self.registry_retry_after = now + 5
                    await self.ha.refresh_color_targets()
                await self.reconcile(now)
            except Exception:
                # Journal or durable ownership unavailable: do not switch blindly.
                log.warning("Colour source reconciliation could not be completed")
            await asyncio.sleep(1)

    async def save(self, pin: str, activation: Activation | None) -> None:
        updated = self.owned.copy()
        if activation is None:
            updated.pop(pin, None)
        else:
            updated[pin] = activation
        await self.persist(updated)
        self.owned = updated

    async def reconcile(self, now: float) -> None:
        demands = self.colors.demand(self.demand())
        for grid, target in self.ha.color_targets.copy().items():
            pin = target.registry_id
            plugins = demands.get(grid, ())
            if plugins:
                self.idle_since.pop(pin, None)
            elif pin in self.owned:
                self.idle_since.setdefault(pin, now)
            if not self.ha.ready or not self.colors.subscribers.get(grid):
                continue
            state = self.ha.switch_states.get(target.entity)
            if state is None:
                continue
            active = self.owned.get(pin)
            if active and state != ("on", active.context):
                if state[0] == "off" and now < self.retry_after.get(pin, 0):
                    continue
                # An off/on cycle or a manual change invalidates our ownership.
                await self.save(pin, None)
                self.idle_since.pop(pin, None)
                active = None
            if not self.enabled() or now < self.retry_after.get(pin, 0):
                continue
            on = bool(plugins)
            elapsed = now - self.idle_since.get(pin, now)
            if (on and state[0] != "off") or (
                not on and (not active or elapsed < self.grace)
            ):
                continue

            def valid() -> bool:
                return (
                    self.enabled()
                    and bool(self.colors.subscribers.get(grid))
                    and grid in self.colors.names
                    and self.ha.switch_states.get(target.entity) == state
                    and bool(self.colors.demand(self.demand()).get(grid)) == on
                )

            if not valid():
                continue
            self.retry_after[pin] = now + 5
            event = "color_source_on" if on else "color_source_off"
            actors = plugins if on else active.plugins if active else ()
            await self.store.append(
                "worker",
                OWNER,
                {
                    "reason": event,
                    "plugins": list(actors),
                    "result": "requested",
                },
            )
            receipt = await self.ha.call_color_switch(grid, target, on, valid)
            if on and receipt.execution == Execution.SENT and receipt.context_id:
                await self.save(pin, Activation(receipt.context_id, plugins))
            await self.store.append(
                "worker",
                OWNER,
                {
                    "reason": event,
                    "plugins": list(actors),
                    "result": receipt.execution,
                },
            )
