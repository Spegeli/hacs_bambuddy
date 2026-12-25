"""BamBuddy's print queue in Home Assistant: the sensor, the release button
and the actions -- release, print on this printer, cancel, move -- with
BamBuddy's refusals in words."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.bambuddy.api import BamBuddyApiError, BamBuddyNotFoundError, BamBuddyPermissionError

from tests.conftest import INTEGRATION, P1S, X1C, entity_id, load_fixture, printer_device_id, printer_uid, set_up, state_of
from tests.helpers import call_action


def _row(job_id: int, **fields: Any) -> dict[str, Any]:
    """A pending job pinned to the X1C (fields override)."""
    base = {**load_fixture("queue.json")[0], "id": job_id, "position": job_id, "printer_id": X1C, "manual_start": False}
    return {**base, **fields}


def _queue(api: SimpleNamespace, *rows: dict[str, Any]) -> None:
    api.get_queue.return_value = list(rows)


async def _act(hass: HomeAssistant, entry: Any, name: str, **data: Any) -> Any:
    return await call_action(hass, name, device_id=printer_device_id(hass, entry), **data)


# The sensor and the button


async def test_queue_sensor_counts_and_lists(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True), _row(2), _row(3, printer_id=P1S))
    entry = await set_up(hass, X1C, P1S)

    state = state_of(hass, "sensor", printer_uid(entry, "queue"))
    assert state.state == "2"
    jobs = state.attributes["jobs"]
    assert [(job["id"], job["waiting"], job["offer"]) for job in jobs] == [(1, "release", "release"), (2, "turn_next", "none")]
    # The job BamBuddy starts next, not the first one, which waits for its release.
    assert state.attributes["next_job"] == jobs[1]
    assert state.attributes["can_manage"] is True
    assert jobs[0]["thumbnail"] == f"/api/bambuddy/queue/{entry.entry_id}/1/thumbnail"
    assert state_of(hass, "sensor", printer_uid(entry, "queue", P1S)).state == "1"


async def test_the_next_job_is_the_first_while_every_job_waits(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True), _row(2, manual_start=True))
    entry = await set_up(hass, X1C)

    state = state_of(hass, "sensor", printer_uid(entry, "queue"))
    assert state.attributes["next_job"]["id"] == 1


async def test_the_queue_lists_stay_out_of_the_recorder(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    from custom_components.bambuddy.sensor import BamBuddyQueueSensor  # noqa: PLC0415

    assert {"jobs", "next_job"} <= BamBuddyQueueSensor._unrecorded_attributes


async def test_queue_sensor_unavailable_when_not_shown(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    bambuddy_api.get_queue.side_effect = BamBuddyPermissionError(403, "API key owner does not have 'queue:read_all' permission")
    entry = await set_up(hass, X1C)

    assert state_of(hass, "sensor", printer_uid(entry, "queue")).state == "unavailable"
    assert state_of(hass, "button", printer_uid(entry, "release_next_job")).state == "unavailable"


async def test_release_next_job_button(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1), _row(2, manual_start=True))
    entry = await set_up(hass, X1C)

    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id(hass, "button", printer_uid(entry, "release_next_job"))}, blocking=True
    )

    bambuddy_api.start_queue_item.assert_awaited_once_with(2, skip_filament_check=False)


async def test_release_next_job_none(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1))
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            "button", "press", {"entity_id": entity_id(hass, "button", printer_uid(entry, "release_next_job"))}, blocking=True
        )
    assert caught.value.translation_key == "queue_nothing_to_release"


async def test_no_manage_queue(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """Without Manage Queue: the list is shown, the button unavailable, the actions refuse before BamBuddy."""
    bambuddy_api.get_auth_me.return_value = {
        **load_fixture("auth_me_control.json"),
        "permissions": [p for p in load_fixture("auth_me_control.json")["permissions"] if p != "queue:update_all"],
    }
    _queue(bambuddy_api, _row(1, manual_start=True))
    entry = await set_up(hass, X1C)

    assert state_of(hass, "sensor", printer_uid(entry, "queue")).attributes["can_manage"] is False
    assert state_of(hass, "button", printer_uid(entry, "release_next_job")).state == "unavailable"
    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)
    assert caught.value.translation_key == "queue_no_permission"
    bambuddy_api.start_queue_item.assert_not_awaited()


# The actions


async def test_get_queue_response(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    entry = await set_up(hass, X1C)

    answer = await call_action(hass, "get_queue", response=True, device_id=printer_device_id(hass, entry))

    assert answer["can_manage"] is True
    assert answer["shown"] is True
    assert [job["id"] for job in answer["jobs"]] == [1]


async def test_release_staged_job(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "release_queue_job", job_id=1)

    bambuddy_api.update_queue_item.assert_not_awaited()
    bambuddy_api.start_queue_item.assert_awaited_once_with(1, skip_filament_check=False)


async def test_release_scheduled_job_clears_time(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, scheduled_time="2099-01-01T14:00:00+00:00"))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "release_queue_job", job_id=1)

    bambuddy_api.update_queue_item.assert_awaited_once_with(1, {"scheduled_time": None})
    bambuddy_api.start_queue_item.assert_not_awaited()


async def test_print_here_pins_and_clears_model(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(4, printer_id=None, target_model="X1C"))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "release_queue_job", job_id=4)

    bambuddy_api.update_queue_item.assert_awaited_once_with(4, {"printer_id": X1C, "target_model": None, "scheduled_time": None})
    bambuddy_api.start_queue_item.assert_not_awaited()


async def test_print_here_clears_mapping_from_other_printer(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """A model job BamBuddy held for another printer: its mapping was made for that printer's slots."""
    _queue(bambuddy_api, _row(6, printer_id=P1S, target_model="X1C", manual_start=True, filament_short=True))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "release_queue_job", job_id=6)

    bambuddy_api.update_queue_item.assert_awaited_once_with(
        6, {"printer_id": X1C, "target_model": None, "scheduled_time": None, "ams_mapping": None}
    )
    bambuddy_api.start_queue_item.assert_awaited_once_with(6, skip_filament_check=False)


