"""Build a read-only cabinet configuration snapshot for one native DOF host."""

import csv
from dataclasses import dataclass
import glob
import math
import os
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

from . import dof_config

RULE_EVENT = re.compile(r"\b([ESLW]\d+)\b", re.I)
MATRIX_LAYER = re.compile(r"\sL(\d+)\s*$", re.I)
MATRIX_WORDS = {
    "metallica_spike": ("METALLICA", 901, "Amber"),
    "iron_maiden_le": ("MUMMY", 911, "Cyan"),
}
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


@dataclass(frozen=True)
class Overlay:
    expression: tuple | None
    events: frozenset[str]
    note: str = ""      # why Expression Lighting is or is not planned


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
    for path, doc in docs.items():
        for col, label in enumerate(_labels(doc)):
            normalized = {"shaker motor": "shaker", "gear motor": "gear",
                          "right slingshot": "slingshot right", "left slingshot": "slingshot left"}.get(label, label)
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
                if name.strip().casefold() in roles:
                    targets.setdefault(name.strip().casefold(), set()).add((path, port - 1))
    return {role: next(iter(items)) for role, items in targets.items() if len(items) == 1}


def _letter_rules(word, first_event, color, width, existing):
    # Keep a dark column between letters. libdof treats right edges as
    # inclusive and floors the endpoints after converting from percentages.
    letter_width = min(6, (width - len(word) + 1) // len(word))
    if letter_width < 3:
        return ()
    pitch = letter_width + 1
    margin = (width - (pitch * len(word) - 1)) // 2
    layers = (int(match[1]) for rule in existing.split("/") if (match := MATRIX_LAYER.search(rule)))
    layer = max(96, len(existing.split("/")) + 1, max(layers, default=0) + 1)
    rules = []
    for index, letter in enumerate(word):
        first = margin + index * pitch
        left = math.ceil(first * 100 / width)
        right = math.ceil((first + letter_width - 1) * 100 / width)
        if width * left // 100 != first or width * right // 100 != first + letter_width - 1:
            # Percentage units cannot place every pixel on wide matrices.
            return _wide_letter_rules(word, first_event, color, layer)
        rules.append(f"L{first_event + index} {color} AT0 AH100 AL{left} AW{right-left} SHPLetter{letter} L{layer}")
    return tuple(rules)


def _wide_letter_rules(word, first_event, color, layer):
    pitch = 100 // len(word)
    return tuple(f"L{first_event + i} {color} AT0 AH100 AL{1 + i*pitch} AW{pitch-2} SHPLetter{letter} L{layer}"
                 for i, letter in enumerate(word))


def _staged_rules(files, rom, title, cabinet, shapes, kit):
    docs = {path: dof_config.parse_ini(path) for path in files.values()}
    rows = _active_rows(docs, rom)
    if not rows or any(re.search(r"\([^)]*,", docs[path].lines[row[0]])
                       for path, row in rows.items()):
        return frozenset()
    targets = _column_targets(docs, files, cabinet, {"shaker", "gear", *BLACK_KNIGHT})
    active = set()
    changes = set()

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

    shaker = targets.get("shaker")
    if (title in SHAKER_GAMES and shaker and shaker[0] in rows
            and not dof_config.padcabinet.settings(kit)["dof_shaker"]):
        number = 8 if title == "metallica_spike" else 35 if title.startswith("foo_fighters_") else 900
        cells = rows[shaker[0]][2]
        current = cells[shaker[1]] if shaker[1] < len(cells) else ""
        if number != 35 or "E126" not in current.upper():
            intensity = re.search(r"\bI(\d+)\b", current, re.I)
            power = min(int(intensity[1]), 32) if intensity else 16
            add(shaker, (f"S{number} M70 MAX600 I{power}",), reserved=number == 900)
    for rule in GEAR.get(title, ()):
        reserved = rule.startswith(("E", "S901 "))
        add(targets.get("gear"), (rule,), reserved=reserved)
    if title == "sword_of_rage_le" and rom.casefold() == "bksorle":
        for role, rule in BLACK_KNIGHT.items():
            add(targets.get(role), (rule,))

    if title in MATRIX_WORDS and cabinet is not None and shapes is not None:
        word, event, color = MATRIX_WORDS[title]
        matrices = [col for col in dof_config.resolve_strip_targets(cabinet, files, parsed_inis=docs)
                    if col.role == "back" and col.ini_path in rows]
        panel_xml = dof_config.xml_root(cabinet.path)
        panels = {node.findtext("Name"): node for node in panel_xml.findall("./Toys/LedStrip")
                  if node.findtext("Width", "0").isdigit() and node.findtext("Height", "0").isdigit()
                  and int(node.findtext("Width", "0")) > 1 and int(node.findtext("Height", "0")) >= 5}
        back_names = {toy.name for toy in cabinet.toys if toy.position == "back" and toy.name in panels}
        panel = panels.get(matrices[0].toy.name) if len(matrices) == 1 and len(back_names) == 1 else None
        names = {node.text for node in dof_config.xml_root(shapes).iter("Name")}
        if panel is not None and all("Letter" + character in names for character in word):
            path, column = matrices[0].ini_path, matrices[0].col - 1
            cells = rows[path][2]
            if column < len(cells):
                text = cells[column]
                symbols = {f"L{event+i}": letter for i, letter in enumerate(word)}
                exact_shape = re.compile(r"^(L\d+) " + color +
                                         r" AT0 AH100 AL\d+ AW\d+ SHPLetter([A-Z]) L(?:1|96)$", re.I)
                def owned(rule):
                    match = exact_shape.fullmatch(rule)
                    return bool(match and symbols.get(match[1].upper()) == match[2].upper())
                base_rules = [rule for rule in text.split("/") if rule not in ("", "0") and not owned(rule)]
                others = [cell for p, (_, _, row) in rows.items() for i, cell in enumerate(row)
                          if (p, i) != (path, column)] + base_rules
                conflict = any(symbols.keys() & {token.upper() for token in RULE_EVENT.findall(rule)}
                               for rule in others)
                rules = _letter_rules(word, event, color, int(panel.findtext("Width")), "/".join(base_rules))
                if not conflict and rules:
                    cells[column] = "/".join([*base_rules, *rules])
                    changes.add(path)
                    active.update(symbols)

    if title == "beatles":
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
        parts[index] = ",".join((key, *cells)).encode(encoding) + parts[index][len(old_line):]
        path.write_bytes(b"".join(parts))
    return frozenset(active)


def build(destination, base, cwd, table_file, rom, title, kit, *, speaker_source=False, expression_source=True):
    """Write only under destination; return None if configuration cannot be resolved."""
    if not base or not title or not rom:
        return None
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
    directories = [directory for directory in (ini_dir, Path(table_file).absolute().parent, source_dir, cwd)
                   if directory is not None]
    sources = _effective_ini_files(directories)
    if not sources:
        return None
    cabinet_pattern = root.findtext("CabinetConfigFilePattern", "").strip()
    cabinet_path = (_matching_path(cabinet_pattern, cwd, variables) if cabinet_pattern
                    else dof_config.find_cabinet([base, cwd], table_file))
    if cabinet_pattern and cabinet_path is None:
        return None
    cabinet = dof_config.read_cabinet_info(cabinet_path) if cabinet_path else None
    shape_pattern = root.findtext("ShapeDefinitionFilePattern", "").strip()
    source_ini = next(iter(sources.values())).parent
    shapes = _matching_path(shape_pattern, cwd, variables) if shape_pattern else source_ini / "DirectOutputShapes.xml"
    if shapes is not None and not shapes.is_file():
        shapes = None

    directory = Path(destination) / "directoutputconfig"
    directory.mkdir()
    files = {}
    for number, source in sources.items():
        files[number] = Path(shutil.copyfile(source, directory / source.name))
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
        if bitmap is not None:
            _child_value(shape_xml, "BitmapFilePattern", bitmap)
            shapes = directory / "DirectOutputShapes.xml"
            ElementTree.ElementTree(shape_xml).write(shapes, encoding="utf-8", xml_declaration=True)
        _child_value(root, "ShapeDefinitionFilePattern", shapes)
    ElementTree.ElementTree(root).write(directory / source_global.name, encoding="utf-8", xml_declaration=True)
    # Write generated expression rules only into the private snapshot too.
    expression = None
    note = ""
    docs = {path: dof_config.parse_ini(path) for path in files.values()}
    rows = _active_rows(docs, rom)
    selected = {row[1].casefold(): row[1] for row in rows.values()}
    if (expression_source and cabinet and len(selected) <= 1 and dof_config.padcabinet.strip_mode(kit) == "auto"
            and not any(re.search(r"\([^)]*,", docs[path].lines[row[0]]) for path, row in rows.items())):
        # The cabinet defines the strip outputs. Create a session row when the export has none for this ROM.
        profile = next(iter(selected.values()), rom)
        plan = dof_config.auto_configure([destination], kit, roms=[profile], cabinet_path=cabinet.path,
                                         sync=True, allowed_write_root=destination, speaker_source=speaker_source,
                                         # Expression Lighting outranks the Config Tool's own effects
                                         # for these strips; destination is a private per-session copy.
                                         replace_existing=True)
        expression = dof_config.prepared_expression_plan(plan)
        note = plan.status
    elif not expression_source:
        note = "the game has no recognized RGB source"
    elif not cabinet:
        note = "no Cabinet.xml was resolved for this session"
    elif len(selected) > 1:
        note = "%d active ROM profiles (%s); rules would target multiple profiles" % (
            len(selected), ", ".join(sorted(selected.values())))
    elif dof_config.padcabinet.strip_mode(kit) != "auto":
        note = "strip mode is %s, not auto" % dof_config.padcabinet.strip_mode(kit)
    else:
        note = "the active ROM row uses a parameter-form (...,...) setting"
    events = _staged_rules(files, rom, title, cabinet, shapes, kit) if rows else frozenset()
    return Overlay(expression, events, note)
