from unittest.mock import AsyncMock

from aiohttp import web

from kaleido.adapters.prisma_history import PrismaHistory
from kaleido.api.prisma_dashboard import history_events


async def test_history_reader_checks_installation_and_uses_bounded_contract_query(
    aiohttp_server,
):
    requested = []

    async def info(request):
        return web.json_response({"installation_id": "fixture"})

    async def history(request):
        requested.append(dict(request.query))
        return web.json_response(
            {
                "items": [
                    {
                        "published_at": "2027-01-01T10:00:00+00:00",
                        "fields": {
                            "value": {"value": True, "status": "valid"},
                            "other": {"value": "unused"},
                        },
                    },
                ]
            }
        )

    peer = web.Application()
    peer.router.add_get("/api/v1/info", info)
    peer.router.add_get("/api/v1/history/query/contracts", history)
    server = await aiohttp_server(peer)
    reader = PrismaHistory(str(server.make_url("/")), "fixture-token", "fixture")
    assert await reader.read("fixture.dark") == [
        {
            "published_at": "2027-01-01T10:00:00+00:00",
            "fields": {"value": {"value": True, "status": "valid"}},
        }
    ]
    await reader.read("fixture.dark")
    assert requested == [{"contract_id": "fixture.dark", "limit": "60"}]
    wrong = PrismaHistory(str(server.make_url("/")), "fixture-token", "other")
    assert await wrong.read("fixture.dark") is None
    assert len(requested) == 1


def test_timeline_only_uses_recorded_changes():
    instance = AsyncMock()
    instance.settings.public_parameters = lambda _: True
    rows = [
        {
            "published_at": f"2027-01-01T10:0{i}:00+00:00",
            "fields": {
                "value": {"status": "valid", "value": value},
            },
        }
        for i, value in [(3, True), (2, True), (1, False)]
    ]
    events = history_events(instance, rows)
    assert [row["label"] for row in events] == ["Nein", "Ja"]
    assert [row["at"] for row in events] == [
        "2027-01-01T10:01:00+00:00",
        "2027-01-01T10:02:00+00:00",
    ]
