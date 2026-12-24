"""Two different configured plugins, each with its own code, state and worker."""

import ast
import json
import shutil
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_e0 import Memory, add_plugin, publication, start_ha, stop, until

from kaleido.adapters.postgres import migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install, mark_working, previous
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido_sdk import SDK_VERSION, Manifest
from kaleido_sdk.testing import published
from kaleido_timer_probe import evaluate

ROOT = Path(__file__).parents[1]
PROBE = ROOT / "examples/plugin-timer-probe"


@pytest.mark.parametrize("directory", [PROBE, ROOT / "examples/plugin-synthetic"])
def test_reference_packages_are_self_contained(directory):
    project = tomllib.loads((directory / "pyproject.toml").read_text())["project"]
    payload = (directory / "manifest.json").read_bytes()
    schema = Manifest.model_json_schema()
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(json.loads(payload))
    manifest = Manifest.model_validate_json(payload)
    assert manifest.version == project["version"]
    assert project["dependencies"] == [f"kaleido-sdk=={SDK_VERSION}"]
    module = manifest.entrypoint.split(":")[0]
    assert (directory / "src" / module / "__init__.py").is_file()
    for path in (directory / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imports = [node.module]
            else:
                continue
            assert all(
                name.split(".")[0] in sys.stdlib_module_names | {"kaleido_sdk", module}
                for name in imports
            )
    if manifest.view:
        version = json.loads(
            (ROOT / "packages/design-system/package.json").read_bytes()
        )["version"]
        assert manifest.view.design_system_version == version
        assert (directory / "ui" / manifest.view.entrypoint).is_file()


@pytest.mark.parametrize(
    ("declared", "pinned", "fits"),
    [
        ("0.2.0", "0.2.0", True),
        ("0.3.0", "0.3.0", True),
        ("0.2.0", "0.3.0", False),
        ("0.3.0", "0.2.0", False),
    ],
)
def test_plugins_for_older_sdks_still_install(tmp_path, declared, pinned, fits):
    source = shutil.copytree(PROBE, tmp_path / "source")
    file = source / "manifest.json"
    changed = json.loads(file.read_bytes()) | {"sdk_version": declared}
    file.write_text(json.dumps(changed), encoding="utf-8")
    project = source / "pyproject.toml"
    project.write_text(
        project.read_text().replace(
            f"kaleido-sdk=={SDK_VERSION}", f"kaleido-sdk=={pinned}"
        ),
        encoding="utf-8",
    )
    spec = PluginSpec("timer_probe", str(source), "0.1.0", {})
    if fits:
        assert install(tmp_path / "installed", spec).manifest.sdk_version == declared
    else:
        with pytest.raises(ValueError, match="Conflicting dependency"):
            install(tmp_path / "installed", spec)


async def test_cached_reference_plugin_and_fallback_survive_a_bad_update(
    tmp_path, monkeypatch
):
    source = tmp_path / "source"
    root = tmp_path / "installed"
    shutil.copytree(PROBE, source)
    spec = PluginSpec("timer_probe", str(source), "0.1.0", {}, memory_limit_mib=144)
    original = install(root, spec)
    mark_working(original)

    # A missing repository must not cause another installation of a known version.
    source.rename(tmp_path / "offline")
    assert install(root, spec).directory == original.directory
    (tmp_path / "offline").rename(source)

    upgrade = PluginSpec("timer_probe", str(source), "0.2.0", {}, memory_limit_mib=144)
    file = source / "manifest.json"
    changed = json.loads(file.read_bytes())
    changed.update(version="0.2.0", sdk_version="9.0.0")
    file.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError):
        install(root, upgrade)
    assert not (root / spec.id / upgrade.version).exists()
    assert previous(root, upgrade) == original

    changed["sdk_version"] = SDK_VERSION
    file.write_text(json.dumps(changed), encoding="utf-8")
    project = source / "pyproject.toml"
    project.write_text(
        project.read_text().replace('version = "0.1.0"', 'version = "0.2.0"'),
        encoding="utf-8",
    )
    candidate = install(root, upgrade)
    assert candidate.directory != original.directory
    assert candidate.manifest.version == upgrade.version
    assert previous(root, upgrade) == original
    assert original.memory_limit_mib == candidate.memory_limit_mib == 144

    workers = []
    real_worker = host.Worker

    def record_probe(directory, entrypoint, **kwargs):
        workers.append(kwargs["memory_limit_mib"])
        return real_worker(directory, entrypoint, **kwargs)

    monkeypatch.setattr(host, "Worker", record_probe)
    memory = Memory()
    runtime = Runtime(memory, None, PrismaResolver(), lambda: False, Authority())
    await host.load_plugins(runtime, memory, root, [upgrade], pytest.fail)
    assert workers == [144]
    assert runtime.slots[upgrade.id].plugin == candidate

    mark_working(candidate)
    assert previous(root, spec) == candidate


def test_timer_plugin_preserves_start_across_restart_and_resets_on_falling_edge():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    delay = timedelta(seconds=5)
    signal = {"fixture.kaleido": {"requested": published(True)}}
    waiting = evaluate(signal, {}, {}, now, ())
    assert waiting.due_at == now + delay
    assert evaluate(signal, {"delay_seconds": 5.0}, {}, now, ()) == waiting
    recovered = evaluate(
        signal, {}, json.loads(json.dumps(waiting.state)), now + delay, ()
    )
    assert recovered.state["phase"] == "elapsed"
    assert recovered.due_at is None
    assert not recovered.desired and not recovered.once
    reset = evaluate(
        {"fixture.kaleido": {"requested": published(False)}},
        {},
        recovered.state,
        now + delay,
        (),
    )
    assert not reset.state and reset.due_at is None


async def test_second_plugin_install_timer_and_removal_do_not_affect_switch(
    aiohttp_server, tmp_path
):
    fake, ha, task = await start_ha(aiohttp_server)
    memory = Memory()
    runtime = Runtime(memory, ha, PrismaResolver(), lambda: True, Authority({}))
    try:
        switch = await add_plugin(runtime, tmp_path)
        spec = PluginSpec("timer_probe", str(PROBE), "0.1.0", {"delay_seconds": 1})
        plugin = install(tmp_path, spec)
        assert plugin.manifest.producer_id != switch.plugin.manifest.producer_id
        assert not plugin.manifest.resources
        assert (plugin.directory / "ui/view.mjs").is_file()
        await runtime.add(plugin, migrations_from(plugin.directory / "migrations"))
        probe = runtime.slots["timer_probe"]
        runtime.update(publication(requested=True, actual=True))
        assert not switch.task and not probe.task
        await runtime.set_active("synthetic", True)
        await runtime.set_active("timer_probe", True)
        await until(lambda: switch.state.get("last_requested") is True)
        await until(lambda: probe.state.get("phase") == "elapsed")
        assert switch.worker and probe.worker
        assert switch.worker.process.pid != probe.worker.process.pid
        assert not switch.faults and not probe.faults
        causes = [
            row["payload"]["cause"]
            for row in memory.rows
            if row["kind"] == "decision" and row["plugin"] == "timer_probe"
        ]
        assert causes == ["activation", "deadline"]
        worker = switch.worker
        await runtime.remove("timer_probe")
        assert list(runtime.slots) == ["synthetic"]
        assert not probe.worker
        runtime.update(publication(2, requested=False))
        await until(lambda: switch.state.get("last_requested") is False)
        assert switch.worker is worker and worker.alive
        assert not fake.calls
    finally:
        await runtime.close()
        await stop(task)
