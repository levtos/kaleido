"""Lamps and covers for selection lists: names, permissions and limits (#46)."""

from dataclasses import replace

import pytest
from lamps import Lights, Store, lamp, lamps
from test_e0 import ROOT
from test_prisma_lamps import LAMP, OTHER, PROBE, TARGET, prisma  # noqa: F401

from kaleido.adapters.ha import HomeAssistantSocket
from kaleido.adapters.prisma import PrismaResolver
from kaleido.adapters.prisma_targets import BROWSE_PER_MINUTE, TargetReason
from kaleido.api.http import RUNTIME
from kaleido.core.authority import Authority
from kaleido.core.plugins import Plugin
from kaleido.core.runtime import Runtime
from kaleido.host import __main__ as host
from kaleido_sdk import Manifest

COVER = "fixture.c01"


def published_lamps(*names, sequence=1, revision=2, registry=2, **types):
    publication = lamps(
        {name: lamp(name, revision=revision) for name in names},
        sequence,
        registry=registry,
    )
    return replace(
        publication, types={name: "resource.light" for name in names} | types
    )


def shown(reader, publication, *names):
    found, pending = reader.describe(publication, names or [LAMP])
    return {r: (d.name, d.target) for r, d in found.items()}, pending


async def test_name_rename_and_device_swap(prisma):  # noqa: F811
    registry, reader, _, work = prisma
    registry.answer = {"display_name": " Stehlampe "}
    publication = published_lamps(LAMP)
    assert shown(reader, publication) == ({}, 1)
    assert await work() is None
    assert shown(reader, publication) == ({LAMP: ("Stehlampe", TARGET)}, 0)
    # A rename only moves the registry revision. The old name stays meanwhile.
    registry.answer, registry.revision = {"display_name": "Leselampe"}, 3
    renamed = published_lamps(LAMP, sequence=2, registry=3)
    assert shown(reader, renamed) == ({LAMP: ("Stehlampe", TARGET)}, 0)
    await work()
    assert shown(reader, renamed) == ({LAMP: ("Leselampe", TARGET)}, 0)
    # A swapped device keeps the resource ID. Nothing old is shown for it.
    registry.targets[LAMP], registry.revision = OTHER, 4
    swapped = published_lamps(LAMP, sequence=3, revision=4, registry=4)
    assert shown(reader, swapped) == ({}, 1)
    await work()
    assert shown(reader, swapped) == ({LAMP: ("Leselampe", OTHER)}, 0)


@pytest.mark.parametrize(
    "answer",
    [{}, {"display_name": None}, {"display_name": f"seen at {TARGET}"}],
)
async def test_older_prisma_or_a_name_with_the_target(prisma, answer):  # noqa: F811
    registry, reader, _, work = prisma
    registry.answer = answer
    publication = published_lamps(LAMP)
    reader.describe(publication, [LAMP])
    await work()
    assert shown(reader, publication) == ({LAMP: (None, TARGET)}, 0)


async def test_a_list_leaves_room_for_plugin_targets(prisma):  # noqa: F811
    registry, reader, now, work = prisma
    names = [f"fixture.r{number:02}" for number in range(40)]
    registry.targets = {name: f"light.t{name[-2:]}" for name in names}
    publication = published_lamps(*names)
    assert reader.describe(publication, names)[1] == 40
    assert await work() == 60
    assert len(registry.asked) == BROWSE_PER_MINUTE
    # A plugin that now needs a target is served at once.
    reader.follow(publication, [names[-1]])
    await work()
    assert registry.asked[-1][0] == names[-1]
    assert reader.reason == TargetReason.RESOLVED
    assert len(registry.asked) == BROWSE_PER_MINUTE + 1
    now[0] += 60
    await work()
    assert reader.describe(publication, names)[1] == 0
    assert len({resource for resource, _ in registry.asked}) == 40


@pytest.mark.parametrize("status", [400, 404])
async def test_a_lamp_prisma_cannot_answer(prisma, status):  # noqa: F811
    registry, reader, _, work = prisma
    registry.status = status
    publication = published_lamps(LAMP)
    reader.describe(publication, [LAMP])
    assert await work() is None
    assert shown(reader, publication) == ({LAMP: (None, None)}, 0)
    # The list never changes what the status page says about plugin targets.
    assert reader.reason == TargetReason.RESOLVED and reader.status()["waiting"] == 0
    assert len(registry.asked) == 1


