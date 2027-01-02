from __future__ import annotations

import asyncio
import json
from pathlib import Path
from secrets import token_urlsafe
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yaml

from kaleido.api.diagnostics import TOOLS
from kaleido.api.http import RuntimeRef
from kaleido.api.mcp_dashboards import TOOLS as DASHBOARD_TOOLS
from kaleido.api.mcp_lights import TOOLS as LIGHT_TOOLS
from kaleido.api.mcp_settings import TOOLS as SETTINGS_TOOLS
from kaleido.host import __main__ as host
from kaleido.host import mcp as lan
from kaleido.host.options import Options
from kaleido.host.security import Redactor
from kaleido.ports.journal import JournalFilter

ROOT = Path(__file__).resolve().parents[1]
MCP = "/mcp"
KEY = token_urlsafe(32)
HEADERS = {
    "Authorization": "Bearer " + KEY,
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}
CID = "a" * 32
SENSITIVE = "do-not-export"


def rpc(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


def row(kind, **payload):
    return {
        "id": 25,
        "kind": kind,
        "plugin": "synthetic",
        "at": "2026-03-01T10:00:00Z",
        "payload": {"correlation_id": CID, **payload},
    }


@pytest.fixture
async def diagnostics(aiohttp_client):
    ref = RuntimeRef()
    options = Options(mcp_enabled=True, mcp_read_token=KEY)
    client = await aiohttp_client(lan.diagnostic_app(options, ref))
    manifest = SimpleNamespace(
        config_revision=2, version="1.0.0", resources={"fixture": ["switch.turn_on"]}
    )
    slot = SimpleNamespace(
        plugin=SimpleNamespace(
            manifest=manifest,
            configuration={"count": 4, "api_key": 83013, "name": SENSITIVE},
        ),
        timer=None,
        status="paused",
        faults=2,
        settings_revision=7,
        uncertain={"fixture"},
    )
    runtime = SimpleNamespace(
        slots={"synthetic": slot},
        enabled=False,
        authority=SimpleNamespace(
            owners={"switch.fixture": "kaleido:synthetic"}, only_on={"switch.fixture"}
        ),
        prisma_ready=lambda: True,
        ha=SimpleNamespace(ready=True),
        store=SimpleNamespace(journal=AsyncMock(return_value=[])),
    )
    ref.instance = runtime
    return client, runtime


async def test_mcp_transport_and_protocol(diagnostics):
    client, runtime = diagnostics
    assert (await client.get(MCP, headers=HEADERS)).status == 405
    assert (await client.post(MCP, json=rpc("ping"))).status == 401
    for extra, code in [
        ({"Origin": "https://example.invalid"}, 403),
        ({"Accept": "text/html"}, 406),
        ({"MCP-Protocol-Version": "unsupported"}, 400),
    ]:
        assert (
            await client.post(MCP, headers={**HEADERS, **extra}, json=rpc("ping"))
        ).status == code
    result = await client.post(
        MCP,
        headers=HEADERS,
        json=rpc(
            "initialize",
            protocolVersion="2025-11-25",
            capabilities={},
            clientInfo={"name": "test", "version": "1"},
        ),
    )
    assert (await result.json())["result"]["capabilities"] == {
        "tools": {"listChanged": False}
    }
    ack = await client.post(
        MCP,
        headers=HEADERS,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert ack.status == 202 and await ack.read() == b""
    catalog = await client.post(MCP, headers=HEADERS, json=rpc("tools/list"))
    tools = (await catalog.json())["result"]["tools"]
    assert (
        {tool["name"] for tool in tools}
        == TOOLS.keys()
        | DASHBOARD_TOOLS.keys()
        | SETTINGS_TOOLS.keys()
        | LIGHT_TOOLS.keys()
    )
    assert {
        tool["name"] for tool in tools if not tool["annotations"]["readOnlyHint"]
    } == {
        "dashboard_speichern",
        "dashboard_wiederherstellen",
        "einstellungen_speichern",
        "einstellungen_wiederherstellen",
        "licht_schalten",
    }
    for name, args in [
        ("set_active", {}),
        ("sending", {"enabled": True}),
        ("warum", {"write": True}),
        ("eingaenge", {}),
        ("rueckmeldungen", {"execution": "invented"}),
        ("fehler", {"before": True}),
    ]:
        denied = await client.post(
            MCP, headers=HEADERS, json=rpc("tools/call", name=name, arguments=args)
        )
        assert (await denied.json())["error"]["code"] == -32602
    runtime.store.journal.assert_not_awaited()


async def test_mcp_dashboard_write_needs_permission_and_a_user_request(diagnostics):
    client, runtime = diagnostics
    runtime.dashboards = SimpleNamespace(save=AsyncMock(return_value=(4, 17)))
    runtime.mcp_action_lock = asyncio.Lock()
    runtime.closing = False
    runtime.mcp_actions = False
    args = {"scope": "home", "change": {"revision": 3, "configuration": {"tiles": []}}}

    async def write(arguments):
        response = await client.post(
            MCP,
            headers=HEADERS,
            json=rpc("tools/call", name="dashboard_speichern", arguments=arguments),
        )
        return await response.json()

    assert (await write(args))["error"]["code"] == -32602
    args["explicit_user_request"] = True
    assert (await write(args))["result"]["structuredContent"][
        "reason"
    ] == "mcp_actions_disabled"
    runtime.dashboards.save.assert_not_awaited()
    runtime.mcp_actions = True
    response = await write(args)
    assert response["result"]["structuredContent"] == {
        "status": "gespeichert",
        "revision": 4,
        "journal_id": 17,
    }
    assert runtime.dashboards.save.await_args.kwargs == {"actor": "mcp"}


async def test_mcp_settings_write_checks_permission_and_uses_shared_validation(
    diagnostics,
):
    client, runtime = diagnostics
    runtime.settings = SimpleNamespace(settings_receipt=AsyncMock(return_value=44))
    runtime.public_settings = lambda slot: True
    runtime.mcp_action_lock = asyncio.Lock()
    runtime.closing = False
    runtime.mcp_actions = False
    runtime.configure = AsyncMock(return_value=8)
    args = {
        "explicit_user_request": True,
        "change": {
            "plugin": "synthetic",
            "revision": 7,
            "schema_version": 2,
            "configuration": {"count": 5},
        },
    }
    assert (await call(client, "einstellungen_speichern", **args))[
        "reason"
    ] == "mcp_actions_disabled"
    runtime.configure.assert_not_awaited()
    runtime.mcp_actions = True
    saved = await call(client, "einstellungen_speichern", **args)
    assert saved == {"status": "gespeichert", "revision": 8, "journal_id": 44}
    runtime.configure.assert_awaited_once_with(
        "synthetic", 7, 2, {"count": 5}, actor="mcp"
    )


async def call(client, name, **args):
    response = await client.post(
        MCP, headers=HEADERS, json=rpc("tools/call", name=name, arguments=args)
    )
    assert response.status == 200
    assert "no-store" in response.headers["Cache-Control"]
    assert SENSITIVE not in await response.text()
    body = (await response.json())["result"]
    assert not body["isError"]
    assert json.loads(body["content"][0]["text"]) == body["structuredContent"]
    return body["structuredContent"]


async def test_live_projection_is_read_only_and_limited(diagnostics):
    client, runtime = diagnostics
    state = await call(client, "zustand")
    assert state["plugins"]["synthetic"]["blocked"] == ["fixture"]
    config = await call(client, "konfiguration", plugin="synthetic")
    assert config["plugins"]["synthetic"]["configuration"] == {
        "count": 4,
        "api_key": "[REDACTED]",
        "name": "[REDACTED]",
    }
    authority = await call(client, "hoheit", plugin="synthetic")
    assert authority["ownership"][0]["only_on"]
    assert runtime.enabled is False
    runtime.store.journal.assert_not_awaited()


async def test_trace_and_timing_use_linked_facts_only(diagnostics):
    client, runtime = diagnostics
    history = runtime.store.journal
    decision = row(
        "decision",
        configuration={"name": SENSITIVE},
        prior_state={"note": SENSITIVE},
        inputs={
            "fixture": {
                "requested": {"value": True, "quality": "stale", "status": "held"},
                "label": {"value": SENSITIVE, "status": "valid"},
            }
        },
        result={
            "reasons": [{"rule_id": "deadline", "message": SENSITIVE}],
            "desired": {
                "fixture": {"value": True, "action": {"data": {"note": SENSITIVE}}}
            },
        },
        plugin_version="1.0.0",
        epoch="fixture",
        publication_seq=21,
        received_at="2026-03-01T10:00:00Z",
        evaluated_at="2026-03-01T10:00:00.002Z",
        finished_at="2026-03-01T10:00:00.005Z",
    )
    feedback = row(
        "feedback",
        execution="sent",
        origin="unknown_result",
        resource="fixture",
        action={"service": "switch.turn_on", "data": {"note": SENSITIVE}},
        reason=SENSITIVE,
    )
    history.side_effect = [[decision], [feedback, decision]]
    trace = await call(client, "warum", resource="fixture")
    assert trace["decision"]["payload"]["result"]["reasons"][0]["rule_id"] == "deadline"
    assert trace["device_effect"] == "not_verified"
    assert trace["trace"][0]["payload"]["origin"] == "unknown_result"
    assert trace["trace"][0]["payload"]["action"] == {"service": "switch.turn_on"}
    assert history.await_args_list[0].kwargs["filters"].resource == "fixture"
    assert history.await_args_list[1].kwargs["filters"] == JournalFilter(
        plugin="synthetic", correlation_id=CID
    )
    history.side_effect = None
    history.return_value = [decision]
    inputs = await call(client, "eingaenge", correlation_id=CID)
    assert (
        inputs["entries"][0]["payload"]["inputs"]["fixture"]["requested"]["status"]
        == "held"
    )
    assert (
        inputs["entries"][0]["payload"]["inputs"]["fixture"]["label"]["value"]
        == "[REDACTED]"
    )
    timing = await call(
        client, "metriken", plugin="synthetic", since="2026-03-01T09:00:00Z"
    )
    assert timing["entries"][0]["payload"]["evaluation_ms"] == 3
    assert timing["entries"][0]["payload"]["received_to_evaluation_ms"] == 2
    history.return_value = [{**decision, "id": n} for n in range(50, 39, -1)]
    page = await call(client, "entscheidungen")
    assert len(page["entries"]) == 10 and page["next_before"] == 41
    history.side_effect = RuntimeError(SENSITIVE)
    unavailable = await client.post(
        MCP, headers=HEADERS, json=rpc("tools/call", name="fehler")
    )
    assert (await unavailable.json())["result"]["isError"]
    assert SENSITIVE not in await unavailable.text()


async def test_mcp_targets_and_compact_decision_history(diagnostics):
    client, runtime = diagnostics
    decision = row(
        "decision",
        bindings={"lamp": "a" * 64, "old": SENSITIVE},
        result={
            "desired": {
                "lamp": {
                    "value": {
                        "on": True,
                        "brightness_percent": 42,
                        "xy": [0.2, 0.3],
                        "media_title": SENSITIVE,
                    }
                }
            },
            "reasons": [{"rule_id": "fallback", "message": SENSITIVE}],
        },
    )
    runtime.store.journal.return_value = [decision, {**decision, "id": 24}]
    page = await call(client, "entscheidungen", limit=2, only_changes=True)
    assert len(page["entries"]) == 1
    payload = page["entries"][0]["payload"]
    assert "bindings" not in payload
    assert payload["result"]["desired"]["lamp"]["value"] == {
        "on": True,
        "brightness_percent": 42,
        "xy": [0.2, 0.3],
    }
    assert SENSITIVE not in json.dumps(page)
    page = await call(client, "entscheidungen", limit=1, include_ids=True)
    assert page["entries"][0]["payload"]["bindings"] == {"lamp": "a" * 64}
    runtime.store.journal.return_value = [
        row(
            "feedback", origin_reasons=["producer_not_allowed"], origin="unknown_result"
        ),
    ]
    page = await call(client, "rueckmeldungen")
    assert page["entries"][0]["payload"]["origin_reasons"] == ["producer_not_allowed"]


def test_options_off_by_default_no_reuse_and_secret_redaction():
    config = yaml.safe_load((ROOT / "kaleido/config.yaml").read_text(encoding="utf-8"))
    assert config["ports"] == {"8098/tcp": None}
    assert config["options"]["mcp_enabled"] is False
    assert config["schema"]["mcp_read_token"] == "password"
    for disabled in (
        Options(),
        Options(mcp_read_token=KEY),
        Options(mcp_enabled="true", mcp_read_token=KEY),
        Options(mcp_enabled=True),
        Options(mcp_enabled=True, mcp_read_token=KEY[:25]),
        Options(mcp_enabled=True, mcp_read_token=KEY, prisma_token=KEY),
    ):
        with pytest.raises(ValueError):
            lan.diagnostic_app(disabled, RuntimeRef())
    settings = Options(
        mcp_enabled=True,
        mcp_read_token=KEY,
        postgres_host="db",
        prisma_url="http://fixture",
        ha_token=token_urlsafe(32),
        prisma_token=token_urlsafe(32),
        prisma_installation_id=token_urlsafe(32),
        postgres_password=token_urlsafe(32),
    )
    assert settings.connectors_configured()
    assert KEY not in repr(settings)
    assert KEY not in str(Redactor(settings.secrets()).clean("header " + KEY))


async def test_lan_listener_lifecycle_and_failures(monkeypatch, caplog):
    # Port zero asks the OS for an ephemeral test port.
    monkeypatch.setattr(lan, "PORT", 0)
    monkeypatch.setattr(lan, "BIND", "127.0.0.1")
    enabled = Options(mcp_enabled=True, mcp_read_token=KEY)
    async with lan.listener(None, RuntimeRef()) as state:
        assert state == "disabled"
    async with lan.listener(Options(mcp_enabled=True), RuntimeRef()) as state:
        assert state == "invalid_key"
    async with lan.listener(enabled, RuntimeRef()) as state:
        assert state == "listening"
    monkeypatch.setattr(lan.web.TCPSite, "start", AsyncMock(side_effect=OSError(KEY)))
    async with lan.listener(enabled, RuntimeRef()) as state:
        assert state == "bind_failed"
    assert KEY not in caplog.text


async def test_lan_socket_has_no_ingress_or_write_routes(diagnostics, monkeypatch):
    client, runtime = diagnostics
    for target in (
        "/",
        "/api/v1/status",
        "/health/live",
        "/api/v1/sending",
        "/api/v1/plugins/synthetic/active",
    ):
        assert (await client.get(target, headers=HEADERS)).status == 404
        assert (
            await client.put(target, headers=HEADERS, json={"enabled": True})
        ).status == 404
    assert (
        await client.post(MCP + "?key=unsupported", json=rpc("ping"), headers=HEADERS)
    ).status == 400
    bad_headers = {**HEADERS, "Authorization": "Bearer " + token_urlsafe(32)}
    assert (await client.post(MCP, json=rpc("ping"), headers=bad_headers)).status == 401
    duplicate = [*HEADERS.items(), ("Authorization", "Bearer " + token_urlsafe(32))]
    assert (await client.post(MCP, json=rpc("ping"), headers=duplicate)).status == 401
    assert (
        await client.post(MCP, json=rpc("ping"), headers={"X-Kaleido-Request": "1"})
    ).status == 401
    assert (
        await client.post(MCP, headers=HEADERS, json=rpc("ping", data="x" * 9000))
    ).status == 413
    assert (
        await client.post(MCP, headers=HEADERS, json=rpc("tools/list") | {"id": KEY})
    ).status == 400
    monkeypatch.setattr(lan, "local_peer", lambda request: False)
    assert (
        await client.post(
            MCP, json=rpc("ping"), headers={**HEADERS, "X-Forwarded-For": "127.0.0.1"}
        )
    ).status == 403
    runtime.store.journal.assert_not_awaited()


async def test_main_application_has_no_mcp_endpoint(monkeypatch, aiohttp_client):
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    app = host.app_for(Options(), ROOT)
    client = await aiohttp_client(app)
    assert app[host.STATUS]()["mcp_status"] == "disabled"
    for url in (MCP, "/api/v1/mcp"):
        response = await client.post(
            url, headers={**HEADERS, "X-Kaleido-Request": "1"}, json=rpc("ping")
        )
        assert response.status == 404


async def test_modern_per_request_metadata(diagnostics):
    client, _ = diagnostics
    protocol = "2026-07-28"
    meta = {
        "io.modelcontextprotocol/protocolVersion": protocol,
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    headers = {
        **HEADERS,
        "MCP-Protocol-Version": protocol,
        "Mcp-Method": "server/discover",
    }
    discovery = await client.post(
        MCP, headers=headers, json=rpc("server/discover", _meta=meta)
    )
    result = (await discovery.json())["result"]
    assert protocol in result["supportedVersions"] and result["cacheScope"] == "private"
    request = rpc("tools/call", _meta=meta, name="zustand", arguments={})
    wrong = await client.post(MCP, headers=headers, json=request)
    assert wrong.status == 400 and (await wrong.json())["error"]["code"] == -32020
    current = await client.post(
        MCP,
        headers={**headers, "Mcp-Method": "tools/call", "Mcp-Name": "zustand"},
        json=request,
    )
    result = (await current.json())["result"]
    assert (
        result["resultType"] == "complete"
        and result["structuredContent"]["sending"] is False
    )
    hidden = await client.post(
        MCP,
        headers={**headers, "Mcp-Method": "tools/call", "Mcp-Name": "konfiguration"},
        json=request,
    )
    assert hidden.status == 400


async def test_nested_private_evidence_is_never_exported(diagnostics):
    client, runtime = diagnostics
    runtime.store.journal.return_value = [
        row(
            "decision",
            inputs={
                "fixture": {
                    "value": {
                        "status": SENSITIVE,
                        "quality": SENSITIVE,
                        "since": SENSITIVE,
                    }
                }
            },
            feedback=[
                {
                    "correlation_id": CID,
                    "reason": SENSITIVE,
                    "execution": "sent",
                    "origin": "accepted",
                }
            ],
            observed_difference={"note": SENSITIVE},
            origin_evidence={"user": SENSITIVE},
        )
    ]
    evidence = await call(client, "uebersteuerungen", plugin="synthetic")
    assert evidence["entries"][0]["payload"]["feedback"] == [
        {"correlation_id": CID, "execution": "sent", "origin": "accepted"}
    ]
    inputs = await call(client, "eingaenge", correlation_id=CID)
    assert inputs["entries"][0]["payload"]["inputs"]["fixture"]["value"] == {}


async def test_mcp_light_write_obeys_permission_and_uses_its_reserved_event(
    diagnostics,
):
    client, runtime = diagnostics
    args = {
        "plugin": "synthetic",
        "epoch": "c" * 32,
        "request_id": "d" * 32,
        "resource": "fixture",
        "explicit_user_request": True,
        "on": True,
    }
    runtime.mcp_actions = False
    runtime.closing = False
    runtime.mcp_action_lock = asyncio.Lock()
    denied = await call(client, "licht_schalten", **args)
    assert denied["status"] == "abgelehnt"

    runtime.mcp_actions = True
    runtime.enabled = True
    runtime.publication = object()
    runtime.prisma_ready = lambda: True
    slot = runtime.slots["synthetic"]
    slot.status = "active"
    slot.evaluation_lock = asyncio.Lock()
    slot.intake = asyncio.Lock()
    slot.event_epoch = args["epoch"]
    slot.channels = {"fixture": object()}
    slot.effective = SimpleNamespace(resources={"fixture": ("light.turn_on",)})
    slot.events = []
    slot.sequence = 0
    slot.offer = lambda cause: None
    slot.plugin.manifest.events = {
        "mcp_manual_light": SimpleNamespace(
            prisma=None, payload_schema={"type": "object"}, ttl_seconds=15
        )
    }
    runtime._targets = lambda slot, publication: {"fixture": "light.fixture"}
    runtime._conflicts = lambda slot, entity: False
    runtime._permission = lambda owner, entity: {"permission": "missing"}
    runtime.store.event_status = AsyncMock(return_value=None)
    runtime.store.accept_event = AsyncMock(return_value=True)
    denied = await call(client, "licht_schalten", **args)
    assert denied["status"] == "abgelehnt"
    runtime.store.accept_event.assert_not_awaited()

    slot.uncertain.clear()
    runtime._permission = lambda owner, entity: {"permission": "granted"}

    async def accept(plugin, epoch, event):
        runtime.store.event_status.return_value = (event, "processed", CID)
        return True

    runtime.store.accept_event.side_effect = accept
    runtime.store.journal.return_value = [
        row(
            "feedback",
            actor="mcp",
            action_id="mcp_" + args["request_id"],
            execution="sent",
        )
    ]
    reply = await call(client, "licht_schalten", **args)
    assert reply["status"] == "gesendet"
    assert reply["journal_id"] == 25
    assert len(slot.events) == 1
    assert slot.events[0].kind == "mcp_manual_light"
    assert slot.events[0].payload == {"resource": "fixture", "on": True}
    assert (await call(client, "licht_schalten", **args))["journal_id"] == 25
    runtime.store.accept_event.assert_awaited_once()


async def test_mcp_why_shows_declared_explanations_and_declared_numeric_settings(
    diagnostics,
):
    client, runtime = diagnostics
    plugin = runtime.slots["synthetic"].plugin
    plugin.manifest.config_schema = {
        "properties": {
            "schedule": {"properties": {"seconds": {}, "installation_id": {}}}
        }
    }
    plugin.configuration["schedule"] = {
        "seconds": 12,
        "installation_id": 321,
        SENSITIVE: 7,
    }
    runtime.store.journal.return_value = [
        row(
            "decision",
            public_reasons=[
                {
                    "rule_id": "dark_gate",
                    "message": "Der Raum ist dunkel.",
                    "resources": ["fixture"],
                }
            ],
            result={
                "desired": {
                    "fixture": {"value": {"on": True, "brightness_percent": 65}}
                },
                "reasons": [{"rule_id": "dark_gate", "message": SENSITIVE}],
            },
        )
    ]
    reply = await call(client, "warum", resource="fixture")
    settings = await call(client, "konfiguration", plugin="synthetic")
    result = reply["decision"]["payload"]["result"]
    assert result["desired"]["fixture"]["value"] == {
        "on": True,
        "brightness_percent": 65,
    }
    assert result["explanations"][0]["message"] == "Der Raum ist dunkel."
    assert result["explanations"][0]["resources"] == ["fixture"]
    assert settings["plugins"]["synthetic"]["configuration"]["schedule"] == {
        "seconds": 12,
        "installation_id": "[REDACTED]",
    }
    assert SENSITIVE not in json.dumps([reply, settings])


def test_resource_reasons_are_closed_and_grouped():
    from types import SimpleNamespace

    from kaleido.core.runtime import public_reasons

    manifest = SimpleNamespace(mcp_reason_messages={"phase": ("Abend",)})
    approved = {"rule": "phase", "message": "Abend", "extra": "hidden"}
    reason = SimpleNamespace(
        rule_id="other",
        message="hidden",
        need={
            "resource_reasons": {
                "a": approved,
                "b": approved,
                "unknown": approved,
                "c": {"rule": "phase", "message": "hidden"},
                "d": [],
            }
        },
    )
    result = SimpleNamespace(reasons=[reason], desired=dict.fromkeys("abcd"))
    assert public_reasons(manifest, result) == [
        {"rule_id": "phase", "message": "Abend", "resources": ["a", "b"]}
    ]


def test_all_mcp_mutations_require_literal_boolean_consent():
    from pydantic import ValidationError

    changes = {**DASHBOARD_TOOLS, **SETTINGS_TOOLS, **LIGHT_TOOLS}
    for model, _, read_only in changes.values():
        if read_only:
            continue
        for invalid in (1, 1.0, "true", False, None):
            with pytest.raises(ValidationError) as error:
                model.model_validate({"explicit_user_request": invalid})
            assert any(
                item["loc"] == ("explicit_user_request",)
                for item in error.value.errors()
            )
