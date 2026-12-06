"""BamBuddy's live connection: a push of a printer's change reads that
printer at once, at most once a second."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
import copy
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import PropertyMock, patch

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.bambuddy.api import (
    BamBuddyApiError,
    BamBuddyAuthError,
    BamBuddyBadAnswerError,
    BamBuddyConnectionError,
    BamBuddyNotFoundError,
    BamBuddyNotJsonError,
    BamBuddyPermissionError,
)
from custom_components.bambuddy.key import KeyGuard
from custom_components.bambuddy.live import async_test, failure_kind, live_settings

from tests.conftest import (
    A1_MINI,
    H2D,
    P1S,
    WS_TOKEN,
    X1C,
    X1E,
    make_entry,
    next_refresh,
    printer_uid,
    set_up,
    setup_integration,
    state_of,
)
from tests.helpers import FakeSocket, never_answers, settle, socket_ready


def _reads(bambuddy_api: SimpleNamespace, printer_id: int) -> int:
    """How often the printer's status was read."""
    return sum(1 for call in bambuddy_api.get_status.await_args_list if call.args == (printer_id,))


def _tokens(bambuddy_api: SimpleNamespace) -> int:
    return int(bambuddy_api.get_ws_token.await_count)


class SlowCloseSocket(FakeSocket):
    """A socket whose close takes its time: aiohttp waits up to two seconds
    for BamBuddy's answer to it."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def close(self) -> bool:
        self.closes += 1
        await self.release.wait()
        self.closed = True
        return True


def _held_back(bambuddy_api: SimpleNamespace) -> asyncio.Event:
    """The status reads wait for the event: a read under way."""
    release = asyncio.Event()
    answer = bambuddy_api.get_status.side_effect

    async def slow(printer_id: int) -> dict[str, Any]:
        await release.wait()
        return answer(printer_id)  # type: ignore[no-any-return]

    bambuddy_api.get_status.side_effect = slow
    return release


# --- A push reads the printer ---------------------------------------------------


async def test_a_push_reads_the_printer_at_once(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """The light went off on the printer: BamBuddy tells, and the light
    shows off -- not at the next poll."""
    entry = await set_up(hass, X1C)
    before = _reads(bambuddy_api, X1C)
    bambuddy_api.statuses[X1C]["chamber_light"] = False

    entry.runtime_data.printers[X1C].async_pushed()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _reads(bambuddy_api, X1C) == before + 1
    assert state_of(hass, "light", printer_uid(entry, "chamber_light")).state == "off"


async def test_a_flood_of_pushes_reads_once_a_second(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A heating printer tells of every degree: one read now, one a second
    later for all that came meanwhile, none more -- for each printer alike."""
    printers = (X1C, A1_MINI, P1S, H2D, X1E)
    entry = await set_up(hass, *printers)
    before = {printer: _reads(bambuddy_api, printer) for printer in printers}

    for _ in range(10):
        for printer in printers:
            entry.runtime_data.printers[printer].async_pushed()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert {printer: _reads(bambuddy_api, printer) - before[printer] for printer in printers} == dict.fromkeys(printers, 1)

    await next_refresh(hass, freezer, 1.0)
    assert {printer: _reads(bambuddy_api, printer) - before[printer] for printer in printers} == dict.fromkeys(printers, 2)

    await next_refresh(hass, freezer, 5.0)
    assert {printer: _reads(bambuddy_api, printer) - before[printer] for printer in printers} == dict.fromkeys(printers, 2)


