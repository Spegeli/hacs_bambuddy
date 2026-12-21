"""Shared fixtures for the BamBuddy tests.

BamBuddy's answers come from tests/fixtures/, one file per answer, built
from the shapes BamBuddy 1.2.5.7 returns. The field names are BamBuddy's own;
the values are invented -- addresses from the documentation range
192.0.2.0/24, made-up serial numbers. Six printers: an X1C printing with an
AMS (1), an A1 Mini idle with an AMS Lite (2), a P1S paused with HMS errors
(3), an H2D with two nozzles, an AMS 2 Pro and an AMS HT (4), an X1E
BamBuddy never reached (5), an H3C with its AMS 3H as BamBuddy 1.3.1
reports it (6), and a P3C with its AMS 3P and five PrintTools as BamBuddy
1.4.0 reports it (7).
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
import copy
from datetime import timedelta
import json
from pathlib import Path
import string
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import (
    ConfigEntriesFlowManager,
    ConfigEntryState,
    OptionsFlowManager,
)
from homeassistant.core import HomeAssistant
from homeassistant.components.repairs.issue_handler import RepairsFlowManager
from homeassistant.data_entry_flow import FlowManager, FlowResultType, section
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import SelectSelector
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.bambuddy import plug_identity
from custom_components.bambuddy.api import BamBuddyClient, BamBuddyConnectionError, BamBuddyNotFoundError
from custom_components.bambuddy.const import DOMAIN

URL = "http://bambuddy.local:8000"
API_KEY = "bb_test_key"
STREAM_TOKEN = "stream-token-123"
# The live connection's token; no test holds a socket unless it opens one itself.
WS_TOKEN = "ws-token-for-tests"

X1C, A1_MINI, P1S, H2D, X1E, H3C, P3C = 1, 2, 3, 4, 5, 6, 7
_STATUSES = {
    X1C: "status_x1c.json",
    A1_MINI: "status_a1mini.json",
    P1S: "status_p1s.json",
    H2D: "status_h2d.json",
    X1E: "status_never.json",
    H3C: "status_h3c.json",
    P3C: "status_p3c.json",
}

# Keys that lack a permission, by their /auth/me answer, with each scope's mark.
SHORT_KEYS = [
    # BamBuddy's create dialog leaves Control Printer off.
    ("auth_me_default.json", {"read_status": "\u2713", "control_printer": "\u2717", "manage_maintenance": "\u2713"}),
    ("auth_me_read.json", {"read_status": "\u2713", "control_printer": "\u2717", "manage_maintenance": "\u2717"}),
    # Its owner may only read: BamBuddy narrows the key to it.
    ("auth_me_viewer.json", {"read_status": "\u2713", "control_printer": "\u2717", "manage_maintenance": "\u2717"}),
    # BamBuddy knows the key: not an invalid one, three marks.
    ("auth_me_other.json", {"read_status": "\u2717", "control_printer": "\u2717", "manage_maintenance": "\u2717"}),
]

_FIXTURES = Path(__file__).parent / "fixtures"
INTEGRATION = Path(__file__).parent.parent / "custom_components" / "bambuddy"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components/bambuddy in every test."""


# The smart plugs' HMAC secret in every test, so their digests are known.
TEST_SECRET = bytes(32)


@pytest.fixture(autouse=True)
def plug_secret(hass_storage: dict[str, Any]) -> None:
    hass_storage["bambuddy.plug_secret"] = {"version": 1, "minor_version": 1, "key": "bambuddy.plug_secret", "data": {"secret": TEST_SECRET.hex()}}


def load_fixture(name: str) -> Any:
    """One of BamBuddy's answers, as tests/fixtures/ holds it."""
    return json.loads((_FIXTURES / name).read_text(encoding="utf-8"))


def translations(language: str) -> dict[str, Any]:
    """The integration's texts in this language (custom_components/bambuddy/translations)."""
    texts: dict[str, Any] = json.loads((INTEGRATION / "translations" / f"{language}.json").read_text(encoding="utf-8"))
    return texts


