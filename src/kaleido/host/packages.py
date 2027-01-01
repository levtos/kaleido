"""Single-file plugins. Inspect untrusted inbox bytes without importing any code."""

import base64
import hashlib
import io
import re
import tempfile
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import time
from typing import Any

import aiohttp
from packaging.version import Version
from pydantic import BaseModel, ConfigDict, Field

from kaleido.api.plugin_ui import checked_png
from kaleido.core.plugins import PluginSpec, _load, _validate_spec
from kaleido_sdk import SUPPORTED, Manifest

LIMIT = 32 * 1024 * 1024
REPOSITORY = r"(?i:levtos)/[a-zA-Z0-9_-]{1,60}"


class GitHubRateLimit(Exception):
    def __init__(self, retry_at: float | None):
        super().__init__("GitHub paused the update check")
        self.retry_at = retry_at


def rate_limit_retry_at(headers: Mapping[str, str], now: float) -> float | None:
    deadlines = []
    if retry := headers.get("Retry-After"):
        try:
            deadlines.append(now + int(retry))
        except ValueError:
            try:
                deadlines.append(parsedate_to_datetime(retry).timestamp())
            except ValueError, OverflowError, OSError:
                pass
    if headers.get("X-RateLimit-Remaining") in {None, "0"}:
        try:
            deadlines.append(int(headers.get("X-RateLimit-Reset", "")))
        except ValueError:
            pass
    return max((deadline for deadline in deadlines if deadline >= now), default=None)


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=512)
    changes: str = Field(max_length=8192)
    repository: str = Field(pattern="^" + REPOSITORY + "$")


@dataclass(frozen=True)
class Offer:
    name: str
    version: str
    details: Details
    digest: str
    source: Path | None
    icon: str | None = None
    sdk_version: str | None = None

    def public(self, old: str | None) -> dict[str, Any]:
        return {
            "plugin": self.name,
            "version": self.version,
            "installed": old,
            "name": self.details.name,
            "description": self.details.description,
            "changes": self.details.changes,
            "digest": self.digest,
            "online": self.source is None,
            "icon": self.icon,
        }


@dataclass(frozen=True)
class FileIssue:
    filename: str
    reason: str


class IncompletePackage(ValueError):
    pass


def read(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Invalid package file")
    with path.open("rb") as stream:
        return stream.read(LIMIT + 1)


def inspect_package(
    data: bytes, source: Path | None, destination: Path | None = None
) -> Offer:
    if len(data) > LIMIT:
        raise ValueError("Large package")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = archive.infolist()
        if len(files) > 2048 or sum(i.file_size for i in files) > LIMIT:
            raise ValueError("Large package")
        seen = set()
        for item in files:
            parts = item.filename.split("/")
            if (
                item.compress_type != zipfile.ZIP_STORED
                or item.filename != item.orig_filename
                or item.flag_bits & 1
                or item.filename.casefold() in seen
                or len(item.filename) > 240
                or len(parts) > 16
                or any(
                    not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", part)
                    or part.endswith(".")
                    for part in parts
                )
            ):
                raise ValueError("Invalid package member")
            seen.add(item.filename.casefold())
        if archive.testzip() is not None:
            raise IncompletePackage("Incomplete package")
        meta = Details.model_validate_json(archive.read("kaleido.json"))
        manifest = Manifest.model_validate_json(archive.read("manifest.json"))
        spec = PluginSpec(manifest.id, "", manifest.version, {})
        _validate_spec(spec)
        Version(spec.version)
        if destination:
            if manifest.sdk_version not in SUPPORTED:
                raise ValueError("Unsupported SDK")
            for file in files:
                target = destination / file.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(archive.read(file))
            _load(destination, spec)
        icon = (
            base64.b64encode(checked_png(archive.read(manifest.icon))).decode("ascii")
            if manifest.icon
            else None
        )
        return Offer(
            spec.id,
            spec.version,
            meta,
            hashlib.sha256(data).hexdigest(),
            source,
            icon,
            manifest.sdk_version,
        )


def scan(
    inbox: Path, cache: dict[Path, tuple[tuple[int, int, int], Offer]] | None = None
) -> tuple[list[Offer], list[FileIssue]]:
    inbox.mkdir(parents=True, exist_ok=True)
    if inbox.is_symlink() or inbox.is_junction():
        raise OSError("Untrusted folder")
    found = []
    errors = []
    entries = set(inbox.glob("*.kaleido"))
    if cache is not None:
        for missing in cache.keys() - entries:
            del cache[missing]
    for path in sorted(entries):
        try:
            stat = path.stat(follow_symlinks=False)
            fingerprint = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
            cached = cache.get(path) if cache is not None else None
            if cached and cached[0] == fingerprint:
                found.append(cached[1])
                continue
            offer = inspect_package(read(path), path)
            found.append(offer)
            if cache is not None:
                cache[path] = (fingerprint, offer)
        except zipfile.BadZipFile, IncompletePackage, KeyError, EOFError:
            errors.append(FileIssue(path.name, "incomplete"))
        except OSError, ValueError, RuntimeError:
            errors.append(FileIssue(path.name, "invalid"))
    return found, errors


def stage(root: Path, offer: Offer, data: bytes) -> Path:
    if hashlib.sha256(data).hexdigest() != offer.digest:
        raise ValueError("File changed")
    root.mkdir(exist_ok=True, parents=True)
    target = root / offer.digest
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root) as temp:
            path = Path(temp) / "bundle"
            if inspect_package(data, offer.source, path) != offer:
                raise ValueError("Offer changed")
            path.rename(target)
    return target


def latest(repository: str, name: str, releases: list[dict[str, Any]]) -> Offer | None:
    if not re.fullmatch(REPOSITORY, repository):
        raise ValueError("Unsupported repository")
    found = []
    for release in releases:
        if release.get("draft"):
            continue
        tag = release["tag_name"]
        if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-(?:beta|rc)\.[0-9]+)?", tag):
            continue
        for asset in release.get("assets", []):
            digest = asset.get("digest") or ""
            if asset.get("name") == name + ".kaleido" and re.fullmatch(
                "sha256:[a-f0-9]{64}", digest
            ):
                found.append(
                    Offer(
                        name,
                        tag[1:],
                        Details(
                            name=name.capitalize(),
                            description="Aus der Veröffentlichung des Plugins.",
                            changes=(
                                release.get("body") or "Keine Beschreibung verfügbar."
                            )[:8192],
                            repository=repository,
                        ),
                        digest[7:],
                        None,
                    )
                )
    return max(found, key=lambda row: Version(row.version), default=None)


async def published(repository: str, name: str) -> Offer | None:
    if not re.fullmatch(REPOSITORY, repository):
        return None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
        async with client.get(
            f"https://api.github.com/repos/{repository}/releases?per_page=30",
            allow_redirects=False,
        ) as response:
            if response.status in {403, 429}:
                raise GitHubRateLimit(rate_limit_retry_at(response.headers, time()))
            response.raise_for_status()
            return latest(repository, name, await response.json())


async def download(offer: Offer) -> bytes:
    url = f"https://github.com/{offer.details.repository}/releases/download/v{offer.version}/{offer.name}.kaleido"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as client:
        async with client.get(url) as response:
            response.raise_for_status()
            content = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                content.extend(chunk)
                if len(content) > LIMIT:
                    raise ValueError("Large package")
            data = bytes(content)
    return data
