import pytest
from pydantic import ValidationError

from kaleido.core.dashboard import Dashboard


def tile():
    return {
        "id": "sample",
        "source": "plugin:sample/overview",
        "display": "status",
        "desktop": {"x": 8, "y": 2, "w": 4, "h": 3},
        "mobile": {"x": 0, "y": 0, "w": 4, "h": 2},
    }


def test_dashboard_has_independent_layouts():
    config = Dashboard.model_validate({"tiles": [tile()]})
    assert config.tiles[0].desktop.x == 8
    assert config.tiles[0].mobile.x == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"tiles": [tile(), tile()]},
        {"tiles": [{**tile(), "mobile": {"x": 1, "y": 0, "w": 4, "h": 2}}]},
        {"tiles": [{**tile(), "desktop": {"x": 9, "y": 0, "w": 4, "h": 2}}]},
        {"tiles": [{**tile(), "source": "https://example.invalid/?access=invalid"}]},
        {"tiles": [{**tile(), "action": "switch.turn_off"}]},
    ],
)
def test_invalid_dashboard_is_rejected(invalid):
    with pytest.raises(ValidationError):
        Dashboard.model_validate(invalid)
