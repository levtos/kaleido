"""Package safety, in-place updates, legacy settings and rollback."""

import io
import json
import zipfile
from uuid import uuid4

import pytest
from build_fixture import build
from test_e0 import EXAMPLE
from test_joint import database as database

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.prisma import PrismaResolver
from kaleido.api.http import RuntimeRef
from kaleido.core.runtime import Runtime
from kaleido.host.__main__ import load_plugins
from kaleido.host.manager import Manager, read_choices
from kaleido.host.options import Options, OwnerOption, PluginOption
from kaleido.host.packages import inspect_package, latest, scan


def test_partial_duplicate_and_unsafe_packages(tmp_path):
    path = tmp_path / "test.kaleido"
    build(path, "0.1.0", True)
    data = path.read_bytes()
    path.write_bytes(data[:55])
    assert scan(tmp_path) == ([], 1)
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
