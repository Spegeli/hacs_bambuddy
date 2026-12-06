"""The API client against an HTTP mock: the request each method sends, and
what becomes of BamBuddy's answer."""
from __future__ import annotations

import logging
from typing import Any, cast
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.bambuddy.api import (
    BamBuddyApiError,
    BamBuddyAuthError,
    BamBuddyBadAnswerError,
    BamBuddyClient,
    BamBuddyConnectionError,
    BamBuddyNotFoundError,
    BamBuddyPermissionError,
    AddressWithLoginError,
    KeyScopes,
    normalise_url,
)

from tests.conftest import API_KEY, SHORT_KEYS, STREAM_TOKEN, URL, load_fixture
from tests.helpers import handshake_refusal, never_answers

API = f"{URL}/api/v1"


def _client(hass: HomeAssistant, **kwargs: Any) -> BamBuddyClient:
    return BamBuddyClient(URL, API_KEY, async_get_clientsession(hass), **kwargs)


@pytest.mark.parametrize(
    ("typed", "normalised"),
    [
        ("192.0.2.5:8000", "http://192.0.2.5:8000"),
        ("http://bambuddy.local:8000/", "http://bambuddy.local:8000"),
        ("https://bb.example.com/api/v1/", "https://bb.example.com"),
        ("https://bb.example.com/api/v1", "https://bb.example.com"),
        ("HTTP://BamBuddy.Local:8000", "http://bambuddy.local:8000"),
        ("https://example.com/bambuddy/", "https://example.com/bambuddy"),
        ("  http://192.0.2.5:8000  ", "http://192.0.2.5:8000"),
        ("bambuddy.local", "http://bambuddy.local"),
        ("http://bambuddy.local:80/", "http://bambuddy.local"),
        ("https://bb.example.com:443", "https://bb.example.com"),
        ("https://bb.example.com:80", "https://bb.example.com:80"),
        ("http://[FD00::5]:8000/", "http://[fd00::5]:8000"),
        ("[fd00::5]:8000", "http://[fd00::5]:8000"),
    ],
)
def test_normalise_url(typed: str, normalised: str) -> None:
    """One form for whatever a user types: the scheme added when missing,
    scheme and host in lower case, the scheme's own port, the trailing
    slash and an /api/v1 the user copied from BamBuddy's docs removed, a
    reverse-proxy path kept -- one server, one entry."""
    assert normalise_url(typed) == normalised


@pytest.mark.parametrize("typed", ["http://admin:secret@bambuddy.local:8000", "https://admin@bb.example.com"])
def test_normalise_url_refuses_a_login(typed: str) -> None:
    """BamBuddy takes the API key; the address is the entry's identity and
    shows in its title: no password in it."""
    with pytest.raises(AddressWithLoginError):
        normalise_url(typed)


@pytest.mark.parametrize("typed", ["", "   ", "ftp://bambuddy.local", "http://", "http://bad host:8000"])
def test_normalise_url_refuses_what_is_no_address(typed: str) -> None:
    with pytest.raises(ValueError):
        normalise_url(typed)