async def test_a_push_during_a_read_reads_once_more_after_it(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """What BamBuddy tells while a read is under way comes with one read
    after it; the read under way is never cut short (its entities would
    go unavailable)."""
    entry = await set_up(hass, X1C)
    coordinator = entry.runtime_data.printers[X1C]
    before = _reads(bambuddy_api, X1C)
    release = _held_back(bambuddy_api)

    coordinator.async_pushed()
    await hass.async_block_till_done()
    coordinator.async_pushed()
    coordinator.async_pushed()
    freezer.tick(2)
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _reads(bambuddy_api, X1C) == before + 2
    assert coordinator.last_update_success


@pytest.mark.parametrize("why", ["shut down", "stopping", "replaced", "reloading"])
async def test_a_push_starts_nothing_when_the_printer_is_on_its_way_out(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, why: str
) -> None:
    """Shut down, Home Assistant stopping, another printer under the number,
    the entry about to reload: no read, no task, no timer."""
    entry = await set_up(hass, X1C)
    coordinator = entry.runtime_data.printers[X1C]
    before = _reads(bambuddy_api, X1C)
    with (
        patch.object(entry, "async_create_background_task") as started,
        patch.object(type(hass), "is_stopping", new_callable=PropertyMock, return_value=why == "stopping"),
    ):
        if why == "shut down":
            await coordinator.async_shutdown()
        coordinator.replaced = why == "replaced"
        entry.runtime_data.reloading = why == "reloading"
        coordinator.async_pushed()
        await hass.async_block_till_done()

        started.assert_not_called()
        assert coordinator._push_later is None
    coordinator.replaced = entry.runtime_data.reloading = False
    assert _reads(bambuddy_api, X1C) == before


async def test_no_read_starts_once_home_assistant_stops(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """Home Assistant stops: it cancels the background tasks, the push read
    among them, before it says it stops. The read wanted meanwhile starts
    no task and no timer after it -- nobody would end them."""
    entry = await set_up(hass, X1C)
    coordinator = entry.runtime_data.printers[X1C]
    _held_back(bambuddy_api)
    coordinator.async_pushed()
    await hass.async_block_till_done()
    # Another change while the read is under way: one more read is wanted.
    coordinator.async_pushed()
    before = _reads(bambuddy_api, X1C)
    reads = [task for task in entry._background_tasks if task.get_name().endswith("push read")]
    assert len(reads) == 1

    with (
        patch.object(entry, "async_create_background_task") as started,
        patch.object(type(hass), "is_stopping", new_callable=PropertyMock, return_value=True),
    ):
        reads[0].cancel()
        await asyncio.gather(*reads, return_exceptions=True)
        started.assert_not_called()
        assert coordinator._push_later is None
    assert _reads(bambuddy_api, X1C) == before


async def test_reads_of_a_printer_take_turns(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """A poll under way answered before the light went off; BamBuddy tells
    of the change, and the push read waits for the poll -- the newer state
    is the one that stays. (Home Assistant 2025.5 runs a coordinator's
    refreshes side by side.)"""
    entry = await set_up(hass, X1C)
    coordinator = entry.runtime_data.printers[X1C]
    light = printer_uid(entry, "chamber_light")
    stale = copy.deepcopy(bambuddy_api.statuses[X1C])
    answer = bambuddy_api.get_status.side_effect
    release = asyncio.Event()
    first = True

    async def poll_then_push(printer_id: int) -> dict[str, Any]:
        nonlocal first
        if first:
            first = False
            await release.wait()
            return stale
        return answer(printer_id)  # type: ignore[no-any-return]

    bambuddy_api.get_status.side_effect = poll_then_push
    poll = hass.async_create_task(coordinator.async_refresh())
    # Not async_block_till_done: it would wait for the poll held back.
    for _ in range(5):
        await asyncio.sleep(0)
    bambuddy_api.statuses[X1C]["chamber_light"] = False
    coordinator.async_pushed()
    for _ in range(5):
        await asyncio.sleep(0)
    release.set()
    await poll
    await hass.async_block_till_done(wait_background_tasks=True)

    assert state_of(hass, "light", light).state == "off"


async def test_a_push_during_a_command_keeps_the_command_guard(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """A read that a command overtook answers with the state from before
    it: the light the command switched does not jump back."""
    entry = await set_up(hass, X1C)
    coordinator = entry.runtime_data.printers[X1C]
    bambuddy_api.statuses[X1C]["chamber_light"] = False
    await coordinator.async_refresh()
    light = printer_uid(entry, "chamber_light")
    assert state_of(hass, "light", light).state == "off"
    stale = copy.deepcopy(bambuddy_api.statuses[X1C])
    stale["chamber_light"] = True
    release = asyncio.Event()

    async def old_answer(printer_id: int) -> dict[str, Any]:
        await release.wait()
        return stale

    bambuddy_api.get_status.side_effect = old_answer
    coordinator.async_pushed()
    await hass.async_block_till_done()
    coordinator.note_command()
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert state_of(hass, "light", light).state == "off"


# --- The live connection -----------------------------------------------------------


async def _later_open(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Past the next attempt, whose socket stays open."""
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await settle(hass)


async def _connected(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory, *printers: int
) -> tuple[MockConfigEntry, FakeSocket]:
    """An entry whose live connection is open: the setup's attempt finds no
    socket (the tests' default), the next one -- a second later -- this one."""
    entry = await set_up(hass, *(printers or (X1C,)))
    socket = socket_ready(bambuddy_api)
    await _later_open(hass, freezer, 1.3)
    return entry, socket


@pytest.fixture
def steady_waits() -> Iterator[None]:
    """The waits between attempts without their jitter."""
    with patch("custom_components.bambuddy.live.random.uniform", return_value=1.0):
        yield


@pytest.mark.usefixtures("steady_waits")
async def test_the_live_connection_takes_a_token_and_connects(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live

    bambuddy_api.open_socket.assert_awaited_with(WS_TOKEN)
    assert live.connected
    assert live.diagnostics()["connections"] == 1

    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not live.connected


@pytest.mark.usefixtures("steady_waits")
async def test_a_message_of_no_known_type_is_ignored_and_the_socket_stays(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A "type" that is a list or an object is no message we know: counted,
    and the connection goes on -- the next push is read."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    before = _reads(bambuddy_api, X1C)

    socket.push({"type": ["printer_status"], "printer_id": X1C})
    socket.push({"type": {"a": 1}})
    # Read only if the socket went on after the two.
    socket.push({"type": "printer_status", "printer_id": X1C, "data": {}})
    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _reads(bambuddy_api, X1C) == before + 1
    live = entry.runtime_data.live.diagnostics()
    assert (live["messages"], live["ignored"]) == (1, 2)


@pytest.mark.usefixtures("steady_waits")
async def test_a_status_push_reads_that_printer(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A change of a printer of this entry reads it; another printer's, a
    message of another kind and anything unreadable are counted, nothing more."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    before = _reads(bambuddy_api, X1C)

    socket.push({"type": "printer_status", "printer_id": X1C, "data": {}})
    socket.push({"type": "printer_status", "printer_id": 99, "data": {}})
    for unread in ({"type": "archive_created", "data": {"id": 3}}, "not json", ["a list"], {"type": "printer_status", "printer_id": True}):
        socket.push(unread)
    socket.send(aiohttp.WSMsgType.BINARY, b"\x00")
    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)

    assert _reads(bambuddy_api, X1C) == before + 1
    live = entry.runtime_data.live.diagnostics()
    assert (live["messages"], live["other_printers"], live["ignored"]) == (1, 1, 5)
    assert live["last_message"] is not None

    # The end of a print reads it too -- at once, not at the next poll
    # (the next socket two seconds later: the waits grow).
    socket = socket_ready(bambuddy_api)
    await _later_open(hass, freezer, 2.3)
    socket.push({"type": "print_complete", "printer_id": X1C, "data": {"status": "completed"}})
    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _reads(bambuddy_api, X1C) == before + 2


@pytest.mark.usefixtures("steady_waits")
async def test_spool_events_read_the_inventory(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A spool assigned, linked by its chip or changed in the inventory reads
    the inventory -- whichever printer it names, or none."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    with patch.object(type(entry.runtime_data.inventory), "async_pushed") as pushed:
        socket.push({"type": "spool_assignment_changed", "printer_id": 99, "data": {}})
        socket.push({"type": "spool_auto_assigned", "printer_id": X1C, "data": {}})
        socket.push({"type": "inventory_changed", "data": {}})
        socket.end()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert pushed.call_count == 3
    live = entry.runtime_data.live.diagnostics()
    assert (live["messages"], live["other_printers"], live["ignored"]) == (3, 0, 0)


@pytest.mark.usefixtures("steady_waits")
async def test_a_print_start_or_end_reads_the_queue(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A job started or ended: the queue changed. A status message does not read it."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    with patch.object(type(entry.runtime_data.queue), "async_pushed") as pushed:
        socket.push({"type": "printer_status", "printer_id": X1C, "data": {}})
        socket.push({"type": "print_start", "printer_id": X1C, "data": {}})
        socket.push({"type": "print_complete", "printer_id": X1C, "data": {}})
        socket.push({"type": "print_complete", "printer_id": 99, "data": {}})
        socket.end()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert pushed.call_count == 2


@pytest.mark.usefixtures("steady_waits")
async def test_a_closed_socket_reconnects_with_a_new_token(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """BamBuddy closed it (4401: the key changed) or aiohttp's heartbeat
    found it dead: a new token, a new socket -- no new key asked for."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    tokens = _tokens(bambuddy_api)

    socket.end(4401)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.live.diagnostics()["last_error"] == "closed 4401"

    socket = socket_ready(bambuddy_api)
    await _later_open(hass, freezer, 2.3)
    assert _tokens(bambuddy_api) == tokens + 1
    assert entry.runtime_data.live.connected

    socket.send(aiohttp.WSMsgType.ERROR, aiohttp.ServerTimeoutError())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.live.diagnostics()["last_error"] == "closed 1006"
    assert not entry.runtime_data.live.connected
    assert hass.config_entries.flow.async_progress() == []


@pytest.mark.usefixtures("steady_waits")
async def test_the_waits_grow_and_settle(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """No socket: the next attempt after 1, 2, 4 … s, at most 60; after a
    connection that held a minute, after a second again -- one that held
    only a few seconds lets them grow on."""
    await set_up(hass, X1C)
    attempts = _tokens(bambuddy_api)

    for wait in (1, 2, 4, 8, 16, 32, 60, 60):
        await next_refresh(hass, freezer, wait - 0.8)
        assert _tokens(bambuddy_api) == attempts, wait
        await next_refresh(hass, freezer, 0.9)
        attempts += 1
        assert _tokens(bambuddy_api) == attempts, wait

    # A connection of a minute and more: then a second's wait again.
    socket = socket_ready(bambuddy_api)
    await _later_open(hass, freezer, 60.2)
    attempts += 1
    await _later_open(hass, freezer, 61)
    bambuddy_api.open_socket.side_effect = BamBuddyConnectionError("WebSocket: refused")
    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)
    await next_refresh(hass, freezer, 1.1)
    assert _tokens(bambuddy_api) == attempts + 1
    attempts += 1

    # A connection of a few seconds: the waits go on growing.
    socket = socket_ready(bambuddy_api)
    await _later_open(hass, freezer, 2.1)
    attempts += 1
    await _later_open(hass, freezer, 5)
    bambuddy_api.open_socket.side_effect = BamBuddyConnectionError("WebSocket: refused")
    socket.end()
    await hass.async_block_till_done(wait_background_tasks=True)
    await next_refresh(hass, freezer, 3.0)
    assert _tokens(bambuddy_api) == attempts
    await next_refresh(hass, freezer, 1.2)
    assert _tokens(bambuddy_api) == attempts + 1


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (BamBuddyNotFoundError(404, "HTTP 404", "GET /ws"), "HTTP 404"),
        (BamBuddyPermissionError(403, "HTTP 403", "GET /ws"), "HTTP 403"),
    ],
)
@pytest.mark.usefixtures("steady_waits")
async def test_a_socket_the_proxy_refuses_retries_quietly(
    hass: HomeAssistant,
    bambuddy_api: SimpleNamespace,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    error: BamBuddyApiError,
    kind: str,
) -> None:
    """A proxy that does not pass WebSockets (404), or one that refuses them
    (403): the poll carries on, the key stays as it is, the log says it once."""
    caplog.set_level(logging.DEBUG, logger="custom_components.bambuddy.live")
    bambuddy_api.open_socket.side_effect = error
    with patch.object(KeyGuard, "async_read_refused") as refused:
        entry = await set_up(hass, X1C)
        reads = _reads(bambuddy_api, X1C)
        for wait in (1.1, 2.1, 4.1):
            await next_refresh(hass, freezer, wait)
        await next_refresh(hass, freezer)

    assert entry.runtime_data.live.diagnostics()["last_error"] == kind
    refused.assert_not_called()
    assert _reads(bambuddy_api, X1C) > reads
    assert caplog.text.count(kind) == 1


@pytest.mark.usefixtures("steady_waits")
async def test_an_unknown_key_asks_the_key_guard_once(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """BamBuddy does not know the key (401): the guard checks it and decides
    on a new one -- once, not at every attempt. A token BamBuddy keeps from
    a key whose owner may not connect (403) is no fault of the key: the
    integration reads as it always did, the guard hears nothing."""
    bambuddy_api.get_ws_token.side_effect = BamBuddyAuthError(401, "Invalid API key", "POST /auth/ws-token")
    with patch.object(KeyGuard, "async_read_refused") as refused:
        entry = await set_up(hass, X1C)
        for wait in (1.1, 2.1):
            await next_refresh(hass, freezer, wait)
        assert refused.call_count == 1
        bambuddy_api.get_ws_token.side_effect = BamBuddyPermissionError(403, "nope", "POST /auth/ws-token")
        for wait in (4.1, 8.1):
            await next_refresh(hass, freezer, wait)
        assert refused.call_count == 1
    bambuddy_api.open_socket.assert_not_awaited()
    assert entry.runtime_data.live.diagnostics()["last_error"] == "HTTP 403"


@pytest.mark.usefixtures("steady_waits")
async def test_unload_ends_the_socket(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    tokens = _tokens(bambuddy_api)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    # An attempt after the unload would fail at once, not hang on a socket.
    bambuddy_api.open_socket.side_effect = BamBuddyConnectionError("WebSocket: refused")

    assert socket.closes >= 1
    await next_refresh(hass, freezer, 120)
    assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_no_attempt_once_home_assistant_stops(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live
    tokens = _tokens(bambuddy_api)

    with patch.object(type(hass), "is_stopping", new_callable=PropertyMock, return_value=True):
        socket.end(1001)
        await hass.async_block_till_done(wait_background_tasks=True)
        # No timer either: nobody would cancel it any more.
        assert live._later is None
        await next_refresh(hass, freezer, 120)
        assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_no_attempt_starts_while_home_assistant_stops(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace
) -> None:
    entry = await set_up(hass, X1C)
    tokens = _tokens(bambuddy_api)

    with patch.object(type(hass), "is_stopping", new_callable=PropertyMock, return_value=True):
        entry.runtime_data.live._async_attempt()
        await hass.async_block_till_done()

    assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_an_unforeseen_failure_stays_in_the_connection(
    hass: HomeAssistant,
    bambuddy_api: SimpleNamespace,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nothing leaves the connection's task -- Home Assistant would log its
    text, and an error's text may carry the URL with the token: only its
    kind is kept, and the next attempt comes."""
    caplog.set_level(logging.DEBUG)
    bambuddy_api.open_socket.side_effect = ValueError(f"http://bambuddy.local/api/v1/ws?token={WS_TOKEN}")
    entry = await set_up(hass, X1C)
    tokens = _tokens(bambuddy_api)

    await next_refresh(hass, freezer, 1.1)

    assert entry.runtime_data.live.diagnostics()["last_error"] == "ValueError"
    assert _tokens(bambuddy_api) == tokens + 1
    assert WS_TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (BamBuddyBadAnswerError(200, "No token in the answer", "POST /auth/ws-token"), "no token in the answer"),
        (BamBuddyNotJsonError(200, "The answer is not JSON"), "not BamBuddy's answer"),
    ],
)
async def test_a_token_answer_that_is_none_says_so(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, error: BamBuddyApiError, kind: str
) -> None:
    """Not an HTTP error: a proxy's page, or an answer without the token."""
    bambuddy_api.get_ws_token.side_effect = error
    entry = await set_up(hass, X1C)

    assert entry.runtime_data.live.diagnostics()["last_error"] == kind
    bambuddy_api.open_socket.assert_not_awaited()


# --- The gap between two pushed reads -------------------------------------------


async def test_a_wider_gap_spaces_the_pushed_reads(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """Every 5 seconds at most: the first push reads at once, what comes in
    the five seconds after is read once at their end."""
    entry = await set_up(hass, X1C)
    printer = entry.runtime_data.printers[X1C]
    printer.push_gap = 5
    before = _reads(bambuddy_api, X1C)

    printer.async_pushed()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _reads(bambuddy_api, X1C) == before + 1
    for seconds in (1, 2):
        printer.async_pushed()
        await next_refresh(hass, freezer, seconds)
        assert _reads(bambuddy_api, X1C) == before + 1
    await next_refresh(hass, freezer, 2.1)
    assert _reads(bambuddy_api, X1C) == before + 2


async def test_a_new_gap_rearms_a_waiting_read(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """A read that waits takes the new gap at once, either way."""
    entry = await set_up(hass, X1C)
    printer = entry.runtime_data.printers[X1C]
    printer.push_gap = 5
    printer.async_pushed()
    await hass.async_block_till_done(wait_background_tasks=True)
    before = _reads(bambuddy_api, X1C)

    printer.async_pushed()
    printer.push_gap = 1
    await next_refresh(hass, freezer, 1.1)
    assert _reads(bambuddy_api, X1C) == before + 1

    printer.async_pushed()
    printer.push_gap = 5
    await next_refresh(hass, freezer, 1.1)
    assert _reads(bambuddy_api, X1C) == before + 1
    await next_refresh(hass, freezer, 4.0)
    assert _reads(bambuddy_api, X1C) == before + 2


# --- Configure's settings at work -----------------------------------------------


@pytest.mark.parametrize(
    ("stored", "enabled", "gap"),
    [
        ({}, True, 1),
        ({"live_updates": False, "push_gap": 2}, False, 2),
        ({"live_updates": True, "push_gap": 5}, True, 5),
        # Edited by hand: only what Configure stores counts.
        ({"push_gap": 3}, True, 1),
        ({"push_gap": "5"}, True, 1),
        ({"push_gap": 5.0}, True, 1),
        ({"push_gap": True}, True, 1),
        ({"live_updates": "no"}, True, 1),
    ],
)
def test_the_stored_settings_are_read_with_care(stored: dict[str, Any], enabled: bool, gap: int) -> None:
    assert live_settings({"printers": [], **stored}) == (enabled, gap)


async def test_live_updates_off_at_setup_open_nothing(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry = make_entry(hass, X1C, live_updates=False)
    await setup_integration(hass, entry)

    await next_refresh(hass, freezer, 120)

    bambuddy_api.get_ws_token.assert_not_awaited()
    assert entry.runtime_data.live.diagnostics()["enabled"] is False


@pytest.mark.usefixtures("steady_waits")
async def test_saving_live_updates_off_ends_the_socket_without_a_reload(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    runtime = entry.runtime_data

    with patch.object(hass.config_entries, "async_reload") as reload:
        hass.config_entries.async_update_entry(entry, options={**entry.options, "live_updates": False})
        await hass.async_block_till_done(wait_background_tasks=True)

    reload.assert_not_called()
    assert entry.runtime_data is runtime
    assert socket.closes == 1
    assert not runtime.live.connected


async def test_saving_live_updates_on_connects_at_once(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    entry = make_entry(hass, X1C, live_updates=False)
    await setup_integration(hass, entry)
    runtime = entry.runtime_data
    socket_ready(bambuddy_api)

    hass.config_entries.async_update_entry(entry, options={**entry.options, "live_updates": True})
    await settle(hass)

    assert entry.runtime_data is runtime
    assert runtime.live.connected


async def test_saving_a_gap_reaches_every_printer(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    entry = await set_up(hass, X1C, A1_MINI)
    runtime = entry.runtime_data

    with patch.object(hass.config_entries, "async_reload") as reload:
        hass.config_entries.async_update_entry(entry, options={**entry.options, "push_gap": 5})
        await hass.async_block_till_done(wait_background_tasks=True)

    reload.assert_not_called()
    assert entry.runtime_data is runtime
    assert {printer.push_gap for printer in runtime.printers.values()} == {5}


@pytest.mark.usefixtures("steady_waits")
async def test_two_quick_saves_end_in_the_last_state(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """Off and on again in two saves without a pause: two listener runs,
    one socket in the end."""
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    second = socket_ready(bambuddy_api)

    hass.config_entries.async_update_entry(entry, options={**entry.options, "live_updates": False})
    hass.config_entries.async_update_entry(entry, options={**entry.options, "live_updates": True})
    await settle(hass)

    live = entry.runtime_data.live
    assert socket.closes == 1
    assert live.connected
    assert live._socket is second


# --- Switched off and on; a test of the connection ------------------------------


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (BamBuddyBadAnswerError(200, "No token in the answer", "POST /auth/ws-token"), "no token in the answer"),
        (BamBuddyNotJsonError(200, "The answer is not JSON"), "not BamBuddy's answer"),
        (BamBuddyNotFoundError(404, "HTTP 404", "GET /ws"), "HTTP 404"),
        (BamBuddyPermissionError(403, "API key lacks websocket:connect", "POST /auth/ws-token"), "HTTP 403"),
        (BamBuddyAuthError(401, "Invalid API key", "POST /auth/ws-token"), "HTTP 401"),
        (BamBuddyConnectionError("WebSocket: ClientConnectorError"), "WebSocket: ClientConnectorError"),
        (TimeoutError(), "TimeoutError"),
        (ValueError(f"http://bambuddy.local/api/v1/ws?token={WS_TOKEN}"), "ValueError"),
    ],
)
def test_failure_kinds_name_no_address(error: BaseException, kind: str) -> None:
    """What failed, by kind: BamBuddy's own text and an error's text (it may
    carry the URL with the token) never come through."""
    assert failure_kind(error) == kind


@pytest.mark.usefixtures("steady_waits")
async def test_switching_off_ends_the_socket_and_every_attempt(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live
    tokens = _tokens(bambuddy_api)

    live.async_set_enabled(False)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert socket.closes == 1
    assert not live.connected
    assert live._later is None
    assert live.diagnostics()["enabled"] is False
    await next_refresh(hass, freezer, 120)
    assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_switching_on_again_connects_at_once(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, _socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live
    live.async_set_enabled(False)
    await hass.async_block_till_done(wait_background_tasks=True)
    tokens = _tokens(bambuddy_api)
    socket_ready(bambuddy_api)

    live.async_set_enabled(True)
    await settle(hass)

    assert _tokens(bambuddy_api) == tokens + 1
    assert live.connected
    assert live.diagnostics()["enabled"] is True


@pytest.mark.usefixtures("steady_waits")
async def test_switching_on_twice_makes_one_attempt(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, _socket = await _connected(hass, bambuddy_api, freezer)
    tokens = _tokens(bambuddy_api)

    entry.runtime_data.live.async_set_enabled(True)
    await settle(hass)

    assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_off_and_on_within_the_close_leave_one_socket(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """Switched off, and on again while the old socket still closes: the
    old attempt touches nothing once it ends -- the new socket stays the
    one, no second attempt waits, and no failure is counted for it."""
    entry = await set_up(hass, X1C)
    first = SlowCloseSocket()
    socket_ready(bambuddy_api, first)
    await _later_open(hass, freezer, 1.3)
    live = entry.runtime_data.live
    assert live.connected

    second = socket_ready(bambuddy_api)
    # Two saves in a row: the new socket opens before the old task ends.
    live.async_set_enabled(False)
    live.async_set_enabled(True)
    await settle(hass)
    assert first.closes == 1
    first.release.set()
    await settle(hass)

    assert live.connected
    assert live._socket is second
    assert live._later is None
    assert live.diagnostics()["connections"] == 2
    # The waits started over with the switch: once this socket ends, the
    # next attempt comes after a second.
    tokens = _tokens(bambuddy_api)
    bambuddy_api.open_socket.side_effect = BamBuddyConnectionError("WebSocket: refused")
    second.end()
    await hass.async_block_till_done(wait_background_tasks=True)
    await next_refresh(hass, freezer, 1.1)
    assert _tokens(bambuddy_api) == tokens + 1


@pytest.mark.parametrize("stage", ["get_ws_token", "open_socket"])
@pytest.mark.usefixtures("steady_waits")
async def test_off_during_an_attempt_leaves_nothing(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory, stage: str
) -> None:
    """Switched off while it waits for the token or the handshake: the
    attempt ends, no next one is planned."""
    entry = await set_up(hass, X1C)
    live = entry.runtime_data.live
    getattr(bambuddy_api, stage).side_effect = never_answers
    live.async_retry_now()
    await settle(hass)
    tokens = _tokens(bambuddy_api)

    live.async_set_enabled(False)
    await settle(hass)

    assert live._task is not None and live._task.done()
    assert live._later is None
    await next_refresh(hass, freezer, 120)
    assert _tokens(bambuddy_api) == tokens


@pytest.mark.usefixtures("steady_waits")
async def test_off_then_unload_leaves_no_task(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, _socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live

    live.async_set_enabled(False)
    await settle(hass)
    assert live._task is not None and live._task.done()

    async with asyncio.timeout(5):
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.usefixtures("steady_waits")
async def test_retry_now_connects_a_waiting_connection(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """The connection waits for its next attempt (up to a minute): a test
    that just opened a socket wakes it -- not while one runs, not when off."""
    entry = await set_up(hass, X1C)
    live = entry.runtime_data.live
    assert live._later is not None
    socket_ready(bambuddy_api)

    live.async_retry_now()
    await settle(hass)
    assert live.connected
    tokens = _tokens(bambuddy_api)
    live.async_retry_now()
    await settle(hass)
    assert _tokens(bambuddy_api) == tokens

    live.async_set_enabled(False)
    await settle(hass)
    live.async_retry_now()
    await settle(hass)
    assert _tokens(bambuddy_api) == tokens
    assert not live.connected


async def test_the_one_off_test_closes_its_socket(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """Configure's test opens the socket and closes it at once; a BamBuddy
    that does not answer ends it at the limit."""
    entry = await set_up(hass, X1C)
    client = entry.runtime_data.client
    socket = socket_ready(bambuddy_api)

    await async_test(client)
    assert socket.closes == 1

    bambuddy_api.get_ws_token.side_effect = never_answers
    with patch("custom_components.bambuddy.live.LIVE_TEST_TIMEOUT", 0.05), pytest.raises(TimeoutError):
        await async_test(client)


async def test_a_connection_that_is_off_has_nothing_to_report(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    entry = make_entry(hass, X1C, live_updates=False)
    await setup_integration(hass, entry)
    live = entry.runtime_data.live

    assert live.enabled is False
    assert live.diagnostics() == {
        "enabled": False,
        "connected": False,
        "connected_since": None,
        "last_message": None,
        "messages": 0,
        "other_printers": 0,
        "ignored": 0,
        "connections": 0,
        "last_error": None,
    }

    # Nothing was tried, so there is nothing to retry: the test of Configure opens nothing.
    live.async_retry_now()
    await settle(hass)
    bambuddy_api.get_ws_token.assert_not_awaited()


@pytest.mark.usefixtures("steady_waits")
async def test_an_open_socket_says_since_when_and_forgets_the_attempt_before(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)
    live = entry.runtime_data.live
    shown = live.diagnostics()

    # The setup's attempt found no socket; the open one carries no error.
    assert shown["connected"] is True
    assert shown["connected_since"] == dt_util.utcnow().isoformat()
    assert shown["last_error"] is None

    socket.push({"type": "pong"})
    await settle(hass)
    assert live.diagnostics()["last_message"] == dt_util.utcnow().isoformat()


@pytest.mark.usefixtures("steady_waits")
@pytest.mark.parametrize(("code", "said"), [(1000, "closed"), (1006, "closed 1006")])
async def test_a_closed_socket_says_how(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory, code: int, said: str
) -> None:
    entry, socket = await _connected(hass, bambuddy_api, freezer)

    socket.end(code)
    await settle(hass)

    shown = entry.runtime_data.live.diagnostics()
    assert (shown["connected"], shown["connected_since"], shown["last_error"]) == (False, None, said)


@pytest.mark.usefixtures("steady_waits")
async def test_a_key_that_works_again_is_told_to_the_guard_when_it_fails_again(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """Once per run of refusals, not once for good: after a token that came, the next 401 counts anew."""
    refusal = BamBuddyAuthError(401, "Invalid API key", "POST /auth/ws-token")
    tokens = iter([refusal, WS_TOKEN, refusal])

    async def token() -> str:
        answer = next(tokens)
        if isinstance(answer, Exception):
            raise answer
        return answer

    bambuddy_api.get_ws_token.side_effect = token
    socket = socket_ready(bambuddy_api)
    with patch.object(KeyGuard, "async_read_refused") as refused:
        await set_up(hass, X1C)
        assert refused.call_count == 1
        assert refused.call_args.args == (refusal,)

        await _later_open(hass, freezer, 1.3)
        socket.end()
        await settle(hass)
        await _later_open(hass, freezer, 2.3)

        assert refused.call_count == 2
