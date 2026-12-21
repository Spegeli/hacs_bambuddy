"""The integration's filament list, made from Bambu Studio's system profiles.

Bambu Studio (https://github.com/bambulab/BambuStudio, AGPL-3.0) ships a
profile per filament, printer and nozzle. This script reads them and writes
the facts the integration needs -- each filament's id, vendor, name, type,
setting id and nozzle range, and which filaments Bambu Studio offers each
printer per nozzle diameter and nozzle -- to
custom_components/bambuddy/filaments.json. From the repository's root:

    python .github/scripts/bambu_filaments.py --fetch [--ref <commit or tag>]

fetches only the files it reads (resources/profiles/BBL, resources/printers)
into .bambu-studio/ in Bambu Studio's own layout -- a sparse clone, ignored
by git, brought up to date on the next run -- and names the commit it read
(--ref takes a commit's full id or a tag). A checkout of your own works too:
<checkout> --commit <sha>. The list goes into the repository wherever the
script runs.

It follows what Bambu Studio's slot dialog does: a filament's setting id and
range are those of the first preset carrying its id by name, whatever the
printer (PresetBundle::get_filament_by_filament_id); a printer is offered the
filaments whose presets name it in compatible_printers; a two-nozzle printer
refuses a filament on a nozzle its preset marks as not printable there
(DevFilaBlackList.cpp check_filaments_printable). No list is written while
Bambu's filament blacklist holds a prohibition the integration neither checks
(CHECKED_RULES, as they read here), nor holds in the list itself
(COVERED_RULES), nor leaves out on purpose (IGNORED_RULES), while the list
no longer holds one of COVERED_RULES, while a filament names a printer in a form the script cannot read, or one
with no machine preset of that name.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

REPOSITORY = "https://github.com/bambulab/BambuStudio"
LICENCE = "AGPL-3.0"
_ROOT = Path(__file__).resolve().parents[2]
OUT = _ROOT / "custom_components" / "bambuddy" / "filaments.json"
# Where --fetch keeps its sparse clone: the repository's root, ignored by git.
FETCH_DIR = _ROOT / ".bambu-studio"
# git fetches a commit by its full id only.
_SHORT_ID = re.compile(r"^[0-9a-f]{4,39}$")
# What the generator reads of Bambu Studio (git's cone mode adds the files
# beside them: resources/profiles/BBL.json among them).
FETCH_PATHS = ("resources/profiles/BBL", "resources/printers")

# Bambu Studio's slot dialog lists these vendors first, then the others by name.
FIRST_VENDORS = ("Bambu Lab", "Generic", "Polymaker")
# And within a vendor these types first (FilamentSelectDialog.cpp), then the others; ties by name.
TYPE_ORDER = ("PLA", "PETG", "ABS", "TPU")
# Bambu Studio's printer names that are not the integration's model keys in capitals.
MODEL_KEYS = {"A1 mini": "A1 MINI", "X1 Carbon": "X1C", "H2D Pro": "H2D PRO"}
_PRINTER = re.compile(r"^Bambu Lab (?P<model>.+) (?P<diameter>\d+(?:\.\d+)?) nozzle$")

# Filaments a printer's own list holds otherwise than Bambu Studio's, per
# model key ("remove"/"add" filament ids, every nozzle diameter of the model).
MODEL_CORRECTIONS: dict[str, dict[str, list[str]]] = {}
# Filaments Bambu Studio lacks, by id, with every field of an entry.
EXTRA_FILAMENTS: dict[str, dict[str, Any]] = {}

# The prohibitions of resources/printers/filaments_blacklist.json the
# integration checks (custom_components/bambuddy/filaments.py), without their
# texts.
CHECKED_RULES: dict[str, dict[str, Any]] = {
    "TPU in the AMS (Bambu Studio's AMS types 1-4 and the AMS 3H)": {
        "type": "TPU", "action": "prohibition", "slot": "ams", "ams_type_id": [1, 2, 3, 4, 6],
    },
    **{
        f"Bambu {kind} in the AMS (types 1-5)": {
            "vendor": "Bambu Lab", "type": kind, "action": "prohibition", "slot": "ams",
            "ams_type_id": [1, 2, 3, 4, 5], "group": "cf_gf_ams", "priority": 2,
        }
        for kind in ("PET-CF", "PA6-CF", "PPS-CF", "PPA-CF")
    },
    "Bambu PPA-CF in the AMS 3H (of the H3C and P3C)": {
        "vendor": "Bambu Lab", "type": "PPA-CF", "model_id": ["N10", "N11"], "action": "prohibition", "slot": "ams",
        "ams_type_id": [6], "group": "ams_6_7_cf_gf_feeding", "priority": 2,
    },
    "only 2.85 mm filament on a TPU285 tool": {
        "white_names": ["2.85mm"], "nozzle_flows": ["TPU285"], "action": "prohibition", "hide_in": ["pre_check", "double_check"],
    },
    "2.85 mm TPU only on a TPU285 tool": {
        "filament_id_vec": ["GFU06", "GFU97"], "nozzle_flows": ["Standard", "High Flow", "TPU High Flow", "E3D High Flow"],
        "action": "prohibition",
    },
    "the H2D's TPU high-flow nozzle": {
        "white_fila_ids": ["GFU04", "GFU03", "GFU01", "GFU00", "GFU99"],
        "nozzle_flows": ["TPU High Flow"],
        "model_id": ["O1D", "O1E"],
        "action": "prohibition",
    },
    "Bambu TPU 85A on the H2D's 0.4 nozzles": {
        "name_suffix": "Bambu TPU 85A",
        "nozzle_flows": ["Standard", "High Flow"],
        "nozzle_diameters": [0.4],
        "model_id": ["O1D", "O1E"],
        "action": "prohibition",
    },
}

CHECKED_RULES["PLA Galaxy through the X2D's filament track switch on 0.2 mm standard nozzles"] = {
    "model_id": ["N6"], "has_filament_switch": True, "slot": "ams", "filament_id_vec": ["GFA15"], "nozzle_flows": ["Standard"],
    "nozzle_diameters": [0.2], "action": "prohibition", "group": "fila_switcher", "priority": 50,
}

# The blacklist's other prohibitions, left out on purpose: why, then the rule.
IGNORED_RULES: dict[str, dict[str, Any]] = {
    f"{name} on a P1 or X1 Carbon high-flow nozzle (BamBuddy reports no flow for their nozzles)": {
        **match, "nozzle_flows": ["High Flow"], "model_id": ["C11", "C12", "BL-P001"], "action": "prohibition",
    }
    for name, match in (
        ("PA6-GF", {"name_suffix": "PA6-GF"}),
        ("PPS-CF", {"type": "PPS-CF"}),
        ("PLA Aero", {"type": "PLA-Aero"}),
        ("ASA Aero", {"type": "ASA-Aero"}),
        ("TPU 85A", {"name_suffix": "TPU 85A"}),
        ("TPU 90A", {"name_suffix": "TPU 90A"}),
    )
}
IGNORED_RULES["TPU with automatic flow calibration on the H2D, A2L, H3C and P3C (a print setting, not a slot's)"] = {
    "type": "TPU", "action": "prohibition", "calib_mode": "auto_pa", "model_id": ["O1D", "O1E", "N9", "N10", "N11"],
}

# The X2D's prohibitions the list itself holds (`check_covered` keeps them so):
# its right nozzle's in the preset's printable bits ("not_on"), the AMS
# refusal of Bambu's PA6-CF and PPA-CF in filaments.py's AMS check, and PLA
# Glow on a 0.2 mm nozzle in Bambu Studio offering no profile for it.
_X2D_RIGHT_NOZZLE: dict[str, Any] = {
    "model_id": ["N6"], "extruder_id": [0], "filament_id_vec": ["GFA11", "GFN06", "GFU04", "GFU03", "GFU01", "GFU00"],
    "action": "prohibition",
}
_X2D_SWITCH_CF: dict[str, Any] = {
    "model_id": ["N6"], "has_filament_switch": True, "slot": "ams", "filament_id_vec": ["GFN05", "GFN06"],
    "action": "prohibition", "group": "cf_gf_ams", "priority": 10,
}
_X2D_02_GLOW: dict[str, Any] = {
    "model_id": ["N6"], "filament_id_vec": ["GFA12"], "nozzle_flows": ["Standard"], "nozzle_diameters": [0.2],
    "action": "prohibition",
}
COVERED_RULES: dict[str, dict[str, Any]] = {
    "the X2D's right nozzle (its list's not_on)": _X2D_RIGHT_NOZZLE,
    "Bambu PA6-CF and PPA-CF on the X2D's filament track switch (refused in every AMS of the X2D)": _X2D_SWITCH_CF,
    "PLA Glow on the X2D's 0.2 mm nozzle (no profile)": _X2D_02_GLOW,
}
# The AMS check of filaments.py refuses Bambu's filaments of these types in an X2D's AMS --
# every AMS an X2D carries is of Bambu Studio's types 1-4; an AMS 3H or AMS 3P (6, 7) would
# take PA6-CF there, and the rule would need its own check.
_REFUSED_IN_AMS = frozenset({"PA6-CF", "PPA-CF"})


def check_covered(printers: dict[str, Any], filaments: dict[str, Any]) -> None:
    """Stops where the list no longer holds one of the X2D's prohibitions
    (COVERED_RULES): Bambu Studio moved a filament, and the rule needs its
    own check in filaments.py."""
    for diameter, nozzle in printers.get("X2D", {}).items():
        offered = set(nozzle.get("ids", []))
        right = set(nozzle.get("not_on", {}).get("0", []))
        if missing := sorted((set(_X2D_RIGHT_NOZZLE["filament_id_vec"]) & offered) - right):
            raise SystemExit(f"The X2D's {diameter} list no longer keeps {missing} off its right nozzle: check filaments.py")
        if diameter == "0.2" and (glow := sorted(set(_X2D_02_GLOW["filament_id_vec"]) & offered)):
            raise SystemExit(f"The X2D's 0.2 list now offers {glow}: check it in filaments.py")
    for fid in _X2D_SWITCH_CF["filament_id_vec"]:
        entry = filaments.get(fid)
        if entry is not None and (entry.get("vendor") != "Bambu Lab" or entry.get("type") not in _REFUSED_IN_AMS):
            raise SystemExit(f"{fid} is no longer a Bambu filament refused in an AMS: check the X2D's track switch rule in filaments.py")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _presets(root: Path, section: str) -> dict[str, dict[str, Any]]:
    """Every preset of a BBL.json list (filament_list, machine_list) by name."""
    profiles = root / "resources" / "profiles"
    manifest = _read(profiles / "BBL.json")
    return {entry["name"]: _read(profiles / "BBL" / entry["sub_path"]) for entry in manifest[section]}


def _resolved(presets: dict[str, dict[str, Any]], name: str) -> dict[str, Any]:
    """A preset with its parents' keys under its own (the inherits chain)."""
    chain: list[dict[str, Any]] = []
    seen: set[str] = set()
    current: str | None = name
    while current and current in presets and current not in seen:
        seen.add(current)
        chain.append(presets[current])
        parent = presets[current].get("inherits")
        current = parent if isinstance(parent, str) else None
    merged: dict[str, Any] = {}
    for preset in reversed(chain):
        merged.update(preset)
    return merged


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _int(value: Any) -> int | None:
    try:
        return int(str(_first(value)))
    except (TypeError, ValueError):
        return None