def _status_of(statuses: dict[int, Any], printer_id: int) -> Any:
    """A printer's status as the mock BamBuddy has it; one it lacks answers 404, as BamBuddy does."""
    if printer_id not in statuses:
        raise BamBuddyNotFoundError(404, "Printer not found", path=f"GET /printers/{printer_id}/status")
    return copy.deepcopy(statuses[printer_id])


def printer_info(printer_id: int) -> dict[str, Any]:
    """BamBuddy's answer for one printer of tests/fixtures/printers.json (the
    H3C of tests/fixtures/printers_h3c.json, the P3C of printers_p3c.json)."""
    listed = load_fixture("printers.json") + load_fixture("printers_h3c.json") + load_fixture("printers_p3c.json")
    return next(p for p in listed if p["id"] == printer_id)


def with_h3c(api: SimpleNamespace) -> None:
    """BamBuddy lists the H3C too (BamBuddy 1.3.1 knows it)."""
    api.get_printers.return_value = load_fixture("printers.json") + load_fixture("printers_h3c.json")


def with_p3c(api: SimpleNamespace) -> None:
    """BamBuddy lists the P3C too (BamBuddy 1.4.0 knows it)."""
    api.get_printers.return_value = load_fixture("printers.json") + load_fixture("printers_p3c.json")


def status_never(printer_id: int, **fields: Any) -> dict[str, Any]:
    """BamBuddy's answer for a printer it never reached (tests/fixtures/status_never.json), under this number."""
    return {**load_fixture("status_never.json"), "id": printer_id, **fields}


def printers_only(*printer_ids: int) -> list[dict[str, Any]]:
    """BamBuddy's printer list with only these printers."""
    return [p for p in load_fixture("printers.json") if p["id"] in printer_ids]


def printers_but(*printer_ids: int) -> list[dict[str, Any]]:
    """BamBuddy's printer list without these printers."""
    return [p for p in load_fixture("printers.json") if p["id"] not in printer_ids]


def printer_serial(printer_id: int) -> str:
    """A printer's serial number, as BamBuddy lists it."""
    printer = printer_info(printer_id)
    return str(printer.get("serial_number") or "")


def printer_key(printer_id: int) -> str:
    """What the integration knows a printer by: its serial number."""
    return printer_serial(printer_id) or f"id{printer_id}"


def ams_key(printer_id: int, ams_id: int) -> str:
    """What the integration knows an AMS unit by: its serial number, else
    its place."""
    units = load_fixture(_STATUSES[printer_id]).get("ams") or []
    unit = next((u for u in units if u["id"] == ams_id), {})
    return str(unit.get("serial_number") or ams_id)


def printer_entry(printer_id: int) -> dict[str, Any]:
    """A printer as the entry's options store it."""
    return {"printer_id": printer_id, "printer_name": printer_name(printer_id), "serial_number": printer_serial(printer_id)}


def printer_name(printer_id: int) -> str:
    """The device name a printer gets: its name in BamBuddy, then model and
    serial."""
    printer = printer_info(printer_id)
    return f"{printer['name']} ({printer['model']} / {printer['serial_number']})"


# The methods of BamBuddyClient that send a command and only report success.
CONTROLS = (
    "execute_hms_action",
    "pause",
    "resume",
    "stop",
    "set_print_speed",
    "set_chamber_light",
    "set_nozzle_temperature",
    "set_bed_temperature",
    "set_chamber_temperature",
    "set_fan_speed",
    "set_airduct_mode",
    "jog_xy",
    "jog_z",
    "jog_extruder",
    "home_axes",
    "clear_hms",
    "clear_plate",
    "refresh_status",
    "load_filament",
    "unload_filament",
    "start_drying",
    "stop_drying",
    "select_extruder",
    "set_ams_backup",
    "configure_slot",
    "reset_slot",
    "refresh_rfid",
    "set_print_option",
    "skip_objects",
    "perform_maintenance",
    "control_plug",
    "unassign_spool",
)


