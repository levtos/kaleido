"""Ingress-only Prisma views. No client-selected upstream methods, headers or URLs."""

from __future__ import annotations

import asyncio
import json
import re
from copy import deepcopy
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from time import monotonic
from typing import Any
from uuid import uuid4

import aiohttp
from aiohttp import web

from kaleido.adapters.postgres import Postgres
from kaleido.adapters.prisma import Prisma
from kaleido.host.options import Options
from kaleido.host.security import Redactor

Doc = dict[str, Any]
CONTRACT = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]+")
DRAFT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}")
DRAFTS = "registry/drafts"
OBJECT = "registry/objects/contract/"
ROOT = "/api/v1/prisma"


ACTIVATION_ERRORS = frozenset(
    {
        "activation_effects_conflict",
        "activation_effects_required",
        "request_identity_conflict",
        "job_identity_conflict",
        "active_revision_conflict",
        "comparison_conflict",
    }
)


class Problem(Exception):
    def __init__(self, code: str, status: int = 409):
        self.code, self.status = code, status


def require(condition: object, code: str = "conflict") -> None:
    if not condition:
        raise Problem(code)


def equivalent(a: Any, b: Any) -> bool:
    """JSON numbers compare by value. Booleans are not numbers in JSON."""
    if type(a) in (float, int) and type(b) in (float, int):
        return bool(a == b)
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(equivalent(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(equivalent(x, y) for x, y in zip(a, b))
    return bool(a == b)


def text(value: Any) -> str:
    if not isinstance(value, str):
        raise Problem("invalid", 502)
    return value


def project(key: str, row: Doc) -> Doc:
    require(CONTRACT.fullmatch(key) and row["contract_id"] == key, "invalid")
    fields = []
    for name, field in row["fields"].items():
        origins = [field.get("value_origin"), *field.get("input_origins", [])]
        fields.append(
            dict(
                name=name,
                status=text(field["status"]),
                quality=text(field["quality"]),
                freshness=text(field.get("freshness") or ""),
                measured=text(field.get("measured_at") or ""),
                origins=sorted({text(x["kind"]) for x in origins if x}),
                reasons=[text(r["code"]) for r in field.get("reasons", [])],
            )
        )
    return dict(
        id=key,
        enabled=row.get("enabled", True),
        available=row["available"],
        quality=text(row["contract_health"]),
        published=text(row["published_at"]),
        fields=fields,
    )


@dataclass
class Plan:
    action: str
    key: str
    payload: Doc
    generation: int
    expires: float
    revision: int
    effects: list[Doc] | None = None


@dataclass
class Pending:
    plan: Plan
    retry: bool = False
    repeated: bool = False
    ref: str = dataclass_field(default_factory=lambda: uuid4().hex)


class Gateway:
    def __init__(
        self, options: Options, stream: Prisma, session: aiohttp.ClientSession
    ):
        self.session = session
        self.options = options
        self.stream = stream
        self.generation = stream.generation
        self.revision = 0
        self.contracts: Doc = {}
        self.mode = "read"

    async def binds_effects(self) -> bool:
        if self.mode != "admin":
            return False
        try:
            caps = await self.call("capabilities", consumer=True)
        except Problem:
            return False
        self.current()
        version = (
            caps.get("activation_effects_version") if isinstance(caps, dict) else None
        )
        return type(version) is int and version == 1

    def current(self) -> None:
        require(
            self.stream.ready and self.stream.generation == self.generation, "resync"
        )

    async def call(
        self,
        path: str,
        body: Doc | None = None,
        *,
        consumer: bool = False,
        put: bool = False,
        job: bool = False,
    ) -> Any:
        token = (
            self.options.prisma_token if consumer else self.options.prisma_admin_token
        ).get_secret_value()
        headers = {"Authorization": "Bearer " + token}
        if body is not None:
            self.current()
            headers["X-Authoring-Protocol"] = "2"
        if job:
            headers["Prefer"] = "respond-async"
        url = self.options.prisma_url.rstrip("/") + "/api/v1/" + path
        try:
            async with self.session.request(
                "GET" if body is None else "PUT" if put else "POST",
                url,
                headers=headers,
                json=body,
                allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    raise Problem("consumer" if consumer else "admin", 403)
                if response.status == 404:
                    raise Problem("missing", 404)
                if response.status in (409, 412):
                    if job or path.startswith("work/jobs/"):
                        try:
                            detail = json.loads(await response.content.read(4096))
                        except ValueError:
                            detail = {}
                        code = detail.get("error") if isinstance(detail, dict) else None
                        if isinstance(code, str) and code in ACTIVATION_ERRORS:
                            raise Problem(code)
                    raise Problem("conflict")
                if response.status in (400, 422):
                    raise Problem("validation", 422)
                accepted = response.status == 202 and (
                    job or path.startswith("work/jobs/")
                )
                if not accepted and response.status != 200:
                    raise Problem("unavailable", 503)
                data = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data.extend(chunk)
                    if len(data) > 8 * 1024 * 1024:
                        raise Problem("invalid", 502)
                result = json.loads(data)
                if accepted:
                    expected = (
                        body["request_id"] if job and body else path.split("/")[2]
                    )
                    require(
                        isinstance(result, dict) and result.get("id") == expected,
                        "uncertain",
                    )
                    return {"pending": True}
                return result
        except aiohttp.ClientError, TimeoutError, ValueError, RecursionError:
            raise Problem("unavailable", 503) from None

    async def read(self) -> Doc:
        info = await self.call("info", consumer=True)
        require(
            info["installation_id"]
            == self.options.prisma_installation_id.get_secret_value(),
            "installation",
        )
        require(info["api_protocol"] == 1, "invalid")
        snap = await self.call("snapshot", consumer=True)
        require(
            info["epoch_id"] == snap["epoch_id"]
            and snap["publication_confirmed"] is True,
            "resync",
        )
        require(
            type(snap["publication_seq"]) is int
            and type(snap["registry_revision"]) is int
            and isinstance(snap["contracts"], dict),
            "invalid",
        )
        self.contracts = snap["contracts"]
        self.revision = snap["registry_revision"]
        admin = self.options.prisma_admin_token.get_secret_value()
        if (
            not self.stream.ready
            or self.stream.epoch != info["epoch_id"]
            or self.generation != self.stream.generation
        ):
            self.mode = "resync"
        elif (
            info.get("object_storage") is not True
            or info.get("authoring_protocol") != 2
        ):
            self.mode = "unsupported"
        elif admin:
            self.mode = (
                "admin"
                if admin.isascii()
                and admin.isprintable()
                and " " not in admin
                and self.options.secrets().count(admin) == 1
                else "denied"
            )
        return snap

    async def metadata(self, key: str) -> Doc:
        require(CONTRACT.fullmatch(key) and key in self.contracts, "missing")
        row = await self.call(OBJECT + key)
        require(
            row["payload"]["contract_id"] == key
            and type(row["row_version"]) is int
            and row["row_version"] > 0,
            "invalid",
        )
        return {
            "row_version": row["row_version"],
            **{
                k: text(row["payload"].get(k, ""))
                for k in ("display_name", "description")
            },
        }

    async def active(self) -> Doc:
        row = await self.call("registry/active")
        require(row["revision"] == self.revision)
        return row["config"]

    async def draft(self, key: str) -> Doc:
        require(DRAFT.fullmatch(key), "missing")
        row = await self.call(f"{DRAFTS}/{key}")
        require(
            row["draft_id"] == key
            and row["base_current"] is True
            and row.get("lifecycle", "open") == "open"
            and row.get("purpose") == "templates"
            and not row.get("portable")
        )
        return row


def choices(config: Doc) -> dict[str, Doc]:
    versions: dict[str, list[int]] = {}
    for item in config.get("definitions", []):
        versions.setdefault(item["type_id"], []).append(item["type_version"])
    return {
        c["contract_id"]: dict(
            template=c["type_id"],
            before=c["type_version"],
            versions=sorted(set(versions[c["type_id"]]) - {c["type_version"]}),
        )
        for c in config["contracts"]
        if c["type_id"] in versions and len(versions[c["type_id"]]) > 1
    }


def switch(config: Doc, key: str, target: int) -> Doc:
    option = choices(config).get(key)
    require(option and type(target) is int and target in option["versions"], "foreign")
    new = deepcopy(config)
    for contract in new["contracts"]:
        if contract["contract_id"] == key:
            contract["type_version"] = target
    return new


def difference(active: Doc, draft: Doc) -> Doc:
    for old, new in zip(active["contracts"], draft["contracts"]):
        if old["type_version"] != new["type_version"]:
            key = old["contract_id"]
            target = new["type_version"]
            require(equivalent(switch(active, key, target), draft), "foreign")
            return dict(id=key, after=target, **choices(active)[key])
    raise Problem("foreign")


class PrismaUI:
    def __init__(self, options: Options | None):
        self.options = options
        self.stream: Prisma | None = None
        self.plans: dict[str, Plan] = {}
        self.pending: Pending | None = None
        self.lock = asyncio.Lock()
        self.store: Postgres | None = None
        self.name_window: list[float] = []

    async def restore(self, store: Postgres, installation: str) -> None:
        self.store = store
        marker = await store.activation_marker()
        if marker is not None:
            # Keep receipt evidence without the command envelope or retry permission.
            proof = json.loads(marker["proof"]) if marker.get("proof") else {}
            self.pending = Pending(
                Plan(
                    "activate",
                    marker["draft"],
                    {
                        "request_id": marker["request_id"],
                        "effects_digest": proof.get("digest"),
                    },
                    -1,
                    0,
                    proof.get("revision", -1),
                    proof.get("effects"),
                ),
                repeated=True,
                ref=marker["ref"],
            )
            if marker["installation"] != installation:
                self.pending.plan.action = "foreign"

    async def clear_pending(self) -> None:
        if self.pending and self.store:
            await self.store.finish_activation(self.pending.plan.payload["request_id"])
        self.pending = None

    def name_delay(self) -> float:
        # Six batches cost at most 72 upstream calls. Reserve room for the consumer.
        now = monotonic()
        self.name_window = [t for t in self.name_window if t > now - 61]
        if len(self.name_window) >= 6:
            return self.name_window[0] + 61 - now
        self.name_window.append(now)
        return 0

    def install(self, app: web.Application) -> None:
        app.router.add_get(ROOT, self.handle)
        for action in (
            "names",
            "metadata",
            "preview",
            "drafts",
            "draft",
            "prepare",
            "validate",
            "confirm",
            "status",
            "retry",
        ):
            app.router.add_post(ROOT + "/" + action, self.handle)

    async def handle(self, request: web.Request) -> web.Response:
        opts = self.options
        if not opts or not opts.prisma_configured():
            raise web.HTTPNotFound()
        if not self.stream:
            raise web.HTTPServiceUnavailable(
                text='{"error":"setup"}', content_type="application/json"
            )
        status = 200
        try:
            # Only the fixed POST routes above are operations. A mounted app may
            # receive the complete Ingress prefix in request.path.
            op = request.path.rsplit("/", 1)[-1] if request.method == "POST" else ""
            if op and request.content_type != "application/json":
                raise Problem("invalid", 415)
            data = await request.json() if op else {}
            if not isinstance(data, dict):
                raise Problem("invalid", 400)
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=8),
                cookie_jar=aiohttp.DummyCookieJar(),
            ) as session:
                gateway = Gateway(opts, self.stream, session)
                if op in ("validate", "confirm", "retry", "status"):
                    async with self.lock:
                        result = await self.dispatch(gateway, op, data)
                else:
                    result = await self.dispatch(gateway, op, data)
        except Problem as error:
            if error.code in {
                "admin",
                "resync",
                "unavailable",
                "effects_unbound",
                "installation",
            }:
                self.invalidate()
            result, status = {"error": error.code}, error.status
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
            IndexError,
        ):
            result, status = {"error": "invalid"}, 400
        return web.json_response(
            Redactor(opts.secrets()).clean(result),
            status=status,
            headers={"Cache-Control": "no-store"},
        )

    def invalidate_activations(self) -> None:
        self.plans = {ref: p for ref, p in self.plans.items() if p.action != "activate"}
        if self.pending:
            self.pending.plan.expires = 0

    def invalidate(self) -> None:
        self.plans.clear()
        if self.pending:
            # Keep the existing job identity for read-only reconciliation.
            self.pending.plan.expires = 0

    def plan(
        self,
        g: Gateway,
        action: str,
        key: str,
        payload: Doc,
        effects: list[Doc] | None = None,
    ) -> str:
        g.current()
        now = monotonic()
        self.plans = {
            k: p
            for k, p in self.plans.items()
            if p.expires > now and p.generation == g.generation
        }
        require(len(self.plans) < 64, "limit")
        ref = str(uuid4())
        self.plans[ref] = Plan(
            action, key, payload, g.generation, now + 900, g.revision, effects
        )
        return ref

    async def dispatch(self, g: Gateway, op: str, data: Doc) -> Doc:
        if op == "names" and (delay := self.name_delay()):
            return dict(retry_after=delay)
        try:
            snap = await g.read()
        except Problem, KeyError, TypeError, ValueError:
            self.invalidate()
            raise
        if g.mode != "admin":
            self.invalidate()
        if not op:
            supported = await g.binds_effects()
            if not supported:
                self.invalidate_activations()
            return dict(
                mode=g.mode,
                revision=g.revision,
                sequence=snap["publication_seq"],
                pending=self.pending.plan.key if self.pending else None,
                pending_ref=self.pending.ref if self.pending else None,
                activation_supported=supported,
                contracts=[project(k, v) for k, v in g.contracts.items()],
            )
        require(g.mode == "admin", g.mode)
        if self.pending and op not in (
            "status",
            "retry",
            "names",
            "metadata",
            "draft",
            "drafts",
        ):
            raise Problem("pending")
        key = data.get("id", "")
        if op == "names":
            keys = data["ids"]
            require(isinstance(keys, list) and len(keys) <= 10)
            names = {}
            for item in keys:
                names[item] = (await g.metadata(item))["display_name"]
            return {"names": names}
        if op == "metadata":
            return await g.metadata(key)
        if op == "preview":
            old = await g.metadata(key)
            require(
                type(data["row_version"]) is int
                and old["row_version"] == data["row_version"] >= 1
            )
            changes = {}
            for field, limit in (("display_name", 256), ("description", 4096)):
                value = data[field]
                require(isinstance(value, str) and len(value) <= limit, "validation")
                if old[field] != value:
                    changes[field] = value
            require(changes, "unchanged")
            preview = await g.call(
                OBJECT + key + "/metadata/preview",
                {"row_version": old["row_version"], **changes},
            )
            before = {k: old[k] for k in changes}
            require(
                preview["object_id"] == key
                and preview["row_version"] == old["row_version"]
                and preview["before"] == before
                and preview["after"] == changes
                and preview["affected_contracts"] == [key]
            )
            ref = self.plan(
                g,
                "metadata",
                key,
                dict(preview_id=preview["preview_id"], request_id=str(uuid4())),
            )
            return dict(ref=ref, before=before, after=changes, contract=key)
        if op == "confirm":
            plan = self.plans.pop(data["ref"], None)
            require(data.get("confirmed") is True, "cancelled")
            if (
                not plan
                or plan.expires <= monotonic()
                or plan.generation != g.generation
                or plan.revision != g.revision
            ):
                raise Problem("conflict")
            return await self.confirm(g, plan)
        if op in ("status", "retry"):
            return await self.recover(g, data, op == "retry")
        return await self.authoring(g, op, key, data)

    async def authoring(self, g: Gateway, op: str, key: str, data: Doc) -> Doc:
        config = await g.active()
        if op == "drafts":
            rows = await g.call(DRAFTS)
            return dict(
                options=choices(config),
                drafts=[
                    dict(
                        id=r["draft_id"],
                        version=r["draft_version"],
                        current=r["base_current"],
                        name=text(r.get("display_name", "")),
                    )
                    for r in rows
                    if DRAFT.fullmatch(r["draft_id"])
                ],
            )
        if op == "prepare":
            require(type(data["revision"]) is int and data["revision"] == g.revision)
            target = data["target"]
            new = switch(config, key, target)
            change = difference(config, new)
            draft_id = data.get("draft")
            version = 0
            name = f"Kaleido · {key}"[:256]
            if draft_id:
                draft = await g.draft(draft_id)
                previous = difference(config, draft["config"])
                require(
                    previous["id"] == key
                    and previous["after"] != target
                    and data["version"] == draft["draft_version"]
                )
                change["previous"] = previous["after"]
                name = draft["display_name"]
                version = draft["draft_version"]
            ref = self.plan(
                g,
                "draft",
                draft_id or str(uuid4()),
                dict(id=key, target=target, version=version, name=name),
            )
            return dict(ref=ref, change=change)
        draft = await g.draft(key)
        version = draft["draft_version"]
        require(type(data["version"]) is int and version == data["version"])
        change = difference(config, draft["config"])
        if op == "draft":
            return dict(change=change)
        require(op == "validate" and self.pending is None, "pending")
        require(await g.binds_effects(), "effects_unbound")
        path = f"{DRAFTS}/{key}"
        validation = await g.call(path + "/validate", {})
        require(
            validation["valid"] is True and validation["base_current"] is True,
            "validation",
        )
        preview = await g.call(path + "/activation-preview", {})
        require(
            type(preview.get("draft_version")) is int
            and type(preview.get("expected_active_revision")) is int
            and preview["draft_id"] == key
            and preview["draft_version"] == version
            and preview["expected_active_revision"] == g.revision
        )
        require(
            preview["retention"]["changed"] is False
            and not preview["retention"]["shortening"]
            and preview["required_confirmations"] == ["impact"]
            and preview["no_effect"] is False,
            "foreign",
        )
        effects = preview.get("context_effects")
        binding = preview.get("activation_effects_version")
        require(
            type(binding) is int
            and binding == 1
            and all(
                isinstance(preview.get(k), str) and preview[k].strip()
                for k in ("effects_digest", "comparison_digest")
            )
            and isinstance(effects, list)
            and draft["base_revision"] == g.revision,
            "effects_unbound",
        )
        for effect in effects:
            require(
                isinstance(effect, dict)
                and set(effect) == {"contract_id", "storage", "slot", "case", "reason"}
                and all(
                    isinstance(v, str)
                    and v.isprintable()
                    and (k == "slot" or v.strip())
                    for k, v in effect.items()
                )
                and effect["case"] in ("b", "c")
                and effect["storage"]
                in (
                    "node",
                    "rules",
                    "events",
                    "catalog_buckets",
                    "latch",
                    "machine",
                    "temporal",
                    "age_input",
                )
                and effect["reason"]
                in (
                    "catalog_classification_changed",
                    "input_derivation_changed",
                    "stored_context_unproven",
                    "definition_or_interface_changed",
                )
                and (
                    effect["slot"]
                    or effect["storage"] not in ("rules", "events", "catalog_buckets")
                ),
                "foreign",
            )
        require(Redactor(g.options.secrets()).clean(effects) == effects, "foreign")
        body = dict(
            activation_effects_version=binding,
            effects_digest=preview["effects_digest"],
            draft_version=version,
            expected_active_revision=g.revision,
            comparison_digest=preview["comparison_digest"],
            confirmations=preview["required_confirmations"],
            request_id=str(uuid4()),
            note="Kaleido",
        )
        return dict(
            ref=self.plan(g, "activate", key, body, effects),
            change=change,
            effects=effects,
            draft=key,
            version=version,
            revision=g.revision,
        )

    async def confirm(self, g: Gateway, p: Plan) -> Doc:
        key, body = p.key, p.payload
        if p.action == "metadata":
            try:
                result = await g.call(OBJECT + key + "/metadata/save", body)
            except Problem as e:
                if e.status < 500:
                    raise
                raise Problem("uncertain") from None
            require(
                result.get("object_id") == key
                and type(result.get("row_version")) is int,
                "uncertain",
            )
            return {"state": "saved"}
        if p.action == "draft":
            config = switch(await g.active(), body["id"], body["target"])
            version = body["version"]
            path = f"{DRAFTS}/{key}"
            payload = dict(config=config, display_name=body["name"])
            if version:
                payload.update(draft_version=version)
            else:
                payload.update(expected_active_revision=p.revision, draft_id=key)
            try:
                await g.call(path if version else DRAFTS, payload, put=bool(version))
            except Problem as e:
                if e.status < 500:
                    raise
            try:
                row = await g.draft(key)
            except Problem as e:
                if e.code == "conflict":
                    raise
                raise Problem("uncertain") from None
            require(
                row["draft_version"] == version + 1
                and row["base_revision"] == p.revision
                and row["display_name"] == body["name"]
                and equivalent(config, row["config"])
            )
            return dict(state="saved", draft=key, version=version + 1)
        require(self.pending is None, "pending")
        require(
            p.action == "activate"
            and p.effects is not None
            and await g.binds_effects(),
            "effects_unbound",
        )
        pending = Pending(p)
        if self.store is None:
            raise Problem("unavailable", 503)
        self.invalidate_activations()
        require(
            await self.store.claim_activation(
                g.stream.installation_ref,
                body["request_id"],
                key,
                pending.ref,
                {
                    "digest": body["effects_digest"],
                    "revision": p.revision,
                    "effects": p.effects,
                },
            ),
            "pending",
        )
        self.pending = pending
        return await self.send(g, p, initial=True)

    async def send(self, g: Gateway, p: Plan, *, initial: bool = False) -> Doc:
        require(self.pending and self.pending.plan is p)
        try:
            require(await g.binds_effects(), "effects_unbound")
            require(p.generation == g.generation and p.expires > monotonic())
        except Problem:
            if initial:
                await self.clear_pending()
            raise
        try:
            result = await g.call(f"{DRAFTS}/{p.key}/activate", p.payload, job=True)
        except Problem as e:
            if e.status >= 500 or e.code == "uncertain":
                return dict(state="uncertain")
            await self.clear_pending()
            raise
        if isinstance(result, dict) and result.get("pending") is True:
            return dict(state="pending")
        return await self.finished(result)

    async def finished(self, result: Doc) -> Doc:
        pending = self.pending
        require(
            pending
            and isinstance(result, dict)
            and type(result.get("revision")) is int
            and result["revision"] > pending.plan.revision
            and result.get("request_id") == pending.plan.payload["request_id"]
            and result.get("draft_id") == pending.plan.key
            and result.get("completion_kind") == "activated"
            and type(result.get("activation_effects_version")) is int
            and result["activation_effects_version"] == 1
            and result.get("effects_digest") == pending.plan.payload["effects_digest"]
            and pending.plan.effects is not None
            and result.get("context_effects") == pending.plan.effects,
            "uncertain",
        )
        await self.clear_pending()
        return dict(state="activated")

    async def failed(self, code: object) -> Doc:
        await self.clear_pending()
        self.invalidate_activations()
        # Never pass free-form upstream error details to the browser.
        if isinstance(code, str) and code in ACTIVATION_ERRORS:
            raise Problem(code)
        raise Problem("activation_failed")

    async def recover(self, g: Gateway, data: Doc, retry: bool) -> Doc:
        pending = self.pending
        if (
            not pending
            or pending.plan.key != data.get("id")
            or pending.ref != data.get("ref")
            or pending.plan.action != "activate"
        ):
            raise Problem("conflict")
        was_allowed, pending.retry = pending.retry, False
        if retry:
            require(was_allowed and data.get("confirmed") is True)
            require(await g.binds_effects(), "effects_unbound")
        p = pending.plan
        request_id = p.payload["request_id"]
        path = f"work/jobs/{request_id}"
        missing = False
        try:
            job = await g.call(path)
        except Problem as e:
            if e.status == 403:
                raise
            missing = e.status == 404
        else:
            require(
                isinstance(job, dict)
                and job.get("id") == request_id
                and job.get("path") == f"{DRAFTS}/{p.key}/activate",
                "uncertain",
            )
            if job.get("phase") in ("failed", "cancelled"):
                return await self.failed(job.get("error"))
            try:
                result = await g.call(path + "/result")
            except Problem as e:
                if e.status in (409, 422) and e.code != "uncertain":
                    return await self.failed(e.code)
                if e.status == 403:
                    raise
            else:
                if isinstance(result, dict) and result.get("pending") is True:
                    return dict(state="pending", retry=False)
                return await self.finished(result)
        receipt = await g.call(f"registry/activation-requests/{request_id}")
        if receipt["status"] == "failed":
            return await self.failed(receipt.get("error"))
        if receipt["status"] == "completed":
            return await self.finished(receipt["result"])
        allowed = (
            missing
            and receipt["status"] == "not_found"
            and not pending.repeated
            and p.generation == g.generation
            and p.revision == g.revision
            and p.expires > monotonic()
        )
        if allowed and not await g.binds_effects():
            self.invalidate_activations()
            allowed = False
        if retry:
            require(allowed)
            pending.repeated = True
            return await self.send(g, p)
        pending.retry = allowed
        return dict(state="uncertain", retry=allowed)
