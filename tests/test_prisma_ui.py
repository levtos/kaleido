from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from aiohttp import web
from pydantic import SecretStr

from kaleido.host import __main__ as host
from kaleido.host.options import Options
from kaleido.host.prisma_ui import ROOT, PrismaUI, equivalent

ID = "room.lamp"
DRAFTS = "registry/drafts"
OBJECT = "registry/objects/contract/" + ID
MARKER = {"X-Kaleido-Request": "1"}


@pytest.fixture
async def setup(aiohttp_client, aiohttp_server, monkeypatch):
    consumer, admin, identity = [uuid4().hex for _ in range(3)]
    stream = SimpleNamespace(generation=1, ready=True, epoch="local")
    info = dict(
        api_protocol=1,
        authoring_protocol=2,
        installation_id=identity,
        epoch_id="local",
        object_storage=True,
    )
    field = dict(
        value="private title",
        status="held",
        quality="degraded",
        freshness="stale",
        value_origin={"kind": "forecast", "provider": admin},
        reasons=[dict(code="input_stale", detail=consumer)],
    )
    row = dict(
        contract_id=ID,
        contract_health="degraded",
        available=True,
        published_at="2026-12-11T00:00:00Z",
        fields={"power": field},
    )
    snap = dict(
        contracts={ID: row},
        publication_seq=8,
        registry_revision=3,
        publication_confirmed=True,
        epoch_id="local",
    )
    active = dict(
        revision=3,
        config=dict(
            contracts=[
                dict(
                    contract_id=ID,
                    type_version=1,
                    type_id="demo.type",
                    parameters={"x": 1},
                )
            ],
            definitions=[dict(type_id="demo.type", type_version=i) for i in [1, 2, 3]],
        ),
    )
    calls = []
    drafts = {}
    errors = {}
    metadata = dict(contract_id=ID, display_name="Lampe", description="", private=admin)

    async def api(r):
        path = r.match_info["path"]
        body = await r.json() if r.can_read_body else {}
        calls.append((path, r.method, body))
        assert r.headers["Authorization"] == "Bearer " + (
            consumer if path in ("info", "snapshot") else admin
        )
        if r.method != "GET":
            assert r.headers["X-Authoring-Protocol"] == "2"
        if path in errors:
            return web.json_response(
                {"error": admin},
                status=errors[path],
                headers={"Location": "/api/v1/trap"},
            )
        if path == "info":
            return web.json_response(info)
        if path == "snapshot":
            return web.json_response(snap)
        if path == OBJECT:
            return web.json_response(dict(row_version=4, payload=metadata))
        if path == OBJECT + "/metadata/preview":
            assert body == dict(row_version=4, display_name="Licht")
            return web.json_response(
                dict(
                    row_version=4,
                    object_id=ID,
                    affected_contracts=[ID],
                    before={"display_name": "Lampe"},
                    after={"display_name": "Licht"},
                    preview_id="server-only",
                )
            )
        if path == OBJECT + "/metadata/save":
            assert (
                set(body) == {"preview_id", "request_id"}
                and body["preview_id"] == "server-only"
            )
            return web.json_response(dict(object_id=ID, row_version=5))
        if path == "registry/active":
            return web.json_response(active)
        if path == DRAFTS and r.method == "GET":
            return web.json_response(list(drafts.values()))
        if path == DRAFTS or r.method == "PUT":
            key = body["draft_id"] if path == DRAFTS else path.split("/")[-1]
            assert body.get("expected_active_revision", 3) == 3
            version = body.get("draft_version", 0) + 1
            doc = deepcopy(body["config"])
            doc["contracts"][0]["parameters"]["x"] = 1.0
            drafts[key] = dict(
                draft_id=key,
                config=doc,
                draft_version=version,
                display_name=body["display_name"],
                purpose="templates",
                base_current=True,
                base_revision=3,
            )
            return web.Response(status=504)
        if path.startswith(DRAFTS + "/"):
            key = path.split("/")[2]
            draft = drafts[key]
            if path.endswith("/validate"):
                return web.json_response(dict(valid=True, base_current=True))
            if path.endswith("/activation-preview"):
                return web.json_response(
                    dict(
                        draft_id=key,
                        draft_version=draft["draft_version"],
                        comparison_digest="private-digest",
                        expected_active_revision=3,
                        required_confirmations=["impact"],
                        context_effects=[],
                        retention=dict(changed=False, shortening=[]),
                        no_effect=False,
                    )
                )
            if path.endswith("/activate"):
                assert r.headers["Prefer"] == "respond-async"
                return web.json_response({}, status=202)
            return web.json_response(draft)
        if path.startswith("work/jobs/"):
            return web.Response(status=404)
        if path.startswith("registry/activation-requests/"):
            return web.json_response(receipt)
        raise AssertionError(path)

    receipt = {"status": "not_found"}
    backend = web.Application()
    backend.router.add_route("*", "/api/v1/{path:.*}", api)
    server = await aiohttp_server(backend)
    options = Options(
        prisma_url=str(server.make_url("/")),
        prisma_token=SecretStr(consumer),
        prisma_admin_token=SecretStr(admin),
        prisma_installation_id=SecretStr(identity),
        postgres_host="fixture",
        postgres_password=SecretStr(uuid4().hex),
        ha_token=SecretStr(uuid4().hex),
    )
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    app = web.Application(middlewares=[host.ingress_only], client_max_size=8192)
    ui = PrismaUI(options)
    ui.stream = stream
    ui.install(app)
    client = await aiohttp_client(app)

    async def call(op="", status=200, **body):
        response = (
            await client.post(ROOT + "/" + op, json=body, headers=MARKER)
            if op
            else await client.get(ROOT)
        )
        assert response.status == status, await response.text()
        text = await response.text()
        assert all(
            secret not in text
            for secret in [
                consumer,
                admin,
                identity,
                "server-only",
                "private title",
                "private-digest",
                "parameters",
            ]
        )
        return await response.json()

    return SimpleNamespace(**locals())


