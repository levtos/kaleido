import asyncio
from contextlib import asynccontextmanager

from aiohttp import web
from test_dispatch_guards import NAME, Transport, create
from test_e0 import RESOURCE, Memory

from kaleido.api.http import RUNTIME, STATUS, RuntimeRef, install_routes
from kaleido.core.runtime import ActivationChanged


async def test_restore_targets_arrive_during_transaction(tmp_path, monkeypatch):
    store, ha = Memory(), Transport()
    rt, slot = await create(tmp_path, store, ha)
    rt.set_enabled(False)
    await store.set_active(NAME, True)
    await store.protect(NAME, RESOURCE)
    slot.uncertain.add(RESOURCE)
    atomic = store.atomic
    attempts = 0

    @asynccontextmanager
    async def resolve_targets():
        nonlocal attempts
        async with atomic():
            attempts += 1
            if attempts == 1:
                monkeypatch.setattr(ha, "members", lambda entity: {entity, "synthetic"})
                rt.targets_resolved()
            yield

    monkeypatch.setattr(store, "atomic", resolve_targets)
    await rt.restore_active()
    try:
        assert slot.task and attempts == 2
        assert slot.uncertain == await store.guarded(NAME) == {RESOURCE}
        assert not rt.enabled and not ha.calls
    finally:
        await rt.set_active(NAME, False)


async def test_restore_failure_bounded_visible_and_cleared(
    tmp_path, monkeypatch, caplog, aiohttp_client
):
    store = Memory()
    rt, slot = await create(tmp_path, store, Transport())
    await store.set_active(NAME, True)
    attempts = 0

    def reject(*args):
        nonlocal attempts
        attempts += 1
        raise ActivationChanged

    with monkeypatch.context() as patch:
        patch.setattr(rt, "_validate_claims", reject)
        await rt.restore_active()
    assert attempts == 3 and not slot.task
    assert "snapshot or targets changed" in caplog.text
    app = web.Application()
    app[RUNTIME] = RuntimeRef(rt)
    app[STATUS] = lambda: {}
    install_routes(app)
    client = await aiohttp_client(app)
    assert (await (await client.get("/api/v1/status")).json())["restore_failed"] == [
        NAME
    ]
    await rt.set_active(NAME, True)
    try:
        assert (await (await client.get("/api/v1/status")).json())[
            "restore_failed"
        ] == []
    finally:
        await rt.set_active(NAME, False)


async def test_pause_between_attempts(tmp_path, monkeypatch):
    store = Memory()
    rt, slot = await create(tmp_path, store, Transport())
    await store.set_active(NAME, True)
    first = asyncio.Event()

    def reject(*args):
        first.set()
        raise ActivationChanged

    monkeypatch.setattr(rt, "_validate_claims", reject)
    restoring = asyncio.create_task(rt.restore_active())
    await asyncio.wait_for(first.wait(), 2)
    await rt.set_active(NAME, False)
    await restoring
    assert not slot.restore_failed and not slot.task and not await store.active(NAME)
