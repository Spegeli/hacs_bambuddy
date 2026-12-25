"""What a printer does with BamBuddy's print queue: its jobs as the sensor,
the actions and the card know them, and the writes -- release, print on
this printer, cancel, move -- with BamBuddy's refusals in words.

BamBuddy keeps the queue: a write needs no printer online. Every write
reads the queue afresh first (a job another tab or BamBuddy changed is
judged as it is now) and after (the card follows at once)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import (
    BamBuddyApiError,
    BamBuddyAuthError,
    BamBuddyConnectionError,
    BamBuddyError,
    BamBuddyNotFoundError,
    BamBuddyPermissionError,
)
from .entity import command_error, connection_error, refuse
from .queue import Job, Offer, gcode_fits, job_attributes, jobs_for, loaded_of, offer, patch_for, positions_after_move, unassigned, waiting

if TYPE_CHECKING:
    from .coordinator import BamBuddyPrinterCoordinator


def thumbnail_url(entry_id: str, job_id: int) -> str:
    """The picture through Home Assistant: the card has no key for BamBuddy."""
    return f"/api/bambuddy/queue/{entry_id}/{job_id}/thumbnail"


def queue_here(coordinator: BamBuddyPrinterCoordinator) -> list[Job]:
    """The jobs this printer shows now."""
    data = coordinator.config_entry.runtime_data.queue.data
    if data is None or not data.shown:
        return []
    return jobs_for(
        data.jobs,
        printer_id=coordinator.printer_id,
        model=coordinator.data.model or None,
        location=coordinator.info.get("location"),
        loaded=loaded_of(coordinator.data),
    )


def queue_view(coordinator: BamBuddyPrinterCoordinator) -> dict[str, Any]:
    """The printer's queue: its jobs in order, and whether the key may change them."""
    entry = coordinator.config_entry
    here = queue_here(coordinator)
    now = dt_util.utcnow()
    said = waiting(here, now)
    jobs = [
        job_attributes(
            job,
            waiting=said[job.id],
            offer=offer(job, coordinator.printer_id, now, coordinator.data.model or None),
            thumbnail=thumbnail_url(entry.entry_id, job.id) if job.thumbnail else None,
        )
        for job in here
    ]
    data = entry.runtime_data.queue.data
    return {"jobs": jobs, "can_manage": entry.runtime_data.queue.can_manage, "shown": data is not None and data.shown}


