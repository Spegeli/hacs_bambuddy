"""A print queue job's picture through Home Assistant: the card has no key
for BamBuddy, so Home Assistant fetches it with the entry's key (in a
header) for a signed-in user."""

from __future__ import annotations

from http import HTTPStatus

from aiohttp import web
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.http import HomeAssistantView

from .api import BamBuddyError
from .const import DOMAIN


class BamBuddyQueueThumbnailView(HomeAssistantView):
    """GET /api/bambuddy/queue/{entry_id}/{job_id}/thumbnail."""

    url = "/api/bambuddy/queue/{entry_id}/{job_id}/thumbnail"
    name = "api:bambuddy:queue_thumbnail"
    requires_auth = True

    async def get(self, request: web.Request, entry_id: str, job_id: str) -> web.Response:
        hass = request.app["hass"]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED or not job_id.isdigit():
            return web.Response(status=HTTPStatus.NOT_FOUND)
        data = entry.runtime_data.queue.data
        job = next((job for job in data.jobs if job.id == int(job_id)), None) if data is not None else None
        if job is None or job.thumbnail is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        try:
            picture = await entry.runtime_data.client.get_queue_thumbnail(job.thumbnail)
        except BamBuddyError:
            return web.Response(status=HTTPStatus.BAD_GATEWAY)
        if picture is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        body, content_type = picture
        return web.Response(body=body, content_type=content_type or "image/png", headers={"Cache-Control": "private, max-age=300"})