def test_json_numbers():
    assert equivalent({"x": [1, 2.0]}, {"x": [1.0, 2]})
    assert not equivalent({"x": True}, {"x": 1})


async def test_consumer(setup):
    s = setup
    assert s.admin in s.options.secrets()
    s.options.prisma_admin_token = SecretStr("")
    assert s.options.connectors_configured()
    result = await s.call()
    assert result["mode"] == "read"
    field = result["contracts"][0]["fields"][0]
    assert (
        field["status"] == "held"
        and field["freshness"] == "stale"
        and field["origins"] == ["forecast"]
    )
    await s.call("metadata", 409, id=ID)
    assert all(path in ("info", "snapshot") for path, _, _ in s.calls)
    s.info["installation_id"] = "different"
    assert (await s.call(status=409))["error"] == "installation"


@pytest.mark.parametrize(
    "status,expected", [(401, 403), (403, 403), (503, 503), (302, 503)]
)
async def test_unavailable(setup, status, expected):
    setup.errors["snapshot"] = status
    await setup.call(status=expected)
    assert [c[0] for c in setup.calls] == ["info", "snapshot"]


async def test_permissions(setup, monkeypatch):
    s = setup
    assert (await s.client.post(ROOT + "/metadata", json={})).status == 403
    assert (
        await s.client.post(ROOT + "/confirm", headers=MARKER, data="bad")
    ).status == 415
    assert (
        await s.client.post(ROOT + "/metadata", headers=MARKER, json={"id": "x" * 9000})
    ).status == 413
    assert (
        await s.client.post(ROOT + "/registry/active", headers=MARKER, json={})
    ).status == 404
    await s.call("metadata", 409, id="../tokens")
    await s.call("status", 409, id="other")
    assert not any(path.startswith(("registry/", "work/")) for path, _, _ in s.calls)
    assert (await s.call("names", ids=[ID]))["names"][ID] == "Lampe"
    s.errors[OBJECT] = 403
    await s.call("names", 403, ids=[ID])
    assert (await s.call())["contracts"][0]["id"] == ID
    s.info["object_storage"] = False
    assert (await s.call())["mode"] == "unsupported"
    await s.call("drafts", 409)
    s.snap["publication_confirmed"] = False
    assert (await s.call(status=409))["error"] == "resync"
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "192.0.2.1")
    assert (await s.client.get(ROOT)).status == 403


