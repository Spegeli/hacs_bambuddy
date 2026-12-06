"""BamBuddy's print queue: which jobs a printer shows, what each offers,
the order, and the entry's minute read."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant

from freezegun.api import FrozenDateTimeFactory

from custom_components.bambuddy.api import BamBuddyConnectionError, BamBuddyPermissionError
from custom_components.bambuddy.key import KeyGuard
from custom_components.bambuddy.models import PrinterData
from custom_components.bambuddy.queue import (
    Job,
    Loaded,
    gcode_fits,
    job_attributes,
    job_of,
    jobs_for,
    loaded_of,
    offer,
    patch_for,
    positions_after_move,
    waiting,
)

from tests.conftest import X1C, load_fixture, next_refresh, set_up

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
LOADED = Loaded(frozenset({"PLA", "PETG"}), frozenset({("PLA", "FEC600"), ("PLA", "FFFFFF"), ("PETG", "000000")}))


def _jobs() -> list[Job]:
    return [job for row in load_fixture("queue.json") if (job := job_of(row)) is not None]


def _by_id(jobs: list[Job]) -> dict[int, Job]:
    return {job.id: job for job in jobs}


def _here(printer_id: int = 3, model: str = "X1C", location: str | None = None, loaded: Loaded = LOADED) -> list[int]:
    return [job.id for job in jobs_for(_jobs(), printer_id=printer_id, model=model, location=location, loaded=loaded)]


def test_job_of_reads_bambuddys_row() -> None:
    jobs = _by_id(_jobs())

    first = jobs[1]
    assert (first.name, first.print_time, first.grams, first.material, first.color) == ("Halterung_Lampe_v3", 8040, 48.0, "PLA", "FF0000")
    assert first.thumbnail == "archives/12/thumbnail"
    # A library file by its name and picture; no alpha in a colour.
    assert (jobs[2].name, jobs[2].thumbnail, jobs[2].color) == ("Kabelclip x12", "library/files/7/thumbnail", "000000")
    assert jobs[2].scheduled_time == datetime(2030, 1, 1, 14, 0, tzinfo=UTC)
    # An archive without a picture has none; a job of several filaments shows the first colour.
    assert jobs[3].thumbnail is None
    assert (jobs[4].material, jobs[4].color, jobs[4].required_types) == ("PLA, PETG", "FFFFFF", ("PLA", "PETG"))
    assert jobs[9].variant_models == ("A1", "X1C")
    assert jobs[9].forced == (("PLA", "FEC600"),)
    assert job_of({"name": "no id"}) is None


def test_a_naive_scheduled_time_is_utc() -> None:
    job = job_of({**load_fixture("queue.json")[0], "scheduled_time": "2030-01-01T14:00:00"})

    assert job is not None
    assert job.scheduled_time == datetime(2030, 1, 1, 14, 0, tzinfo=UTC)


def test_gcode_fits_as_bambuddy() -> None:
    assert gcode_fits("X1C", "P1S") is True
    assert gcode_fits("A1", "X1C") is False
    assert gcode_fits(None, "X1C") is True
    assert gcode_fits("C11", "X1C") is True
    assert gcode_fits("A1 Mini", "A1 mini") is True


def test_loaded_of_reads_the_trays() -> None:
    data = PrinterData(
        {"model": "X1C"},
        {
            "ams": [{"id": 0, "tray": [{"id": 0, "tray_type": "PLA", "tray_color": "FEC600FF"}, {"id": 1, "tray_type": ""}]}],
            "vt_tray": [{"id": 254, "tray_type": "petg", "tray_color": "000000FF"}],
        },
    )

    assert loaded_of(data) == Loaded(frozenset({"PLA", "PETG"}), frozenset({("PLA", "FEC600"), ("PETG", "000000")}))


def test_jobs_for_pinned_model_and_unassigned() -> None:
    """Pinned to this printer; a model job of its model (its location, its filament);
    an unassigned job whose file fits; in BamBuddy's order."""
    assert _here() == [9, 1, 4, 2, 6, 7, 3]
    # The model job for the Workshop only there.
    assert 5 in _here(location="Workshop")
    assert 5 not in _here(location="")
    # Another printer of the model: not 3's own jobs.
    assert _here(printer_id=4) == [9, 4, 6, 7]
    # Not loaded: the job needing PETG, the variant's forced colour.
    assert _here(loaded=Loaded(frozenset({"PLA"}), frozenset({("PLA", "FFFFFF")}))) == [1, 2, 6, 7, 3]
    # An A1 Mini: neither the X1C jobs nor the P1S file; the A1 Mini file.
    assert _here(printer_id=9, model="A1 Mini") == [8]


