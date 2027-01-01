"""Package safety, in-place updates, legacy settings and rollback."""

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from aiohttp import web
from build_fixture import build
from test_e0 import EXAMPLE
from test_joint import database as database

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RuntimeRef
from kaleido.core.runtime import Runtime
from kaleido.host import manager as update_host
from kaleido.host import packages as update_packages
from kaleido.host.__main__ import load_plugins
from kaleido.host.manager import Manager, read_choices
from kaleido.host.options import Options, OwnerOption, PluginOption
from kaleido.host.packages import (
    FileIssue,
    GitHubRateLimit,
    inspect_package,
    latest,
    rate_limit_retry_at,
    scan,
    stage,
)


def test_partial_duplicate_and_unsafe_packages(tmp_path):
    path = tmp_path / "test.kaleido"
    build(path, "0.1.0", True)
    data = path.read_bytes()
    path.write_bytes(data[:55])
    assert scan(tmp_path) == ([], [FileIssue(path.name, "incomplete")])
    path.write_bytes(data)
    assert scan(tmp_path)[0][0].version == "0.1.0"
    for member in (
        "../escape",
        "a/b/../../../escape",
        "manifest.JSON",
        "/file",
        "C:/file",
    ):
        stream = io.BytesIO(data)
        with zipfile.ZipFile(stream, "a") as archive:
            archive.writestr(member, "x")
        with pytest.raises(ValueError):
            inspect_package(stream.getvalue(), None)


def test_release_requires_matching_asset_and_hash():
    repo = "Levtos/probe"
    asset = {"name": "probe.kaleido", "digest": "sha256:" + "a" * 64}
    releases = [{"tag_name": f"v0.1.0-beta.{n}", "assets": [asset]} for n in (10, 9)]
    assert latest(repo, "probe", releases).version == "0.1.0-beta.10"
    assert latest(repo, "other", releases) is None
    asset.pop("digest")
    assert latest(repo, "probe", releases) is None


def test_release_candidates_sort_after_beta_and_before_stable(tmp_path):
    repo = "Levtos/probe"
    asset = {"name": "probe.kaleido", "digest": "sha256:" + "a" * 64}
    releases = [
        {"tag_name": "v9.0.0-rc.1", "draft": True, "assets": [asset]},
        {"tag_name": "v9.0.0-dev.1", "assets": [asset]},
    ]
    for version in ("0.1.0-beta.13", "0.1.0-rc.1", "0.1.0-rc.2", "0.1.0"):
        releases.insert(1, {"tag_name": "v" + version, "assets": [asset]})
        assert latest(repo, "probe", releases).version == version
        path = tmp_path / (version + ".kaleido")
        build(path, version)
        data = path.read_bytes()
        package = inspect_package(data, path)
        assert package.version == version
        assert stage(tmp_path / "bundles", package, data).is_dir()


@pytest.fixture
def manager(tmp_path):
    manifest = SimpleNamespace(version="0.1.0-beta.13")
    slot = SimpleNamespace(plugin=SimpleNamespace(manifest=manifest))
    runtime = RuntimeRef(SimpleNamespace(slots={"probe": slot}))
    options = Options(
        plugin_directory=tmp_path / "installed",
        plugins=(
            PluginOption(
                id="probe",
                version=manifest.version,
                source="https://github.com/Levtos/probe",
            ),
        ),
    )
    instance = Manager(options, runtime, tmp_path / "inbox")
    instance.inbox.mkdir()
    return instance


async def test_catalog_names_unusable_files_and_ignores_old_or_equal(
    manager, aiohttp_client
):
    inbox = manager.inbox
    (inbox / "teilweise.kaleido").write_bytes(b"partial")
    build(inbox / "neuer-sdk.kaleido", "0.1.0-rc.1", sdk="9.0.0")
    build(inbox / "andere-quelle.kaleido", "0.1.0-rc.2", repository="Levtos/other")
    build(inbox / "alt.kaleido", "0.1.0-beta.12", sdk="9.0.0")
    build(inbox / "gleich.kaleido", "0.1.0-beta.13", repository="Levtos/other")
    build(inbox / "passend.kaleido", "0.1.0")
    app = web.Application()
    manager.routes(app)
    client = await aiohttp_client(app)
    response = await (await client.get("/api/v1/packages")).json()
    assert response["file_issues"] == [
        {"filename": "teilweise.kaleido", "reason": "incomplete"},
        {"filename": "andere-quelle.kaleido", "reason": "repository"},
        {"filename": "neuer-sdk.kaleido", "reason": "kaleido_version"},
    ]
    assert [(row["installed"], row["version"]) for row in response["items"]] == [
        ("0.1.0-beta.13", "0.1.0")
    ]