async def test_metadata(setup):
    s = setup
    body = dict(id=ID, row_version=4, display_name="Licht", description="")
    await s.call("preview", 409, **{**body, "row_version": 2})
    p = await s.call("preview", **body)
    await s.call("confirm", 409, ref=p["ref"], confirmed=False)
    await s.call("confirm", 409, ref=p["ref"], confirmed=True)
    p = await s.call("preview", **body)
    s.stream.generation += 1
    await s.call("confirm", 409, ref=p["ref"], confirmed=True)
    assert not any(path.endswith("/save") for path, _, _ in s.calls)
    p = await s.call("preview", **body)
    result = await s.call("confirm", ref=p["ref"], confirmed=True)
    assert result["state"] == "saved"
    await s.call("confirm", 409, ref=p["ref"], confirmed=True)
    assert sum(path.endswith("/save") for path, _, _ in s.calls) == 1
    s.errors[OBJECT + "/metadata/save"] = 409
    p = await s.call("preview", **body)
    assert (await s.call("confirm", 409, ref=p["ref"], confirmed=True))[
        "error"
    ] == "conflict"


async def save_draft(s):
    plan = await s.call("prepare", id=ID, target=2, revision=3)
    assert not s.drafts
    result = await s.call("confirm", ref=plan["ref"], confirmed=True)
    key = result["draft"]
    assert s.drafts[key]["draft_version"] == 1
    assert (await s.call("drafts"))["drafts"][0]["id"] == key
    return key


async def test_foreign_change(setup):
    key = await save_draft(setup)
    setup.drafts[key]["config"]["definitions"].pop()
    assert (await setup.call("validate", 409, id=key, version=1))["error"] == "foreign"
    assert not any(path.endswith("/activate") for path, _, _ in setup.calls)


async def test_draft_recovery_and_activation(setup):
    s = setup
    key = await save_draft(s)
    plan = await s.call("prepare", id=ID, target=3, revision=3, draft=key, version=1)
    result = await s.call("confirm", ref=plan["ref"], confirmed=True)
    assert result["version"] == 2
    assert len(s.drafts) == 1
    plan = await s.call("validate", id=key, version=2)
    assert (await s.call("confirm", ref=plan["ref"], confirmed=True))[
        "state"
    ] == "pending"
    assert (await s.call())["pending"] == key
    await s.call("validate", 409, id=key, version=2)
    command = s.calls[[p.endswith("/activate") for p, _, _ in s.calls].index(True)][2]
    assert (
        command["comparison_digest"] == "private-digest"
        and command["draft_version"] == 2
        and command["confirmations"] == ["impact"]
    )
    job = "work/jobs/" + command["request_id"]
    s.errors[job] = 200
    s.errors[job + "/result"] = 202
    assert not (await s.call("status", id=key))["retry"]
    s.errors[job + "/result"] = 404
    assert not (await s.call("status", id=key))["retry"]
    del s.errors[job]
    assert (await s.call("status", id=key))["retry"]
    assert sum(p.endswith("/activate") for p, _, _ in s.calls) == 1
    await s.call("retry", id=key, confirmed=True)
    await s.call("retry", 409, id=key, confirmed=True)
    assert [b for p, _, b in s.calls if p.endswith("/activate")] == [command, command]
    s.receipt.update(
        status="completed",
        result={"revision": 4, "request_id": command["request_id"], "draft_id": key},
    )
    assert (await s.call("status", id=key))["state"] == "activated"
    assert not (await s.call())["pending"]


