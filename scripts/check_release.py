"""Validate the coordinated version before publishing the image."""

import json
import re
import sys
import tomllib
from pathlib import Path


def _sections(path):
    """The released sections of a changelog, headed by their version."""
    parts = path.read_text("utf-8").split("\n## ")[1:]
    return [part.strip() for part in parts]


def check_app_folder(root):
    """Home Assistant reads only kaleido/, so that folder has to keep up."""
    folder = root / "kaleido"
    if not all((folder / n).is_file() for n in ("DOCS.md", "icon.png", "logo.png")):
        raise ValueError("App folder is missing documentation or images")
    config = (folder / "config.yaml").read_text("utf-8")
    (version,) = re.findall(r"^version: *(\S+) *$", config, re.MULTILINE)
    log = folder / "CHANGELOG.md"
    released = _sections(log) if log.is_file() else []
    if not released or released[0].splitlines()[0] != version:
        raise ValueError("App changelog is missing or outdated")
    main = [s for s in _sections(root / "CHANGELOG.md") if s.splitlines()[0] == version]
    if (
        main != released[:1]
        or not released[0][len(version) :].strip()
        or any(s.splitlines()[0] == "Unveröffentlicht" for s in released)
    ):
        raise ValueError("App changelog differs from the main changelog")
    return version


def validate(root, version, tags):
    number = r"(?:0|[1-9][0-9]*)"
    match = re.fullmatch(
        rf"({number}\.{number}\.{number})(?:-(beta|rc)\.([1-9][0-9]*))?", version
    )
    if not match:
        raise ValueError("Expected X.Y.Z, X.Y.Z-beta.N or X.Y.Z-rc.N")
    base, channel, sequence = match.groups()
    if channel == "beta" and base == "0.1.0" and int(sequence) <= 4:
        raise ValueError("Expected a fresh beta tag after beta 4")
    if version in tags:
        raise ValueError("Expected a fresh release tag")
    python_version = base
    if channel:
        python_version += {"beta": "b", "rc": "rc"}[channel] + sequence
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))
    locked = tomllib.loads((root / "uv.lock").read_text("utf-8"))
    (app,) = [p for p in locked["package"] if p["name"] == "kaleido"]
    if (
        project["project"]["version"] != python_version
        or app["version"] != python_version
    ):
        raise ValueError("Python project or lock does not match app version")
    frontend = root / "frontend"
    package = json.loads((frontend / "package.json").read_bytes())
    lock = json.loads((frontend / "package-lock.json").read_bytes())
    if any(p["version"] != version for p in (package, lock, lock["packages"][""])):
        raise ValueError("Frontend or lock does not match app version")
    changes = (root / "CHANGELOG.md").read_text("utf-8").split("\n## ")
    published = [c for c in changes[1:] if c.splitlines()[0] != "Unveröffentlicht"]
    if (
        not published
        or not published[0].startswith(version + "\n")
        or not published[0][len(version) :].strip()
    ):
        raise ValueError("New release notes missing")
    if check_app_folder(root) != version:
        raise ValueError("App configuration does not match app version")
    return "prerelease" if channel else "stable"


if __name__ == "__main__":
    print(
        validate(
            Path.cwd(), sys.argv[1], Path(sys.argv[2]).read_text("utf-8").splitlines()
        )
    )
