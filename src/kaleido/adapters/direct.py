"""Transport permissions, never a device-state or policy engine."""

import math
import re
from typing import Any

from kaleido_sdk import Action


def permitted(action: Action, entity: str | None) -> bool:
    if action.service_only or not entity:
        return False
    domain = entity.partition(".")[0]
    if domain not in {"switch", "light"} or action.service not in {
        f"{domain}.turn_on",
        f"{domain}.turn_off",
    }:
        return False
    data = action.data
    if not data:
        return True
    if domain != "light":
        return False
    keys = {"transition"}
    if action.service == "light.turn_on":
        keys.update(("brightness", "color_temp_kelvin", "xy_color"))
    if data.keys() - keys or ("color_temp_kelvin" in data and "xy_color" in data):
        return False
    for key, value in data.items():
        if key == "xy_color":
            if (
                not isinstance(value, list)
                or len(value) != 2
                or not all(
                    isinstance(x, (float, int))
                    and not isinstance(x, bool)
                    and 0 <= x <= 1
                    for x in value
                )
            ):
                return False
        elif key == "transition":
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value < 0
                or (isinstance(value, float) and not math.isfinite(value))
            ):
                return False
        elif (
            type(value) is not int
            or value <= 0
            or (key == "brightness" and value > 255)
        ):
            return False
    return True


def rejection(
    entity: str,
    pin: str,
    entry: dict[str, Any],
    device: dict[str, Any],
    state: dict[str, Any],
) -> str | None:
    platform = entry.get("platform")
    if platform in ("switch_as_x", "template"):
        return "Umleitung. Binde den zugrunde liegenden Einzelkanal."
    if platform == "group" or "entity_id" in (state.get("attributes") or {}):
        return "Gruppen sind keine direkten Einzelkanäle."
    if (
        platform not in ("mqtt", "shelly", "esphome")
        or entry.get("entity_id") != entity
        or entry.get("id") != pin
        or not pin
        or not entry.get("unique_id")
        or entry.get("disabled_by") is not None
        or not entry.get("device_id")
        or device.get("id") != entry["device_id"]
        or device.get("disabled_by") is not None
        or state.get("state") not in ("on", "off")
        or entity.partition(".")[0] not in ("light", "switch")
    ):
        return "Identität oder Verfügbarkeit des Einzelkanals ist ungeklärt."
    identifiers = [
        item[1]
        for item in device.get("identifiers", [])
        if isinstance(item, (list, tuple))
        and len(item) == 2
        and item[0] == platform
        and isinstance(item[1], str)
        and item[1]
    ]
    if not identifiers:
        return "Gerät und Plattform stimmen nicht überein."
    # A Zigbee group may have a registry device of its own. Require an IEEE device ID.
    if platform == "mqtt" and not any(
        re.fullmatch(r"zigbee2mqtt_0x[0-9a-fA-F]{16}", key) for key in identifiers
    ):
        return "Kein bestätigtes Zigbee-Einzelgerät. MQTT-Gruppen bleiben gesperrt."
    return None