async def test_update_search_opens_only_when_stale_and_shares_inflight_checks(
    manager, monkeypatch, aiohttp_client
):
    clock = [1000]
    monkeypatch.setattr(update_host, "time", lambda: clock[0])
    entered, finish = asyncio.Event(), asyncio.Event()
    candidate = latest(
        "Levtos/probe",
        "probe",
        [
            {
                "tag_name": "v0.1.0-rc.1",
                "assets": [{"name": "probe.kaleido", "digest": "sha256:" + "a" * 64}],
            }
        ],
    )

    async def lookup(repo, name):
        entered.set()
        await finish.wait()
        return candidate

    published = AsyncMock(side_effect=lookup)
    monkeypatch.setattr(update_host, "published", published)
    app = web.Application()
    manager.routes(app)
    client = await aiohttp_client(app)
    path = "/api/v1/packages/check"

    initial = await (await client.get("/api/v1/packages")).json()
    assert initial["update_check"]["last_checked"] is None
    published.assert_not_called()
    automatic = asyncio.create_task(client.post(path + "?when=stale"))
    await asyncio.wait_for(entered.wait(), 1)
    pending = await (await client.get("/api/v1/packages")).json()
    assert pending["update_check"]["checking"]
    # Attach a second caller while the first is still waiting for GitHub.
    attached = asyncio.create_task(manager.check_updates())
    await asyncio.sleep(0)
    assert not attached.done()
    published.assert_awaited_once_with("Levtos/probe", "probe")
    finish.set()
    result = await (await automatic).json()
    await attached
    assert result["update_check"] == {
        "checking": False,
        "last_checked": 1000,
        "error": None,
        "retry_at": None,
    }
    assert result["items"][0]["installed"] == "0.1.0-beta.13"
    assert result["items"][0]["version"] == "0.1.0-rc.1"
    clock[0] = 1060
    assert (await client.post(path + "?when=stale")).ok
    assert (await client.get("/api/v1/packages")).ok
    published.assert_awaited_once()
    clock[0] = 1061
    assert (await client.post(path + "?when=stale")).ok
    assert (await client.post(path + "?when=now")).ok
    assert published.await_count == 3


@pytest.mark.parametrize(
    ("failure", "reason", "retry"),
    [
        (GitHubRateLimit(1360), "rate_limit", 1360),
        (GitHubRateLimit(None), "rate_limit", 1060),
        (TimeoutError(), "unavailable", 1060),
    ],
)
async def test_failed_search_keeps_offers_and_waits(
    manager, monkeypatch, failure, reason, retry
):
    clock = [1000]
    monkeypatch.setattr(update_host, "time", lambda: clock[0])
    candidate = latest(
        "Levtos/probe",
        "probe",
        [
            {
                "tag_name": "v0.1.0-rc.1",
                "assets": [{"name": "probe.kaleido", "digest": "sha256:" + "a" * 64}],
            }
        ],
    )
    manager.remote["probe"] = candidate
    published = AsyncMock(side_effect=[failure, None])
    monkeypatch.setattr(update_host, "published", published)
    await manager.check_updates()
    assert manager.remote == {"probe": candidate}
    assert (manager.update_error, manager.retry_at) == (reason, retry)
    clock[0] = retry - 1
    await manager.check_updates()
    published.assert_awaited_once()
    clock[0] = retry
    await manager.check_updates()
    assert (manager.remote, manager.update_error, manager.retry_at) == ({}, None, None)


async def test_background_search_starts_immediately_and_repeats(manager, monkeypatch):
    assert update_host.UPDATE_INTERVAL == 600
    monkeypatch.setattr(update_host, "UPDATE_INTERVAL", 0.001)
    second = asyncio.Event()
    calls = 0

    async def lookup(repo, name):
        nonlocal calls
        calls += 1
        if calls == 2:
            second.set()

    monkeypatch.setattr(update_host, "published", lookup)
    runner = asyncio.create_task(manager.updates())
    try:
        await asyncio.wait_for(second.wait(), 2)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert not manager.checking


