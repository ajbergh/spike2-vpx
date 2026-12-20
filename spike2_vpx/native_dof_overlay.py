"""Build a read-only cabinet configuration snapshot for one native DOF host."""

import csv
from dataclasses import dataclass, field
import glob
import json
import os
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

from . import dof_config, stern_dof_matrix
from native_dof_extra_toys import JAWS_FAN
import padlaunch
from spike2_metallica_awards import PROFILES

RULE_EVENT = re.compile(r"\b([ESLW]\d+)\b", re.I)
PORTABLE_SETTING = "native_stern_dof"
CAPTIONS_SETTING = "native_stern_captions"
PRESERVE_SPEAKERS_SETTING = "dof_preserve_speaker_rules"
DISABLE_B2S_SETTING = "native_dof_disable_b2s"
CAPTIONS_BY_TITLE = {}
ALIASES_BY_TITLE = {}
for profile in PROFILES.values():
    title = profile["title"]
    ALIASES_BY_TITLE.setdefault(title, tuple(profile["dof_profiles"]))
    events = CAPTIONS_BY_TITLE.setdefault(title, set())
    events.update(spec[0] for spec in profile["audits"].values())
    if profile.get("qualification"):
        events.add(profile["qualification"][0])


def _base_title(title):
    return padlaunch.game_for(title) if title else ""

# Iron Maiden's original tribute assigns its matrix effects to scripted E
# numbers. The Stern runtime already exposes these real coils as S events.
IRON_MAIDEN_MATRIX = (
    "S11 Gold M90 AT0 AH65 AL0 AW31",
    "S12 Gold M90 AT0 AH65 AL68 AW31",
    "S13 Gold M90 AT30 AH69 AL34 AW31",
    "S46 Dark_orange M60 AT75 AH24 AL52 AW47",
    "S48 Dark_orange M60 AT75 AH24 AL0 AW47",
)
GEAR = {
    "beatles": ("E903 M80 MAX5500",),
    "godzilla_le": ("E906 M350 MAX350",),
    "iron_maiden_le": ("S5|S7 M60 MAX800",),
    "jaws_le": ("E901 M350 MAX350", "S3 M80 MAX900"),
    "john_wick_le": ("E905 M70 MAX800",),
    "jurassic_park_le": ("S901 M80 MAX900",),
    "rush_le": ("E904 M350 MAX350",),
    "turtles_le": ("S22 M80 MAX900",),
    "turtles_pro": ("S22 M80 MAX900",),
}
SHAKER_GAMES = frozenset({
    "aerosmith", "batman", "beatles", "deadpool_pro", "dungeons_and_dragons_le",
    "foo_fighters_le", "foo_fighters_pro",
    "godzilla_le", "guardians", "guardians_le", "iron_maiden_le", "james_bond_le",
    "james_bond_pro", "jaws_le", "john_wick_le", "john_wick_pro", "jurassic_park_le",
    "jurassic_park_pro", "mando_le", "metallica_spike", "munsters_pro", "rush_le",
    "star_wars_pro", "sword_of_rage_le", "turtles_le", "turtles_pro",
})
BLACK_KNIGHT = {
    "slingshot right": "S14", "slingshot left": "S15",
    "10 bumper back right": "S12", "10 bumper back center": "S13",
    "10 bumper back left": "S11", "flipper right": "S46|S34", "flipper left": "S48",
}
JAWS_CONTACTORS = {
    "slingshot right": ("E104", "S9"),
    "slingshot left": ("E103", "S10"),
    "flipper right": ("E102", "S46"),
    "flipper left": ("E101", "S48"),
}
JAWS_BUMPER = ("E109", "S5")
CONTACTOR_COILS = {
    "slingshot right": (8, 2), "slingshot left": (8, 3),
    "flipper right": (8, 0), "flipper left": (8, 5),
}
BUTTON_COLUMNS = {"lockdown": "launch button", "start": "start button", "tournament_start": "tournament start"}
MECHANICAL_ROLES = frozenset({"shaker", "gear", "fan", *BUTTON_COLUMNS.values(), *CONTACTOR_COILS})
# Exact reference-export rules whose legacy triggers can be replaced by the ROM lamp.
LEGACY_LAUNCH = {
    "jaws_le": ("E204", "BLINK", "F500", "FD550"),
    "godzilla_le": ("W16", "BLINK", "FU500", "FD550"),
    "godzilla_le_70th": ("W16", "BLINK", "FU500", "FD550"),
    "metallica_spike": ("W23", "BLINK", "FU500", "FD600"),
    "turtles_le": ("W14", "BLINK", "FU500", "FD650"),
    "turtles_pro": ("W14", "BLINK", "FU500", "FD650"),
}
DEADPOOL_CONTACTORS = {
    "slingshot right": ("E104", 891, (8, 2)),
    "slingshot left": ("E103", 892, (8, 3)),
}
DEADPOOL_BUMPERS = (
    ("E107", 893, (9, 2)), ("E108", 894, (9, 3)), ("E109", 895, (9, 4)),
)
LED_GEOMETRY = re.compile(r"\b(?:AL|AT|AW|AH)\d+\b", re.I)
# The two playfield GI banks in the Stern Pro and LE maps. Data East's
# GI relay is active when the GI is off, as in the VPX SolGi callback.
TURTLES_GI = ((8, 0), (8, 1), (8, 2), (9, 0), (9, 1), (9, 2))


