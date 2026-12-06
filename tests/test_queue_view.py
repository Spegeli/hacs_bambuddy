"""A queue job's picture through Home Assistant: only for a signed-in user,
the key never in the address or the answer."""

from __future__ import annotations

from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from tests.conftest import API_KEY, X1C, load_fixture, set_up


async def _entry(hass: HomeAssistant, api: SimpleNamespace) -> str:
    api.get_queue.return_value = [{**load_fixture("queue.json")[0], "printer_id": X1C}]
    api.get_queue_thumbnail.return_value = (b"\x89PNG", "image/png")
    return (await set_up(hass, X1C)).entry_id


async def test_thumbnail_served(hass: HomeAssistant, bambuddy_api: SimpleNamespace, hass_client: ClientSessionGenerator) -> None:
    entry_id = await _entry(hass, bambuddy_api)
    client = await hass_client()

    answer = await client.get(f"/api/bambuddy/queue/{entry_id}/1/thumbnail")

    assert answer.status == 200
    assert answer.content_type == "image/png"
    assert await answer.read() == b"\x89PNG"
    bambuddy_api.get_queue_thumbnail.assert_awaited_once_with("archives/12/thumbnail")


async def test_thumbnail_needs_auth(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, hass_client_no_auth: ClientSessionGenerator
) -> None:
    entry_id = await _entry(hass, bambuddy_api)
    client = await hass_client_no_auth()

    answer = await client.get(f"/api/bambuddy/queue/{entry_id}/1/thumbnail")

    assert answer.status == 401
    bambuddy_api.get_queue_thumbnail.assert_not_awaited()


async def test_thumbnail_unknown_job_404(hass: HomeAssistant, bambuddy_api: SimpleNamespace, hass_client: ClientSessionGenerator) -> None:
    entry_id = await _entry(hass, bambuddy_api)
    client = await hass_client()

    for path in (f"{entry_id}/2", f"{entry_id}/x", "nope/1"):
        assert (await client.get(f"/api/bambuddy/queue/{path}/thumbnail")).status == 404
    bambuddy_api.get_queue_thumbnail.return_value = None
    assert (await client.get(f"/api/bambuddy/queue/{entry_id}/1/thumbnail")).status == 404


async def test_thumbnail_key_not_in_url(hass: HomeAssistant, bambuddy_api: SimpleNamespace, hass_client: ClientSessionGenerator) -> None:
    entry_id = await _entry(hass, bambuddy_api)
    client = await hass_client()

    answer = await client.get(f"/api/bambuddy/queue/{entry_id}/1/thumbnail")

    assert API_KEY not in str(answer.url)
    assert API_KEY.encode() not in await answer.read()
    assert all(API_KEY not in value for value in answer.headers.values())
