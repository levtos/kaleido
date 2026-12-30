"""Real ingress, persistence and host with synthetic Prisma publications and grids."""

import asyncio
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
from test_colors import SENSOR, row
from test_e0 import publication, published
from test_plugin_ui import HEADERS, probe

from kaleido.adapters.colors import ColorFeed
from kaleido.adapters.postgres import Postgres, migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RUNTIME
from kaleido.core.authority import Authority
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido.host.security import Redactor
from kaleido.ports.interfaces import Arrival
from kaleido_sdk import EventSpec, InputRef, PrismaEvent


async def test_upgrade_choose_swap_delete_restart(
    aiohttp_client, tmp_path, monkeypatch
):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    fixture = probe(tmp_path)
    name = "probe_" + uuid4().hex
    logical = "fixture.motion"
    key = "alternate.motion"
    other = "second.motion"
    event = PrismaEvent(stream="motion", contract=logical)
    manifest = fixture.manifest.model_copy(
        update=dict(
            id=name,
            inputs=tuple(
                InputRef(
                    contract=logical,
                    field=f,
                    contract_type="motion",
                    display_name="Bewegung",
                )
                for f in ("value", "left")
            ),
            events={
                "edge": EventSpec(
                    ttl_seconds=10,
                    payload_schema={"type": "object", "additionalProperties": False},
                    prisma=event,
                )
            },
            color_sources=("screen",),
        )
    )
    plugin = replace(fixture, manifest=manifest)
    schema = migrations_from(plugin.directory / "migrations")
    endpoint = f"/api/v1/plugins/{name}/links"
    migrations = migrations_from(Path(__file__).parents[1] / "migrations")
    dsn = os.environ["KALEIDO_TEST_DATABASE"]
    admin = await asyncpg.connect(dsn)
    await admin.execute(f"CREATE DATABASE {name}")
    url = dsn.rsplit("/", 1)[0] + "/" + name
    store = None
    try:
        # Everything through beta.12, with an existing user setting.
        store = await Postgres.open(
            {k: v for k, v in migrations.items() if k < "021"},
            Redactor().clean,
            dsn=url,
        )
        await store.prepare(manifest, schema)
        await store.write_settings(
            name, 0, manifest.config_revision, {"delay_seconds": 17}
        )
        await store.pool.close()
        store = await Postgres.open(migrations, Redactor().clean, dsn=url)
        values = {"value": published(True), "left": published(False)}
        pub = replace(
            publication(),
            fields={
                key: values,
                "partial": {"value": published(True)},
                "wrong": values,
            },
            types={key: "motion", "partial": "motion", "wrong": "different"},
        )

        async def open_host():
            ha = SimpleNamespace(names={})
            rt = Runtime(
                store, ha, PrismaResolver(), lambda: True, Authority(), settings=store
            )
            await rt.add(plugin, schema)
            slot = rt.slots[name]
            ha.colors = ColorFeed({(name, "screen"): "sensor.synthetic_old"}, rt.color)
            rt.bind_colors(slot)
            ha.colors.seed([row(1, "inactive")])
            rt.update(pub)
            app = host.app_for(None, tmp_path)
            app[RUNTIME].instance = rt
            return rt, slot, await aiohttp_client(app)

        rt, slot, client = await open_host()
        assert slot.plugin.configuration["delay_seconds"] == 17
        data = await (await client.get(endpoint)).json()
        item, color = data["rows"]
        assert item["suggestion"] == key and not rt._inputs(slot, pub)
        assert color["status"] == "error" and "grid" not in str(color.keys())

        async def save(rev, **changes):
            return await client.put(
                endpoint, headers=HEADERS, json={"revision": rev, "changes": changes}
            )

        assert (await save(0, **{logical: "partial"})).status == 400
        async with slot.evaluation_lock, rt.send_lock:
            pending = asyncio.create_task(
                save(0, **{logical: key, "color:screen": SENSOR})
            )
            await asyncio.sleep(0)
            assert not pending.done()
        answer = await pending
        assert answer.status == 200
        assert (await answer.json())["rows"][1]["status"] == "inactive"
        assert not slot.wakeup.is_set() and not slot.outbox.queue
        assert rt._inputs(slot, pub) == {logical: values}
        assert (await save(0, **{logical: key})).status == 409
        slot.task = asyncio.current_task()
        assert next(iter(rt.listening())).contract == key
        stream = next(iter(rt.listening()))
        members = rt.listening()[stream]
        now = datetime.now(UTC)
        batch = (Arrival(1, "edge1", now, now + timedelta(seconds=10), {}),)
        await rt.receive(stream, pub.epoch, batch, members, gap=False, invalid=0)
        assert [e.stream for e in slot.events] == ["motion.fixture.motion"]
        slot.task = None
        pub = replace(
            pub,
            fields={**pub.fields, other: values, logical: values},
            types={**pub.types, other: "motion", logical: "motion"},
        )
        rt.update(pub)
        assert (await save(1, **{logical: other})).status == 200
        assert not slot.events
        await rt.receive(stream, pub.epoch, batch, members, gap=False, invalid=0)
        assert not slot.events
        pub = replace(pub, fields={logical: values})
        rt.update(pub)
        assert rt._inputs(slot, pub) == {}
        rt, slot, client = await open_host()
        assert (
            slot.link_revision == 2
            and slot.choices[logical] == other
            and not rt._inputs(slot, pub)
        )
        assert slot.grids["screen"].sample.state == "inactive"
        assert (await save(2, **{logical: None})).status == 200
        assert rt._inputs(slot, pub) == {logical: values}
    finally:
        if store:
            await store.pool.close()
        await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        await admin.close()


async def test_consumer_group_names_and_members(aiohttp_server, tmp_path):
    from aiohttp import web
    from test_e0 import FakePrisma, stop, until

    from kaleido.adapters.prisma import Prisma
    from kaleido.core.links import rows

    fake = FakePrisma(uuid4().hex)
    group = "demo.group"

    async def names(request):
        assert request.query["display_names"] == "1"
        return web.json_response({group: {"display_name": "Beispielgruppe"}})

    fake.app.router.add_get("/api/v1/contracts", names)
    server = await aiohttp_server(fake.app)
    prisma = Prisma(str(server.make_url("/")), uuid4().hex, fake.installation)
    seen = []
    task = asyncio.create_task(prisma.run(seen.append))
    try:
        await asyncio.wait_for(fake.subscribed.wait(), 3)
        await fake.publish("snapshot", 1)
        await until(lambda: seen and seen[-1] and seen[-1].display_names)
        pub = replace(
            seen[-1],
            types={group: "light.group"},
            fields={
                group: {
                    "members": published({"demo.first": True, "demo.second": False})
                }
            },
        )
        manifest = probe(tmp_path).manifest.model_copy(
            update={
                "inputs": (
                    InputRef(
                        contract="demo.slot",
                        field="members",
                        contract_type="light.group",
                        display_name="Platz",
                    ),
                )
            }
        )
        row = rows(manifest, {"demo.slot": group}, pub)[0]
        assert row["displayName"] == "Beispielgruppe" and row["label"] == "Platz"
        assert row["members"] == ["demo.first", "demo.second"]
    finally:
        await stop(task)