@pytest.fixture
def bambuddy_api() -> Iterator[SimpleNamespace]:
    """BamBuddyClient's requests, answered from the fixtures without a
    network: one AsyncMock per method that talks to BamBuddy. The mocks
    replace the methods on the class, so a call carries no `self`:
    `assert_awaited_once_with(X1C, ...)`. A test changes a printer's status
    through `statuses` (read again on every refresh), any other answer
    through its mock."""
    statuses = {printer_id: load_fixture(name) for printer_id, name in _STATUSES.items()}
    # Every printer the X1C's tasks, under its own number.
    maintenance = {printer_id: {**load_fixture("maintenance_x1c.json"), "printer_id": printer_id} for printer_id in _STATUSES}
    # Each plug's status, by its number as text (read again on every refresh).
    plug_statuses: dict[str, Any] = load_fixture("plug_statuses.json")
    mocks = {
        "get_version": AsyncMock(return_value="1.2.5.7"),
        "get_auth_status": AsyncMock(return_value=load_fixture("auth_status.json")),
        "get_auth_me": AsyncMock(return_value=load_fixture("auth_me_control.json")),
        "get_system_info": AsyncMock(return_value=load_fixture("system_info.json")),
        "get_statistics": AsyncMock(return_value=load_fixture("archives_stats.json")),
        "get_update_check": AsyncMock(return_value=load_fixture("update_check.json")),
        "get_firmware_updates": AsyncMock(return_value=load_fixture("firmware_updates.json")),
        "get_printers": AsyncMock(return_value=load_fixture("printers.json")),
        "get_printer": AsyncMock(
            side_effect=lambda printer_id: printer_info(printer_id)
        ),
        "get_status": AsyncMock(side_effect=lambda printer_id: _status_of(statuses, printer_id)),
        "get_stream_token": AsyncMock(return_value=STREAM_TOKEN),
        "get_ws_token": AsyncMock(return_value=WS_TOKEN),
        "open_socket": AsyncMock(side_effect=BamBuddyConnectionError("WebSocket: no socket in tests")),
        # Nobody else watches: BamBuddy ends the camera connection.
        "stop_camera": AsyncMock(return_value=True),
        "get_snapshot": AsyncMock(return_value=b"jpeg"),
        "get_cover": AsyncMock(return_value=b"png"),
        "get_print_objects": AsyncMock(return_value=load_fixture("print_objects.json")),
        # No AMS unit named in BamBuddy.
        "get_ams_labels": AsyncMock(return_value={}),
        "get_maintenance": AsyncMock(
            side_effect=lambda printer_id: copy.deepcopy(
                maintenance.setdefault(printer_id, {**load_fixture("maintenance_x1c.json"), "printer_id": printer_id})
            )
        ),
        "get_diagnostic": AsyncMock(return_value=load_fixture("diagnostic_offline.json")),
        "get_kprofiles": AsyncMock(return_value=load_fixture("kprofiles.json")),
        # No smart plugs unless a test gives BamBuddy some (`with_plugs`).
        "get_smart_plugs": AsyncMock(return_value=[]),
        # BamBuddy's spool inventory: none by default (tests/test_inventory.py sets its own).
        "get_spools": AsyncMock(return_value=[]),
        "get_spool_assignments": AsyncMock(return_value=[]),
        "get_spoolman_status": AsyncMock(return_value={"enabled": False, "connected": False, "url": None}),
        "get_spoolman_spools": AsyncMock(return_value=[]),
        "get_spoolman_assignments": AsyncMock(return_value=[]),
        "assign_spool": AsyncMock(return_value={}),
        # BamBuddy's print queue: empty unless a test fills it.
        "get_queue": AsyncMock(return_value=[]),
        "get_queue_thumbnail": AsyncMock(return_value=None),
        "start_queue_item": AsyncMock(return_value=None),
        "update_queue_item": AsyncMock(return_value=None),
        "cancel_queue_item": AsyncMock(return_value=None),
        "reorder_queue": AsyncMock(return_value=None),
        "get_plug_status": AsyncMock(side_effect=lambda plug_id, patient=True: copy.deepcopy(plug_statuses[str(plug_id)])),
        **{name: AsyncMock(return_value=None) for name in CONTROLS},
    }
    with patch.multiple(BamBuddyClient, **mocks):
        yield SimpleNamespace(statuses=statuses, maintenance=maintenance, plug_statuses=plug_statuses, **mocks)


