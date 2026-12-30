"""Operator-owned choices overlay legacy configuration; no changes to app options."""

import asyncio
import hashlib
import os
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from packaging.version import Version
from pydantic import BaseModel, Field

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.postgres import migrations_from
from kaleido.api.http import RuntimeRef
from kaleido.core.plugins import PluginSpec, install, previous_producer
from kaleido.core.runtime import Runtime
from kaleido.core.work_process import Worker
from kaleido.host.options import Options, OwnerOption
from kaleido.host.packages import (
    REPOSITORY,
    Offer,
    download,
    inspect_package,
    published,
    read,
    scan,
    stage,
)


class Selection(BaseModel):
    version: str
    repository: str = Field(pattern=r"^(?i:levtos)/[a-zA-Z0-9_-]{1,60}$")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Choices(BaseModel):
    plugins: dict[str, Selection] = {}
    owners: dict[str, OwnerOption] = {}
    previous: dict[str, Selection] = {}
    restored: dict[str, str] = {}


def save_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    Path(file.name).replace(path)


def read_choices(path: Path) -> Choices:
    return (
        Choices.model_validate_json(path.read_bytes()) if path.exists() else Choices()
    )


def repository(spec: PluginSpec) -> str | None:
    parsed = urlsplit(spec.source)
    name = parsed.path.strip("/").removesuffix(".git")
    return (
        name
        if parsed.hostname == "github.com" and re.fullmatch(REPOSITORY, name)
        else None
    )