def _type(preset: dict[str, Any]) -> str:
    """The type Bambu Studio sends (DynamicPrintConfig::get_filament_type):
    a support filament's PLA and PA as PLA-S and PA-S."""
    kind = str(_first(preset.get("filament_type")) or "")
    if str(_first(preset.get("filament_is_support"))) == "1":
        if preset.get("filament_id") == "GFS00" or kind == "PLA":
            return "PLA-S"
        if preset.get("filament_id") == "GFS01" or kind == "PA":
            return "PA-S"
    return kind


def _check_rules(root: Path) -> None:
    """Stops when a prohibition the integration checks reads otherwise, and
    on a prohibition it neither checks nor leaves out on purpose."""
    rules = _read(root / "resources" / "printers" / "filaments_blacklist.json").get("blacklist") or []
    found = [{key: value for key, value in rule.items() if key not in ("description", "wiki")} for rule in rules]
    for name, rule in CHECKED_RULES.items():
        if rule not in found:
            raise SystemExit(f"Bambu's filament blacklist no longer holds the rule for {name}: check filaments.py")
    known = [*CHECKED_RULES.values(), *COVERED_RULES.values(), *IGNORED_RULES.values()]
    for rule in found:
        if rule.get("action") == "prohibition" and rule not in known:
            raise SystemExit(
                f"Bambu's filament blacklist has a prohibition the integration neither checks nor leaves out: {rule}; "
                "check it in filaments.py and CHECKED_RULES, or name it in IGNORED_RULES with the reason"
            )