def make_entry(
    hass: HomeAssistant, *printer_ids: int, url: str = URL, title: str = "BamBuddy (bambuddy.local)", **options: Any
) -> MockConfigEntry:
    """A BamBuddy entry as the config flow creates it, with these printers
    (and Configure's settings, if given); added to Home Assistant, not set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        data={"url": url, "api_key": API_KEY, "verify_ssl": True},
        options={
            "printers": [printer_entry(printer_id) for printer_id in printer_ids],
            **options,
        },
        unique_id=url,
        version=2,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    return entry


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set `entry` up and wait until it is loaded."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    # The update checks run beside the setup.
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


async def set_up(hass: HomeAssistant, *printer_ids: int) -> MockConfigEntry:
    """An entry with these printers, set up and loaded."""
    entry = make_entry(hass, *printer_ids)
    await setup_integration(hass, entry)
    return entry


async def try_set_up(hass: HomeAssistant, *printer_ids: int, **options: Any) -> MockConfigEntry:
    """An entry with these printers, its setup tried -- for one that fails
    or waits to retry: nothing asserted."""
    entry = make_entry(hass, *printer_ids, **options)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def next_refresh(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 11) -> None:
    """Past the printers' next poll: a coordinator's next refresh comes 9 to
    10.5 seconds after the last (other intervals: `seconds`)."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    # The coordinators refresh in background tasks.
    await hass.async_block_till_done(wait_background_tasks=True)


async def past_polls(hass: HomeAssistant, freezer: FrozenDateTimeFactory, polls: int) -> None:
    """`polls` of the printers' polls of 11 s one after another: past the
    minute's details read (6), the system information's 5 minutes (30)."""
    for _ in range(polls):
        await next_refresh(hass, freezer)


async def past_the_minute(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Past the printers' minute: their details, print hours and names read again."""
    await past_polls(hass, freezer, 6)


def entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str:
    """The entity ID Home Assistant gave the entity `unique_id` of
    `platform` -- looked up, never spelled."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert found is not None, (platform, unique_id)
    return found


def plug_unique_id(hass: HomeAssistant, entry_id: str, plug_id: int, key: str) -> str:
    """A linked plug's entity's unique ID, as the running entry makes it:
    take it before a change, look it up in the registry after it."""
    entry = hass.config_entries.async_get_entry(entry_id)
    assert entry is not None
    unique_id = entry.runtime_data.plugs.entity_unique_id(plug_id, key)
    assert unique_id is not None, (plug_id, key)
    return str(unique_id)


def plug_identifier_of(hass: HomeAssistant, entry_id: str, plug_id: int) -> tuple[str, str]:
    """A linked plug's device identifier, as the running entry makes it."""
    entry = hass.config_entries.async_get_entry(entry_id)
    assert entry is not None
    identifier: tuple[str, str] | None = entry.runtime_data.plugs.identifier(plug_id)
    assert identifier is not None, plug_id
    return identifier


def plug_digest(plug_type: str, source: str) -> str:
    """The six characters a plug's entity IDs carry for what it switches."""
    return plug_identity.source_key(TEST_SECRET, plug_type, source)[:6]


def no_entity(hass: HomeAssistant, platform: str, unique_id: str) -> bool:
    """Whether the entity `unique_id` of `platform` does not exist."""
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id) is None


def printer_uid(entry: MockConfigEntry, key: str, printer_id: int = X1C) -> str:
    """The unique ID of a printer's entity `key`."""
    return f"{entry.entry_id}_p{printer_key(printer_id)}_{key}"