def test_a_location_is_no_filter_when_empty() -> None:
    job = job_of({**load_fixture("queue.json")[4], "target_location": ""})
    assert job is not None

    assert [j.id for j in jobs_for([job], printer_id=3, model="X1C", location=None, loaded=LOADED)] == [5]


def test_held_model_job_pins_here() -> None:
    """A model job BamBuddy gave printer 4 (and holds): also on 3, and there it is printed here."""
    held = _by_id(_jobs())[6]

    assert 6 in _here(printer_id=3)
    assert offer(held, 3, NOW) == "print_here"
    assert offer(held, 4, NOW) == "print_here"


def test_offer_and_waiting() -> None:
    jobs = _by_id(_jobs())

    assert offer(jobs[1], 3, NOW) == "release"
    assert offer(jobs[2], 3, NOW) == "release"
    assert offer(jobs[3], 3, NOW) == "none"
    assert offer(jobs[4], 3, NOW) == "print_here"
    assert offer(jobs[7], 3, NOW) == "print_here"
    # Several models' files: BamBuddy picks the printer; nothing to release.
    assert offer(jobs[9], 3, NOW) == "none"
    staged = Job(**{**jobs[9].__dict__, "manual_start": True})
    assert offer(staged, 3, NOW) == "release"

    here = jobs_for(_jobs(), printer_id=3, model="X1C", location=None, loaded=LOADED)
    said = waiting(here, NOW)
    assert (said[1], said[2], said[6]) == ("release", "scheduled", "filament")
    assert (said[9], said[4], said[7], said[3]) == ("turn_next", "turn_later", "printer", "turn_later")


def test_patch_for() -> None:
    jobs = _by_id(_jobs())

    assert patch_for(jobs[4], 3) == {"printer_id": 3, "target_model": None, "scheduled_time": None}
    assert patch_for(jobs[7], 3) == {"printer_id": 3, "target_model": None, "scheduled_time": None}
    # Held for printer 4: its mapping was made for 4's trays.
    assert patch_for(jobs[6], 3) == {"printer_id": 3, "target_model": None, "scheduled_time": None, "ams_mapping": None}
    # Held here: its mapping stays.
    assert patch_for(Job(**{**jobs[6].__dict__, "printer_id": 3}), 3) == {"printer_id": 3, "target_model": None, "scheduled_time": None}


def test_positions_after_move_keeps_others() -> None:
    def job(job_id: int, position: int) -> Job:
        return Job(**{**_jobs()[0].__dict__, "id": job_id, "position": position})

    here = [job(1, 2), job(2, 5), job(3, 9)]
    assert positions_after_move(here, 3, 1) == [(3, 2), (1, 5), (2, 9)]
    assert positions_after_move(here, 1, 9) == [(2, 2), (3, 5), (1, 9)]
    assert positions_after_move([job(1, 4), job(2, 4)], 2, 1) == [(2, 4), (1, 5)]


def test_job_attributes() -> None:
    jobs = _by_id(_jobs())

    said = job_attributes(jobs[4], waiting="turn_later", offer="print_here", thumbnail="/api/bambuddy/queue/e/4/thumbnail")
    assert said == {
        "id": 4,
        "name": "Zahnrad_Satz",
        "print_time": 3600,
        "grams": 22.5,
        "material": "PLA, PETG",
        "color": "FFFFFF",
        "waiting": "turn_later",
        "scheduled_time": None,
        "offer": "print_here",
        "any_model": "X1C",
        "unassigned": False,
        "picks_printer": False,
        "thumbnail": "/api/bambuddy/queue/e/4/thumbnail",
    }
    assert job_attributes(jobs[7], waiting="turn_later", offer="print_here", thumbnail=None)["unassigned"] is True
    assert job_attributes(jobs[2], waiting="scheduled", offer="release", thumbnail=None)["scheduled_time"] == "2030-01-01T14:00:00+00:00"


