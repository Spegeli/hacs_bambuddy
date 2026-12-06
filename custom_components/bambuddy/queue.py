"""BamBuddy's print queue: the entry reads every waiting job once a minute,
and each printer shows the jobs BamBuddy could start on it.

BamBuddy's rules (routes/print_queue.py, services/print_scheduler.py,
frontend utils/printer.ts): a job pinned to a printer waits for that
printer; a job for a model (and a location) goes to the first free printer
of that model -- and stays held there with its model when its filament is
short; a job without either never starts until someone gives it a printer.
Here a model or unassigned job is printed *on this printer* by pinning it to
it, so BamBuddy cannot choose another one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import logging
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import BamBuddyClient, BamBuddyError
from .const import DOMAIN, INVENTORY_PUSH_COOLDOWN, QUEUE_AFTER_RELEASE, QUEUE_INTERVAL
from .models import PrinterData, display_model, is_int, is_number, model_key
from .timers import async_call_later_until_stop

if TYPE_CHECKING:
    from .coordinator import BamBuddyConfigEntry
    from .key import KeyCheck

_LOGGER = logging.getLogger(__name__)

type Offer = Literal["release", "print_here", "none"]
type Waiting = Literal["release", "filament", "scheduled", "printer", "turn_next", "turn_later"]

# G-code of one of these models runs on the others (BamBuddy's utils/printer_models.py GCODE_COMPAT_FAMILIES).
_GCODE_FAMILIES = (frozenset({"X1", "X1C", "X1E", "P1P", "P1S"}),)


@dataclass(frozen=True)
class Job:
    """A waiting job as BamBuddy lists it."""

    id: int
    name: str
    printer_id: int | None
    target_model: str | None
    target_location: str | None
    position: int
    manual_start: bool
    filament_short: bool
    scheduled_time: datetime | None
    print_time: int | None
    grams: float | None
    material: str | None
    color: str | None
    sliced_for: str | None
    required_types: tuple[str, ...]
    forced: tuple[tuple[str, str], ...]
    variant_models: tuple[str, ...]
    thumbnail: str | None


@dataclass(frozen=True)
class Loaded:
    """What a printer has loaded: types, and (type, colour) pairs."""

    types: frozenset[str]
    pairs: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class QueueData:
    jobs: tuple[Job, ...]
    shown: bool


NOT_SHOWN = QueueData((), False)


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _hex(value: Any) -> str | None:
    """A colour as six capitals: "#FF0000FF" -> "FF0000"."""
    text = (_text(value) or "").lstrip("#").upper()
    return text[:6] if len(text) >= 6 else None


def _when(value: Any) -> datetime | None:
    """BamBuddy's time; one without a zone is UTC."""
    parsed = dt_util.parse_datetime(value) if isinstance(value, str) else None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def job_of(row: Any) -> Job | None:
    """A row of BamBuddy's list; none without its number."""
    if not isinstance(row, dict) or not is_int(row.get("id")):
        return None
    archive, library = row.get("archive_id"), row.get("library_file_id")
    if is_int(archive) and _text(row.get("archive_thumbnail")):
        thumbnail: str | None = f"archives/{archive}/thumbnail"
    elif is_int(library) and _text(row.get("library_file_thumbnail")):
        thumbnail = f"library/files/{library}/thumbnail"
    else:
        thumbnail = None
    colors = (_text(row.get("filament_color")) or "").split(",")
    grams = row.get("filament_used_grams")
    seconds = row.get("print_time_seconds")
    overrides: list[Any] = row["filament_overrides"] if isinstance(row.get("filament_overrides"), list) else []
    variants: list[Any] = row["variants"] if isinstance(row.get("variants"), list) else []
    return Job(
        id=row["id"],
        name=_text(row.get("archive_name")) or _text(row.get("library_file_name")) or f"#{row['id']}",
        printer_id=row["printer_id"] if is_int(row.get("printer_id")) else None,
        target_model=_text(row.get("target_model")),
        target_location=_text(row.get("target_location")),
        position=row["position"] if is_int(row.get("position")) else 0,
        manual_start=row.get("manual_start") is True,
        filament_short=row.get("filament_short") is True,
        scheduled_time=_when(row.get("scheduled_time")),
        print_time=seconds if is_int(seconds) else None,
        grams=float(grams) if is_number(grams) else None,
        material=_text(row.get("filament_type")),
        color=_hex(colors[0]),
        sliced_for=_text(row.get("sliced_for_model")),
        required_types=tuple(t.strip().upper() for t in row.get("required_filament_types") or [] if isinstance(t, str) and t.strip()),
        forced=tuple(
            ((_text(o.get("type")) or "").upper(), _hex(o.get("color")) or "")
            for o in overrides
            if isinstance(o, dict) and o.get("force_color_match") is True
        ),
        variant_models=tuple(m for v in variants if isinstance(v, dict) and (m := _text(v.get("target_model")))),
        thumbnail=thumbnail,
    )