def switch_off_uid(entry: MockConfigEntry, key: str, printer_id: int = X1C) -> str:
    """The unique ID of a part of a printer's switch-off after the print."""
    return f"{entry.entry_id}_switchoff_{printer_key(printer_id)}_{key}"


def ams_uid(entry: MockConfigEntry, ams_id: int, key: str, printer_id: int = X1C) -> str:
    """The unique ID of an AMS unit's entity `key`."""
    return f"{entry.entry_id}_p{printer_key(printer_id)}_ams{ams_key(printer_id, ams_id)}_{key}"


def printer_device(entry: MockConfigEntry, printer_id: int) -> str:
    """BamBuddy's identifier of a printer's device."""
    return f"{entry.entry_id}_printer_{printer_key(printer_id)}"


def ams_device(entry: MockConfigEntry, printer_id: int, ams_id: int) -> str:
    """BamBuddy's identifier of an AMS unit's device."""
    return f"{printer_device(entry, printer_id)}_ams_{ams_key(printer_id, ams_id)}"


def instance_uid(entry: MockConfigEntry, key: str) -> str:
    """The unique ID of the instance's entity `key`."""
    return f"{entry.entry_id}_{key}"


def device_id(hass: HomeAssistant, entry: MockConfigEntry, identifier: str) -> str:
    """The registry ID of the entry's device with BamBuddy's `identifier`
    (async_get_device by identifiers is deprecated from 2026.8 on)."""
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if (DOMAIN, identifier) in device.identifiers:
            return device.id
    raise AssertionError(identifier)


def printer_device_id(hass: HomeAssistant, entry: MockConfigEntry, printer_id: int = X1C) -> str:
    """The registry ID of a printer's device."""
    return device_id(hass, entry, printer_device(entry, printer_id))


def state_at(hass: HomeAssistant, entity: str) -> Any:
    """The state object of an entity found by its entity ID."""
    state = hass.states.get(entity)
    assert state is not None, entity
    return state


def state_of(hass: HomeAssistant, platform: str, unique_id: str) -> Any:
    """The state object of an entity found by its unique ID."""
    return state_at(hass, entity_id(hass, platform, unique_id))


def placeholders(template: str) -> frozenset[str]:
    """The {placeholders} of a text, parsed as Home Assistant parses them."""
    return frozenset(
        field for _, field, _, _ in string.Formatter().parse(template) if field is not None
    )


def _field_problems(step: dict, result: Mapping[str, Any], selectors: dict) -> list[tuple]:
    """A form's fields without a label, and a choice of a translated
    selector without its text: the user would read the raw key."""
    problems: list[tuple] = []
    schema = result.get("data_schema")
    for key, value in (schema.schema.items() if schema is not None else ()):
        name = str(key)
        if isinstance(value, section):
            labels = step.get("sections", {}).get(name, {}).get("data", {})
            problems += [("no field label", result["step_id"], f"{name}.{inner}") for inner in map(str, value.schema.schema) if inner not in labels]
            continue
        if name not in step.get("data", {}):
            problems.append(("no field label", result["step_id"], name))
        if isinstance(value, SelectSelector) and (translation := value.config.get("translation_key")):
            texts = selectors.get(translation, {}).get("options", {})
            for option in value.config.get("options", []):
                choice = option["value"] if isinstance(option, dict) else option
                if choice not in texts:
                    problems.append(("no choice text", translation, choice))
    return problems