async def test_the_queue_is_read_with_the_entry(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    bambuddy_api.get_queue.return_value = load_fixture("queue.json")
    entry = await set_up(hass, X1C)
    queue = entry.runtime_data.queue

    assert queue.data.shown is True
    assert [job.id for job in queue.data.jobs] == [9, 1, 4, 5, 2, 6, 7, 8, 3]
    assert queue.can_manage is True


async def test_refused_read_hides_queue(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """The queue needs only optional permissions: a refusal never reaches the key guard."""
    bambuddy_api.get_queue.side_effect = BamBuddyPermissionError(403, "API key owner does not have 'queue:read_all' permission")
    with patch.object(KeyGuard, "async_read_refused") as refused:
        entry = await set_up(hass, X1C)

    assert entry.runtime_data.queue.data.shown is False
    refused.assert_not_called()
    assert not hass.config_entries.flow.async_progress()


async def test_one_failed_queue_read_keeps_the_last(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    bambuddy_api.get_queue.return_value = load_fixture("queue.json")
    entry = await set_up(hass, X1C)
    queue = entry.runtime_data.queue

    bambuddy_api.get_queue.side_effect = BamBuddyConnectionError("down")
    await queue.async_refresh()
    assert queue.data.shown is True
    await queue.async_refresh()
    assert queue.data.shown is False


async def test_a_push_reads_the_queue(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    entry = await set_up(hass, X1C)
    before = bambuddy_api.get_queue.await_count

    entry.runtime_data.queue.async_pushed()
    await hass.async_block_till_done()

    assert bambuddy_api.get_queue.await_count == before + 1



async def test_print_end_reads_queue_without_live(
    hass: HomeAssistant, bambuddy_api: SimpleNamespace, freezer: FrozenDateTimeFactory
) -> None:
    """The printer's own poll sees a job end: the queue is read, also without the live connection."""
    bambuddy_api.statuses[X1C]["state"] = "RUNNING"
    entry = await set_up(hass, X1C)
    with patch.object(type(entry.runtime_data.queue), "async_pushed") as pushed:
        bambuddy_api.statuses[X1C]["state"] = "FINISH"
        await next_refresh(hass, freezer)
        assert pushed.call_count == 1
        await next_refresh(hass, freezer)
        assert pushed.call_count == 1


def test_queue_diagnostics_keep_no_names() -> None:
    from custom_components.bambuddy.queue import QueueData, diagnostics  # noqa: PLC0415

    coordinator = SimpleNamespace(data=QueueData(tuple(_jobs()), True), can_manage=True)
    said = diagnostics(coordinator)  # type: ignore[arg-type]

    assert said["shown"] is True and said["can_manage"] is True and said["jobs"] == 9
    assert "Halterung" not in str(said)


def test_an_unassigned_job_waits_for_a_printer() -> None:
    """BamBuddy never starts a job without a printer: it is never next in line."""
    jobs = _by_id(_jobs())
    unassigned = Job(**{**jobs[7].__dict__, "position": 0})
    pinned = jobs[3]

    said = waiting([unassigned, pinned], NOW)
    assert said == {7: "printer", 3: "turn_next"}


def test_a_pinned_job_of_another_model_family_is_not_offered() -> None:
    """BamBuddy checks the file's model only when a model is set: a pinned
    A1 file is never released on an X1C from here."""
    staged = Job(**{**_by_id(_jobs())[1].__dict__, "sliced_for": "A1"})

    assert offer(staged, 3, NOW, "X1C") == "none"
    assert offer(staged, 3, NOW, "A1") == "release"
    # A printer whose model BamBuddy does not know: BamBuddy's own rule, unknown fits.
    assert offer(staged, 3, NOW, None) == "release"
    unassigned = Job(**{**_by_id(_jobs())[7].__dict__, "sliced_for": "A1"})
    assert offer(unassigned, 3, NOW, "X1C") == "none"


async def test_a_read_begun_before_a_fresh_one_keeps_the_fresh(hass: HomeAssistant, bambuddy_api: SimpleNamespace) -> None:
    """The minute's read is slow (BamBuddy opens every file); an action's read
    after its write is newer and stays."""
    import asyncio  # noqa: PLC0415

    old = load_fixture("queue.json")
    bambuddy_api.get_queue.return_value = old
    entry = await set_up(hass, X1C)
    queue = entry.runtime_data.queue
    release = asyncio.Event()

    async def slow() -> list[dict[str, object]]:
        await release.wait()
        return old

    bambuddy_api.get_queue.side_effect = slow
    minute = hass.async_create_task(queue.async_refresh())
    await asyncio.sleep(0)
    bambuddy_api.get_queue.side_effect = None
    bambuddy_api.get_queue.return_value = old[:1]
    await queue.async_read_fresh()
    release.set()
    await minute

    assert [job.id for job in queue.data.jobs] == [1]