async def test_print_here_refuses_wrong_model(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """A file BamBuddy would send to any printer: refused here where it cannot run.
    (Unassigned jobs of another model are not listed; a model job's file can still differ.)"""
    _queue(bambuddy_api, _row(4, printer_id=None, target_model="X1C", sliced_for_model="A1"))
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=4)

    assert caught.value.translation_key == "queue_wrong_model"
    bambuddy_api.update_queue_item.assert_not_awaited()


async def test_job_of_other_printer_refused_no_patch(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(5, printer_id=P1S, manual_start=True))
    entry = await set_up(hass, X1C, P1S)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=5)

    assert caught.value.translation_key == "queue_job_gone"
    bambuddy_api.update_queue_item.assert_not_awaited()
    bambuddy_api.start_queue_item.assert_not_awaited()


async def test_release_filament_short_lines(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    deficit = [
        {"slot_id": 1, "ams_id": 0, "tray_id": 1, "filament_type": "PLA", "required_grams": 48.0, "remaining_grams": 20.0},
        {"slot_id": 2, "ams_id": None, "tray_id": None, "filament_type": "PETG", "required_grams": 12.0, "remaining_grams": None},
    ]
    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = BamBuddyApiError(
        409, "insufficient_filament", "POST /queue/1/start", {"code": "insufficient_filament", "deficit": deficit}
    )
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    said = caught.value.translation_placeholders or {}
    assert caught.value.translation_key == "queue_filament_short"
    assert said["slots"] == "A2 PLA 48/20 g; PETG 12/? g"
    assert json.loads(said["deficit"]) == [
        {"ams_id": 0, "tray_id": 1, "type": "PLA", "required": 48.0, "remaining": 20.0},
        {"ams_id": None, "tray_id": None, "type": "PETG", "required": 12.0, "remaining": None},
    ]


async def test_release_ignore_filament(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "release_queue_job", job_id=1, ignore_filament=True)

    bambuddy_api.start_queue_item.assert_awaited_once_with(1, skip_filament_check=True)


async def test_release_unmatched_filament(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = BamBuddyApiError(
        409, "unmatched_filament", "POST /queue/1/start", {"code": "unmatched_filament", "missing": ["PETG", "TPU"]}
    )
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    assert caught.value.translation_key == "queue_filament_missing"
    assert (caught.value.translation_placeholders or {})["materials"] == "PETG, TPU"


async def test_release_unmatched_filament_names_the_short_spools_too(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """BamBuddy 1.4.1 asks a missing filament first and puts the short spools
    in the same answer (#3966): Release anyway skips both checks."""
    deficit = [{"ams_id": 0, "tray_id": 1, "filament_type": "PLA", "required_grams": 48.2, "remaining_grams": 20.0}]
    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = BamBuddyApiError(
        409,
        "unmatched_filament",
        "POST /queue/1/start",
        {"code": "unmatched_filament", "missing": ["PETG"], "deficit": deficit},
    )
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    said = caught.value.translation_placeholders or {}
    assert caught.value.translation_key == "queue_filament_missing_short"
    assert said["materials"] == "PETG"
    assert json.loads(said["missing"]) == ["PETG"]
    assert said["slots"] == "A2 PLA 48/20 g"
    assert json.loads(said["deficit"]) == [{"ams_id": 0, "tray_id": 1, "type": "PLA", "required": 48.2, "remaining": 20.0}]


async def test_cancel_job(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1))
    entry = await set_up(hass, X1C)
    reads = bambuddy_api.get_queue.await_count

    await _act(hass, entry, "cancel_queue_job", job_id=1)

    bambuddy_api.cancel_queue_item.assert_awaited_once_with(1)
    # Read before the write and after it.
    assert bambuddy_api.get_queue.await_count == reads + 2


async def test_move_job_sends_only_here(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """The X1C's jobs at places 2, 5, 9; the P1S's job at 3 keeps its place."""
    _queue(bambuddy_api, _row(1, position=2), _row(2, position=5), _row(3, position=9), _row(4, position=3, printer_id=P1S))
    entry = await set_up(hass, X1C, P1S)

    await _act(hass, entry, "move_queue_job", job_id=3, position=1)

    bambuddy_api.reorder_queue.assert_awaited_once_with([(3, 2), (1, 5), (2, 9)])


async def test_a_move_to_its_place_sends_nothing(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, position=2), _row(2, position=5))
    entry = await set_up(hass, X1C)

    await _act(hass, entry, "move_queue_job", job_id=1, position=1)

    bambuddy_api.reorder_queue.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (BamBuddyNotFoundError(404, "Queue item not found"), "queue_job_gone"),
        (BamBuddyPermissionError(403, "You can only start your own queue items"), "queue_not_own"),
        (BamBuddyPermissionError(403, "This job waits for review by an admin"), "queue_awaiting_review"),
        (BamBuddyPermissionError(403, "API key owner does not have 'queue:update_all' permission"), "queue_owner_lacks"),
        (BamBuddyPermissionError(403, "API key does not have 'can_queue' permission"), "queue_no_permission"),
        (BamBuddyApiError(400, "Can only start pending items, current status: 'printing'"), "queue_job_not_waiting"),
        (BamBuddyApiError(400, "A caller limited to certain printers must queue to a specific printer"), "queue_printer_limited"),
        (BamBuddyApiError(409, "Item is being dispatched — cancel it first"), "queue_dispatching"),
        (BamBuddyApiError(400, "Budget exceeded"), "queue_refused"),
    ],
)
async def test_queue_refusals(hass: HomeAssistant, bambuddy_api: SimpleNamespace, error: BamBuddyApiError, key: str) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = error
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    assert caught.value.translation_key == key


