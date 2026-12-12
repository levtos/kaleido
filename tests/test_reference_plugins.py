"""Two different configured plugins, each with its own code, state and worker."""

import ast
import json
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_e0 import Memory, add_plugin, publication, start_ha, stop, until

from kaleido.adapters.postgres import migrations_from
from kaleido.adapters.prisma import PrismaResolver
from kaleido.core.authority import Authority
from kaleido.core.plugins import PluginSpec, install
from kaleido.core.runtime import Runtime
from kaleido_sdk import SDK_VERSION, Manifest
from kaleido_sdk.testing import published
from kaleido_timer_probe import evaluate

ROOT = Path(__file__).parents[1]
PROBE = ROOT / "examples/plugin-timer-probe"


@pytest.mark.parametrize("directory", [PROBE, ROOT / "examples/plugin-synthetic"])
def test_reference_packages_are_self_contained(directory):
    project = tomllib.loads((directory / "pyproject.toml").read_text())["project"]
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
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


def test_timer_plugin_preserves_start_across_restart_and_resets_on_falling_edge():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    delay = timedelta(seconds=5)
    signal = {"fixture.kaleido": {"requested": published(True)}}
    waiting = evaluate(signal, {}, {}, now, ())
    assert waiting.due_at == now + delay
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