class Manager:
    def __init__(self, options: Options, ref: RuntimeRef, inbox: Path):
        self.ref = ref
        self.options = options
        self.directory = options.plugin_directory
        self.path = self.directory / "operator.json"
        self.inbox = inbox
        self.choices = Choices()
        self.offers: dict[str, Offer] = {}
        self.cache: dict[Path, tuple[tuple[int, int, int], Offer]] = {}
        self.remote: dict[str, Offer] = {}
        self.lock = asyncio.Lock()
        self.network = asyncio.Event()
        self.failed = 0
        self.offline = False
        self.revision = 0

    def routes(self, app: web.Application) -> None:
        app.router.add_get("/api/v1/packages", self.catalog)
        app.router.add_put("/api/v1/packages", self.activate)
        app.router.add_get("/api/v1/permissions", self.permissions)
        app.router.add_put("/api/v1/permissions", self.change)

    def effective(self, choices: Choices) -> Options:
        self.options.ownership()  # Preserve the legacy duplicate and pin checks.
        owners = {o.entity: o for o in self.options.authority}
        for key, row in choices.owners.items():
            previous = owners.get(key)
            if row.entity != key:
                raise ValueError("Invalid resource")
            if previous and previous.only_on:
                row = row.model_copy(update={"only_on": True})
            owners[key] = row
        return self.options.model_copy(update={"authority": tuple(owners.values())})

    def specs(self) -> list[PluginSpec]:
        legacy = self.options.plugin_specs()
        specs = {s.id: s for s in legacy}
        if len(legacy) != len(specs):
            raise ValueError("Duplicate plugin")
        for name, choice in self.choices.plugins.items():
            base = specs.get(name, PluginSpec(name, "", choice.version, {}))
            specs[name] = replace(
                base,
                version=choice.version,
                source=str(self.directory / "bundles" / choice.digest),
            )
        return list(specs.values())

    async def rollback(self, name: str, version: str) -> None:
        # Called under Runtime.management after the compatibility check.
        selected = self.choices.model_copy(deep=True)
        if name not in selected.plugins:
            return
        fallback = selected.previous.pop(name, None)
        if fallback and fallback.version == version:
            selected.plugins[name] = fallback
        elif any(
            s.id == name and s.version == version for s in self.options.plugin_specs()
        ):
            del selected.plugins[name]
        else:
            # The worker may have a still older last-working marker.
            selected.plugins[name] = selected.plugins[name].model_copy(
                update={"version": version}
            )
        selected.restored[name] = version
        await asyncio.to_thread(
            save_private, self.path, selected.model_dump_json().encode()
        )
        self.choices = selected

    async def loaded(self, runtime: Runtime) -> None:
        runtime.on_rollback = self.rollback
        for name, slot in runtime.slots.items():
            selected = self.choices.plugins.get(name)
            if selected and selected.version != slot.plugin.manifest.version:
                await self.rollback(name, slot.plugin.manifest.version)

    def repositories(self) -> dict[str, str]:
        result = {
            s.id: repo for s in self.options.plugin_specs() if (repo := repository(s))
        }
        result.update({k: v.repository for k, v in self.choices.plugins.items()})
        return result

    async def updates(self) -> None:
        while True:
            self.network.clear()
            self.offline = False
            for name, repo in self.repositories().items():
                try:
                    release = await published(repo, name)
                    if release is not None:
                        self.remote[name] = release
                    else:
                        self.remote.pop(name, None)
                except Exception:
                    self.offline = True
            try:
                async with asyncio.timeout(3600):
                    await self.network.wait()
            except TimeoutError:
                pass

    async def refresh(self) -> None:
        self.offers = {}
        try:
            local, self.failed = await asyncio.to_thread(scan, self.inbox, self.cache)
        except OSError:
            self.failed = 1
            local = []
        runtime = self.ref.instance
        if not runtime:
            return
        repos = self.repositories()
        for offer in [*local, *self.remote.values()]:
            slot = runtime.slots.get(offer.name)
            if slot and Version(offer.version) <= Version(slot.plugin.manifest.version):
                continue
            if (
                offer.name in repos
                and repos[offer.name].lower() != offer.details.repository.lower()
            ):
                self.failed += 1
                continue
            current = self.offers.get(offer.name)
            if current is None or Version(current.version) < Version(offer.version):
                self.offers[offer.name] = offer

    async def catalog(self, request: web.Request) -> web.Response:
        runtime = self.ref.instance
        if not runtime:
            raise web.HTTPServiceUnavailable()
        async with self.lock:
            await self.refresh()
            rows = [
                offer.public(
                    runtime.slots[name].plugin.manifest.version
                    if name in runtime.slots
                    else None
                )
                for name, offer in self.offers.items()
            ]
        return web.json_response(
            {
                "items": rows,
                "failed": self.failed,
                "offline": self.offline,
                "restored": self.choices.restored,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def activate(self, request: web.Request) -> web.Response:
        runtime = self.ref.instance
        if not runtime:
            raise web.HTTPServiceUnavailable()
        data = await request.json()
        async with self.lock:
            await self.refresh()
            offer = self.offers.get(data["plugin"])
            if not offer or offer.digest != data.get("digest"):
                raise web.HTTPConflict()
            try:
                await self.apply(runtime, offer)
            except Exception:
                return web.json_response({"installed": False}, status=422)
        self.network.set()
        return web.json_response({"installed": True})

    async def apply(self, runtime: Runtime, offer: Offer) -> None:
        name = offer.name
        data = (
            await asyncio.to_thread(read, offer.source)
            if offer.source
            else await download(offer)
        )
        actual = await asyncio.to_thread(inspect_package, data, offer.source)
        if (actual.name, actual.version, actual.digest) != (
            name,
            offer.version,
            offer.digest,
        ) or actual.details.repository.lower() != offer.details.repository.lower():
            raise ValueError("Unexpected package")
        source = await asyncio.to_thread(
            stage, self.directory / "bundles", actual, data
        )
        old = runtime.slots.get(name)
        if old and Version(offer.version) <= Version(old.plugin.manifest.version):
            raise ValueError("Not an update")
        base = next(
            (s for s in self.specs() if s.id == name),
            PluginSpec(name, "", offer.version, {}),
        )
        spec = replace(base, source=str(source), version=offer.version)
        target = self.directory / name / offer.version
        if target.exists():
            # Never execute stale bytes left by a failed attempt with the same version.
            def matches() -> bool:
                expected = {
                    p.relative_to(source) for p in source.rglob("*") if p.is_file()
                }
                existing = {
                    p.relative_to(target)
                    for p in target.rglob("*")
                    if p.is_file() and "__pycache__" not in p.relative_to(target).parts
                }
                return existing == expected and all(
                    (target / f.relative_to(source)).is_file()
                    and (target / f.relative_to(source)).read_bytes() == f.read_bytes()
                    for f in source.rglob("*")
                    if f.is_file()
                )

            if not await asyncio.to_thread(matches):
                raise ValueError("Version already used")
        plugin = await asyncio.to_thread(install, self.directory, spec)
        identity = (
            old.plugin.manifest.producer_id
            if old
            else await asyncio.to_thread(previous_producer, self.directory, spec)
        )
        if identity and identity != plugin.manifest.producer_id:
            raise ValueError("Unexpected producer")
        migrations = await asyncio.to_thread(
            migrations_from, plugin.directory / "migrations"
        )
        # A failed import leaves the existing worker, permissions and storage untouched.
        worker = Worker(
            plugin.directory,
            plugin.manifest.entrypoint,
            memory_limit_mib=plugin.memory_limit_mib,
        )
        try:
            await worker.ready()
        finally:
            await worker.close()
        async with runtime.management:
            selected = self.choices.model_copy(deep=True)
            selected.restored.pop(name, None)
            if name in selected.plugins:
                selected.previous[name] = selected.plugins[name]
            selected.plugins[name] = Selection(
                version=offer.version,
                repository=actual.details.repository,
                digest=offer.digest,
            )
            if runtime.slots.get(name) is not old:
                raise ValueError("Plugin changed")
            active = bool(old and old.task)
            if old:
                await runtime._pause(old)
            try:
                candidate = await runtime._prepare(plugin, migrations)
                if old:
                    candidate.startup_fallback = (
                        old.plugin,
                        migrations_from(old.plugin.directory / "migrations"),
                    )
                await asyncio.to_thread(
                    save_private, self.path, selected.model_dump_json().encode()
                )
                self.choices = selected
            except Exception:
                if old:
                    # Re-check the storage revision before resuming the prior code.
                    candidate = await runtime._prepare(
                        old.plugin, migrations_from(old.plugin.directory / "migrations")
                    )
                else:
                    raise
            runtime.slots[name] = candidate
            runtime.bind_colors(candidate)
            runtime._follow()
            runtime.on_listening()
        if active:
            try:
                await runtime.set_active(
                    name, True, manual=False, restore=(candidate, 0)
                )
                if candidate.task is not None:
                    async with asyncio.timeout(10):
                        await candidate.started.wait()
            except ValueError:
                candidate.restore_failed = True
                raise
        if candidate.plugin.manifest.version != offer.version:
            raise ValueError("Previous version restored")

    def resources(self, runtime: Runtime) -> dict[str, tuple[str, str]]:
        pub = runtime.publication
        if not pub or not runtime.prisma_ready():
            return {}
        devices, _ = runtime.resolver.describe(
            pub,
            [
                key
                for key, kind in pub.types.items()
                if kind in {"resource.light", "resource.switch"}
            ],
        )
        names = getattr(runtime.ha, "names", {})
        return {
            key: (
                device.target,
                device.name or names.get(device.target) or "Gerät ohne Namen",
            )
            for key, device in devices.items()
            if device.target
        }

    async def permissions(self, request: web.Request) -> web.Response:
        runtime = self.ref.instance
        if not runtime:
            raise web.HTTPServiceUnavailable()
        rows = []
        for key, (target, label) in self.resources(runtime).items():
            owner = runtime.authority.owner(target)
            rows.append(
                {
                    "resource": key,
                    "name": label,
                    "owner": owner,
                    "kind": target.partition(".")[0],
                    "reference": reference(key, target),
                    "limited": target in runtime.authority.only_on,
                }
            )
        return web.json_response(
            {"items": rows, "revision": self.revision},
            headers={"Cache-Control": "no-store"},
        )

    async def change(self, request: web.Request) -> web.Response:
        runtime = self.ref.instance
        if not runtime or not isinstance(runtime.ha, HomeAssistantSocket):
            raise web.HTTPServiceUnavailable()
        data = await request.json()
        async with self.lock, runtime.management:
            if data.get("revision") != self.revision:
                raise web.HTTPConflict()
            key = data["resource"]
            name = data["plugin"]
            revoke = data.get("allow") is False
            if name not in runtime.slots or type(data.get("allow")) is not bool:
                raise web.HTTPBadRequest()
            resource = self.resources(runtime).get(key)
            if not resource or reference(key, resource[0]) != data.get("reference"):
                raise web.HTTPConflict()
            target = resource[0]
            owner = f"kaleido:{name}"
            expected = owner if revoke else "keiner"
            if runtime.authority.owner(target) != expected:
                raise web.HTTPConflict()
            try:
                ha = runtime.ha
                pin = None if revoke else await ha.registry_pin(target)
                selected = self.choices.model_copy(deep=True)
                selected.owners[target] = OwnerOption(
                    entity=target,
                    owner="keiner" if revoke else owner,
                    registry_id=pin,
                    only_on=target in runtime.authority.only_on,
                )
                options = self.effective(selected)
                authority = options.ownership()
                pins = {
                    row.entity: row.registry_id
                    for row in options.authority
                    if row.owner.startswith("kaleido:")
                }
                async with runtime.send_lock:
                    if self.resources(runtime).get(key) != resource:
                        raise ValueError("Changed target")
                    await asyncio.to_thread(
                        save_private, self.path, selected.model_dump_json().encode()
                    )
                    self.choices = selected
                    self.revision += 1
                    runtime.authority = authority
                    await ha.update_pins(pins)
                    runtime.refresh("send_permission")
            except Exception:
                raise web.HTTPConflict() from None
        return web.json_response({"saved": True})


def reference(resource: str, target: str) -> str:
    return hashlib.sha256(f"{resource}\0{target}".encode()).hexdigest()