def _legacy_lighting(rows, title, native_events, native_coils, bindings):
    if native_events is None:
        return set()
    if title in {"turtles_le", "turtles_pro"}:
        profile, source = "tmnt", "S11"
        lamp = (TURTLES_GI, True)
    elif title == "beatles":
        profile, source = "seawitch", "S19"
        lamp = (((1, 0),), False)  # Coin Enable is active when coins are accepted.
    elif title in {"godzilla_le", "godzilla_le_70th"} and (native_coils or {}).get(48) == (8, 5):
        profile, source = "godzilla", "S15"
        lamp = None
    else:
        return set()
    if source in native_events:
        return set()

    destination = "S48"
    number = None
    if lamp is not None:
        if bindings is None:
            return set()
        used = native_events | {event.upper() for _, _, cells in rows.values()
                                for cell in cells for event in RULE_EVENT.findall(cell)}
        number = next((n for n in range(916, 930) if f"S{n}" not in used), None)
        if number is None:
            return set()
        destination = f"S{number}"
    pattern = re.compile(r"^(\s*)" + source + r"(?=\s)", re.I)
    changed = set()
    for path, (_, key, cells) in rows.items():
        if key.casefold() != profile:
            continue
        for column, cell in enumerate(cells):
            rules = cell.split("/")
            originals = {rule.strip().casefold() for rule in rules}
            converted = set()
            updated = []
            for rule in rules:
                replacement = pattern.sub(r"\g<1>" + destination, rule, count=1) if LED_GEOMETRY.search(rule) else rule
                normalized = replacement.strip().casefold()
                if replacement == rule or normalized not in originals | converted:
                    updated.append(replacement)
                if replacement != rule:
                    converted.add(normalized)
                    changed.add(path)
            cells[column] = "/".join(updated)
    if changed and number is not None:
        bindings[number] = lamp
    return changed


def _replace_contactors(rows, docs, targets, routes, bumpers, *, reserved=False):
    """Use the ROM coils in place of equivalent rules on named outputs."""
    changes = set()
    claimed = set()

    def rule_event(rule):
        parts = rule.split(None, 1)
        return parts[0].upper() if parts else ""

    def replace(target, legacy, coil):
        if not target:
            return
        path, column = target
        if path not in rows or column >= len(rows[path][2]):
            return
        cells = rows[path][2]
        rules = cells[column].split("/")
        sources = [rule_event(rule) for rule in rules]
        if sources.count(legacy) > 1 or any(source != legacy and legacy in RULE_EVENT.findall(source)
                                             for source in sources):
            return
        if reserved and any((other, index) != target
                            and any(coil in RULE_EVENT.findall(rule_event(rule)) for rule in cell.split("/"))
                            for other, (_, _, values) in rows.items() for index, cell in enumerate(values)):
            return
        already_mapped = any(coil in RULE_EVENT.findall(source) for source in sources)
        if legacy not in sources:
            if already_mapped:
                claimed.add(coil)
            return
        updates = []
        for rule, source in zip(rules, sources):
            if source != legacy:
                updates.append(rule)
            elif not already_mapped:
                updates.append(re.sub(r"^\s*" + legacy + r"\b", coil, rule, count=1, flags=re.I))
                already_mapped = True
        cells[column] = "/".join(updates)
        changes.add(path)
        claimed.add(coil)

    for role, (legacy, coil) in routes.items():
        replace(targets.get(role), legacy, coil)

    # Config Tool profiles may place the same bumper rule in different zones.
    for legacy, coil in bumpers:
        candidates = [(path, column) for path, (_, _, cells) in rows.items()
                      for column, label in enumerate(_labels(docs[path]))
                      if "bumper" in label and column < len(cells)
                      and any(rule_event(rule) in (legacy, coil) for rule in cells[column].split("/"))]
        if len(candidates) == 1:
            replace(candidates[0], legacy, coil)
    return changes, claimed