def _vendors(filaments: dict[str, dict[str, Any]]) -> list[str]:
    present = {entry["vendor"] for entry in filaments.values()}
    first = [vendor for vendor in FIRST_VENDORS if vendor in present]
    return first + sorted(present - set(first), key=lambda vendor: vendor.encode("utf-8"))


def _usable(presets: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The presets a user can pick: instantiated, with an id, printers and a setting id."""
    return {
        name: preset
        for name, preset in presets.items()
        if preset.get("instantiation") == "true"
        and preset.get("filament_id")
        and preset.get("compatible_printers")
        and preset.get("setting_id")
    }


def _filament_entries(by_name: list[str], usable: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """One entry per filament id: the first preset by name that carries it; then the extra ones."""
    filaments: dict[str, dict[str, Any]] = {}
    for name in by_name:
        preset = usable[name]
        fid = str(preset["filament_id"])
        if fid in filaments:
            continue
        filaments[fid] = {
            "vendor": str(_first(preset.get("filament_vendor")) or ""),
            "name": name.split(" @")[0],
            "type": _type(preset),
            "setting_id": str(preset["setting_id"]),
            "temp_min": _int(preset.get("nozzle_temperature_range_low")),
            "temp_max": _int(preset.get("nozzle_temperature_range_high")),
        }
    filaments.update(EXTRA_FILAMENTS)
    return filaments


def _offered(by_name: list[str], usable: dict[str, dict[str, Any]]) -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
    """Per printer and diameter: the first preset carrying each id (its printable bits)."""
    offered: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for name in by_name:
        preset = usable[name]
        for printer in preset["compatible_printers"]:
            match = _PRINTER.match(str(printer))
            if not match:
                raise SystemExit(f"{name} names a printer the generator cannot read: {printer!r}")
            offered.setdefault((match["model"], match["diameter"]), {}).setdefault(str(preset["filament_id"]), preset)
    return offered


def _check_machines(offered: dict[tuple[str, str], dict[str, dict[str, Any]]], machine_presets: dict[str, dict[str, Any]]) -> None:
    """Every model and nozzle the list offers has Bambu Studio's machine preset."""
    for model, diameter in offered:
        if f"Bambu Lab {model} {diameter} nozzle" not in machine_presets:
            raise SystemExit(f"Bambu Studio has no machine preset Bambu Lab {model} {diameter} nozzle: its nozzle rules would go unseen")


# The key the list sorts filament ids by.
_Order = Callable[[str], tuple[int, int, bytes]]


def _order(filaments: dict[str, dict[str, Any]], vendors: list[str]) -> _Order:
    """The list's order of filaments: by vendor, then type, then name."""

    def order(fid: str) -> tuple[int, int, bytes]:
        entry = filaments[fid]
        vendor = vendors.index(entry["vendor"]) if entry["vendor"] in vendors else len(vendors)
        kind = TYPE_ORDER.index(entry["type"]) if entry["type"] in TYPE_ORDER else len(TYPE_ORDER)
        return vendor, kind, str(entry["name"]).encode("utf-8")

    return order


def _not_on(ids: dict[str, dict[str, Any]], extruders: list[str], order: _Order) -> dict[str, list[str]]:
    """A two-nozzle printer's filaments each nozzle refuses (the preset's printable bits)."""
    not_on: dict[str, list[str]] = {}
    for fid, preset in ids.items():
        printable = _int(preset.get("filament_printable"))
        levels = _int(preset.get("filament_extruder_compatibility")) or 0
        for index, physical in enumerate(extruders):
            refused = (printable is not None and not (printable >> index) & 1) or (levels >> (3 * index)) & 7 == 1
            if refused:
                not_on.setdefault(physical, []).append(fid)
    return {physical: sorted(found, key=order) for physical, found in sorted(not_on.items())}


def _apply_corrections(printers: dict[str, dict[str, Any]], filaments: dict[str, dict[str, Any]], order: _Order) -> None:
    """The models' corrections (MODEL_CORRECTIONS): ids removed, ids the list has added."""
    for key, change in MODEL_CORRECTIONS.items():
        for nozzle in printers.get(key, {}).values():
            kept = [fid for fid in nozzle["ids"] if fid not in change.get("remove", [])]
            kept += [fid for fid in change.get("add", []) if fid not in kept and fid in filaments]
            nozzle["ids"] = sorted(kept, key=order)


def build(root: Path, commit: str) -> dict[str, Any]:
    """The list, as filaments.json holds it."""
    _check_rules(root)
    version = str(_read(root / "resources" / "profiles" / "BBL.json").get("version") or "")
    filament_presets = _presets(root, "filament_list")
    usable = _usable({name: _resolved(filament_presets, name) for name in filament_presets})
    by_name = sorted(usable, key=lambda name: name.encode("utf-8"))
    filaments = _filament_entries(by_name, usable)
    offered = _offered(by_name, usable)
    machine_presets = _presets(root, "machine_list")
    _check_machines(offered, machine_presets)
    vendors = _vendors(filaments)
    order = _order(filaments, vendors)

    printers: dict[str, dict[str, Any]] = {}
    for (model, diameter), ids in offered.items():
        key = MODEL_KEYS.get(model, model.upper())
        nozzle: dict[str, Any] = {"ids": sorted(ids, key=order)}
        machine = _resolved(machine_presets, f"Bambu Lab {model} {diameter} nozzle")
        extruders = [str(item) for item in machine.get("physical_extruder_map") or []]
        if len(extruders) > 1 and (not_on := _not_on(ids, extruders, order)):
            nozzle["not_on"] = not_on
        printers.setdefault(key, {})[diameter] = nozzle
    _apply_corrections(printers, filaments, order)
    check_covered(printers, filaments)

    return {
        "source": {"repository": REPOSITORY, "commit": commit, "profiles": version, "licence": LICENCE},
        "vendors": vendors,
        "filaments": filaments,
        "printers": printers,
    }


def _git(*args: str, cwd: Path | None = None) -> str:
    try:
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
    except subprocess.CalledProcessError as err:
        # Named by its command, past the options before it ("-c name=value").
        command = next((arg for index, arg in enumerate(args) if not arg.startswith("-") and (index == 0 or args[index - 1] != "-c")), "")
        raise SystemExit(f"git {command} failed: {(err.stderr or err.stdout or '').strip()}") from None


def fetch(target: Path, ref: str = "HEAD") -> str:
    """Bambu Studio's files the generator reads, at a commit, tag or its
    newest state, into a sparse clone at target (made on the first run); the
    commit it holds then."""
    if not (target / ".git").exists():
        _git("clone", "--quiet", "--filter=blob:none", "--no-checkout", "--sparse", "--depth", "1", f"{REPOSITORY}.git", str(target))
    elif _git("remote", "get-url", "origin", cwd=target).removesuffix(".git").rstrip("/") != REPOSITORY:
        raise SystemExit(f"{target} is no clone of Bambu Studio: remove it, and the next run makes one")
    _git("sparse-checkout", "set", "--cone", *FETCH_PATHS, cwd=target)
    _git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", ref, cwd=target)
    # By force: a file changed by hand in the folder goes back to Bambu Studio's.
    _git("-c", "advice.detachedHead=false", "checkout", "--quiet", "--force", "--detach", "FETCH_HEAD", cwd=target)
    return _git("rev-parse", "HEAD", cwd=target)


def _check_arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """The arguments that go together, or the parser's error."""
    if args.fetch == (args.checkout is not None) or (args.checkout is not None and not args.commit):
        parser.error("give --fetch, or a checkout with its --commit")
    if args.fetch and args.commit:
        parser.error("--fetch names the commit it reads: leave out --commit")
    if args.ref and not args.fetch:
        parser.error("--ref goes with --fetch")
    if args.ref and _SHORT_ID.match(args.ref):
        parser.error("--ref takes a commit's full id (40 characters) or a tag")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make the integration's filament list from Bambu Studio's profiles.")
    parser.add_argument("checkout", type=Path, nargs="?", help="a Bambu Studio checkout of your own (with --commit)")
    parser.add_argument("--commit", help="that checkout's commit, named in the list")
    parser.add_argument("--fetch", action="store_true", help=f"fetch what the list needs into {FETCH_DIR.name}/ instead")
    parser.add_argument("--ref", help="with --fetch: a commit's full id or a tag (default: the newest state)")
    parser.add_argument("--out", type=Path, default=OUT, help="where to write the list (default: the integration's filaments.json)")
    args = parser.parse_args(argv)
    _check_arguments(parser, args)
    if args.fetch:
        root, commit = FETCH_DIR, fetch(FETCH_DIR, args.ref or "HEAD")
    else:
        root, commit = args.checkout, args.commit
    data = build(root, commit)
    args.out.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