def loaded_of(data: PrinterData) -> Loaded:
    """Every slot's and external spool's filament."""
    trays = [tray for unit in data.ams_units for tray in unit.get("tray") or [] if isinstance(tray, dict)]
    trays += data.external_spools
    types: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for tray in trays:
        kind = (_text(tray.get("tray_type")) or "").upper()
        if not kind:
            continue
        types.add(kind)
        if color := _hex(tray.get("tray_color")):
            pairs.add((kind, color))
    return Loaded(frozenset(types), frozenset(pairs))


def _norm(model: str | None) -> str:
    return model_key(display_model(model)).replace(" ", "").replace("-", "")


def gcode_fits(sliced_for: str | None, model: str | None) -> bool:
    """BamBuddy's is_gcode_compatible: unknown on either side fits."""
    if not sliced_for or not model:
        return True
    a, b = _norm(sliced_for), _norm(model)
    return a == b or any(a in family and b in family for family in _GCODE_FAMILIES)


def _same_model(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and _norm(a) == _norm(b)


def _filament_fits(job: Job, loaded: Loaded) -> bool:
    """BamBuddy's own printer card: the required types and forced colours loaded."""
    return set(job.required_types) <= loaded.types and all(pair in loaded.pairs for pair in job.forced)


def _shows(job: Job, printer_id: int, model: str | None, location: str | None, loaded: Loaded) -> bool:
    if job.target_model or job.variant_models:
        # A model job, also one BamBuddy holds for a printer: every printer of its models.
        models = job.variant_models or (job.target_model,)
        if not any(_same_model(m, model) for m in models):
            return False
        if job.target_location and job.target_location != (location or None):
            return False
        return job.printer_id == printer_id or _filament_fits(job, loaded)
    if job.printer_id is not None:
        return job.printer_id == printer_id
    # Unassigned: where its file runs and its filament is loaded.
    return gcode_fits(job.sliced_for, model) and _filament_fits(job, loaded)


def jobs_for(jobs: Sequence[Job], *, printer_id: int, model: str | None, location: str | None, loaded: Loaded) -> list[Job]:
    """The jobs this printer shows, in BamBuddy's order."""
    location = location or None
    shown = [job for job in jobs if _shows(job, printer_id, model, location, loaded)]
    return sorted(shown, key=lambda job: (job.position, job.id))


def _held(job: Job, now: datetime) -> bool:
    return job.manual_start or job.filament_short or (job.scheduled_time is not None and job.scheduled_time > now)


def unassigned(job: Job) -> bool:
    """A job for no printer and no model: BamBuddy never starts it by itself."""
    return job.printer_id is None and not job.target_model and not job.variant_models


def offer(job: Job, printer_id: int, now: datetime, model: str | None = None) -> Offer:
    """What this printer's card offers for the job: nothing for a file of
    another model family (BamBuddy would send it as it is)."""
    if job.variant_models:
        # BamBuddy picks among the models' files itself.
        return "release" if _held(job, now) else "none"
    if not gcode_fits(job.sliced_for, model):
        return "none"
    if job.target_model or job.printer_id is None:
        return "print_here"
    return "release" if _held(job, now) else "none"


def waiting(jobs_here: Sequence[Job], now: datetime) -> dict[int, Waiting]:
    """Why each job waits; the first that waits for nothing is next."""
    said: dict[int, Waiting] = {}
    first = True
    for job in jobs_here:
        if job.filament_short:
            said[job.id] = "filament"
        elif job.manual_start:
            said[job.id] = "release"
        elif job.scheduled_time is not None and job.scheduled_time > now:
            said[job.id] = "scheduled"
        elif unassigned(job):
            said[job.id] = "printer"
        else:
            said[job.id] = "turn_next" if first else "turn_later"
            first = False
    return said


def patch_for(job: Job, here: int) -> dict[str, Any]:
    """Pin a job to this printer: no model, no time; a mapping made for
    another printer's slots goes (BamBuddy 1.2.5.7 would keep it)."""
    changes: dict[str, Any] = {"printer_id": here, "target_model": None, "scheduled_time": None}
    if job.printer_id is not None and job.printer_id != here:
        changes["ams_mapping"] = None
    return changes


def positions_after_move(jobs_here: Sequence[Job], job_id: int, to: int) -> list[tuple[int, int]]:
    """This printer's jobs in their new order, over the places they hold:
    other printers' jobs keep theirs. `to` counts from 1."""
    order = sorted(jobs_here, key=lambda job: (job.position, job.id))
    places = sorted(job.position for job in order)
    if len(set(places)) < len(places):
        places = [places[0] + i for i in range(len(places))]
    moved = next(job for job in order if job.id == job_id)
    order.remove(moved)
    order.insert(max(0, min(to - 1, len(order))), moved)
    return [(job.id, place) for job, place in zip(order, places, strict=True)]


def job_attributes(job: Job, *, waiting: Waiting, offer: Offer, thumbnail: str | None) -> dict[str, Any]:
    """A job as the sensor, the action and the card know it."""
    return {
        "id": job.id,
        "name": job.name,
        "print_time": job.print_time,
        "grams": job.grams,
        "material": job.material,
        "color": job.color,
        "waiting": waiting,
        "scheduled_time": job.scheduled_time.isoformat() if job.scheduled_time else None,
        "offer": offer,
        "any_model": display_model(job.target_model) if job.target_model and not job.variant_models else None,
        "unassigned": unassigned(job),
        "picks_printer": bool(job.variant_models),
        "thumbnail": thumbnail,
    }


class BamBuddyQueueCoordinator(DataUpdateCoordinator[QueueData]):
    """The entry's view of BamBuddy's print queue: one read a minute."""

    config_entry: BamBuddyConfigEntry

    def __init__(self, hass: HomeAssistant, entry: BamBuddyConfigEntry, client: BamBuddyClient, first: KeyCheck) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} queue",
            update_interval=QUEUE_INTERVAL,
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=INVENTORY_PUSH_COOLDOWN, immediate=True),
            always_update=False,
        )
        self.client = client
        self._first_can_manage = first.scopes.can_manage_queue if first.scopes is not None else False
        self._failures = 0
        self._shut_down = False
        # Bumped by every fresh read: a slower read begun before one keeps what it set.
        self._generation = 0

    @property
    def can_manage(self) -> bool:
        """The key has Manage Queue (the last answered check)."""
        runtime = getattr(self.config_entry, "runtime_data", None)
        return runtime.key.can_manage_queue if runtime is not None else self._first_can_manage

    async def _read(self) -> QueueData:
        rows = await self.client.get_queue()
        jobs = [job for row in rows if (job := job_of(row)) is not None]
        return QueueData(tuple(sorted(jobs, key=lambda job: (job.position, job.id))), True)

    async def async_read_fresh(self) -> QueueData:
        """A read for an action: the entry's view takes it at once; BamBuddy's errors go to the caller."""
        self._generation += 1
        fresh = await self._read()
        self._failures = 0
        self.async_set_updated_data(fresh)
        return fresh

    async def _async_update_data(self) -> QueueData:
        began = self._generation
        try:
            fresh = await self._read()
        except BamBuddyError as err:
            # A refused read too (an owner who may not read every job): no queue, nothing more.
            self._failures += 1
            _LOGGER.debug("The print queue could not be read: %s", err)
            if self._failures == 1 and self.data is not None:
                return self.data
            return NOT_SHOWN
        if began != self._generation and self.data is not None:
            # An action read the queue meanwhile, after its write: that is newer.
            return self.data
        self._failures = 0
        return fresh

    @callback
    def async_pushed(self) -> None:
        """A print started or ended: read soon (debounced)."""
        runtime = getattr(self.config_entry, "runtime_data", None)
        if self._shut_down or self.hass.is_stopping or (runtime is not None and runtime.reloading):
            return
        self.config_entry.async_create_background_task(self.hass, self.async_request_refresh(), f"{self.name} push read")

    @callback
    def async_read_after_release(self) -> None:
        """Once more after BamBuddy's scheduler had its pass (it starts a released job within 30 s)."""

        @callback
        def _due(_: datetime) -> None:
            self.async_pushed()

        self.config_entry.async_on_unload(async_call_later_until_stop(self.hass, QUEUE_AFTER_RELEASE, _due))

    async def async_shutdown(self) -> None:
        self._shut_down = True
        await super().async_shutdown()


def diagnostics(coordinator: BamBuddyQueueCoordinator) -> dict[str, Any]:
    """Counts and kinds only: a job's name stays out."""
    data = coordinator.data or NOT_SHOWN
    return {
        "shown": data.shown,
        "can_manage": coordinator.can_manage,
        "jobs": len(data.jobs),
        "kinds": [
            {"id": job.id, "pinned": job.printer_id is not None, "model": bool(job.target_model), "variants": len(job.variant_models)}
            for job in data.jobs
        ],
    }
