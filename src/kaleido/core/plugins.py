from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version as PackageVersion
from pydantic import TypeAdapter

from kaleido import VERSION
from kaleido.core.settings import configuration_for
from kaleido.core.worker_memory import DEFAULT_MEMORY_MIB
from kaleido_sdk import (
    SUPPORTED,
    Document,
    Manifest,
    Version,
    selections,
)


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
    try:
        TypeAdapter(Version).validate_python(spec.version, strict=True)
    except ValueError:
        raise ValueError("An exact plugin version is required") from None


def _profile(directory: Path, sdk_version: str) -> None:
    # Validate what the plugin declares. Never pip-install plugin dependencies
    # or execute a package build in the host process.
    project_path = directory / "pyproject.toml"
    if not project_path.exists():
        return
    project = tomllib.loads(project_path.read_text(encoding="utf-8")).get("project", {})
    if not isinstance(project, dict) or "dependencies" in project.get("dynamic", []):
        raise ValueError("Invalid runtime profile")
    python = ".".join(str(item) for item in sys.version_info[:3])
    if not SpecifierSet(project.get("requires-python", "")).contains(python):
        raise ValueError("Plugin requires another Python version")
    requirements = project.get("dependencies", [])
    if not isinstance(requirements, list):
        raise ValueError("Invalid dependency declarations")
    for item in requirements:
        dependency = Requirement(item)
        if dependency.marker and not dependency.marker.evaluate():
            continue
        if (
            dependency.url
            or dependency.extras
            or dependency.name.lower().replace("_", "-")
            not in {"kaleido-sdk", "pydantic", "jsonschema"}
        ):
            raise ValueError("Dependency outside the supplied runtime profile")
        try:
            version = installed_version(dependency.name)
            if (
                dependency.name.lower().replace("_", "-") == "kaleido-sdk"
                and sdk_version in SUPPORTED
            ):
                # The supplied SDK still speaks every supported older version.
                version = sdk_version
            if not dependency.specifier.contains(version):
                raise ValueError("Conflicting dependency")
        except PackageNotFoundError:
            raise ValueError("Missing runtime dependency") from None


def _load(directory: Path, spec: PluginSpec) -> Plugin:
    if directory.is_symlink() or any(
        path.is_symlink() or path.is_junction() for path in directory.rglob("*")
    ):
        raise ValueError("Plugin package contains a symbolic link")
    manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
    minimum = manifest.minimum_kaleido_version
    if minimum is not None and PackageVersion(VERSION) < PackageVersion(minimum):
        raise ValueError(f"Plugin requires Kaleido {minimum}")
    _profile(directory, manifest.sdk_version)
    selections(manifest, {})
    if (manifest.id, manifest.version) != (
        spec.id,
        spec.version,
    ) or manifest.sdk_version not in SUPPORTED:
        raise ValueError("Plugin or SDK version mismatch")
    if not re.fullmatch(r"[a-zA-Z_][\w.]*(?::[a-zA-Z_]\w*)", manifest.entrypoint):
        raise ValueError("Invalid plugin entrypoint")
    if any(ref.field in {"entity_id", "resource_binding"} for ref in manifest.inputs):
        raise ValueError("Resource routing fields belong to the resolver")
    configuration = configuration_for(
        manifest, spec.configuration, schema_version=manifest.config_revision
    )
    module = directory / "src" / manifest.entrypoint.split(":")[0].replace(".", "/")
    if not (module.with_suffix(".py").is_file() or (module / "__init__.py").is_file()):
        raise ValueError("Missing plugin entrypoint")
    return Plugin(manifest, directory, configuration, spec.memory_limit_mib)


def install(root: Path, spec: PluginSpec) -> Plugin:
    _validate_spec(spec)
    directory = root / spec.id / spec.version
    if directory.resolve() != root.resolve() / spec.id / spec.version:
        raise ValueError("Plugin directory must stay inside the installation root")
    if not directory.exists():
        directory.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory.parent) as temp:
            candidate = Path(temp) / "plugin"
            source = Path(spec.source)
            if source.is_dir():
                shutil.copytree(
                    source,
                    candidate,
                    symlinks=True,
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
            _load(candidate, spec)
            candidate.rename(directory)
    return _load(directory, spec)


def previous_producer(root: Path, spec: PluginSpec) -> str | None:
    """Check identity independently of the fallback configuration schema."""
    _validate_spec(spec)
    directory = root / spec.id
    marker = directory / "last-working.json"
    if not marker.exists():
        return None
    if marker.resolve() != root.resolve() / spec.id / marker.name:
        raise ValueError("Invalid working marker")
    version = TypeAdapter(Version).validate_json(marker.read_bytes())
    if version == spec.version:
        return None
    file = directory / version / "manifest.json"
    if file.resolve() != root.resolve() / spec.id / version / file.name:
        raise ValueError("Invalid working package")
    manifest = Manifest.model_validate_json(file.read_bytes())
    if manifest.id != spec.id or manifest.version != version:
        raise ValueError("Invalid working identity")
    return manifest.producer_id


def previous(root: Path, spec: PluginSpec) -> Plugin | None:
    try:
        _validate_spec(spec)
        if (root / spec.id).resolve() != root.resolve() / spec.id:
            return None
        version = json.loads((root / spec.id / "last-working.json").read_bytes())
        if not isinstance(version, str) or version == spec.version:
            return None
        fallback = PluginSpec(
            spec.id, spec.source, version, spec.configuration, spec.memory_limit_mib
        )
        _validate_spec(fallback)
        directory = root / spec.id / version
        if directory.resolve() != root.resolve() / spec.id / version:
            return None
        return _load(directory, fallback)
    except OSError, ValueError:
        return None


def mark_working(plugin: Plugin) -> None:
    path = plugin.directory.parent / "last-working.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(plugin.manifest.version), encoding="utf-8")
    temporary.replace(path)