@dataclass(frozen=True)
class Overlay:
    expression: tuple | None
    events: frozenset[str]
    captions: dict[int, int] = field(default_factory=dict)
    progress: dict[int, tuple[str, int]] = field(default_factory=dict)
    existing_events: frozenset[str] = frozenset()
    note: str = ""
    button_events: dict[str, int] = field(default_factory=dict)
    legacy_lights: dict[int, tuple[tuple, bool]] = field(default_factory=dict)


def _child_value(root, name, value):
    child = root.find(name)
    if child is None:
        child = ElementTree.SubElement(root, name)
    child.text = str(value)


def _matching_path(value, cwd, variables):
    if not value or not value.strip():
        return None
    path = dof_config._expand_dof_path(value, cwd, variables)
    matches = sorted(Path(item) for item in glob.glob(str(path)))
    files = [item for item in matches if item.is_file()]
    return files[0] if len(files) == 1 else None


def _effective_ini_files(directories):
    # libdof searches all DirectOutputConfig locations before LedControl,
    # and takes every controller file from the first matching directory.
    for prefix in ("directoutputconfig", "ledcontrol"):
        for directory in dict.fromkeys(directories):
            files = {number: path for number, path in dof_config.find_ini_files([directory]).items()
                     if path.name.casefold().startswith(prefix)}
            if files:
                return files
    return {}


def _active_rows(docs, rom):
    # libdof chooses its matching tier across all controller files, then
    # uses the first matching record per controller in that tier.
    key = rom.casefold()
    predicates = (lambda value: key == value.casefold(),
                  lambda value: key.startswith(value.casefold() + "_"),
                  lambda value: rom.startswith(value))
    for matches in predicates:
        rows = {}
        for path, doc in docs.items():
            for row in doc.rows:
                if matches(row[1]):
                    rows[path] = row
                    break
        if rows:
            return rows
    return {}


def _labels(doc):
    for line in doc.lines:
        if not re.match(r'^\s*#\s*"Rom"\s*,', line, re.I):
            continue
        fields = next(csv.reader([line.lstrip().lstrip("#").lstrip()]), [])
        return [field.strip().casefold() for field in fields[1:]]
    return []


def _column_targets(docs, files, cabinet, roles):
    targets = {}
    aliases = {"shaker motor": "shaker", "gear motor": "gear", "fan motor": "fan", "blower": "fan",
               "lockdown button": "launch button", "action button": "launch button",
               "tournament start button": "tournament start",
               "right slingshot": "slingshot right", "left slingshot": "slingshot left",
               "right flipper": "flipper right", "left flipper": "flipper left"}

    def normalize(label):
        back = re.fullmatch(r"(?:\d+\s+)?bumper back (right|center|centre|left)", label)
        if back:
            return "10 bumper back " + back[1].replace("centre", "center")
        return aliases.get(label, label)

    for path, doc in docs.items():
        for col, label in enumerate(_labels(doc)):
            normalized = normalize(label)
            if normalized in roles:
                targets.setdefault(normalized, set()).add((path, col))
    if cabinet is not None:
        for equivalent in cabinet.ledwiz_equivalents:
            path = files.get(equivalent.number)
            if path not in docs:
                continue
            # With mixed RGB/analog outputs the displayed column and the
            # hardware number need not be identical. Use labeled INI columns.
            outputs = equivalent.outputs
            if tuple(port for port, _ in outputs) != tuple(range(1, len(outputs) + 1)):
                continue
            explicit = _labels(docs[path])
            if explicit:
                continue
            if len(outputs) != docs[path].col_count or any(t.is_rgb and t.name in dict(outputs).values()
                                                          for t in cabinet.toys):
                continue
            for port, name in outputs:
                normalized = normalize(name.strip().casefold())
                if normalized in roles:
                    targets.setdefault(normalized, set()).add((path, port - 1))
    return {role: next(iter(items)) for role, items in targets.items() if len(items) == 1}


