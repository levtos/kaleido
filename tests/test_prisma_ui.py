"""Kaleido hands the browser only the address of Prisma's own interface (#38)."""

import logging

import pytest
from aiohttp import web
from pydantic import SecretStr

from kaleido.host.prisma_ui import ROOT, PrismaUI

PATH = "/api/hassio_ingress/synthetic_token-1/"
CONSUMER, INSTALLATION = "synthetic-consumer", "synthetic-installation"


class Options:
    prisma_token = SecretStr(CONSUMER)
    prisma_installation_id = SecretStr(INSTALLATION)

    def __init__(self, url, configured=True):
        self.prisma_url, self.configured = url, configured

    def prisma_configured(self):
        return self.configured


@pytest.fixture
async def setup(aiohttp_server, aiohttp_client):
    seen = {"status": 200, "info": {"installation_id": INSTALLATION, "ui_path": PATH}}

    async def info(request):
        assert request.headers["Authorization"] == "Bearer " + CONSUMER
        if seen["status"] != 200:
            return web.json_response({"error": "synthetic"}, status=seen["status"])
        return web.json_response(seen["info"])

    prisma = web.Application()
    prisma.router.add_get("/api/v1/info", info)
    server = await aiohttp_server(prisma)
    app = web.Application()
    PrismaUI(Options(str(server.make_url("/")))).install(app)
    client = await aiohttp_client(app)

    async def ask():
        response = await client.get(ROOT)
        assert response.status == 200
        assert response.headers["Cache-Control"] == "no-store"
        text = await response.text()
        assert CONSUMER not in text and INSTALLATION not in text
        return await response.json()

    seen["ask"] = ask
    return seen


async def test_the_address_is_passed_on_and_never_logged(setup, caplog):
    caplog.set_level(logging.DEBUG, logger="kaleido")
    assert await setup["ask"]() == {"state": "ok", "path": PATH}
    assert "synthetic_token-1" not in caplog.text


@pytest.mark.parametrize(
    ("change", "state"),
    [
        ({"info": {"installation_id": INSTALLATION}}, "update"),
        ({"info": {"installation_id": INSTALLATION, "ui_path": None}}, "unknown"),
        (
            {"info": {"installation_id": "someone-else", "ui_path": PATH}},
            "installation",
        ),
        ({"info": ["not", "an", "object"]}, "unavailable"),
        ({"info": {"installation_id": INSTALLATION, "x": "y" * 70_000}}, "unavailable"),
        ({"status": 401}, "denied"),
        ({"status": 503}, "unavailable"),
        ({"status": 302}, "unavailable"),
    ],
)
async def test_every_other_answer_names_its_reason(setup, change, state):
    setup.update(change)
    assert await setup["ask"]() == {"state": state}


@pytest.mark.parametrize(
    "path",
    [
        "/api/hassio_ingress/token",
        "/api/hassio_ingress/a/b/",
        "/api/hassio_ingress/../",
        "//elsewhere.invalid/api/hassio_ingress/a/",
        "https://elsewhere.invalid/api/hassio_ingress/a/",
        "/api/hassio_ingress/a/?x=1",
        "javascript:alert(1)",
        7,
    ],
)
async def test_only_a_plain_ingress_path_reaches_the_browser(setup, path):
    setup["info"] = {"installation_id": INSTALLATION, "ui_path": path}
    assert await setup["ask"]() == {"state": "unknown"}


async def test_without_a_running_prisma_or_a_setup(aiohttp_client):
    app = web.Application()
    PrismaUI(Options("http://127.0.0.1:1")).install(app)
    client = await aiohttp_client(app)
    assert await (await client.get(ROOT)).json() == {"state": "unavailable"}
    plain = web.Application()
    PrismaUI(Options("http://127.0.0.1:1", configured=False)).install(plain)
    assert (await (await aiohttp_client(plain)).get(ROOT)).status == 404