async def test_the_version_is_read_without_the_key(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """BamBuddy names its version and whether its authentication is on on
    public routes: the setup reads them before it knows whether the key is
    good."""
    aioclient_mock.get(f"{API}/updates/version", json={"version": "1.2.5.7", "repo": "maziggy/bambuddy"})

    aioclient_mock.get(f"{API}/auth/status", json={"auth_enabled": True, "requires_setup": False})

    client = _client(hass)
    assert await client.get_version() == "1.2.5.7"
    assert await client.get_auth_status() == {"auth_enabled": True, "requires_setup": False}

    for _, _, _, headers in aioclient_mock.mock_calls:
        assert "X-API-Key" not in (headers or {})


@pytest.mark.parametrize(
    ("call", "args", "verb", "url"),
    [
        ("get_auth_me", (), "GET", f"{API}/auth/me"),
        ("get_system_info", (), "GET", f"{API}/system/info"),
        ("get_statistics", (), "GET", f"{API}/archives/stats"),
        ("get_update_check", (), "GET", f"{API}/updates/check"),
        ("get_firmware_updates", (), "GET", f"{API}/firmware/updates"),
        ("get_printers", (), "GET", f"{API}/printers/"),
        ("get_printer", (1,), "GET", f"{API}/printers/1"),
        ("get_status", (1,), "GET", f"{API}/printers/1/status"),
        ("get_maintenance", (1,), "GET", f"{API}/maintenance/printers/1"),
        ("get_diagnostic", (1,), "GET", f"{API}/printers/1/diagnostic"),
        ("get_spoolman_status", (), "GET", f"{API}/spoolman/status"),
        ("get_plug_status", (3,), "GET", f"{API}/smart-plugs/3/status"),
    ],
)
async def test_each_read_reaches_its_path_with_the_key(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    call: str,
    args: tuple[int, ...],
    verb: str,
    url: str,
) -> None:
    """BamBuddy's routes, and the key its scoped API keys are checked by."""
    answer: Any = [{"id": 1, "answer": call}] if call == "get_printers" else {"answer": call}
    aioclient_mock.request(verb, url, json=answer)

    assert await getattr(_client(hass), call)(*args) == answer

    [(method, called, _, headers)] = aioclient_mock.mock_calls
    assert (method, str(called)) == (verb, url)
    assert headers["X-API-Key"] == API_KEY


async def test_an_hms_answer_goes_as_json(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy's execute-action takes a JSON body: the fault's full code,
    the action, the job it belongs to."""
    url = f"{API}/printers/1/hms/execute-action"
    aioclient_mock.post(url, json={"success": True, "message": "HMS action executed"})

    await _client(hass).execute_hms_action(1, "0700200000020012", "RESUME_PRINTING", "498765432")

    [(method, called, body, _)] = aioclient_mock.mock_calls
    assert (method, str(called), body) == (
        "POST",
        url,
        {"print_error": "0700200000020012", "action": "RESUME_PRINTING", "job_id": "498765432"},
    )


@pytest.mark.parametrize(
    ("call", "args", "url"),
    [
        ("pause", (1,), f"{API}/printers/1/print/pause"),
        ("resume", (1,), f"{API}/printers/1/print/resume"),
        ("stop", (1,), f"{API}/printers/1/print/stop"),
        ("set_print_speed", (1, 3), f"{API}/printers/1/print-speed?mode=3"),
        ("set_chamber_light", (1, True), f"{API}/printers/1/chamber-light?on=true"),
        ("set_chamber_light", (1, False), f"{API}/printers/1/chamber-light?on=false"),
        ("set_nozzle_temperature", (1, 220, 1), f"{API}/printers/1/temperature/nozzle?target=220&nozzle=1"),
        ("set_bed_temperature", (1, 60), f"{API}/printers/1/temperature/bed?target=60"),
        ("set_chamber_temperature", (1, 45), f"{API}/printers/1/temperature/chamber?target=45"),
        ("set_fan_speed", (1, "aux", 40), f"{API}/printers/1/fan-speed?fan=aux&speed=40"),
        ("set_airduct_mode", (1, "heating"), f"{API}/printers/1/airduct-mode?mode=heating"),
        ("jog_xy", (1, 10.0, -1.0), f"{API}/printers/1/xy-jog?x=10.0&y=-1.0"),
        ("jog_z", (1, -5.0), f"{API}/printers/1/bed-jog?distance=-5.0"),
        ("jog_extruder", (1, 10.0), f"{API}/printers/1/extruder-jog?distance=10.0"),
        ("home_axes", (1,), f"{API}/printers/1/home-axes?axes=all"),
        ("clear_hms", (1,), f"{API}/printers/1/hms/clear"),
        ("clear_plate", (1,), f"{API}/printers/1/clear-plate"),
        ("refresh_status", (1,), f"{API}/printers/1/refresh-status"),
        ("load_filament", (1, 254), f"{API}/printers/1/ams/load?tray_id=254"),
        ("unload_filament", (1,), f"{API}/printers/1/ams/unload"),
        ("unload_filament", (1, 30), f"{API}/printers/1/ams/unload?tray_id=30"),
        ("start_drying", (1, 128, 65, 8), f"{API}/printers/1/drying/start?ams_id=128&temp=65&duration=8"),
        # The AMS 3H's drying zone names its filament: BamBuddy takes its cooling temperature from it.
        ("start_drying", (1, 32, 55, 12, "PETG"), f"{API}/printers/1/drying/start?ams_id=32&temp=55&duration=12&filament=PETG"),
        ("stop_drying", (1, 128), f"{API}/printers/1/drying/stop?ams_id=128"),
        ("select_extruder", (1, 1), f"{API}/printers/1/select-extruder?extruder=1"),
        ("set_ams_backup", (1, True), f"{API}/printers/1/ams-backup?enabled=true"),
        ("set_ams_backup", (1, False), f"{API}/printers/1/ams-backup?enabled=false"),
        ("reset_slot", (1, 0, 2), f"{API}/printers/1/ams/0/tray/2/reset"),
        ("refresh_rfid", (1, 128, 0), f"{API}/printers/1/ams/128/slot/0/refresh"),
    ],
)
async def test_each_command_reaches_its_route(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    call: str,
    args: tuple[Any, ...],
    url: str,
) -> None:
    """Every control is a POST with its parameters in the query, as
    BamBuddy's FastAPI routes read them. The chamber light's flag goes as
    text: aiohttp refuses a Python bool in a query."""
    aioclient_mock.post(url, json={"success": True, "message": "sent"})

    assert await getattr(_client(hass), call)(*args) is None

    [(method, called, _, headers)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("POST", url)
    assert headers["X-API-Key"] == API_KEY


@pytest.mark.parametrize(
    ("status", "body", "error", "detail"),
    [
        (401, {"detail": "Authentication required"}, BamBuddyAuthError, None),
        (
            403,
            {"detail": "API key does not have 'can_control_printer' permission"},
            BamBuddyPermissionError,
            "API key does not have 'can_control_printer' permission",
        ),
        (404, {"detail": "Printer not found"}, BamBuddyNotFoundError, "Printer not found"),
        (500, {"detail": "Failed to pause print"}, BamBuddyApiError, "Failed to pause print"),
        (422, {"detail": [{"type": "missing", "msg": "Field required"}]}, BamBuddyApiError, "Field required"),
        # A page instead of BamBuddy's text: the status (a gateway's is no answer, below).
        (500, b"<html>Internal error</html>", BamBuddyApiError, "HTTP 500"),
    ],
)
async def test_each_failure_becomes_its_error(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    body: Any,
    error: type[Exception],
    detail: str | None,
) -> None:
    """A wrong key, a missing permission, an unknown printer and BamBuddy's
    own refusals each reach the caller as their own error, with
    BamBuddy's text where it sent one."""
    url = f"{API}/printers/1/print/pause"
    if isinstance(body, bytes):
        aioclient_mock.post(url, status=status, content=body)
    else:
        aioclient_mock.post(url, status=status, json=body)

    with pytest.raises(error) as raised:
        await _client(hass).pause(1)

    if detail is not None:
        assert detail in str(raised.value)


@pytest.mark.parametrize("failure", [aiohttp.ClientConnectionError("refused"), TimeoutError()])
async def test_an_unreachable_bambuddy_is_a_connection_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, failure: Exception
) -> None:
    aioclient_mock.get(f"{API}/system/info", exc=failure)

    with pytest.raises(BamBuddyConnectionError):
        await _client(hass).get_system_info()


async def test_a_closed_session_is_a_connection_error(hass: HomeAssistant) -> None:
    """Home Assistant closes its web session as it stops: a request a timer
    sends after that ("Session is closed", a RuntimeError) is one more
    BamBuddy Home Assistant does not reach."""
    session = aiohttp.ClientSession()
    await session.close()

    with pytest.raises(BamBuddyConnectionError):
        await BamBuddyClient(URL, API_KEY, session).get_printers()


async def test_an_answer_that_is_no_json_is_an_api_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A proxy page in front of BamBuddy answers 200 with HTML."""
    aioclient_mock.get(f"{API}/system/info", content=b"<html>login</html>")

    with pytest.raises(BamBuddyApiError):
        await _client(hass).get_system_info()


async def test_the_stream_token_never_reaches_the_log(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """The token travels in the camera's snapshot and stream URLs: whoever
    reads the log could watch the printer."""
    caplog.set_level(logging.DEBUG, logger="custom_components.bambuddy")
    aioclient_mock.post(f"{API}/printers/camera/stream-token", json={"token": STREAM_TOKEN})

    client = _client(hass)
    assert await client.get_stream_token() == STREAM_TOKEN
    assert client.stream_url(1, STREAM_TOKEN, 30) == f"{API}/printers/1/camera/stream?fps=30&token={STREAM_TOKEN}"
    assert STREAM_TOKEN not in caplog.text
    assert API_KEY not in caplog.text


async def test_the_print_objects_and_skipping_them(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The objects come from the running job; skipping takes their ids as a
    JSON array -- BamBuddy's route reads a bare list as the body."""
    objects = {"objects": [{"id": 87, "name": "Bracket", "x": 72.4, "y": 128.0, "skipped": False}], "total": 1}
    aioclient_mock.get(f"{API}/printers/1/print/objects", json=objects)
    aioclient_mock.post(f"{API}/printers/1/print/skip-objects", json={"success": True, "skipped_objects": [87]})
    client = _client(hass)

    assert await client.get_print_objects(1) == objects
    await client.skip_objects(1, [87])

    assert aioclient_mock.mock_calls[1][2] == [87]


async def test_the_snapshot_is_fetched_with_the_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{API}/printers/1/camera/snapshot", content=b"jpeg")

    assert await _client(hass).get_snapshot(1, STREAM_TOKEN) == b"jpeg"

    [(_, url, _, _)] = aioclient_mock.mock_calls
    assert url.query["token"] == STREAM_TOKEN


async def test_the_cover_is_fetched_with_the_key(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """BamBuddy 1.2.5.6 and newer take the key for the cover."""
    aioclient_mock.get(f"{API}/printers/1/cover", content=b"png")

    assert await _client(hass).get_cover(1) == b"png"

    [(_, _, _, headers)] = aioclient_mock.mock_calls
    assert headers["X-API-Key"] == API_KEY


@pytest.mark.parametrize(("verify_ssl", "ssl"), [(False, False), (True, True)])
async def test_certificate_checks_can_be_turned_off(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, verify_ssl: bool, ssl: bool
) -> None:
    """A BamBuddy behind a self-signed certificate: aiohttp skips the
    check with ssl=False and makes it with ssl=True."""
    aioclient_mock.get(f"{API}/system/info", json={})
    session = async_get_clientsession(hass)
    client = BamBuddyClient(URL, API_KEY, session, verify_ssl=verify_ssl)

    with patch.object(session, "request", wraps=session.request) as request:
        await client.get_system_info()

    assert request.call_args.kwargs["ssl"] is ssl


async def test_configuring_a_slot(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy's own Configure dialog: all in the query, the colour with its
    alpha; an empty filament id lets BamBuddy keep the slot's preset."""
    url = (
        f"{API}/printers/1/slots/255/1/configure?tray_info_idx=&tray_type=PETG&tray_sub_brands=Generic+PETG"
        "&tray_color=C12E1FFF&nozzle_temp_min=220&nozzle_temp_max=260&cali_idx=-1&nozzle_diameter=0.6"
    )
    aioclient_mock.post(url, json={"success": True, "message": "Configured AMS 255 tray 1 with Generic PETG"})

    await _client(hass).configure_slot(
        1, 255, 1, tray_type="PETG", name="Generic PETG", color="C12E1FFF", temp_min=220, temp_max=260, nozzle_diameter="0.6"
    )

    [(method, called, _, _)] = aioclient_mock.mock_calls
    assert (method, called.path, dict(called.query)) == (
        "POST",
        "/api/v1/printers/1/slots/255/1/configure",
        {
            "tray_info_idx": "",
            "tray_type": "PETG",
            "tray_sub_brands": "Generic PETG",
            "tray_color": "C12E1FFF",
            "nozzle_temp_min": "220",
            "nozzle_temp_max": "260",
            "cali_idx": "-1",
            "nozzle_diameter": "0.6",
        },
    )


async def test_configuring_a_slot_with_bambu_studios_setting_id(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Bambu Studio's own setting id goes with its profile: BamBuddy derives
    a wrong one for SUNLU's (and the support filaments') ids."""
    url = f"{API}/printers/1/slots/0/2/configure"
    aioclient_mock.post(url, json={"success": True, "message": "Configured"})

    await _client(hass).configure_slot(
        1, 0, 2, tray_type="PLA", name="SUNLU PLA+", color="000000FF", temp_min=190, temp_max=240,
        tray_info_idx="GFSNL03", setting_id="GFSNLS03_04",
    )

    [(_, called, _, _)] = aioclient_mock.mock_calls
    assert (called.query["tray_info_idx"], called.query["setting_id"]) == ("GFSNL03", "GFSNLS03_04")


async def test_a_slot_with_its_k_profile(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The printer's own calibration: BamBuddy selects it for the slot under
    the profile's filament, so the selection holds."""
    url = f"{API}/printers/1/slots/0/2/configure"
    aioclient_mock.post(url, json={"success": True, "message": "Configured"})

    await _client(hass).configure_slot(
        1, 0, 2, tray_type="PLA", name="Generic PLA", color="FFFFFFFF", temp_min=190, temp_max=240,
        tray_info_idx="GFL99", cali_idx=3, kprofile_filament_id="GFL99", kprofile_setting_id="GFSL99", k_value=0.018,
    )

    [(_, called, _, _)] = aioclient_mock.mock_calls
    assert {key: called.query[key] for key in ("cali_idx", "kprofile_filament_id", "kprofile_setting_id", "k_value")} == {
        "cali_idx": "3",
        "kprofile_filament_id": "GFL99",
        "kprofile_setting_id": "GFSL99",
        "k_value": "0.018",
    }


async def test_the_printers_k_profiles(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Per nozzle diameter, with BamBuddy's trailing slash; the printer is
    asked live, which can take BamBuddy 16 s."""
    aioclient_mock.get(f"{API}/printers/1/kprofiles/?nozzle_diameter=0.6", json={"profiles": [{"slot_id": 1}], "nozzle_diameter": "0.6"})

    assert await _client(hass).get_kprofiles(1, "0.6") == [{"slot_id": 1}]


async def test_k_profiles_the_printer_did_not_answer(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy 1.3 answers 504 where the printer answered none of its
    attempts (maziggy/bambuddy#3404): None, not an empty list -- that one is
    a printer without profiles. Another error stays an error, and a proxy's
    bare 504 is a BamBuddy that cannot be reached, as on every route."""
    url = f"{API}/printers/1/kprofiles/?nozzle_diameter=0.4"
    aioclient_mock.get(url, status=504, json={"detail": "The printer did not answer the K-profile request"})
    assert await _client(hass).get_kprofiles(1, "0.4") is None

    aioclient_mock.clear_requests()
    aioclient_mock.get(url, status=400, json={"detail": "Printer not connected"})
    with pytest.raises(BamBuddyApiError):
        await _client(hass).get_kprofiles(1, "0.4")

    aioclient_mock.clear_requests()
    aioclient_mock.get(url, status=504, text="Gateway Timeout")
    with pytest.raises(BamBuddyConnectionError):
        await _client(hass).get_kprofiles(1, "0.4")


@pytest.mark.parametrize(("enabled", "flag"), [(True, "true"), (False, "false")])
async def test_switching_a_detector(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, enabled: bool, flag: str) -> None:
    """"never_halt" makes BamBuddy leave the sensitivity out: the printer
    keeps the one its user chose."""
    url = f"{API}/printers/1/print-options?module_name=clump_detector&enabled={flag}&sensitivity=never_halt"
    aioclient_mock.post(url, json={"success": True})

    await _client(hass).set_print_option(1, "clump_detector", enabled)

    [(method, called, _, _)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("POST", url)


async def test_ams_labels(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy's names of the AMS units, by place: blank names and keys
    that are no place left out."""
    aioclient_mock.get(f"{API}/printers/1/ams-labels", json={"0": "Silk", "1": "  ", "x": "y", "2": None, "128": "Dryer ", "²": "Super"})

    assert await _client(hass).get_ams_labels(1) == {0: "Silk", 128: "Dryer"}


async def test_the_printer_list_takes_only_printers(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """An entry of BamBuddy's list that is no printer with a number is left
    out, as in the plug list: the other printers set up."""
    aioclient_mock.get(f"{API}/printers/", json=[{"id": 1, "name": "Workshop"}, "x", {"name": "no id"}, {"id": True}, {"id": "2"}, None])

    assert await _client(hass).get_printers() == [{"id": 1, "name": "Workshop"}]


async def test_ams_labels_that_are_no_object(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Another answer is none: the coordinator keeps the labels it read last."""
    aioclient_mock.get(f"{API}/printers/1/ams-labels", json=[])

    with pytest.raises(BamBuddyApiError):
        await _client(hass).get_ams_labels(1)


@pytest.mark.parametrize("status", [502, 503, 504])
async def test_a_proxy_without_bambuddy_is_no_answer(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int) -> None:
    """BamBuddy restarting behind a reverse proxy: the proxy's page is no
    error BamBuddy sent -- it cannot be reached."""
    aioclient_mock.get(f"{API}/printers/1/status", status=status, text="<html>Bad Gateway</html>")

    with pytest.raises(BamBuddyConnectionError):
        await _client(hass).get_status(1)


async def test_bambuddys_own_unavailable_keeps_its_text(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/printers/1/status", status=503, json={"detail": "Printer service is starting"})

    with pytest.raises(BamBuddyApiError) as raised:
        await _client(hass).get_status(1)

    assert raised.value.detail == "Printer service is starting"


async def test_marking_a_maintenance_task_done(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy wants a body; its note says the reset came from Home Assistant."""
    aioclient_mock.post(f"{API}/maintenance/items/17/perform", json={"id": 17, "is_due": False})

    assert await _client(hass).perform_maintenance(17) is None

    [(method, called, body, headers)] = aioclient_mock.mock_calls
    assert (method, str(called), body) == ("POST", f"{API}/maintenance/items/17/perform", {"notes": "Reset from Home Assistant"})
    assert headers["X-API-Key"] == API_KEY


async def test_the_smart_plugs_are_read(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy's plug list comes from its database: one cheap read."""
    aioclient_mock.get(f"{API}/smart-plugs/", json=[{"id": 3, "name": "X1C plug", "printer_id": 1}])

    assert await _client(hass).get_smart_plugs() == [{"id": 3, "name": "X1C plug", "printer_id": 1}]


async def test_an_entry_that_is_no_plug_with_a_number_is_left_out(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/smart-plugs/", json=[{"id": 3}, "odd", {"name": "no id"}, {"id": "4"}])

    assert await _client(hass).get_smart_plugs() == [{"id": 3}]


async def test_a_plug_list_that_is_no_list_is_refused(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/smart-plugs/", json={"detail": "odd"})

    with pytest.raises(BamBuddyApiError):
        await _client(hass).get_smart_plugs()


@pytest.mark.parametrize(("on", "action"), [(True, "on"), (False, "off")])
async def test_a_plug_is_switched(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, on: bool, action: str) -> None:
    """On and off by name: BamBuddy's toggle skips its bookkeeping (the
    printer marked offline, the scripts of the printer)."""
    aioclient_mock.post(f"{API}/smart-plugs/3/control", json={"success": True, "action": action})

    assert await _client(hass).control_plug(3, on) is None

    [(method, called, body, headers)] = aioclient_mock.mock_calls
    assert (method, str(called), body) == ("POST", f"{API}/smart-plugs/3/control", {"action": action})
    assert headers["X-API-Key"] == API_KEY


@pytest.mark.parametrize(("call", "url"), [("get_spools", "inventory/spools"), ("get_spool_assignments", "inventory/assignments")])
async def test_the_inventory_lists_reach_their_paths(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, call: str, url: str
) -> None:
    """BamBuddy's spools (archived ones left out) and their slots, for every printer at once."""
    aioclient_mock.get(f"{API}/{url}", json=[{"id": 1}])

    assert await getattr(_client(hass), call)() == [{"id": 1}]
    [(method, called, _, headers)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("GET", f"{API}/{url}")
    assert headers["X-API-Key"] == API_KEY


@pytest.mark.parametrize(("move", "body"), [
    (False, {"spool_id": 7, "printer_id": 2, "ams_id": 0, "tray_id": 1}),
    (True, {"spool_id": 7, "printer_id": 2, "ams_id": 0, "tray_id": 1, "move": True}),
])
async def test_a_spool_is_assigned(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, move: bool, body: dict[str, Any]
) -> None:
    """The four numbers; "move" only when moving (1.2.5.7 ignores it, the newer line takes the
    spool out of its other slot)."""
    aioclient_mock.post(f"{API}/inventory/assignments", json={"id": 3, "configured": True})

    assert await _client(hass).assign_spool(7, 2, 0, 1, move=move) == {"id": 3, "configured": True}
    [(method, called, sent, _)] = aioclient_mock.mock_calls
    assert (method, str(called), sent) == ("POST", f"{API}/inventory/assignments", body)


@pytest.mark.parametrize(("move", "body"), [
    (False, {"spoolman_spool_id": 7, "printer_id": 2, "ams_id": 0, "tray_id": 1}),
    (True, {"spoolman_spool_id": 7, "printer_id": 2, "ams_id": 0, "tray_id": 1, "move": True}),
])
async def test_a_spoolman_spool_is_assigned(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, move: bool, body: dict[str, Any]
) -> None:
    """In Spoolman mode: BamBuddy's Spoolman table, the spool by its Spoolman number."""
    aioclient_mock.post(f"{API}/spoolman/inventory/slot-assignments", json={"id": 7})

    assert await _client(hass).assign_spool(7, 2, 0, 1, move=move, spoolman=True) == {"id": 7}
    [(method, called, sent, _)] = aioclient_mock.mock_calls
    assert (method, str(called), sent) == ("POST", f"{API}/spoolman/inventory/slot-assignments", body)


async def test_a_spoolman_assignment_is_removed_by_its_spool(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.delete(f"{API}/spoolman/inventory/slot-assignments/7", json={"id": 7})

    assert await _client(hass).unassign_spool(2, 0, 1, spoolman_spool_id=7) is None
    [(method, called, _, _)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("DELETE", f"{API}/spoolman/inventory/slot-assignments/7")


@pytest.mark.parametrize(("call", "url"), [
    ("get_spoolman_spools", "spoolman/inventory/spools"),
    ("get_spoolman_assignments", "spoolman/inventory/slot-assignments/all"),
])
async def test_the_spoolman_inventory_is_read(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, call: str, url: str) -> None:
    aioclient_mock.get(f"{API}/{url}", json=[{"id": 1}])

    assert await getattr(_client(hass), call)() == [{"id": 1}]


async def test_a_spool_assignment_is_removed(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The slot by its printer, unit and place; nothing goes to the printer."""
    aioclient_mock.delete(f"{API}/inventory/assignments/2/255/1", json={"status": "deleted"})

    assert await _client(hass).unassign_spool(2, 255, 1) is None
    [(method, called, _, _)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("DELETE", f"{API}/inventory/assignments/2/255/1")


@pytest.mark.parametrize(("fixture", "can_assign"), [("auth_me_control.json", True), ("auth_me_read.json", False)])
async def test_check_key_keeps_the_optional_permissions(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, fixture: str, can_assign: bool
) -> None:
    """Manage Inventory is no scope the integration needs: it changes neither what is
    missing nor the marks, it only says whether spools may be assigned."""
    aioclient_mock.get(f"{API}/auth/me", json=load_fixture(fixture))

    scopes = await _client(hass).check_key()

    assert scopes.can_assign_spools is can_assign
    assert "inventory:read" in scopes.optional
    assert set(scopes) == {"read_status", "control_printer", "manage_maintenance"}


async def test_a_plug_that_does_not_answer_is_an_api_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy reached, the plug not: 503 with BamBuddy's text, no proxy."""
    aioclient_mock.post(f"{API}/smart-plugs/3/control", status=503, json={"detail": "Failed to communicate with device"})

    with pytest.raises(BamBuddyApiError) as caught:
        await _client(hass).control_plug(3, False)

    assert (caught.value.status, caught.value.detail) == (503, "Failed to communicate with device")


@pytest.mark.parametrize(
    ("answer", "free"),
    [({"stopped": 1}, True), ({"stopped": 0}, True), ({"stopped": 0, "skipped": True}, False)],
)
async def test_stopping_the_camera(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any], free: bool
) -> None:
    """BamBuddy ends the printer's camera connection only when nobody
    watches any more; it says so with `skipped`."""
    aioclient_mock.post(f"{API}/printers/1/camera/stop", json=answer)

    assert await _client(hass).stop_camera(1) is free


async def test_a_proxys_404_is_no_answer_of_bambuddys(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A reverse proxy before a BamBuddy that is not up (Traefik: "404 page not found", text) is a
    connection problem; BamBuddy's own 404 always carries its JSON detail."""
    aioclient_mock.get(f"{API}/updates/version", status=404, text="404 page not found", headers={"Content-Type": "text/plain"})
    aioclient_mock.get(f"{API}/printers/7/status", status=404, json={"detail": "Printer not found"})

    with pytest.raises(BamBuddyConnectionError):
        await _client(hass).get_version()
    with pytest.raises(BamBuddyNotFoundError):
        await _client(hass).get_status(7)


async def test_no_snapshot_token_in_the_log(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """The snapshot carries the camera token in its address; neither a good nor a refused one logs it."""
    caplog.set_level(logging.DEBUG, logger="custom_components.bambuddy")
    aioclient_mock.get(f"{API}/printers/1/camera/snapshot", content=b"jpeg")
    aioclient_mock.get(f"{API}/printers/2/camera/snapshot", status=401, json={"detail": "Valid camera stream token required"})

    assert await _client(hass).get_snapshot(1, STREAM_TOKEN) == b"jpeg"
    with pytest.raises(BamBuddyAuthError):
        await _client(hass).get_snapshot(2, STREAM_TOKEN)

    assert STREAM_TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("call", "args", "kwargs", "total"),
    [
        # A connect that hangs is told apart from a slow answer: 5 s for every connect.
        ("get_status", (1,), {}, 10),
        # BamBuddy walks through its whole archive for it; briefly at setup.
        ("get_system_info", (), {}, 30),
        ("get_system_info", (), {"patient": False}, 10),
        # BamBuddy asks every smart plug for its energy, one after another; briefly at setup.
        ("get_statistics", (), {}, 30),
        ("get_statistics", (), {"patient": False}, 10),
        # It probes the printer's ports and waits up to ten seconds for a report: some 26 seconds at worst.
        ("get_diagnostic", (1,), {}, 40),
        # BamBuddy asks GitHub (10 s of its own) and, per printer model, Bambu Lab's pages live.
        ("get_update_check", (), {}, 60),
        ("get_firmware_updates", (), {}, 60),
        # The printer is asked live: up to about 16 seconds.
        ("get_kprofiles", (1, "0.4"), {}, 25),
        # BamBuddy waits up to 15 seconds for a fresh frame.
        ("get_snapshot", (1, STREAM_TOKEN), {}, 20),
        ("get_print_objects", (1,), {}, 60),
        ("get_cover", (1,), {}, 30),
        ("control_plug", (3, False), {}, 30),
        # BamBuddy asks the plug itself: a Home Assistant plug with energy sensors takes several
        # calls of up to ten seconds each. At Home Assistant's start they may not hold the setup up.
        ("get_plug_status", (3,), {}, 30),
        ("get_plug_status", (3,), {"patient": False}, 5),
    ],
)
async def test_the_slow_answers_get_their_time(
    hass: HomeAssistant, call: str, args: tuple[Any, ...], kwargs: dict[str, Any], total: int
) -> None:
    client = _client(hass)
    with patch.object(client, "_request", AsyncMock(return_value={})) as request:
        await getattr(client, call)(*args, **kwargs)
    timeout = request.await_args.kwargs["timeout"]
    assert (timeout.total, timeout.connect) == (total, 5)


@pytest.mark.parametrize(
    ("fixture", "marks"),
    [
        # BamBuddy's default toggles and Control Printer: the extra toggles do no harm.
        ("auth_me_control.json", {"read_status": "\u2713", "control_printer": "\u2713", "manage_maintenance": "\u2713"}),
        *SHORT_KEYS,
    ],
)
async def test_check_key_marks_each_toggle(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, fixture: str, marks: dict[str, str]
) -> None:
    """A toggle counts only with every permission the integration uses
    under it; the marks are what the texts show."""
    aioclient_mock.get(f"{API}/auth/me", json=load_fixture(fixture))

    scopes = await _client(hass).check_key()

    assert scopes.marks() == marks
    assert scopes.missing == [key for key, value in marks.items() if value == "\u2717"]
    assert aioclient_mock.mock_calls[-1][3]["X-API-Key"] == API_KEY


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401, "json": {"detail": "Authentication required"}}, BamBuddyAuthError),
        ({"status": 403, "json": {"detail": "API key owner is deactivated or no longer exists"}}, BamBuddyPermissionError),
        ({"json": {"username": "api-key:bb_x..."}}, BamBuddyBadAnswerError),
        ({"json": {"permissions": None}}, BamBuddyBadAnswerError),
    ],
)
async def test_check_key_refusals(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any], error: type[Exception]
) -> None:
    aioclient_mock.get(f"{API}/auth/me", **answer)

    with pytest.raises(error):
        await _client(hass).check_key()


async def test_an_error_names_its_route_without_the_query(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The guard's warning names the route BamBuddy refused; the camera's
    token travels in the query and must not."""
    aioclient_mock.get(f"{API}/printers/3/cover", status=403, json={"detail": "nope"})

    with pytest.raises(BamBuddyPermissionError) as raised:
        await _client(hass).get_cover(3)

    assert raised.value.path == "GET /printers/3/cover"
    assert STREAM_TOKEN not in raised.value.path


# --- BamBuddy's live connection -----------------------------------------------


class _Session:
    """aiohttp's session as far as the socket needs it."""

    def __init__(self, ws_connect: AsyncMock, *, closed: bool = False) -> None:
        self.ws_connect = ws_connect
        self.closed = closed


def _socket_client(ws_connect: AsyncMock, *, closed: bool = False, url: str = URL) -> BamBuddyClient:
    """A client whose session only opens sockets."""
    return BamBuddyClient(url, API_KEY, cast(aiohttp.ClientSession, _Session(ws_connect, closed=closed)))


async def test_the_live_token(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy mints a token for its WebSocket; a key with Read Status may ask for one."""
    aioclient_mock.post(f"{API}/auth/ws-token", json={"token": "abc"})

    assert await _client(hass).get_ws_token() == "abc"


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401, "json": {"detail": "Invalid API key"}}, BamBuddyAuthError),
        ({"status": 403, "json": {"detail": "API key does not have 'can_read_status' permission"}}, BamBuddyPermissionError),
        ({"json": {"token": ""}}, BamBuddyBadAnswerError),
        ({"json": {}}, BamBuddyBadAnswerError),
    ],
)
async def test_a_live_token_refused_or_missing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any], error: type[Exception]
) -> None:
    aioclient_mock.post(f"{API}/auth/ws-token", **answer)

    with pytest.raises(error):
        await _client(hass).get_ws_token()


@pytest.mark.parametrize("url", [URL, "https://example.com/bambuddy"])
async def test_the_socket_opens_with_the_token(url: str) -> None:
    """At the instance's address, its path kept, the token as the query;
    aiohttp pings when the socket is quiet, waits for no message, and closes
    fast: an unload waits for it."""
    socket = object()
    ws_connect = AsyncMock(return_value=socket)

    assert await _socket_client(ws_connect, url=url).open_socket("abc") is socket

    ws_connect.assert_awaited_once()
    assert ws_connect.await_args is not None
    (address,), options = ws_connect.await_args
    assert address == f"{url}/api/v1/ws"
    assert options["params"] == {"token": "abc"}
    assert options["heartbeat"] == 30
    assert options["ssl"] is True
    assert options["timeout"].ws_receive is None
    assert options["timeout"].ws_close == 2.0


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, BamBuddyAuthError), (403, BamBuddyPermissionError), (404, BamBuddyNotFoundError), (500, BamBuddyApiError)],
)
async def test_a_refused_socket_says_why_without_its_address(status: int, error: type[BamBuddyApiError]) -> None:
    """aiohttp's refusal names the URL -- the token travels there."""
    ws_connect = AsyncMock(side_effect=handshake_refusal(f"{API}/ws?token=secret-ws-token", status))

    with pytest.raises(error) as raised:
        await _socket_client(ws_connect).open_socket("secret-ws-token")

    assert raised.value.status == status
    assert str(raised.value) == f"HTTP {status}"
    assert "secret-ws-token" not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None or raised.value.__suppress_context__


@pytest.mark.parametrize("failure", [aiohttp.ClientConnectionError("refused"), TimeoutError(), RuntimeError("Session is closed")])
async def test_an_unreachable_socket(failure: BaseException) -> None:
    ws_connect = AsyncMock(side_effect=failure)

    with pytest.raises(BamBuddyConnectionError) as raised:
        await _socket_client(ws_connect).open_socket("secret-ws-token")

    assert str(raised.value) == f"WebSocket: {type(failure).__name__}"
    assert raised.value.__cause__ is None


async def test_no_socket_once_the_session_closed() -> None:
    """Home Assistant closed its web session -- it stops."""
    ws_connect = AsyncMock()

    with pytest.raises(BamBuddyConnectionError):
        await _socket_client(ws_connect, closed=True).open_socket("abc")

    ws_connect.assert_not_awaited()


async def test_a_handshake_that_hangs_gives_up() -> None:
    """aiohttp's own limit for the upgrade is the session's five minutes."""
    with patch("custom_components.bambuddy.api._WS_HANDSHAKE_TIMEOUT", 0.01), pytest.raises(BamBuddyConnectionError):
        await _socket_client(AsyncMock(side_effect=never_answers)).open_socket("abc")


async def test_a_dict_detail_is_kept_as_data(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """BamBuddy's 409 for a short filament carries a dict: kept whole beside the text."""
    deficit = [{"slot_id": 1, "ams_id": 0, "tray_id": 1, "filament_type": "PLA", "required_grams": 48.0, "remaining_grams": 20.0}]
    aioclient_mock.post(
        f"{API}/queue/5/start", status=409, json={"detail": {"code": "insufficient_filament", "deficit": deficit}}
    )

    with pytest.raises(BamBuddyApiError) as caught:
        await _client(hass).start_queue_item(5)

    assert caught.value.status == 409
    assert caught.value.data == {"code": "insufficient_filament", "deficit": deficit}
    assert caught.value.detail == "insufficient_filament"


async def test_a_text_detail_has_no_data(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(f"{API}/queue/5/cancel", status=400, json={"detail": "Cannot cancel item with status 'printing'"})

    with pytest.raises(BamBuddyApiError) as caught:
        await _client(hass).cancel_queue_item(5)

    assert caught.value.data is None
    assert caught.value.detail == "Cannot cancel item with status 'printing'"


async def test_the_queue_is_read_pending(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/queue/", json=[{"id": 1}])

    assert await _client(hass).get_queue() == [{"id": 1}]
    [(method, called, _, _)] = aioclient_mock.mock_calls
    assert (method, str(called)) == ("GET", f"{API}/queue/?status=pending")


@pytest.mark.parametrize(
    ("call", "args", "kwargs", "method", "path", "body"),
    [
        ("start_queue_item", (5,), {}, "POST", "/queue/5/start?skip_filament_check=false", None),
        ("start_queue_item", (5,), {"skip_filament_check": True}, "POST", "/queue/5/start?skip_filament_check=true", None),
        ("cancel_queue_item", (7,), {}, "POST", "/queue/7/cancel", None),
        ("update_queue_item", (4, {"printer_id": 3, "target_model": None}), {}, "PATCH", "/queue/4",
         {"printer_id": 3, "target_model": None}),
        ("reorder_queue", ([(5, 3), (7, 4)],), {}, "POST", "/queue/reorder",
         {"items": [{"id": 5, "position": 3}, {"id": 7, "position": 4}]}),
    ],
)
async def test_the_queue_writes(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    call: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    method: str,
    path: str,
    body: Any,
) -> None:
    """Each write as BamBuddy's routes take it."""
    getattr(aioclient_mock, method.lower())(f"{API}{path.split('?')[0]}", json={})

    assert await getattr(_client(hass), call)(*args, **kwargs) is None
    [(sent, called, data, _)] = aioclient_mock.mock_calls
    assert (sent, str(called)) == (method, f"{API}{path}")
    assert data == body


async def test_a_queue_picture_comes_with_its_type(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/archives/12/thumbnail", content=b"\x89PNG", headers={"Content-Type": "image/png"})

    assert await _client(hass).get_queue_thumbnail("archives/12/thumbnail") == (b"\x89PNG", "image/png")


async def test_a_missing_queue_picture_is_none(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{API}/library/files/3/thumbnail", status=404, json={"detail": "Thumbnail not found"})

    assert await _client(hass).get_queue_thumbnail("library/files/3/thumbnail") is None


def test_manage_queue_is_an_optional_permission() -> None:
    assert KeyScopes({}, frozenset({"queue:update_all"})).can_manage_queue is True
    assert KeyScopes({}, frozenset({"queue:read_all"})).can_manage_queue is False