@pytest.mark.parametrize(
    ("headers", "deadline"),
    [
        ({"Retry-After": "120", "X-RateLimit-Remaining": "3"}, 1120),
        ({"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1300"}, 1300),
        ({"Retry-After": "120", "X-RateLimit-Reset": "1300"}, 1300),
        ({"Retry-After": "Thu, 01 Jan 1970 00:20:00 GMT"}, 1200),
        ({"Retry-After": "invalid", "X-RateLimit-Reset": "999"}, None),
    ],
)
def test_github_rate_limit_headers(headers, deadline):
    assert rate_limit_retry_at(headers, 1000) == deadline


@pytest.mark.parametrize("status", [403, 429])
async def test_github_rate_limit_stops_before_reading_releases(monkeypatch, status):
    session = MagicMock()
    session.__aenter__.return_value = session
    response = session.get.return_value.__aenter__.return_value
    response.status = status
    response.headers = {"Retry-After": "120"}
    monkeypatch.setattr(update_packages.aiohttp, "ClientSession", lambda **_: session)
    monkeypatch.setattr(update_packages, "time", lambda: 1000)
    with pytest.raises(GitHubRateLimit) as error:
        await update_packages.published("Levtos/probe", "probe")
    assert error.value.retry_at == 1120
    response.json.assert_not_called()


async def test_old_configuration_and_authority_survive_update_and_restart(
    database, tmp_path
):
    import shutil

    name = "probe_" + uuid4().hex[:12]
    legacy = shutil.copytree(EXAMPLE, tmp_path / "legacy")
    file = legacy / "manifest.json"
    file.write_text(json.dumps(json.loads(file.read_bytes()) | {"id": name}))
    options = Options(
        plugin_directory=tmp_path / "installed",
        plugins=(
            PluginOption(
                id=name,
                version="0.1.0",
                source=str(legacy),
                configuration='{"invert":true}',
            ),
        ),
        authority=(
            OwnerOption(entity="switch.example", owner="kaleido:" + name, only_on=True),
        ),
    )
    ha = HomeAssistantSocket("", "", None)
    current = Runtime(
        database,
        ha,
        PrismaResolver(),
        lambda: False,
        options.ownership(),
        settings=database,
    )
    manager = Manager(options, RuntimeRef(current), tmp_path / "inbox")
    manager.inbox.mkdir()

    def failed(reason):
        raise AssertionError(reason)

    await load_plugins(current, database, manager.directory, manager.specs(), failed)
    path = manager.inbox / "update.kaleido"
    build(path, "0.1.1", name=name)
    await manager.refresh()
    assert current.slots[name].plugin.manifest.version == "0.1.0"
    await manager.apply(current, manager.offers[name])
    assert current.slots[name].plugin.configuration["invert"] is True
    build(path, "0.1.2", True, name)
    await manager.refresh()
    candidate = manager.offers[name]
    path.write_bytes(b"partial")
    with pytest.raises(Exception, match="zip file"):
        await manager.apply(current, candidate)
    build(path, "0.1.2", True, name)
    await manager.refresh()
    from kaleido.core.work_process import WorkerError

    with pytest.raises(WorkerError):
        await manager.apply(current, manager.offers[name])
    assert current.slots[name].plugin.manifest.version == "0.1.1"
    await current.close()
    restored = Runtime(
        database,
        ha,
        PrismaResolver(),
        lambda: False,
        options.ownership(),
        settings=database,
    )
    second = Manager(options, RuntimeRef(restored), tmp_path / "inbox")
    second.choices = read_choices(second.path)
    assert second.effective(second.choices).ownership() == options.ownership()
    await load_plugins(restored, database, manager.directory, second.specs(), failed)
    assert restored.slots[name].plugin.manifest.version == "0.1.1"
    assert restored.slots[name].plugin.configuration["invert"] is True
    await restored.close()


