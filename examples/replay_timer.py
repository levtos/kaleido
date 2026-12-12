"""Offline SDK smoke test. Run with only the SDK and the probe installed."""

from pathlib import Path

from kaleido_sdk import Manifest
from kaleido_sdk.replay import Scenario, replay
from kaleido_timer_probe import evaluate

PROBE = Path(__file__).parent / "plugin-timer-probe"


def main() -> None:
    manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
    case = Scenario.model_validate_json((PROBE / "replay.json").read_bytes())
    results = replay(evaluate, case.frames, case.starting_state, manifest=manifest)
    for frame, result in zip(case.frames, results, strict=True):
        print(frame.now.isoformat(), result.reasons[0].rule_id)


if __name__ == "__main__":
    main()
