"""Check the coordinated beta version before the manual image push."""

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
    match = re.fullmatch(r"0\.1\.0-beta\.([1-9][0-9]*)", version)
    if not match or int(match[1]) <= 4 or version in tags:
        raise ValueError("Expected a fresh beta tag after beta 4")
    python_version = f"0.1.0b{match[1]}"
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


if __name__ == "__main__":
    validate(Path.cwd(), sys.argv[1], Path(sys.argv[2]).read_text("utf-8").splitlines())