def _staged_rules(files, rom, title, cabinet, shapes, kit, *, record_matrix=False, matrix_only=False,
                  native_coils=None, button_events=None, native_events=None, legacy_lights=None):
    docs = {path: dof_config.parse_ini(path) for path in files.values()}
    rows = _active_rows(docs, rom)
    if not rows or any(re.search(r"\([^)]*,", docs[path].lines[row[0]])
                       for path, row in rows.items()):
        return frozenset(), {}, {}, frozenset()
    old_markers = {}
    panels, _ = stern_dof_matrix.panel_targets(files, docs, cabinet) if shapes else ([], {})
    if sum(panel.ini_path in rows for panel in panels) == 1:
        for path, (_, key, cells) in rows.items():
            marker = stern_dof_matrix.managed_row(docs[path].lines, key)
            if marker is not None:
                old_markers[path] = marker[0]
                _, column, owned = marker
                if column < len(cells):
                    cells[column] = stern_dof_matrix.without_rules(cells[column], owned)
    existing_events = frozenset(event.upper() for _, _, cells in rows.values()
                         for cell in cells for rule in cell.split("/") if rule.strip()
                         for event in RULE_EVENT.findall(rule.split()[0]))
    targets = _column_targets(docs, files, cabinet, {*MECHANICAL_ROLES, *BLACK_KNIGHT})
    active = set()
    changes = set(old_markers)

    def add(target, rules, *, reserved=False):
        if not target or not rules:
            return
        path, column = target
        if path not in rows:
            return
        _, _, cells = rows[path]
        if column >= len(cells):
            return
        current = cells[column]
        settings = [] if current in ("", "0") else current.split("/")
        edits = []
        for rule in rules:
            triggers = set(rule.split()[0].split("|"))
            if reserved:
                collisions = [(p, col, text) for p, (_, _, values) in rows.items()
                              for col, cell in enumerate(values) for text in cell.split("/")
                              if set(t.upper() for t in RULE_EVENT.findall(text)) & triggers]
                if any((p, col) != target or text.split()[0].upper() != rule.split()[0]
                       for p, col, text in collisions):
                    continue
                active.update(triggers)
                if collisions:
                    continue
            elif any(triggers <= set(setting.upper().split()[0].split("|"))
                     for setting in settings if setting.strip()):
                continue
            edits.append(rule)
        if edits:
            cells[column] = "/".join([*settings, *edits])
            changes.add(path)

    settings = dof_config.padcabinet.settings(kit)
    manual_events = {settings[name] for name in ("dof_start", "dof_lockdown", "dof_shaker")}
    base_title = _base_title(title)
    if not matrix_only:
        changes.update(_legacy_lighting(rows, title, native_events, native_coils, legacy_lights))
        if title == "jaws_le":
            edited, _ = _replace_contactors(rows, docs, targets, JAWS_CONTACTORS, (JAWS_BUMPER,))
            changes.update(edited)
            fan = targets.get("fan")
            if fan and fan[0] in rows and JAWS_FAN not in manual_events:
                path, column = fan
                cells = rows[path][2]
                trigger = f"E{JAWS_FAN}"
                rule = f"{trigger} M750 MAX750"
                if column < len(cells):
                    current = cells[column].upper().split()
                    if current in ([], ["0"], ["E220", "750"], rule.split()):
                        add(fan, (rule,), reserved=True)
                        if trigger in active and current == ["E220", "750"]:
                            cells[column] = rule
        occupied = {int(token[1:]) for _, _, values in rows.values() for cell in values
                    for token in RULE_EVENT.findall(cell.upper()) if token.startswith("E")} | manual_events
        for role, preferred in dof_config.padcabinet.automatic_buttons(title).items():
            target = targets.get(BUTTON_COLUMNS[role])
            if not target or target[0] not in rows or settings.get(f"dof_{role}", 0):
                continue
            path, column = target
            cells = rows[path][2]
            if column >= len(cells):
                continue
            current = cells[column].upper().split()
            legacy_launch = role == "lockdown" and tuple(current) == LEGACY_LAUNCH.get(title)
            if current == [f"E{preferred}"] and preferred not in manual_events:
                number = preferred
            elif current in ([], ["0"]) or legacy_launch:
                number = next((n for n in (preferred, *range(920, 1000)) if n not in occupied), None)
            else:
                continue
            if number is None:
                continue
            trigger = f"E{number}"
            add(target, (trigger,), reserved=True)
            if trigger in active:
                occupied.add(number)
                if legacy_launch:
                    cells[column] = trigger
                if button_events is not None:
                    button_events[role] = number
        if title.startswith("deadpool_pro") and rom.casefold() == "jpsdeadpool" and native_coils:
            routes = {role: (legacy, f"S{number}") for role, (legacy, number, address) in DEADPOOL_CONTACTORS.items()
                      if native_coils.get(number) == address}
            bumpers = [(legacy, f"S{number}") for legacy, number, address in DEADPOOL_BUMPERS
                       if native_coils.get(number) == address]
            edited, claimed = _replace_contactors(rows, docs, targets, routes, bumpers, reserved=True)
            changes.update(edited)
            active.update(claimed)
        if title in ("godzilla_le", "godzilla_le_70th") and any(
                row[1].casefold() == "godzilla" for row in rows.values()):
            edits = {"slingshot right": ("S10", "S13"), "slingshot left": ("S11", "S12")}
            if native_coils:
                # The original has one pop bumper. Use these cabinet outputs
                # for two other physical kicks in the playfield.
                if native_coils.get(3) == (8, 8):
                    edits["10 bumper back right"] = ("S10", "S3")
                if native_coils.get(7) == (9, 1):
                    edits["10 bumper back center"] = ("S11", "S7")
            edited, _ = _replace_contactors(rows, docs, targets, edits, ())
            changes.update(edited)
        shaker = targets.get("shaker")
        if ((title in SHAKER_GAMES or base_title in SHAKER_GAMES) and shaker and shaker[0] in rows
                and not dof_config.padcabinet.settings(kit)["dof_shaker"]):
            number = 8 if base_title == "metallica_spike" else 35 if base_title.startswith("foo_fighters_") else 900
            cells = rows[shaker[0]][2]
            current = cells[shaker[1]] if shaker[1] < len(cells) else ""
            if number != 35 or "E126" not in current.upper():
                intensity = re.search(r"\bI(\d+)\b", current, re.I)
                power = min(int(intensity[1]), 32) if intensity else 16
                add(shaker, (f"S{number} M70 MAX600 I{power}",), reserved=number == 900)
        for rule in GEAR.get(title) or GEAR.get(base_title, ()):
            reserved = rule.startswith(("E", "S901 "))
            add(targets.get("gear"), (rule,), reserved=reserved)
        if base_title == "sword_of_rage_le" and rom.casefold() == "bksorle":
            for role, rule in BLACK_KNIGHT.items():
                add(targets.get(role), (rule,))

        if base_title == "iron_maiden_le":
            panels = dof_config.resolve_strip_targets(cabinet, files, parsed_inis=docs,
                                                      only_toys=stern_dof_matrix.panel_widths(cabinet))
            if len(panels) == 1 and panels[0].ini_path in rows:
                add((panels[0].ini_path, panels[0].col - 1), IRON_MAIDEN_MATRIX)

    reserved = {f"E{number}" for number in manual_events if number}
    wanted_captions = (CAPTIONS_BY_TITLE.get(title) or CAPTIONS_BY_TITLE.get(base_title, ())
                       if kit.get(CAPTIONS_SETTING) else ())
    captions, progress, matrix_changes = stern_dof_matrix.stage(
        files, docs, rows, cabinet, shapes, base_title, wanted_captions, reserved)
    changes.update(matrix_changes)
    active.update(f"L{number}" for kind, number in progress.values() if kind == "L")

    if title == "beatles" and not matrix_only:
        existing = [rule for _, _, cells in rows.values() for cell in cells for rule in cell.split("/")
                    if "W905" in RULE_EVENT.findall(rule.upper())]
        if existing and all("W5" in rule.upper().split()[0].split("|") for rule in existing):
            active.add("W905")
        for path, (_, _, cells) in rows.items():
            if existing:
                break
            for col, cell in enumerate(cells):
                updated = re.sub(r"(^|/)([SWLE]\d+\|)*W5(?=[ /|]|$)",
                                 lambda match: match[0] + "|W905", cell, flags=re.I)
                if updated != cell:
                    changes.add(path)
                    active.add("W905")
                    cells[col] = updated

    for path in changes:
        doc = docs[path]
        index, key, cells = rows[path]
        parts = path.read_bytes().splitlines(keepends=True)
        old_line = parts[index].rstrip(b"\r\n")
        encoding = "utf-8" if doc.encoding == "utf-8-sig" else doc.encoding
        newline = parts[index][len(old_line):]
        parts[index] = ",".join((key, *cells)).encode(encoding) + newline
        marker_index = old_markers.get(path)
        if record_matrix and path in matrix_changes:
            marker = stern_dof_matrix.MANAGED_PREFIX + key.casefold() + " " + json.dumps(
                matrix_changes[path], ensure_ascii=True, separators=(",", ":"))
            if marker_index is None:
                parts.insert(index, marker.encode("ascii") + doc.newline.encode("ascii"))
            else:
                original = parts[marker_index]
                terminator = original[len(original.rstrip(b"\r\n")):]
                parts[marker_index] = marker.encode("ascii") + terminator
        elif marker_index is not None:
            del parts[marker_index]
        path.write_bytes(b"".join(parts))
    return frozenset(active), captions, progress, existing_events


