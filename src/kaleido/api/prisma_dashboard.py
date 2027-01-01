import re
from collections.abc import Callable, Mapping
from datetime import datetime

from aiohttp import web

from kaleido.core.runtime import Runtime
from kaleido_sdk import Document, FieldValue, JsonValue

CONTRACT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}")


def display(value: object) -> str | None:
    if type(value) is bool:
        return "Ja" if value else "Nein"
    if isinstance(value, (int, float)):
        return f"{value:g}".replace(".", ",")
    if isinstance(value, str) and 0 < len(value) <= 160:
        return value
    return None


def source_field(fields: Mapping[str, FieldValue] | None) -> FieldValue | None:
    return fields.get("value") if fields else None


def public_label(instance: Runtime, label: str | None) -> str | None:
    return (
        label
        if label
        and instance.settings
        and instance.settings.public_parameters({"label": label})
        else None
    )


def history_events(instance: Runtime, rows: list[Document]) -> list[JsonValue]:
    result: list[JsonValue] = []
    previous: str | None = None
    for row in reversed(rows):
        fields = row.get("fields")
        field = fields.get("value") if isinstance(fields, dict) else None
        stamp = row.get("published_at")
        if not isinstance(field, dict) or not isinstance(stamp, str):
            continue
        try:
            at = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        value = (
            public_label(instance, display(field.get("value")))
            if field.get("status") == "valid"
            else None
        )
        label = value if value is not None else "Kein bestätigter Wert"
        if label == previous:
            continue
        result.append({"id": f"{len(result)}:{stamp}", "at": stamp, "label": label})
        previous = label
    return result[-20:]


def install(app: web.Application, runtime: Callable[[web.Request], Runtime]) -> None:
    async def catalog(request: web.Request) -> web.Response:
        instance = runtime(request)
        snapshot = instance.publication
        items = []
        if snapshot is not None and instance.prisma_ready():
            for key, name in sorted(
                snapshot.display_names.items(), key=lambda item: item[1].casefold()
            ):
                field = source_field(snapshot.fields.get(key))
                if (
                    field is not None
                    and CONTRACT.fullmatch(key)
                    and public_label(instance, name)
                ):
                    items.append(
                        {"id": f"prisma:{key}", "label": name, "display": "timeline"}
                    )
                if len(items) == 256:
                    break
        return web.json_response(
            {"items": items}, headers={"Cache-Control": "no-store"}
        )

    async def reading(request: web.Request) -> web.Response:
        instance = runtime(request)
        snapshot = instance.publication
        key = request.match_info["contract"]
        if (
            not CONTRACT.fullmatch(key)
            or snapshot is None
            or not instance.prisma_ready()
        ):
            raise web.HTTPNotFound()
        if not public_label(instance, snapshot.display_names.get(key)):
            raise web.HTTPNotFound()
        field = source_field(snapshot.fields.get(key))
        if field is None:
            raise web.HTTPNotFound()
        headline = (
            public_label(instance, display(field.value))
            if field.status == "valid"
            else None
        )
        values: Document = {
            "headline": headline or "Kein bestätigter Wert",
            "events": [],
        }
        if request.query.get("history") == "1":
            recorded = (
                await instance.prisma_history(key) if instance.prisma_history else None
            )
            if recorded is None:
                values["detail"] = (
                    "Prisma stellt den Verlauf für diese Angabe gerade nicht bereit."
                )
            else:
                values["events"] = history_events(instance, recorded)
        return web.json_response(
            {"state": "active", "reading": values},
            headers={"Cache-Control": "no-store"},
        )

    app.router.add_get("/api/v1/dashboard-prisma", catalog)
    app.router.add_get("/api/v1/dashboard-prisma/{contract}", reading)
