"""Bambu Studio's filament profiles: what a slot is offered, and its names.

`filaments.json` holds Bambu Studio's system profiles (made by
.github/scripts/bambu_filaments.py): each filament's vendor, name, type,
setting id and nozzle range, and what Bambu Studio offers each printer per
nozzle diameter and nozzle. A slot without a chip is offered those for its
printer's model, the diameter of the nozzle that feeds it, and its kind
(an AMS slot or an external spool), less what Bambu Studio prohibits there.

Read once when the integration is imported (an executor job); nothing here
imports Home Assistant or the rest of the integration.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import re
from typing import Any, Final

_DATA: Final[dict[str, Any]] = json.loads((Path(__file__).parent / "filaments.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Filament:
    """A Bambu Studio profile, as its slot dialog sends it."""

    id: str
    vendor: str
    name: str
    type: str
    setting_id: str
    temp_min: int
    temp_max: int


@dataclass(frozen=True)
class Slot:
    """What decides a slot's offer: the printer's model key (as
    `models.model_key` gives it), the nozzle diameter (`diameter`), an AMS
    slot or an external spool, the nozzles it feeds (0 the right or only
    one, 1 the left; both on the filament track switch), their BamBuddy
    nozzle codes ("HS01"), the AMS unit's type as Bambu Studio counts it
    (`ams_type`: 5 the A2L's AMS Lite, 6 the AMS 3H, 7 the AMS 3P; None for the others and
    an external spool), and each nozzle's diameter (`diameters`)."""

    model: str | None
    diameter: str
    ams: bool
    extruders: frozenset[int]
    nozzle_types: Mapping[int, str]
    ams_type: int | None = None
    # Each nozzle's diameter as Bambu Studio offers by (`diameter`): the X2D's
    # rule for its filament track switch asks every nozzle the slot reaches.
    diameters: Mapping[int, str] | None = None
    # A rack AMS slot before a TPU285 tool (the H3C, the P3C): the AMS's TPU refusal
    # gives way to the tool's own rule (only the 2.85 mm TPUs).
    tpu_285_tool: bool = False


FILAMENTS: Final[dict[str, Filament]] = {fid: Filament(id=fid, **entry) for fid, entry in _DATA["filaments"].items()}
VENDORS: Final[tuple[str, ...]] = tuple(_DATA["vendors"])
_PRINTERS: Final[dict[str, dict[str, dict[str, Any]]]] = _DATA["printers"]

# Bambu Studio's order within a vendor: these types first, then the others; ties by name.
_TYPE_ORDER = ("PLA", "PETG", "ABS", "TPU")


def _rank(item: Filament) -> tuple[int, int, bytes]:
    vendor = VENDORS.index(item.vendor) if item.vendor in VENDORS else len(VENDORS)
    kind = _TYPE_ORDER.index(item.type) if item.type in _TYPE_ORDER else len(_TYPE_ORDER)
    return vendor, kind, item.name.encode("utf-8")


# Bambu Studio's prohibitions the integration checks (its filament blacklist;
# the generator stops when they read otherwise there).
_TPU_HIGH_FLOW_TPUS = frozenset({"GFU04", "GFU03", "GFU01", "GFU00", "GFU99"})
_H2D_FAMILY = frozenset({"H2D", "H2D PRO"})
# A BamBuddy nozzle code ("HS01", the H3C's also "HS01-0.4" with its
# diameter): its second letter the flow, as Bambu Studio reads it.
_NOZZLE_CODE = re.compile(r"^[A-Z]([A-Z])\d{2}(?:-[\d.]+)?$")
_FLOW = {"S": "standard", "A": "standard", "X": "standard", "H": "high", "E": "high", "B": "e3d", "U": "tpu", "T": "tpu285"}
# What an AMS takes, by Bambu Studio's AMS type: TPU only in the A2L's AMS
# Lite (5) and the P3C's AMS 3P (7); Bambu's PET-CF, PA6-CF and PPS-CF not in
# types 1-5 (an unknown type counts as one of them), Bambu's PPA-CF in none
# but the AMS 3P.
_TPU_AMS_TYPES = frozenset({5, 7})
_BAMBU_CF = frozenset({"PET-CF", "PA6-CF", "PPS-CF"})
_CF_AMS_TYPES = frozenset({6, 7})
# Bambu Studio's 2.85 mm TPU, which only its TPU285 tool takes -- and that tool nothing else.
_TPU_285 = frozenset({"GFU06", "GFU97"})


def get(filament_id: str | None) -> Filament | None:
    """The profile with this id, None for one Bambu Studio does not have
    (a user's own, or BamBuddy's misreading of one)."""
    return FILAMENTS.get(filament_id) if filament_id else None


def label(filament_id: str | None) -> str | None:
    """A slot's name by its profile: Bambu Lab's without "Bambu", as a chip
    names the spool ("PLA Basic"), every other vendor's in full ("Generic
    PLA", "SUNLU PLA+")."""
    item = get(filament_id)
    if item is None:
        return None
    return item.name.removeprefix("Bambu ") if item.vendor == "Bambu Lab" else item.name


def field_name(item: Filament) -> str:
    """The name under its vendor: without the vendor's first word where it
    starts with it ("PLA Basic", "PLA", "PLA+"); Polymaker's lines keep
    theirs ("PolyTerra PLA")."""
    first = item.vendor.split(" ")[0] + " "
    return item.name.removeprefix(first)


