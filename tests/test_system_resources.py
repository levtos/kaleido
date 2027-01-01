from pathlib import Path

from kaleido.api.system_resources import Resources


def test_resources_measure_deltas_and_available_memory(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    stats = proc / "stat"
    stats.write_text("cpu  50 0 25 25 0 0 0 0 1000 1000\n")
    (proc / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 650 kB\n")
    metrics = Resources(tmp_path, proc)
    first = metrics.sample()
    assert first["cpu"] is None
    assert first["memory"] == 35
    assert first["total"] and first["free"] is not None
    stats.write_text("cpu  60 0 35 40 5 0 0 0 2000 2000\n")
    assert metrics.sample()["cpu"] == 50
    stats.unlink()
    assert metrics.sample()["cpu"] is None
