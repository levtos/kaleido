import pytest

from kaleido.adapters.direct import permitted, rejection
from kaleido_sdk import Action


@pytest.mark.parametrize(
    "platform,domain,ok",
    [
        ("mqtt", "light", True),
        ("shelly", "switch", True),
        ("esphome", "light", True),
        ("switch_as_x", "light", False),
        ("template", "switch", False),
        ("group", "light", False),
    ],
)
def test_channel(platform, domain, ok):
    name = f"{domain}.fixture"
    entry = dict(
        id="channel",
        unique_id="unique",
        device_id="shared",
        entity_id=name,
        platform=platform,
    )
    device = dict(
        id="shared", identifiers=[[platform, "zigbee2mqtt_0x0000000000000001"]]
    )
    assert (rejection(name, "channel", entry, device, {"state": "on"}) is None) == ok
    assert rejection(
        name,
        "channel",
        entry,
        device,
        {"state": "off", "attributes": {"entity_id": []}},
    )
    assert rejection(name, "changed", entry, device, {"state": "on"})
    if platform == "mqtt":
        device["identifiers"] = [["mqtt", "zigbee2mqtt_group_1"]]
        assert rejection(name, "channel", entry, device, {"state": "on"})


@pytest.mark.parametrize(
    "data",
    [
        dict(brightness=True),
        dict(brightness=0),
        dict(brightness=256),
        dict(entity_id="other"),
        dict(transition=-1),
        dict(xy_color=[1]),
        dict(xy_color=[0, 1], color_temp_kelvin=3000),
        dict(target={}),
    ],
)
def test_parameters(data):
    assert not permitted(Action(service="light.turn_on", data=data), "light.fixture")
    assert permitted(
        Action(
            service="light.turn_on",
            data={"brightness": 255, "color_temp_kelvin": 3000, "transition": 0.2},
        ),
        "light.fixture",
    )
    assert permitted(
        Action(service="light.turn_off", data={"transition": 1}), "light.fixture"
    )
    assert not permitted(
        Action(service="switch.turn_on", data={"brightness": 1}), "switch.fixture"
    )