async def test_a_rejected_key_is_not_shown_as_loading(prisma):  # noqa: F811
    registry, reader, _, work = prisma
    registry.status = 403
    publication = published_lamps(LAMP)
    assert reader.describe(publication, [LAMP])[1] == 1
    await work()
    assert reader.describe(publication, [LAMP]) == ({}, 0)


async def test_without_authority_home_assistant_still_names_devices():
    ha = HomeAssistantSocket("ws://127.0.0.1:1", "fixture", None)

    async def states():
        return [{"entity_id": TARGET, "attributes": {"friendly_name": "Flur"}}]

    ha._states = states
    assert await ha._verify_target() is False
    assert ha.names == {TARGET: "Flur"}


class Home(Lights):
    def __init__(self):
        super().__init__()
        self.names = {
            TARGET: "Gerät an der Tür",
            OTHER: "Gerät am Fenster",
            "cover.fixture": "Rollo Küche",
        }
        self.rejections = {}


async def test_ingress_list_shows_names_and_permission(
    prisma,  # noqa: F811
    aiohttp_client,
    tmp_path,
    monkeypatch,
):
    registry, reader, _, work = prisma
    monkeypatch.setattr(host, "SUPERVISOR_INGRESS_PEER", "127.0.0.1")
    second = "fixture.r02"
    registry.targets = {LAMP: TARGET, second: OTHER, COVER: "cover.fixture"}
    registry.answer = {"display_name": "Deckenlicht"}
    ha = Home()
    ready = [False]
    rt = Runtime(
        Store(),
        ha,
        PrismaResolver("synthetic-installation", reader),
        lambda: ready[0],
        Authority({TARGET: "kaleido:channel_probe", OTHER: "legacy"}),
    )
    manifest = Manifest.model_validate_json((PROBE / "manifest.json").read_bytes())
    configuration = {"resources": [{"resource": LAMP, "template": "adjustable"}]}
    await rt.add(Plugin(manifest, ROOT, configuration), {})
    app = host.app_for(None, tmp_path)
    app[RUNTIME].instance = rt
    client = await aiohttp_client(app)
    base = "/api/v1/plugins/channel_probe/devices"

    async def read(query=""):
        response = await client.get(base + query)
        assert response.status == 200
        text = await response.text()
        # The physical target never leaves the host.
        assert TARGET not in text and OTHER not in text and "cover." not in text
        return await response.json()

    assert await read() == {"ready": False, "pending": 0, "devices": []}
    ready[0] = True
    rt.update(published_lamps(LAMP, second, COVER, **{COVER: "resource.cover"}))
    first = await read()
    assert first["pending"] == 2
    assert {row["permission"] for row in first["devices"]} == {"unknown"}
    await work()
    rows = (await read())["devices"]
    assert rows == [
        {
            "resource": LAMP,
            "name": "Deckenlicht",
            "device": "Gerät an der Tür",
            "permission": "granted",
        },
        {
            "resource": second,
            "name": "Deckenlicht",
            "device": "Gerät am Fenster",
            "permission": "missing",
        },
    ]

    async def permission():
        return (await read())["devices"][0]

    ha.rejections = {TARGET: "Der Kanal ist nicht verfügbar."}
    assert await permission() == rows[0] | {
        "permission": "rejected",
        "reason": "Der Kanal ist nicht verfügbar.",
    }
    ha.rejections = {}
    rt.authority = replace(rt.authority, only_on=frozenset({TARGET}))
    assert (await permission())["permission"] == "only_on"
    # An older Prisma sends no name, so Home Assistant's device name is shown.
    registry.answer, registry.revision = {}, 3
    rt.update(
        published_lamps(
            LAMP, second, COVER, sequence=2, registry=3, **{COVER: "resource.cover"}
        )
    )
    await read("?type=resource.cover")
    await read()
    await work()
    covers = (await read("?type=resource.cover"))["devices"]
    assert [(row["resource"], row["name"]) for row in covers] == [
        (COVER, "Rollo Küche")
    ]
    assert sorted(row["name"] for row in (await read())["devices"]) == [
        "Gerät am Fenster",
        "Gerät an der Tür",
    ]
    assert (await client.get(base + "?type=light.group")).status == 400
    assert (await client.get("/api/v1/plugins/other/devices")).status == 404