def _recover_matrix(files, rows, docs, sources, cabinet):
    """Recover blank or overwritten matrix cells using an explicit cabinet donor."""
    panels, widths = stern_dof_matrix.panel_targets(files, docs, cabinet)
    if len(panels) != 1 or panels[0].ini_path not in rows:
        return False
    panel = panels[0]
    path = panel.ini_path
    donor = sources[panel.controller_number].with_name("SternMatrixRecovery.json")
    if not donor.is_file():
        return False
    try:
        saved = json.loads(donor.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            return False
        key = panel.toy.name.casefold()
        if (saved.get("controller") != panel.controller_number or saved.get("panel") != key
                or saved.get("width") != widths[key] or saved.get("output") != panel.col):
            return False
        doc = docs[path]
        header = _labels(doc)
        if not header or header != saved.get("header"):
            return False
        index, rom, cells = rows[path]
        cell = panel.col - 1
        rules = saved.get("matrix", {}).get(rom.casefold())
        if not isinstance(rules, str) or not rules.strip() or "\n" in rules or "\r" in rules or "," in rules:
            return False
        if cell >= len(cells):
            return False
        original = cells[cell]
        autogenerated = dof_config.padcabinet.parse_strip_dof_cell(original)
        if original not in ("", "0") and (not autogenerated or autogenerated[1] != 1):
            return False
        lines = path.read_bytes().splitlines(keepends=True)
        previous = lines[index].rstrip(b"\r\n")
        fields = previous.split(b",")
        if len(fields) != len(cells) + 1:
            return False
        encoding = "utf-8" if doc.encoding == "utf-8-sig" else doc.encoding
        fields[cell + 1] = rules.encode(encoding)
        lines[index] = b",".join(fields) + lines[index][len(previous):]
        path.write_bytes(b"".join(lines))
        return True
    except (OSError, ValueError, TypeError, UnicodeError, AttributeError):
        return False


def resolve_configuration(base, cwd, table_file="", rom=""):
    """Locate the configuration that the Native DOF host would use."""
    cwd = Path(cwd).absolute()
    base = Path(base).absolute()
    source_global = base / "directoutputconfig" / "GlobalConfig_B2SServer.xml"
    if not source_global.is_file():
        source_global = cwd / "directoutputconfig" / source_global.name
    if source_global.is_file():
        root = dof_config.xml_root(source_global)
        if root.tag != "GlobalConfig":
            return None
    else:
        root = ElementTree.Element("GlobalConfig")
    source_dir = source_global.parent
    variables = {"globalconfigdir": str(source_dir), "globalconfigdirectory": str(source_dir),
                 "tabledir": str(Path(table_file).absolute().parent), "tablename": Path(table_file).stem,
                 "romname": rom}
    explicit_ini = root.findtext("IniFilesPath", "").strip()
    ini_dir = dof_config._expand_dof_path(explicit_ini, cwd, variables) if explicit_ini else None
    directories = [directory for directory in (ini_dir, Path(table_file).absolute().parent if table_file else None, source_dir, cwd)
                   if directory is not None]
    sources = _effective_ini_files(directories)
    if not sources:
        return None
    cabinet_pattern = root.findtext("CabinetConfigFilePattern", "").strip()
    cabinet_path = _matching_path(cabinet_pattern, cwd, variables)
    if cabinet_path is None:
        # Some exported Native DOF folders contain Cabinet.xml next to the
        # INIs but carry a legacy GlobalConfig with a stale absolute path.
        local_cabinets = [path for folder in dict.fromkeys((source_dir, next(iter(sources.values())).parent))
                          if folder.is_dir() for path in folder.iterdir()
                          if path.is_file() and path.name.casefold() == "cabinet.xml"]
        if len(local_cabinets) == 1:
            cabinet_path = local_cabinets[0]
    if cabinet_pattern and cabinet_path is None:
        return None
    if cabinet_path is None:
        cabinet_path = dof_config.find_cabinet([base, cwd], table_file)
        if cabinet_path is not None:
            cabinet_path = cabinet_path.absolute()
    shape_pattern = root.findtext("ShapeDefinitionFilePattern", "").strip()
    source_ini = next(iter(sources.values())).parent
    shapes = _matching_path(shape_pattern, cwd, variables) if shape_pattern else source_ini / "DirectOutputShapes.xml"
    if shapes is not None and not shapes.is_file():
        shapes = None

    return root, source_global, variables, sources, cabinet_path, shapes


def resolve_rom(base, table_file, rom, title):
    """Use a known alias only when the current cabinet has no matching row."""
    aliases = ALIASES_BY_TITLE.get(title) or ALIASES_BY_TITLE.get(_base_title(title), ())
    if not base or not aliases:
        return rom
    base = Path(base)
    folder = base / "directoutputconfig"
    cwd = folder if folder.is_dir() and not (folder / "GlobalConfig_B2SServer.xml").is_file() else base
    resolved = resolve_configuration(base, cwd, table_file, rom)
    if resolved is None:
        return rom
    sources = resolved[3]
    docs = {path: dof_config.parse_ini(path) for path in sources.values()}
    if _active_rows(docs, rom):
        return rom
    return next((alias for alias in aliases if _active_rows(docs, alias)), rom)


def _stage_jaws_mechanical_alias(docs, files, cabinet, rom):
    """Preserve the active lighting profile while including the cabinet's Jaws toy rules."""
    if rom.casefold() != "jaws_50th_anniversarynopup":
        return []
    rows = _active_rows(docs, rom)
    profile_names = {row[1].casefold(): row[1] for row in rows.values()}
    if len(profile_names) != 1:
        return []
    profile = next(iter(profile_names.values()))
    if not dof_config._ROM_NAME_RE.fullmatch(profile):
        return []
    targets = _column_targets(docs, files, cabinet, {*MECHANICAL_ROLES, *BLACK_KNIGHT})
    mechanical_files = sorted({path for path, _ in targets.values()} - rows.keys())
    staged = []
    for path in mechanical_files:
        doc = docs[path]
        source = next((row for name in ("JAWS_50Th_Anniversary", "Jaws")
                       for row in doc.rows if row[1].casefold() == name.casefold()), None)
        if source is None or re.search(r"\([^)]*,", doc.lines[source[0]]):
            continue
        index = source[0]
        lines = path.read_bytes().splitlines(keepends=True)
        newline = doc.newline.encode("ascii")
        payload = lines[index].rstrip(b"\r\n").partition(b",")[2]
        if not lines[index].endswith((b"\r", b"\n")):
            lines[index] += newline
        lines.insert(index + 1, profile.encode("ascii") + b"," + payload + newline)
        path.write_bytes(b"".join(lines))
        docs[path] = dof_config.parse_ini(path)
        staged.append(path.name)
    return staged


def _stage_missing_profile(docs, files, cabinet, rom, title, kit, native_coils):
    if not dof_config._ROM_NAME_RE.fullmatch(rom):
        return
    base_title = _base_title(title)
    planned = {}
    if kit.get(PORTABLE_SETTING, True):
        native_coils = native_coils or {}
        targets = _column_targets(docs, files, cabinet, MECHANICAL_ROLES)
        for role, address in CONTACTOR_COILS.items():
            numbers = [n for n, coil in native_coils.items() if coil == address and 0 < n < 891]
            if role in targets and len(numbers) == 1:
                path, column = targets[role]
                planned.setdefault(path, {})[column] = f"S{numbers[0]}"
        shaker = 8 if base_title == "metallica_spike" else 35 if base_title.startswith("foo_fighters_") else 900
        if "shaker" in targets and (title in SHAKER_GAMES or base_title in SHAKER_GAMES) and native_coils.get(shaker) == (1, 0):
            planned.setdefault(targets["shaker"][0], {})
        if "gear" in targets and (title in GEAR or base_title in GEAR):
            planned.setdefault(targets["gear"][0], {})
        if base_title == "jaws_le" and "fan" in targets:
            planned.setdefault(targets["fan"][0], {})
        for role in dof_config.padcabinet.automatic_buttons(title):
            target = targets.get(BUTTON_COLUMNS[role])
            if target:
                planned.setdefault(target[0], {})

    if rom.casefold() in (title.casefold(), base_title.casefold()) and (
            title in CAPTIONS_BY_TITLE or base_title in CAPTIONS_BY_TITLE):
        panels = dof_config.resolve_strip_targets(cabinet, files, parsed_inis=docs,
                                                  only_toys=stern_dof_matrix.panel_widths(cabinet))
        if len(panels) == 1 and docs[panels[0].ini_path].col_count >= panels[0].col:
            planned.setdefault(panels[0].ini_path, {})
    for path, settings in planned.items():
        doc = docs[path]
        if doc.section_end is None or not doc.col_count or any(col >= doc.col_count for col in settings):
            continue
        cells = [settings.get(col, "0") for col in range(doc.col_count)]
        lines = path.read_bytes().splitlines(keepends=True)
        newline = doc.newline.encode("ascii")
        if doc.section_end == len(lines) and lines and not lines[-1].endswith((b"\n", b"\r")):
            lines[-1] += newline
        lines.insert(doc.section_end, ",".join((rom, *cells)).encode("ascii") + newline)
        path.write_bytes(b"".join(lines))
        docs[path] = dof_config.parse_ini(path)


def build(destination, base, cwd, table_file, rom, title, kit, *, speaker_source=False,
          expression_source=True, native_coils=None, native_events=None):
    """Write only under destination; return None if configuration cannot be resolved."""
    if not base or not title or not rom:
        return None
    resolved = resolve_configuration(base, cwd, table_file, rom)
    if resolved is None:
        return None
    root, source_global, variables, sources, cabinet_path, shapes = resolved
    cabinet = dof_config.read_cabinet_info(cabinet_path) if cabinet_path else None
    source_dir = source_global.parent
    source_ini = next(iter(sources.values())).parent
    cwd = Path(cwd).absolute()

    directory = Path(destination) / "directoutputconfig"
    directory.mkdir()
    files = {}
    for number, source in sources.items():
        files[number] = Path(shutil.copyfile(source, directory / source.name))
        backup = source.with_name(source.name + ".spike2vpx.bak")
        if backup.is_file():
            shutil.copyfile(backup, directory / backup.name)
    for source in source_ini.iterdir():
        if source.is_file() and source.name.casefold().startswith("tablemappings."):
            shutil.copyfile(source, directory / source.name)
    for entry in root.findall("./TableConfigFilePatterns/FilePattern"):
        if entry.text:
            entry.text = re.sub(r"\{GlobalConfig(?:Dir|Directory)\}", lambda _: str(source_dir), entry.text,
                                flags=re.I)
    _child_value(root, "IniFilesPath", directory)
    _child_value(root, "LogFilePattern", directory / "DirectOutput.log")
    if cabinet_path:
        _child_value(root, "CabinetConfigFilePattern", cabinet_path)
    if shapes is not None:
        shape_xml = dof_config.xml_root(shapes)
        bitmap = _matching_path(shape_xml.findtext("BitmapFilePattern"), shapes.parent,
                                {**variables, "dlldir": str(shapes.parent)})
        if bitmap is None:
            sibling = shapes.with_suffix(".png")
            bitmap = sibling if sibling.is_file() else None
        if bitmap is not None:
            shapes = directory / "DirectOutputShapes.xml"
            # Native DOF derives the PNG path from the loaded XML filename.
            # Copy both files even when the XML declares an absolute bitmap.
            staged_bitmap = shapes.with_suffix(".png")
            shutil.copyfile(bitmap, staged_bitmap)
            _child_value(shape_xml, "BitmapFilePattern", staged_bitmap)
            ElementTree.ElementTree(shape_xml).write(shapes, encoding="utf-8", xml_declaration=True)
        _child_value(root, "ShapeDefinitionFilePattern", shapes)
    ElementTree.ElementTree(root).write(directory / source_global.name, encoding="utf-8", xml_declaration=True)
    # Write generated expression rules only into the private snapshot too.
    expression = None
    docs = {path: dof_config.parse_ini(path) for path in files.values()}
    jaws_aliases = _stage_jaws_mechanical_alias(docs, files, cabinet, rom) if title == "jaws_le" else []
    rows = _active_rows(docs, rom)
    if not rows:
        _stage_missing_profile(docs, files, cabinet, rom, title, kit, native_coils)
        rows = _active_rows(docs, rom)
    panels, _ = stern_dof_matrix.panel_targets(files, docs, cabinet)
    restored = dof_config._restore_rgb_rules(panels, destination)
    if restored:
        docs = {path: dof_config.parse_ini(path) for path in files.values()}
        rows = _active_rows(docs, rom)
    if _recover_matrix(files, rows, docs, sources, cabinet):
        docs = {path: dof_config.parse_ini(path) for path in files.values()}
        rows = _active_rows(docs, rom)
    selected = {row[1].casefold(): row[1] for row in rows.values()}
    if not expression_source:
        note = "the game has no recognized RGB source"
    elif not cabinet:
        note = "no Cabinet.xml was resolved for this session"
    elif len(selected) > 1:
        note = "multiple active ROM profiles would receive expression rules"
    elif dof_config.padcabinet.strip_mode(kit) != "auto":
        note = "Expression Lighting is outside automatic mode"
    elif any(re.search(r"\([^)]*,", docs[path].lines[row[0]]) for path, row in rows.items()):
        note = "the active ROM row uses a parameter-form (...,...) setting"
    else:
        # Retain v0.8.2's automatic expression support for ROMs without a
        # Config Tool profile. These rules are written to the session copy.
        profile = next(iter(selected.values()), rom)
        plan = dof_config.auto_configure([destination], kit, roms=[profile], cabinet_path=cabinet.path,
                                         sync=True, allowed_write_root=destination, speaker_source=speaker_source,
                                         replace_existing=True,
                                         preserve_speaker_rules=bool(kit.get(PRESERVE_SPEAKERS_SETTING)))
        expression = dof_config.prepared_expression_plan(plan)
        note = plan.status
    if jaws_aliases:
        note += " Restored existing Jaws profile rules in " + ", ".join(jaws_aliases) + "."
    button_events = {}
    legacy_lights = {}
    events, captions, progress, existing = _staged_rules(files, rom, title, cabinet, shapes, kit,
                                                         native_coils=native_coils, button_events=button_events,
                                                         native_events=native_events, legacy_lights=legacy_lights)
    return Overlay(expression, events, captions, progress, existing, note, button_events, legacy_lights)
