"""One-hop references to the original, immutable journal values."""

import hashlib
import json
from typing import Any

import asyncpg

# Keys are fixed by the host. A path never comes from plugin JSON.
SECTIONS = (
    "inputs",
    "prior_state",
    "context.resources",
    "context.guards",
    "context.data",
)
type Payload = dict[str, Any]
type Refs = dict[str, dict[str, int]]


def _section(payload: Payload, name: str) -> Payload | None:
    root = payload.get("context") if name.startswith("context.") else payload
    value = root.get(name.split(".")[-1]) if isinstance(root, dict) else None
    return value if isinstance(value, dict) else None


def _parts(plugin: str, payload: Payload) -> dict[bytes, tuple[str, str]]:
    parts = {}
    for name in (*SECTIONS, "configuration"):
        if name == "configuration":
            # Keep the entire versioned configuration together.
            section = {"configuration": payload[name]} if name in payload else {}
        else:
            section = _section(payload, name) or {}
        for key, value in section.items():
            canonical = json.dumps(
                [plugin, name, key, value],
                sort_keys=True,
                allow_nan=False,
                separators=(",", ":"),
            )
            parts[hashlib.sha256(canonical.encode()).digest()] = (name, key)
    return parts


async def append_decision(
    db: asyncpg.Connection, plugin: str, payload: Payload
) -> None:
    # The caller may use an identity sanitizer. Never prune its own objects.
    payload = payload.copy()
    if isinstance(payload.get("context"), dict):
        payload["context"] = payload["context"].copy()
    for path in SECTIONS:
        if (section := _section(payload, path)) is not None:
            root = payload["context"] if path.startswith("context.") else payload
            root[path.split(".")[-1]] = section.copy()
    parts = _parts(plugin, payload)
    refs: Refs = {}
    if parts:
        known = await db.fetch(
            "SELECT fingerprint,entry FROM journal_part WHERE fingerprint=ANY($1::bytea[])",
            list(parts),
        )
        for row in known:
            name, key = parts.pop(row["fingerprint"])
            container = payload if name == "configuration" else _section(payload, name)
            assert container is not None
            del container[key]
            refs.setdefault(name, {})[key] = row["entry"]
    entry = await db.fetchval(
        "INSERT INTO journal(kind,plugin,payload,part_refs) VALUES ('decision',$1,$2::jsonb,$3::jsonb) RETURNING id",
        plugin,
        json.dumps(payload),
        json.dumps(refs) if refs else None,
    )
    if parts:
        # A concurrent first writer may also store its own inline copy. Later
        # references use the winner. Neither writer can introduce a chain.
        await db.execute(
            "INSERT INTO journal_part(fingerprint,entry) SELECT fp,$2 FROM unnest($1::bytea[]) AS fp ORDER BY fp ON CONFLICT DO NOTHING",
            list(parts),
            entry,
        )


async def complete(
    db: asyncpg.Connection | asyncpg.Pool, rows: list[asyncpg.Record]
) -> list[Payload]:
    refs: list[Refs] = [
        json.loads(row["part_refs"]) if row["part_refs"] else {} for row in rows
    ]
    ids = {
        entry for ref in refs for section in ref.values() for entry in section.values()
    }
    originals = {}
    if ids:
        originals = {
            row["id"]: json.loads(row["payload"])
            for row in await db.fetch(
                "SELECT id,payload FROM journal WHERE id=ANY($1::bigint[])", sorted(ids)
            )
        }
    result = []
    for row, ref in zip(rows, refs, strict=True):
        payload = json.loads(row["payload"])
        for name, keys in ref.items():
            for key, entry in keys.items():
                source = originals[entry]
                if name == "configuration":
                    payload[name] = source[name]
                else:
                    target = _section(payload, name)
                    original = _section(source, name)
                    if target is None or original is None:
                        raise ValueError("Invalid journal reference")
                    target[key] = original[key]
        result.append(payload)
    return result
