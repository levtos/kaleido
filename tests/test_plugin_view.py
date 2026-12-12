"""The manifest declares an asset name, never a URL or an arbitrary path."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from kaleido_sdk import Manifest, PluginView

EXAMPLE = Path(__file__).parents[1] / "examples/plugin-synthetic/manifest.json"
VIEW = {
    "entrypoint": "view.mjs",
    "design_system_version": "0.2.0",
    "title": "Zeitprüfung",
}


def test_view_is_optional_and_roundtrips_with_its_manifest():
    existing = Manifest.model_validate_json(EXAMPLE.read_bytes())
    assert existing.view is None
    with_view = Manifest.model_validate({**existing.model_dump(), "view": VIEW})
    assert with_view.view == PluginView.model_validate(VIEW)
    assert Manifest.model_validate_json(with_view.model_dump_json()) == with_view


@pytest.mark.parametrize(
    "change",
    [
        {"entrypoint": asset}
        for asset in (
            "",
            "../view.mjs",
            "/view.mjs",
            r"ui\view.mjs",
            "x%2fview.mjs",
            "https://example.invalid/view.mjs",
            "view.mjs#entry",
            "view.mjs?ref",
            "view.js",
            "x" * 125 + ".mjs",
        )
    ]
    + [
        {"design_system_version": "^0.2.0"},
        {"design_system_version": "latest"},
        {"title": "  "},
        {"title": "a\nb"},
        {"title": "x" * 81},
        {"script": "extra"},
    ],
)
def test_invalid_view_is_rejected(change):
    with pytest.raises(ValidationError):
        PluginView.model_validate({**VIEW, **change})
