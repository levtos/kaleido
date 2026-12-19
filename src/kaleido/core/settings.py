"""Public plugin parameters. Connector credentials live exclusively in the host."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator

from kaleido_sdk import Document, Manifest, selections

MAX_SETTINGS_BYTES = 48 * 1024


class SettingsConflict(ValueError):
    """The client no longer has the latest saved configuration."""


def _check_references(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"$ref", "$dynamicRef", "$recursiveRef"} and (
                not isinstance(child, str) or not child.startswith("#/")
            ):
                raise ValueError("Only local schema pointers are supported")
            _check_references(child)
    elif isinstance(value, list):
        for child in value:
            _check_references(child)


def configuration_for(
    manifest: Manifest, configuration: Document, *, schema_version: int
) -> Document:
    """Import an older compatible schema only when today's validator accepts it."""
    if (
        type(schema_version) is not int
        or not 1 <= schema_version <= manifest.config_revision
    ):
        raise ValueError("Incompatible configuration schema")
    schema = manifest.config_schema
    _check_references(schema)
    validator = Draft202012Validator(schema)
    validator.check_schema(schema)
    result = deepcopy(configuration)
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for key, descriptor in properties.items():
            if isinstance(descriptor, dict) and "default" in descriptor:
                result.setdefault(key, deepcopy(descriptor["default"]))
    if (
        len(json.dumps(result, allow_nan=False, ensure_ascii=False).encode())
        > MAX_SETTINGS_BYTES
    ):
        raise ValueError("Configuration is too large")
    if not validator.is_valid(result):
        raise ValueError("Invalid plugin configuration")
    selections(manifest, result)
    for spec in manifest.events.values():
        _check_references(spec.payload_schema)
        if (
            spec.payload_schema.get("type") != "object"
            or spec.payload_schema.get("additionalProperties") is not False
        ):
            raise ValueError("Closed event schema required")
        Draft202012Validator.check_schema(spec.payload_schema)
    return result
