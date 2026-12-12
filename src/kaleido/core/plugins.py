from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from kaleido.core.worker_memory import DEFAULT_MEMORY_MIB
from kaleido_sdk import SDK_VERSION, Document, Manifest


@dataclass(frozen=True)
class PluginSpec:
    id: str
    source: str
    version: str
    configuration: Document
    memory_limit_mib: int = DEFAULT_MEMORY_MIB


@dataclass(frozen=True)
class Plugin:
    manifest: Manifest
    directory: Path
    configuration: Document
    memory_limit_mib: int = DEFAULT_MEMORY_MIB


def _validate_spec(spec: PluginSpec) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", spec.id):
        raise ValueError("Invalid plugin ID")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?", spec.version):
        raise ValueError("An exact plugin version is required")


def _load(directory: Path, spec: PluginSpec) -> Plugin:
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
    if (manifest.id, manifest.version, manifest.sdk_version) != (
        spec.id,
        spec.version,
        SDK_VERSION,
    ):
        raise ValueError("Plugin or SDK version mismatch")
    if not re.fullmatch(r"[a-zA-Z_][\w.]*(?::[a-zA-Z_]\w*)", manifest.entrypoint):
        raise ValueError("Invalid plugin entrypoint")
    if any(
        ref.field == "entity_id" and ref.contract in manifest.resources
        for ref in manifest.inputs
    ):
        raise ValueError("Resource routing fields belong to the resolver")
    validator = Draft202012Validator(manifest.config_schema)
    validator.check_schema(manifest.config_schema)
    if not validator.is_valid(spec.configuration):
        raise ValueError("Invalid plugin configuration")
    if not (directory / "src").is_dir():
        raise ValueError("Missing plugin package")
    return Plugin(manifest, directory, spec.configuration, spec.memory_limit_mib)


def install(root: Path, spec: PluginSpec) -> Plugin:
    _validate_spec(spec)
    directory = root / spec.id / spec.version
    if not directory.exists():
        directory.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory.parent) as temp:
            candidate = Path(temp) / "plugin"
            source = Path(spec.source)
            if source.is_dir():
                shutil.copytree(
                    source,
                    candidate,
                    ignore=shutil.ignore_patterns(
                        ".git", ".venv", "__pycache__", "dist", "*.egg-info"
                    ),
                )
            else:
                uri = urlsplit(spec.source)
                if (
                    uri.scheme != "https"
                    or not uri.hostname
                    or uri.username
                    or uri.password
                ):
                    raise ValueError(
                        "Plugin source must be a local directory or HTTPS Git URL"
                    )
                result = subprocess.run(
                    [
                        "git",
                        "-c",
                        "credential.helper=",
                        "clone",
                        "--depth",
                        "1",
                        "--branch",
                        f"v{spec.version}",
                        "--",
                        spec.source,
                        str(candidate),
                    ],
                    timeout=45,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if result.returncode:
                    raise ValueError("Plugin download failed")
                tag = subprocess.check_output(
                    ["git", "-C", str(candidate), "tag", "--points-at", "HEAD"],
                    text=True,
                    timeout=5,
                    stderr=subprocess.DEVNULL,
                )
                if f"v{spec.version}" not in tag.splitlines():
                    raise ValueError("Missing exact plugin tag")
            if any(path.is_symlink() for path in candidate.rglob("*")):
                raise ValueError("Plugin package contains a symbolic link")
            _load(candidate, spec)
            candidate.rename(directory)
    return _load(directory, spec)


def previous(root: Path, spec: PluginSpec) -> Plugin | None:
    try:
        version = json.loads((root / spec.id / "last-working.json").read_bytes())
        if not isinstance(version, str) or version == spec.version:
            return None
        fallback = PluginSpec(
            spec.id, spec.source, version, spec.configuration, spec.memory_limit_mib
        )
        _validate_spec(fallback)
        return _load(root / spec.id / version, fallback)
    except OSError, ValueError:
        return None


def mark_working(plugin: Plugin) -> None:
    path = plugin.directory.parent / "last-working.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(plugin.manifest.version), encoding="utf-8")
    temporary.replace(path)