def diameter(model: str | None, reported: str | None) -> str:
    """The nozzle diameter Bambu Studio offers a slot by: BamBuddy's, read as
    a number ("0.40" is "0.4"); 0.4 where there is none, and on the H2C, which
    changes nozzles from its rack."""
    if model == "H2C":
        return "0.4"
    try:
        value = float(str(reported))
    except ValueError:
        return "0.4"
    return f"{value:g}" if value > 0 else "0.4"


@cache
def _every_model(diameter: str) -> tuple[str, ...]:
    """Every model's filaments for a nozzle diameter, in Bambu Studio's
    order: what a printer of no known model is offered. Made once."""
    every = {fid for model in _PRINTERS.values() for fid in model.get(diameter, {}).get("ids", [])}
    return tuple(sorted(every, key=lambda fid: _rank(FILAMENTS[fid])))


def _printer_entry(slot: Slot) -> dict[str, Any] | None:
    """The list's entry for the slot's model and nozzle diameter; None for a
    printer of no known model."""
    printer = _PRINTERS.get(slot.model) if slot.model else None
    return None if printer is None else printer.get(slot.diameter, {})


def _offered_ids(slot: Slot) -> Sequence[str]:
    entry = _printer_entry(slot)
    if entry is not None:
        return tuple(entry.get("ids", []))
    return _every_model(slot.diameter)


def _not_on(slot: Slot) -> Mapping[str, list[str]]:
    entry = _printer_entry(slot)
    return entry.get("not_on", {}) if entry is not None else {}


def _flow(code: str | None) -> str | None:
    match = _NOZZLE_CODE.match(code or "")
    return _FLOW.get(match.group(1)) if match else None


def _not_for_ams(item: Filament, slot: Slot) -> bool:
    if not slot.ams:
        return False
    if item.type == "TPU":
        return not slot.tpu_285_tool and slot.ams_type not in _TPU_AMS_TYPES
    if item.vendor != "Bambu Lab":
        return False
    if item.type in _BAMBU_CF:
        return slot.ams_type not in _CF_AMS_TYPES
    return item.type == "PPA-CF" and slot.ams_type != 7


# Bambu Studio's rule for the X2D's filament track switch: no PLA Galaxy
# through it on 0.2 mm standard nozzles -- an external spool instead. Every
# nozzle the slot reaches must be one, or a larger one could take it.
_X2D_SWITCH_02 = frozenset({"GFA15"})


def _switch_refuses(item: Filament, slot: Slot) -> bool:
    if slot.model != "X2D" or not slot.ams or item.id not in _X2D_SWITCH_02 or slot.extruders != frozenset({0, 1}):
        return False
    diameters = slot.diameters or {}
    return all(diameters.get(extruder) == "0.2" and _flow(slot.nozzle_types.get(extruder)) == "standard" for extruder in slot.extruders)


def _nozzle_refuses(item: Filament, slot: Slot, extruder: int) -> bool:
    flow = _flow(slot.nozzle_types.get(extruder))
    if (flow == "tpu285") != (item.id in _TPU_285):
        return True
    if slot.model not in _H2D_FAMILY:
        return False
    if flow == "tpu" and item.id not in _TPU_HIGH_FLOW_TPUS:
        return True
    return item.name == "Bambu TPU 85A" and slot.diameter == "0.4" and flow in ("standard", "high")


def refusal(filament_id: str, slot: Slot) -> str | None:
    """Why Bambu Studio would not let a slot take a filament, as the key of
    the integration's refusal; None where it would."""
    item = get(filament_id)
    if item is None or filament_id not in _offered_ids(slot):
        return "filament_not_offered"
    if _not_for_ams(item, slot) or _switch_refuses(item, slot):
        return "filament_not_for_ams"
    not_on = _not_on(slot)
    extruders = slot.extruders or frozenset({0})
    blocked = {
        extruder: "nozzle" if _nozzle_refuses(item, slot, extruder) else "side" if filament_id in not_on.get(str(extruder), []) else None
        for extruder in extruders
    }
    if not all(blocked.values()):
        return None
    if len(blocked) > 1:
        return "filament_not_for_nozzle"
    extruder, why = next(iter(blocked.items()))
    if why == "nozzle":
        return "filament_not_for_nozzle"
    return "filament_not_left" if extruder == 1 else "filament_not_right"


def of_type(tray_type: str) -> Filament | None:
    """The profile a slot's type stands for where its own is unknown: its
    first Generic in Bambu Studio's order ("Generic PLA" before "Generic PLA
    High Speed", "Generic TPU for AMS"), else the type's first; None for a
    type the list lacks."""
    kind = tray_type.upper()
    same = [item for item in FILAMENTS.values() if item.type.upper() == kind]
    if not same:
        return None
    return min(same, key=lambda item: (item.vendor != "Generic", _rank(item)))


def offer(slot: Slot) -> list[tuple[str, list[Filament]]]:
    """The slot's filaments by vendor, in Bambu Studio's order; a vendor with
    none left out."""
    by_vendor: dict[str, list[Filament]] = {}
    for fid in _offered_ids(slot):
        if refusal(fid, slot) is None:
            item = FILAMENTS[fid]
            by_vendor.setdefault(item.vendor, []).append(item)
    return [(vendor, by_vendor[vendor]) for vendor in VENDORS if vendor in by_vendor]


def filament_mm(filament_id: str | None) -> float | None:
    """The filament diameter a profile is for: 2.85 mm for the two TPU285
    profiles, 1.75 mm for every other one the list knows; None for an
    unknown id (BamBuddy keeps no diameter of a spool)."""
    if not filament_id or get(filament_id) is None:
        return None
    return 2.85 if filament_id in _TPU_285 else 1.75