async def test_a_cancel_of_a_started_job(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1))
    bambuddy_api.cancel_queue_item.side_effect = BamBuddyApiError(400, "Cannot cancel item with status 'printing'")
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "cancel_queue_job", job_id=1)

    assert caught.value.translation_key == "queue_job_not_waiting"


async def test_a_server_error_is_a_command_error(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = BamBuddyApiError(500, "Internal Server Error")
    entry = await set_up(hass, X1C)

    with pytest.raises(HomeAssistantError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    assert caught.value.translation_key == "command_failed"


async def test_release_next_prefers_a_release_and_never_an_unassigned_job(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(
        bambuddy_api,
        _row(1, position=1, printer_id=None, target_model=None),
        _row(2, position=2, printer_id=None, target_model="X1C"),
        _row(3, position=3, manual_start=True),
    )
    entry = await set_up(hass, X1C)
    press = {"entity_id": entity_id(hass, "button", printer_uid(entry, "release_next_job"))}

    await hass.services.async_call("button", "press", press, blocking=True)
    bambuddy_api.start_queue_item.assert_awaited_once_with(3, skip_filament_check=False)
    bambuddy_api.update_queue_item.assert_not_awaited()

    _queue(bambuddy_api, _row(1, position=1, printer_id=None, target_model=None), _row(2, position=2, printer_id=None, target_model="X1C"))
    await hass.services.async_call("button", "press", press, blocking=True)
    bambuddy_api.update_queue_item.assert_awaited_once_with(2, {"printer_id": X1C, "target_model": None, "scheduled_time": None})

    _queue(bambuddy_api, _row(1, position=1, printer_id=None, target_model=None))
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call("button", "press", press, blocking=True)
    assert caught.value.translation_key == "queue_nothing_to_release"


async def test_a_pinned_job_of_another_model_is_refused(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    _queue(bambuddy_api, _row(1, manual_start=True, sliced_for_model="A1"))
    entry = await set_up(hass, X1C)

    with pytest.raises(ServiceValidationError) as caught:
        await _act(hass, entry, "release_queue_job", job_id=1)

    assert caught.value.translation_key == "queue_wrong_model"
    bambuddy_api.start_queue_item.assert_not_awaited()


async def test_get_queue_says_whether_it_was_read(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    bambuddy_api.get_queue.side_effect = BamBuddyPermissionError(403, "API key owner does not have 'queue:read_all' permission")
    entry = await set_up(hass, X1C)

    answer = await call_action(hass, "get_queue", response=True, device_id=printer_device_id(hass, entry))

    assert answer == {"jobs": [], "can_manage": True, "shown": False}


async def test_a_refused_key_on_a_write_goes_to_the_key_guard(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    from custom_components.bambuddy.api import BamBuddyAuthError  # noqa: PLC0415
    from custom_components.bambuddy.key import KeyGuard  # noqa: PLC0415

    _queue(bambuddy_api, _row(1, manual_start=True))
    bambuddy_api.start_queue_item.side_effect = BamBuddyAuthError(401, "Invalid API key")
    entry = await set_up(hass, X1C)

    with patch.object(KeyGuard, "async_refused", return_value=HomeAssistantError("key")) as refused:
        with pytest.raises(HomeAssistantError, match="key"):
            await _act(hass, entry, "release_queue_job", job_id=1)
    refused.assert_awaited_once()


def test_the_actions_name_the_queue_sensors_attribute_as_shown() -> None:
    """Home Assistant shows the Queue sensor's attributes by these names: the
    actions' help names the attribute Jobs as the user sees it."""
    for name in ("strings.json", "translations/de.json"):
        texts = json.loads((INTEGRATION / name).read_text(encoding="utf-8"))
        shown = texts["entity"]["sensor"]["queue"]["state_attributes"]
        assert set(shown) == {"jobs", "next_job", "can_manage"}
        jobs = shown["jobs"]["name"]
        for action in ("release_queue_job", "cancel_queue_job", "move_queue_job"):
            assert jobs in texts["services"][action]["fields"]["job_id"]["description"], (name, action)
