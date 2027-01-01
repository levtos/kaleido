"""Translate logical declarations at the host boundary. Keep operator choices separate from automatic bindings."""

from collections import defaultdict
from collections.abc import Mapping

from pydantic import JsonValue

from kaleido.ports.interfaces import Publication
from kaleido_sdk import Document, InputRef, Manifest, PrismaEvent


def declarations(manifest: Manifest) -> dict[str, list[InputRef]]:
    groups: dict[str, list[InputRef]] = defaultdict(list)
    for ref in manifest.inputs:
        groups[ref.contract].append(ref)
    for event in manifest.events.values():
        if event.prisma and event.prisma.contract:
            groups.setdefault(event.prisma.contract, [])
    return dict(groups)


def stream_for(stream: PrismaEvent, choices: Mapping[str, str]) -> PrismaEvent:
    if stream.contract and stream.contract in choices:
        return stream.model_copy(update={"contract": choices[stream.contract]})
    return stream


def matches(pub: Publication, actual: str, refs: list[InputRef]) -> bool:
    fields = pub.fields.get(actual)
    return (
        fields is not None
        and all(
            (not r.contract_type or r.contract_type == pub.types.get(actual))
            and (not r.required or r.field in fields)
            for r in refs
        )
        and (not refs or any(r.field in fields for r in refs))
    )


def automatic(
    manifest: Manifest, choices: Mapping[str, str], pub: Publication
) -> dict[str, str]:
    changes = {}
    for key, refs in declarations(manifest).items():
        if (
            key in choices
            or not any(r.contract_type for r in refs)
            or any(r.contract_type == "light.group" for r in refs)
        ):
            continue
        if matches(pub, key, refs):
            changes[key] = key
        elif all(ref.auto_select for ref in refs):
            candidates = [c for c in pub.fields if matches(pub, c, refs)]
            if len(candidates) == 1:
                changes[key] = candidates[0]
    return changes


def rows(
    manifest: Manifest, choices: Mapping[str, str], pub: Publication | None
) -> list[Document]:
    result: list[Document] = []
    for key, refs in declarations(manifest).items():
        kind = next((r.contract_type for r in refs if r.contract_type), None)
        actual = choices.get(key, key)
        present = pub is not None and actual in pub.fields
        selected = actual if present or key in choices else None
        candidates = (
            sorted(c for c in pub.fields if matches(pub, c, refs)) if pub else []
        )
        suggestions = candidates if kind and not selected else []
        status = (
            "connected"
            if actual in candidates
            else "mismatch"
            if present
            else "suggestion"
            if suggestions
            else "missing"
        )
        fields = pub.fields.get(actual, {}) if pub else {}
        value = next(
            (fields[r.field] for r in refs if r.field in fields and r.field == "value"),
            None,
        )
        if value is None:
            value = next((fields[r.field] for r in refs if r.field in fields), None)
        members = fields.get("members")
        any_expected = any(ref.field in fields for ref in refs)
        missing_fields: list[JsonValue] = []
        if status == "mismatch":
            missing_fields.extend(
                sorted(
                    {
                        ref.field
                        for ref in refs
                        if ref.field not in fields
                        and (ref.required or not any_expected)
                    }
                )
            )
        result.append(
            dict(
                key=key,
                label=next((r.display_name for r in refs if r.display_name), key),
                displayName=pub.display_names.get(actual) if pub else None,
                members=[*sorted(members.value)]
                if kind == "light.group"
                and status == "connected"
                and members
                and isinstance(members.value, dict)
                else [],
                required=any(r.required for r in refs) or not refs,
                kind=kind,
                actual_kind=pub.types.get(actual)
                if pub and status == "mismatch"
                else None,
                missing_fields=missing_fields,
                status=status,
                automatic="auto:" + key in choices,
                choice=choices.get(key),
                selected=selected,
                value=value.value if value and status == "connected" else None,
                quality=value.status if value else None,
                options=[
                    {
                        "id": c,
                        "name": pub.display_names.get(c, c) if pub else c,
                        **(
                            {
                                "members": [*sorted(field.value)]
                                if (field := pub.fields[c].get("members"))
                                and isinstance(field.value, dict)
                                else []
                            }
                            if pub and kind == "light.group"
                            else {}
                        ),
                    }
                    for c in candidates
                ],
                suggestion=suggestions[0] if len(suggestions) == 1 else None,
            )
        )
    return result
