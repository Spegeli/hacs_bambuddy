"""BamBuddy's buttons: pause, resume and stop a print, tell BamBuddy the
plate is clear, clear HMS errors, refresh the status; a smart plug's script,
and "not this time" for the switch-off after the print."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import BamBuddyClient
from .auto_off import AutoOff, auto_off_for
from .coordinator import BamBuddyConfigEntry, BamBuddyPrinterCoordinator
from .entity import (
    BamBuddyAutoOffPart,
    BamBuddyDescribedEntity,
    BamBuddyPlugMainEntity,
    async_add_plug_entities,
    async_run_command,
    async_switch_plug,
)
from .models import ACTIVE_STATES, ENDED_STATES, JOB_STATES, PrinterData
from .plug_coordinator import BamBuddyPlugCoordinator
from .plugs import Plug
from .queue_actions import async_release_next

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BamBuddyButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[BamBuddyClient, int], Awaitable[None]]
    allowed: Callable[[PrinterData], bool] | None = None
    refusal: str = "not_now"
    # The refusal by the printer's state, where one text does not fit all.
    refusal_fn: Callable[[PrinterData], str] | None = None
    # BamBuddy acts without the printer: the button stays available.
    available_when_offline: bool = False


def _plate_waits(data: PrinterData) -> bool:
    """BamBuddy takes the plate as cleared after a print, or while its queue
    waits for it."""
    return bool(data.status.get("awaiting_plate_clear")) or data.state in ENDED_STATES


BUTTONS: tuple[BamBuddyButtonDescription, ...] = (
    BamBuddyButtonDescription(
        key="pause",
        translation_key="pause",
        press_fn=lambda client, printer: client.pause(printer),
        allowed=lambda data: data.state in ACTIVE_STATES,
        refusal_fn=lambda data: "already_paused" if data.state == "PAUSE" else "not_printing",
    ),
    BamBuddyButtonDescription(
        key="resume",
        translation_key="resume",
        press_fn=lambda client, printer: client.resume(printer),
        # Not in the middle of a filament change: the print would go on
        # while the AMS still feeds or purges.
        allowed=lambda data: data.state == "PAUSE" and not data.changing_filament,
        refusal_fn=lambda data: "filament_change" if data.state == "PAUSE" and data.changing_filament else "not_paused",
    ),
    BamBuddyButtonDescription(
        key="stop",
        translation_key="stop",
        press_fn=lambda client, printer: client.stop(printer),
        allowed=lambda data: data.state in JOB_STATES,
        refusal="no_print",
    ),
    BamBuddyButtonDescription(
        key="clear_plate",
        translation_key="plate_cleared",
        press_fn=lambda client, printer: client.clear_plate(printer),
        allowed=_plate_waits,
        refusal="plate_not_waiting",
        # A finished print on a printer switched off: BamBuddy's queue waits
        # all the same, and BamBuddy sends the printer nothing.
        available_when_offline=True,
    ),
    BamBuddyButtonDescription(
        key="clear_hms",
        translation_key="clear_hms_errors",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda client, printer: client.clear_hms(printer),
    ),
    # Asks the printer for its full status; Read Status suffices.
    BamBuddyButtonDescription(
        key="refresh_status",
        translation_key="refresh_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda client, printer: client.refresh_status(printer),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: BamBuddyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        BamBuddyButton(coordinator, description)
        for coordinator in runtime.printers.values()
        for description in BUTTONS
    )
    async_add_entities(BamBuddyReleaseNextJob(coordinator) for coordinator in runtime.printers.values())
    plugs = runtime.plugs

    def create(plug: Plug) -> list[tuple[str, Callable[[], ButtonEntity]]]:
        entities: list[tuple[str, Callable[[], ButtonEntity]]] = []
        if plug.kind == "script":
            entities.append(("run", partial(BamBuddyPlugRun, plugs, plug)))
        auto_off = auto_off_for(entry, plug)
        if auto_off is not None:
            entities.append(("auto_off_skip", partial(BamBuddyAutoOffSkip, plugs, plug, auto_off)))
        return entities

    async_add_plug_entities(plugs, async_add_entities, create)


class BamBuddyButton(BamBuddyDescribedEntity, ButtonEntity):
    """Available whenever the printer is: pressed at the wrong time, it says
    why it does nothing."""

    entity_description: BamBuddyButtonDescription

    async def async_press(self) -> None:
        description = self.entity_description
        await async_run_command(
            self.coordinator,
            partial(description.press_fn, self.coordinator.client, self.coordinator.printer_id),
            allowed=description.allowed,
            refusal=description.refusal_fn(self.coordinator.data) if description.refusal_fn else description.refusal,
            offline_ok=description.available_when_offline,
        )


class BamBuddyReleaseNextJob(BamBuddyDescribedEntity, ButtonEntity):
    """The first job of BamBuddy's print queue this printer could release or
    print here. BamBuddy keeps the queue: also while the printer is off.
    Only with Manage Queue."""

    def __init__(self, coordinator: BamBuddyPrinterCoordinator) -> None:
        super().__init__(coordinator, _RELEASE_NEXT_JOB)
        self.available_when_offline = True

    @property
    def available(self) -> bool:
        runtime = self.coordinator.config_entry.runtime_data
        data = runtime.queue.data
        return super().available and runtime.queue.can_manage and data is not None and data.shown

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        queue = self.coordinator.config_entry.runtime_data.queue
        self.async_on_remove(queue.async_add_listener(self.async_write_ha_state))

    async def async_press(self) -> None:
        await async_release_next(self.coordinator)


# BamBuddy keeps the queue: also while the printer is off (`available_when_offline`).
_RELEASE_NEXT_JOB = ButtonEntityDescription(key="release_next_job", translation_key="release_next_job")


class BamBuddyPlugRun(BamBuddyPlugMainEntity, ButtonEntity):
    """A Home Assistant script BamBuddy keeps as a plug: it runs, it has
    no on and off."""

    _attr_translation_key = "plug_run"

    def __init__(self, coordinator: BamBuddyPlugCoordinator, plug: Plug) -> None:
        super().__init__(coordinator, plug, "run")

    async def async_press(self) -> None:
        plug = self.plug
        if plug is not None:
            await async_switch_plug(self.coordinator, plug, True)


class BamBuddyAutoOffSkip(BamBuddyAutoOffPart, ButtonEntity):
    """Not this time: while the switch-off after the print waits, the
    printer stays on."""

    _attr_translation_key = "auto_off_skip"

    def __init__(self, coordinator: BamBuddyPlugCoordinator, plug: Plug, auto_off: AutoOff) -> None:
        super().__init__(coordinator, plug, "auto_off_skip", auto_off)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._follow_auto_off()

    @property
    def available(self) -> bool:
        """While it waits -- not once the switch-off is on its way."""
        return self.auto_off.phase == "waiting" and not self.auto_off.switching

    async def async_press(self) -> None:
        self.auto_off.skip()