def flow_text_problems(texts: dict, result: Mapping[str, Any], selectors: dict | None = None) -> list[tuple]:
    """What the flow result `result` shows without a text, and every
    placeholder a text it shows uses that the code did not supply. `texts`
    are the flow's part of the English strings: `config`, `options` or a
    repair's `fix_flow`; `selectors` the strings' translated choices."""
    problems: list[tuple] = []
    shown: list[str] = []
    if result["type"] in (FlowResultType.FORM, FlowResultType.MENU):
        step = texts.get("step", {}).get(result["step_id"])
        if step is None:
            return [("no step texts", result["step_id"])]
        shown += [step.get("title", ""), step.get("description", "")]
    if result["type"] == FlowResultType.FORM:
        problems += _field_problems(step, result, selectors or {})
        shown += step.get("data_description", {}).values()
        for part in step.get("sections", {}).values():
            shown += [part.get("description", ""), *part.get("data_description", {}).values()]
        for error in (result.get("errors") or {}).values():
            if error in texts.get("error", {}):
                shown.append(texts["error"][error])
            else:
                problems.append(("no error text", result["step_id"], error))
    elif result["type"] == FlowResultType.MENU:
        # The frontend fills no placeholder into a menu's title (it shows
        # the braces), but into its description and button labels.
        if placeholders(step.get("title", "")):
            problems.append(("placeholder in a menu title", result["step_id"]))
        labels = step.get("menu_options", {})
        for option in result["menu_options"]:
            if option in labels:
                shown.append(labels[option])
            else:
                problems.append(("no menu option text", result["step_id"], option))
    elif result["type"] == FlowResultType.ABORT:
        if result["reason"] in texts.get("abort", {}):
            shown.append(texts["abort"][result["reason"]])
        else:
            problems.append(("no abort text", result["reason"]))
    elif result["type"] == FlowResultType.CREATE_ENTRY and result.get("description"):
        # The success dialog's text.
        if result["description"] in texts.get("create_entry", {}):
            shown.append(texts["create_entry"][result["description"]])
        else:
            problems.append(("no create_entry text", result["description"]))
    supplied = set(result.get("description_placeholders") or {})
    problems.extend(
        ("placeholder not supplied", result.get("step_id") or result.get("reason") or result.get("description"), missing)
        for text in shown
        if (missing := placeholders(text) - supplied)
    )
    return problems


@pytest.fixture(autouse=True)
def check_flow_texts() -> Iterator[None]:
    """Every form, menu and abort a BamBuddy flow shows has its texts, and
    every placeholder of a text it shows is supplied.

    Home Assistant core checks this with its check_translations fixture,
    which pytest-homeassistant-custom-component does not ship. Without the
    check, a dropped text or a renamed placeholder shows the user a raw key
    or a literal {placeholder}. Checked for the config, the options and the
    repair flows: the step's title and texts, a form's fields, choices,
    errors and sections, a menu's option labels, and the abort reason.
    Read from translations/en.json, which equals strings.json (test_strings).
    """
    english = translations("en")
    problems: list[tuple] = []
    original = FlowManager._async_handle_step

    def _texts(manager: FlowManager, flow: Any) -> dict | None:
        """The texts of the kind of flow `flow` is; None for a flow of
        another integration."""
        if isinstance(manager, OptionsFlowManager):
            entry = manager.hass.config_entries.async_get_entry(flow.handler)
            return english["options"] if entry and entry.domain == DOMAIN else None
        if isinstance(manager, ConfigEntriesFlowManager) and flow.handler == DOMAIN:
            return english["config"]
        if isinstance(manager, RepairsFlowManager) and flow.handler == DOMAIN:
            issue_id = getattr(flow, "issue_id", None) or flow.context.get("issue_id")
            issue = ir.async_get(manager.hass).async_get_issue(DOMAIN, issue_id)
            return english["issues"][issue.translation_key]["fix_flow"] if issue and issue.translation_key else None
        return None

    async def _checked(self: FlowManager, flow: Any, *args: Any, **kwargs: Any) -> Any:
        # Before the step: a repair that finishes deletes its issue.
        texts = _texts(self, flow)
        result = await original(self, flow, *args, **kwargs)
        if texts is not None:
            problems.extend(flow_text_problems(texts, result, english.get("selector", {})))
        return result

    with patch.object(FlowManager, "_async_handle_step", _checked):
        yield
    assert problems == []