async def test_ingress_status_and_missing_dependencies(
    aiohttp_client, monkeypatch, tmp_path
):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<head></head>", encoding="utf-8")
    app = host.app_for(
        Options(
            prisma_url="http://127.0.0.1:1",
            prisma_token=SecretStr(uuid4().hex),
            prisma_installation_id=SecretStr(uuid4().hex),
        ),
        tmp_path,
    )
    client = await aiohttp_client(app)
    assert (await (await client.get("/api/v1/status")).json())["prisma_configured"]
    page = await client.get(
        "/", headers={"X-Ingress-Path": "/api/hassio_ingress/test/"}
    )
    assert '<base href="/api/hassio_ingress/test/">' in await page.text()
    response = await client.get(ROOT)
    assert response.status == 503 and (await response.json())["error"] == "setup"
    plain = await aiohttp_client(host.app_for(Options(), tmp_path))
    assert not (await (await plain.get("/api/v1/status")).json())["prisma_configured"]
    assert (await plain.get(ROOT)).status == 404


async def test_lost_metadata_response_and_epoch_guard(setup):
    s = setup
    body = dict(id=ID, row_version=4, display_name="Licht", description="")
    s.stream.epoch = "other"
    await s.call("preview", 409, **body)
    s.stream.epoch = "local"
    p = await s.call("preview", **body)
    s.errors[OBJECT + "/metadata/save"] = 504
    result = await s.call("confirm", 409, ref=p["ref"], confirmed=True)
    assert result["error"] == "uncertain"
    await s.call("confirm", 409, ref=p["ref"], confirmed=True)
    assert sum(path.endswith("/save") for path, _, _ in s.calls) == 1


async def test_draft_conflict_and_final_job_result(setup):
    s = setup
    key = await save_draft(s)
    await s.call("validate", 409, id=key, version=2)
    s.errors[DRAFTS + "/" + key + "/activation-preview"] = 409
    await s.call("validate", 409, id=key, version=1)
    s.errors.clear()
    plan = await s.call("validate", id=key, version=1)
    await s.call("confirm", ref=plan["ref"], confirmed=True)
    request_id = s.ui.pending.plan.payload["request_id"]
    path = "work/jobs/" + request_id
    s.errors[path] = 200
    s.errors[path + "/result"] = 409
    assert (await s.call("status", 409, id=key))["error"] == "conflict"
    assert (await s.call())["pending"] is None


async def test_consumer_outage_invalidates_preview(setup):
    s = setup
    plan = await s.call(
        "preview", id=ID, row_version=4, display_name="Licht", description=""
    )
    s.errors["info"] = 503
    await s.call(status=503)
    s.errors.clear()
    await s.call("confirm", 409, ref=plan["ref"], confirmed=True)
    assert not any(path.endswith("/save") for path, _, _ in s.calls)


async def test_ingress_prefix_keeps_prisma_operations_distinct(setup, aiohttp_client):
    child = web.Application(middlewares=[host.ingress_only])
    setup.ui.install(child)
    app = web.Application()
    prefix = "/api/hassio_ingress/kaleido-browser"
    app.add_subapp(prefix, child)
    client = await aiohttp_client(app)
    overview = await client.get(prefix + ROOT)
    assert overview.status == 200
    assert (await overview.json())["contracts"][0]["id"] == ID
    path = prefix + ROOT + "/metadata"
    assert (await client.post(path, json={"id": ID})).status == 403
    row = await client.post(path, json={"id": ID}, headers=MARKER)
    assert row.status == 200 and (await row.json())["row_version"] == 4


async def test_admin_key_cannot_double_as_mcp_key(setup):
    from kaleido.api.http import RuntimeRef
    from kaleido.host.mcp import diagnostic_app

    s = setup
    s.options.mcp_enabled = True
    s.options.mcp_read_token = SecretStr(s.admin)
    assert s.options.connectors_configured()
    with pytest.raises(ValueError, match="separate read key"):
        diagnostic_app(s.options, RuntimeRef())
    assert (await s.call())["mode"] == "denied"
    await s.call("metadata", 409, id=ID)
    assert all(path in ("info", "snapshot") for path, _, _ in s.calls)
    s.options.mcp_read_token = SecretStr(uuid4().hex)
    diagnostic_app(s.options, RuntimeRef())
    assert (await s.call())["mode"] == "admin"
    assert (await s.call("metadata", id=ID))["row_version"] == 4
