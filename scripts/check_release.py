"""Check the coordinated beta version before the manual image push."""

import json
import re
import sys
import tomllib
from pathlib import Path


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


if __name__ == "__main__":
    validate(Path.cwd(), sys.argv[1], Path(sys.argv[2]).read_text("utf-8").splitlines())