async def test_real_start_failed_after_probe_persists_rollback(
    database, tmp_path, monkeypatch
):
    from test_e0 import publication, until

    from kaleido.core.work_process import Worker

    name = "probe_" + uuid4().hex[:12]
    options = Options(plugin_directory=tmp_path / "installed")
    ha = HomeAssistantSocket("", "", None)
    current = Runtime(
        database,
        ha,
        PrismaResolver(),
        lambda: True,
        options.ownership(),
        settings=database,
    )
    manager = Manager(options, RuntimeRef(current), tmp_path / "inbox")
    manager.inbox.mkdir()
    path = manager.inbox / "update.kaleido"
    build(path, "0.1.0", name=name)
    await manager.loaded(current)
    await manager.refresh()
    await manager.apply(current, manager.offers[name])
    current.update(publication())
    await current.set_active(name, True)
    await until(current.slots[name].started.is_set)
    build(path, "0.1.1", name=name)
    await manager.refresh()
    calls = 0
    original = Worker.ready

    async def fail_second_start(worker):
        nonlocal calls
        calls += 1
        await original(worker)
        if calls == 2:
            raise OSError("Startup interrupted after probe")

    monkeypatch.setattr(Worker, "ready", fail_second_start)
    try:
        with pytest.raises(ValueError, match="Previous version restored"):
            await manager.apply(current, manager.offers[name])
        assert calls == 3
        assert current.slots[name].plugin.manifest.version == "0.1.0"
        assert current.slots[name].worker.alive
        assert manager.choices.restored[name] == "0.1.0"
        restarted = Manager(options, RuntimeRef(), manager.inbox)
        restarted.choices = read_choices(restarted.path)
        assert restarted.specs()[0].version == "0.1.0"
        assert await database.active(name)
    finally:
        await current.close()


async def test_database_wizard_and_no_implicit_access(
    tmp_path, aiohttp_client, monkeypatch
):
    import os
    from urllib.parse import urlsplit

    from test_e0 import ROOT, until

    from kaleido.host import __main__ as host

    dsn = urlsplit(os.environ["KALEIDO_TEST_DATABASE"])
    options = Options(plugin_directory=tmp_path / "plugins")
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    app = host.app_for(options, ROOT, inbox=tmp_path / "inbox")
    client = await aiohttp_client(app)
    path = "/api/v1/database"
    headers = {"X-Kaleido-Request": "1"}
    data = dict(
        host=dsn.hostname,
        port=dsn.port,
        database=dsn.path[1:],
        user=dsn.username,
        password=dsn.password or uuid4().hex,
        tls=False,
        save=False,
    )
    assert (await client.put(path, json=data)).status == 403
    assert (await client.get(path)).status == 405
    response = await client.put(path, json=data, headers=headers)
    assert await response.json() == {"connected": True}
    assert not (options.plugin_directory / "connection.json").exists()
    data["save"] = True
    assert (await client.put(path, json=data, headers=headers)).status == 200
    await until(lambda: app[host.RUNTIME].instance is not None)
    status = await (await client.get("/api/v1/status")).json()
    assert status["database"] and not status["sending"] and not status["prisma"]
    assert data["password"] not in json.dumps(status)
    assert (await client.put(path, json=data, headers=headers)).status == 409
    assert (await client.get("/api/v1/plugins")).status == 200


def test_plugin_minimum_host_version_is_checked_before_install(tmp_path, monkeypatch):
    from kaleido.core import plugins

    initial = tmp_path / "source.kaleido"
    build(initial, "0.1.0")
    output = io.BytesIO()
    with zipfile.ZipFile(initial) as source, zipfile.ZipFile(output, "w") as archive:
        for name in source.namelist():
            data = source.read(name)
            if name == "manifest.json":
                manifest = json.loads(data)
                manifest["minimum_kaleido_version"] = "0.2.0-beta.1"
                data = json.dumps(manifest).encode()
            archive.writestr(name, data)
    data = output.getvalue()
    package = inspect_package(data, initial)
    monkeypatch.setattr(plugins, "VERSION", "0.1.0-beta.22")
    with pytest.raises(ValueError, match="Plugin requires Kaleido 0.2.0-beta.1"):
        stage(tmp_path / "old", package, data)
    monkeypatch.setattr(plugins, "VERSION", "0.2.0-beta.1")
    assert stage(tmp_path / "upgraded", package, data).is_dir()