def next_of(jobs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The job BamBuddy starts next: the first that waits for nothing.
    While every job waits for something, the first of the list."""
    return next((job for job in jobs if job["waiting"] == "turn_next"), jobs[0] if jobs else None)


def _slot_name(ams_id: Any, tray_id: Any) -> str | None:
    """A slot as Bambu letters it: A2, HT-A, Ext (the neutral form for the log)."""
    if not isinstance(ams_id, int) or not isinstance(tray_id, int):
        return None
    if 0 <= ams_id < 26:
        return f"{chr(65 + ams_id)}{tray_id + 1}"
    if 128 <= ams_id < 154:
        return f"HT-{chr(65 + ams_id - 128)}"
    return "Ext"


def _grams(value: Any) -> str:
    return f"{round(value)}" if isinstance(value, (int, float)) else "?"


def _short_spools(data: dict[str, Any]) -> tuple[str, str] | None:
    """BamBuddy's `deficit`: the short spools in words and for the card; none without one."""
    rows = [row for row in data.get("deficit") or [] if isinstance(row, dict)]
    if not rows:
        return None
    deficit = [
        {
            "ams_id": row.get("ams_id"),
            "tray_id": row.get("tray_id"),
            "type": row.get("filament_type") or "",
            "required": row.get("required_grams"),
            "remaining": row.get("remaining_grams"),
        }
        for row in rows
    ]
    slots = "; ".join(
        " ".join(part for part in (_slot_name(r["ams_id"], r["tray_id"]), r["type"]) if part)
        + f" {_grams(r['required'])}/{_grams(r['remaining'])} g"
        for r in deficit
    )
    return slots, json.dumps(deficit, separators=(",", ":"))


def _filament_refusal(data: dict[str, Any]) -> HomeAssistantError | None:
    """BamBuddy's 409s: too little filament (by slot), or a filament in no slot.
    From 1.4.1 a filament in no slot comes with the short spools of the same
    job (#3966), which Release anyway skips as well."""
    if data.get("code") == "insufficient_filament":
        slots, deficit = _short_spools(data) or ("", "[]")
        return refuse("queue_filament_short", slots=slots, deficit=deficit)
    if data.get("code") == "unmatched_filament":
        missing = [str(item) for item in data.get("missing") or []]
        said = {"materials": ", ".join(missing), "missing": json.dumps(missing)}
        if short := _short_spools(data):
            return refuse("queue_filament_missing_short", **said, slots=short[0], deficit=short[1])
        return refuse("queue_filament_missing", **said)
    return None


def queue_failure(err: BamBuddyError, printer: str) -> HomeAssistantError:
    """BamBuddy's answer to a queue write, in words. Its routes need only
    optional permissions: a refusal is no matter for the key's guard."""
    if isinstance(err, BamBuddyConnectionError):
        return connection_error(err)
    if not isinstance(err, BamBuddyApiError):
        return command_error(err)
    detail = err.detail.lower()
    if isinstance(err.data, dict) and (refusal := _filament_refusal(err.data)) is not None:
        return refusal
    if isinstance(err, BamBuddyNotFoundError):
        return refuse("queue_job_gone", printer=printer)
    if isinstance(err, (BamBuddyAuthError, BamBuddyPermissionError)):
        if "waits for review" in detail:
            return refuse("queue_awaiting_review")
        if "you can only" in detail:
            return refuse("queue_not_own")
        if "api key owner does not have" in detail:
            return refuse("queue_owner_lacks")
        return refuse("queue_no_permission")
    if err.status == 409 and "being dispatched" in detail:
        return refuse("queue_dispatching")
    if err.status == 400 and ("can only start pending" in detail or "can only update pending" in detail or "cannot cancel" in detail):
        return refuse("queue_job_not_waiting")
    if err.status == 400 and "limited to certain printers" in detail:
        return refuse("queue_printer_limited")
    if 400 <= err.status < 500:
        return refuse("queue_refused", error=err.detail)
    return command_error(err)


async def _failure(coordinator: BamBuddyPrinterCoordinator, err: BamBuddyError) -> HomeAssistantError:
    """A refused key (401) goes to the key guard, which checks it; the rest in the queue's words."""
    if isinstance(err, BamBuddyAuthError):
        return await coordinator.config_entry.runtime_data.key.async_refused(err)
    return queue_failure(err, coordinator.short_name)


def _may(coordinator: BamBuddyPrinterCoordinator) -> None:
    if not coordinator.config_entry.runtime_data.queue.can_manage:
        raise refuse("queue_no_permission")


async def _fresh_job(coordinator: BamBuddyPrinterCoordinator, job_id: int) -> tuple[Job, list[Job]]:
    """The job as BamBuddy has it now, among this printer's jobs."""
    queue = coordinator.config_entry.runtime_data.queue
    try:
        await queue.async_read_fresh()
    except BamBuddyError as err:
        raise await _failure(coordinator, err) from err
    here = queue_here(coordinator)
    job = next((job for job in here if job.id == job_id), None)
    if job is None:
        raise refuse("queue_job_gone", printer=coordinator.short_name)
    return job, here


async def _after(coordinator: BamBuddyPrinterCoordinator) -> None:
    """The queue read again after a write (the card follows); a failed read changes nothing."""
    try:
        await coordinator.config_entry.runtime_data.queue.async_read_fresh()
    except BamBuddyError:
        return


async def async_release(coordinator: BamBuddyPrinterCoordinator, job_id: int, *, ignore_filament: bool = False) -> None:
    """Release a job, or print a model or unassigned job on this printer."""
    _may(coordinator)
    job, _ = await _fresh_job(coordinator, job_id)
    now = dt_util.utcnow()
    model = coordinator.data.model or None
    if not job.variant_models and not gcode_fits(job.sliced_for, model):
        raise refuse("queue_wrong_model", printer=coordinator.short_name, model=job.sliced_for or "")
    given: Offer = offer(job, coordinator.printer_id, now, model)
    if given == "none":
        raise refuse("queue_nothing_to_release", printer=coordinator.short_name)
    client = coordinator.client
    queue = coordinator.config_entry.runtime_data.queue
    try:
        if given == "print_here":
            await client.update_queue_item(job.id, patch_for(job, coordinator.printer_id))
        elif job.scheduled_time is not None and job.scheduled_time > now:
            await client.update_queue_item(job.id, {"scheduled_time": None})
        if job.manual_start or job.filament_short or ignore_filament:
            await client.start_queue_item(job.id, skip_filament_check=ignore_filament)
    except BamBuddyError as err:
        await _after(coordinator)
        raise await _failure(coordinator, err) from err
    await _after(coordinator)
    queue.async_read_after_release()


async def async_release_next(coordinator: BamBuddyPrinterCoordinator) -> None:
    """The first job this printer could release or print here."""
    _may(coordinator)
    queue = coordinator.config_entry.runtime_data.queue
    try:
        await queue.async_read_fresh()
    except BamBuddyError as err:
        raise await _failure(coordinator, err) from err
    now = dt_util.utcnow()
    model = coordinator.data.model or None
    here = queue_here(coordinator)
    # A job this printer may release first; else a model job printed here.
    # Never a job for no printer: someone chooses where that one prints.
    job = next((job for job in here if offer(job, coordinator.printer_id, now, model) == "release"), None) or next(
        (job for job in here if offer(job, coordinator.printer_id, now, model) == "print_here" and not unassigned(job)), None
    )
    if job is None:
        raise refuse("queue_nothing_to_release", printer=coordinator.short_name)
    await async_release(coordinator, job.id)


async def async_cancel(coordinator: BamBuddyPrinterCoordinator, job_id: int) -> None:
    """Cancel a waiting job: it stays in BamBuddy's history."""
    _may(coordinator)
    job, _ = await _fresh_job(coordinator, job_id)
    try:
        await coordinator.client.cancel_queue_item(job.id)
    except BamBuddyError as err:
        await _after(coordinator)
        raise await _failure(coordinator, err) from err
    await _after(coordinator)


async def async_move(coordinator: BamBuddyPrinterCoordinator, job_id: int, position: int) -> None:
    """Move a job within this printer's list (1 = first); other printers' jobs keep their places."""
    _may(coordinator)
    _, here = await _fresh_job(coordinator, job_id)
    moves = positions_after_move(here, job_id, position)
    changed = [(job, place) for job, place in moves if next(j for j in here if j.id == job).position != place]
    if not changed:
        return
    try:
        await coordinator.client.reorder_queue(changed)
    except BamBuddyError as err:
        await _after(coordinator)
        raise await _failure(coordinator, err) from err
    await _after(coordinator)
