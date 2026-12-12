"""Run explicitly against the pinned Prisma checkout in the isolated M8 CI job."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from aiohttp import ClientSession, web
from core_contracts.api import API
from core_contracts.app import apply_work
from core_contracts.clock import SystemClock
from core_contracts.contract_types import type_registry
from core_contracts.freshness_templates import upgrade_document
from core_contracts.operations import OperationsSettings
from core_contracts.persistence import PostgresStore
from core_contracts.runtime import Runtime
from core_contracts.security import Tokens
from core_contracts.work_client import WorkClient
from pydantic import SecretStr
from tests.conftest import activate
from tests.conftest import config as config
from tests.test_declarative import definition, observation, registry
from tests.test_object_storage_postgres import b37_schema as b37_schema
from tests.test_postgres import MIGRATIONS
from tests.test_postgres import database as database
from tests.test_truth_lane_acceptance import worker_config

from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import Prisma
from kaleido.host.options import Options
from kaleido.host.prisma_ui import ROOT, Gateway, PrismaUI, Problem
from kaleido.host.security import Redactor

CONTRACT = "fixture.echo"


@pytest.mark.parametrize("lane", ["direct", "linux"])
async def test_real_prisma(
    lane,
    database,
    config,
    b37_schema,
    tmp_path,
    aiohttp_client,
    aiohttp_server,
    monkeypatch,
):
    linux = lane == "linux"
    if linux:
        assert sys.platform == "linux"
    doc = registry(config, definition())
    doc["definitions"].append(dict(definition(), type_version=2))
    clock = SystemClock()
    settings = OperationsSettings(work_max_workers=1)
    legacy = PostgresStore(database, b37_schema, tls=False, operations=settings)
    await legacy.open()
    seed = Runtime(legacy, clock, type_registry(), operations=settings)
    try:
        await seed.start()
        await activate(seed, upgrade_document(doc))
    finally:
        await seed.stop()
        await legacy.close()

    installation = str(uuid4())
    store = PostgresStore(
        database, MIGRATIONS, tls=False, object_storage=True, operations=settings
    )
    await store.open()
    rt = Runtime(store, clock, type_registry(), operations=settings)
    rt.installation_id = installation
    await rt.start()
    tokens = Tokens(tmp_path / "synthetic")
    local = await Postgres.open(
        migrations_from(Path(__file__).resolve().parents[1] / "migrations"),
        Redactor().clean,
        dsn=os.environ["KALEIDO_TEST_DATABASE"],
    )
    prepared = asyncio.Event()
    release = asyncio.Event()

    async def apply(operation, plan):
        if operation == "activation_prepared":
            prepared.set()
            await asyncio.wait_for(release.wait(), 20)
        return await apply_work(rt, operation, plan)

    work = WorkClient(clock, apply=apply, writer_idle=rt.writer_idle) if linux else None
    tasks = [asyncio.create_task(clock.run())]
    try:
        if work:
            tasks.append(
                asyncio.create_task(
                    work.supervise(worker_config(database, settings, installation))
                )
            )
            await asyncio.wait_for(work.ready.wait(), 35)
        api = API(rt, tokens, installation, work=work)
        peer = await aiohttp_server(api.application())
        url = str(peer.make_url("/")).rstrip("/")
        options = Options(
            prisma_url=url,
            prisma_token=SecretStr(tokens.values["consumer"]),
            prisma_admin_token=SecretStr(tokens.values["admin"]),
            prisma_installation_id=SecretStr(installation),
        )
        rt.ingest_snapshot([observation(rt, True)])
        await rt.submit("tick")
        assert rt.confirmed
        stream = Prisma(url, tokens.values["consumer"], installation)
        ready = asyncio.Event()
        tasks.append(
            asyncio.create_task(
                stream.run(lambda event: ready.set() if event else None)
            )
        )
        await asyncio.wait_for(ready.wait(), 10)

        async def host():
            ui = PrismaUI(options)
            ui.stream = stream
            await ui.restore(local, stream.installation_ref)
            app = web.Application()
            ui.install(app)
            client = await aiohttp_client(app)

            async def call(op="", status=200, **body):
                resp = (
                    await client.post(ROOT + "/" + op, json=body)
                    if op
                    else await client.get(ROOT)
                )
                data = await resp.json()
                assert resp.status == status, (op, resp.status, data.get("error"))
                return data

            return ui, call

        async def slots(**rules):
            state = rt.state.clone()
            node = state.tables["node_state"][CONTRACT]
            node["fingerprint"] = "unproven"
            if rules:
                node["rules"] = rules
            else:
                for k in ("rules", "events", "machine", "temporal", "age_input"):
                    node.pop(k, None)
            await rt._commit(state)

        ui, call = await host()
        assert (await call())["activation_supported"]
        plan = await call("prepare", id=CONTRACT, target=2, revision=1)
        key = (await call("confirm", ref=plan["ref"], confirmed=True))["draft"]

        async def status_for(job, failed):
            async with asyncio.timeout(45):
                while True:
                    record = await store.pool.fetchrow(
                        "SELECT phase FROM cc_work_job WHERE id=$1", job
                    )
                    if record and record["phase"] in ("failed", "finished"):
                        assert record["phase"] == ("failed" if failed else "finished")
                        break
                    await clock.sleep(0.1)
            return await call(
                "status", 409 if failed else 200, id=key, ref=ui.pending.ref
            )

        await slots()
        preview = await call("validate", id=key, version=1)
        assert preview["effects"] == []
        if linux:
            response = await call("confirm", ref=preview["ref"], confirmed=True)
            assert response["state"] == "pending"
            await asyncio.wait_for(prepared.wait(), 35)
            initial = ui.pending.plan.payload["request_id"]
            assert (await call("status", id=key, ref=ui.pending.ref))[
                "state"
            ] == "pending"
        await slots(one={"temporal": 1})
        if linux:
            release.set()
            failed = await status_for(initial, True)
            failed_receipt = await store.get("activation_receipt", initial)
            assert failed_receipt["error"] == "activation_effects_conflict"
            assert not await local.activation_marker()
        else:
            failed = await call("confirm", 409, ref=preview["ref"], confirmed=True)
        assert failed["error"] in (
            "activation_effects_conflict",
            "activation_failed",
            "conflict",
        )
        assert rt.state.active_revision == 1
        assert rt.state.tables["node_state"][CONTRACT]["rules"]["one"]["temporal"] == 1
        await call("confirm", 409, ref=preview["ref"], confirmed=True)
        if not linux:
            # Same number of effects, different slot. Then a vanished target.
            for replacement in ({"two": {"temporal": 1}}, {}):
                plan = await call("validate", id=key, version=1)
                await slots(**replacement)
                error = await call("confirm", 409, ref=plan["ref"], confirmed=True)
                assert error["error"] == "activation_effects_conflict"
                assert rt.state.active_revision == 1
                await slots(one={"temporal": 1})
        preview = await call("validate", id=key, version=1)
        assert any(e["slot"] == "one" for e in preview["effects"])
        await slots(one={"temporal": 9})
        # Drop only the response after acceptance by the real coordinator.
        original_call = Gateway.call

        async def disconnect(g, path, *args, **kwargs):
            result = await original_call(g, path, *args, **kwargs)
            if kwargs.get("job"):
                assert result == {"pending": True}
                raise Problem("unavailable", 503)
            return result

        with monkeypatch.context() as m:
            if linux:
                m.setattr(Gateway, "call", disconnect)
            result = await call("confirm", ref=preview["ref"], confirmed=True)
        if linux:
            assert result["state"] == "uncertain"
            envelope = ui.pending.plan.payload
            uid = ui.pending.plan.payload["request_id"]
            assert uid != initial
            proof = ui.pending.plan.payload["effects_digest"]
            ui, call = await host()
            result = await status_for(uid, False)
            saved = await store.get("activation_receipt", uid)
            assert saved["result"]["effects_digest"] == proof
            assert saved["result"]["context_effects"] == preview["effects"]
            # The probe client alone replays the envelope to test Prisma idempotency.
            async with ClientSession(
                headers={
                    "Authorization": "Bearer " + tokens.values["admin"],
                    "X-Authoring-Protocol": "2",
                    "Prefer": "respond-async",
                }
            ) as probe:
                endpoint = f"{url}/api/v1/registry/drafts/{key}/activate"
                async with probe.post(endpoint, json=envelope) as duplicate:
                    assert (
                        duplicate.status == 202
                        and (await duplicate.json())["id"] == uid
                    )
                async with probe.post(
                    endpoint, json=envelope | {"effects_digest": "changed"}
                ) as altered:
                    assert altered.status == 409
                    assert (await altered.json())["error"] == "job_identity_conflict"
            assert await store.get("activation_receipt", uid) == saved
        assert result["state"] == "activated" and rt.state.active_revision == 2
        assert not await local.activation_marker()
        assert "one" not in rt.state.tables["node_state"].get(CONTRACT, {}).get(
            "rules", {}
        )
    finally:
        release.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await rt.stop()
        await store.close()
        await local.pool.close()
