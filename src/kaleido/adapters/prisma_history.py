"""Bounded read of actual Prisma publications for visible dashboard elements."""

import asyncio
import json
from time import monotonic

import aiohttp

from kaleido_sdk import Document


class PrismaHistory:
    def __init__(self, base: str, token: str, installation: str) -> None:
        self.base = base.rstrip("/")
        self.token = token
        self.installation = installation
        self.cache: dict[str, tuple[float, list[Document] | None]] = {}
        self.lock = asyncio.Lock()

    async def read(self, contract: str) -> list[Document] | None:
        async with self.lock:
            now = monotonic()
            cached = self.cache.get(contract)
            if cached and now - cached[0] < 60:
                return cached[1]
            if len(self.cache) >= 128:
                self.cache = {
                    key: item for key, item in self.cache.items() if now - item[0] < 60
                }
                if len(self.cache) >= 128:
                    return None
            result = await self._fetch(contract)
            self.cache[contract] = (now, result)
            return result

    async def _fetch(self, contract: str) -> list[Document] | None:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=3),
                headers={"Authorization": "Bearer " + self.token},
            ) as session:
                async with session.get(
                    self.base + "/api/v1/info", allow_redirects=False
                ) as response:
                    if (
                        response.status != 200
                        or response.content_length is None
                        or response.content_length > 16384
                    ):
                        return None
                    info = await response.json()
                    if (
                        not isinstance(info, dict)
                        or info.get("installation_id") != self.installation
                    ):
                        return None
                async with session.get(
                    self.base + "/api/v1/history/query/contracts",
                    params={"contract_id": contract, "limit": "60"},
                    allow_redirects=False,
                ) as response:
                    if response.status != 200:
                        return None
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(32768):
                        body.extend(chunk)
                        if len(body) > 1024 * 1024:
                            return None
            raw = json.loads(body)
            items = raw.get("items") if isinstance(raw, dict) else None
            if isinstance(items, list):
                return [
                    {
                        "published_at": item.get("published_at"),
                        "fields": {
                            "value": {
                                "status": field.get("status"),
                                "value": field.get("value"),
                            }
                        },
                    }
                    for item in items[:60]
                    if isinstance(item, dict)
                    and isinstance(parts := item.get("fields"), dict)
                    and isinstance(field := parts.get("value"), dict)
                    and type(field.get("value")) in (type(None), bool, int, float, str)
                ]
        except aiohttp.ClientError, OSError, ValueError, RecursionError:
            return None
        return None
