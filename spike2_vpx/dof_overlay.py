"""Give one launch a private DOF configuration driven by the game's own lights and coils.

VPMU reports every light as a lamp and every coil as a solenoid, and VPX's DOF plugin receives
both. The user's DirectOutput folder is copied, a row for the ROM set is added to the copy, and
only the private launch profile points at it. Tables, VPX settings and DOF files are not changed.
"""

import csv
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

from spike2_vpx import dof_config
from spike2_vpx.spike2_devices import COIL, LED

# Conditions cannot show blends, so a zone shows one of the colors its red, green and blue lamps make.
COLORS = (("#FF0000", (1, 0, 0)), ("#00FF00", (0, 1, 0)), ("#0000FF", (0, 0, 1)), ("#FFFF00", (1, 1, 0)),
          ("#00FFFF", (0, 1, 1)), ("#FF00FF", (1, 0, 1)), ("#FFFFFF", (1, 1, 1)))
SIDE_ZONES = 12
_CHANNEL = re.compile(r"^(.*?)(?:\s*-\s*|\s+)(R|G|B|RED|GRN|GREEN|BLU|BLUE)$", re.I)

# Cabinet output name -> the game's coil, or the lamps of its button.
COILS = {"flipper left": r"left flipper$", "flipper right": r"right flipper$",
         "slingshot left": r"left sling", "slingshot right": r"right sling",
         "bumper left": r"left .*bumper", "bumper center": r"(bot|bottom|cent(er|re)) .*bumper",
         "bumper right": r"(right|rt) .*bumper", "shaker": r"shaker", "gear": r"gear", "fan": r"fan|blower",
         "knocker": r"knocker"}
BUTTONS = {"start button": r"start button", "tournament start": r"tournament start",
           "launch button": r"(action|launch|lock ?down) button"}
_ALIASES = {"left flipper": "flipper left", "right flipper": "flipper right",
            "left slingshot": "slingshot left", "right slingshot": "slingshot right",
            "shaker motor": "shaker", "gear motor": "gear", "fan motor": "fan", "blower": "fan",
            "lockdown button": "launch button", "action button": "launch button",
            "tournament start button": "tournament start"}


def output_role(name):
    """What a cabinet output named *name* is, or an empty string."""
    plain = " ".join(name.casefold().split())
    if bumper := re.fullmatch(r"(?:\d+ )?bumper (?:(?:back|middle) )?(left|center|centre|right)", plain):
        return "bumper " + bumper[1].replace("centre", "center")
    plain = _ALIASES.get(plain, plain)
    return plain if plain in COILS or plain in BUTTONS else ""


def strip_role(name):
    """The side of a light strip named *name*: left, right or speaker, else an empty string."""
    words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower()))
    if words & {"flasher", "flashers", "beacon", "beacons", "strobe", "knocker", "button", "gi"}:
        return ""
    if words & {"speaker", "speakers", "ring", "rings"}:
        return "speaker"
    if words & {"topper", "back", "rear", "backboard", "backstrip", "matrix", "undercab", "underglow", "under"}:
        return ""
    sides = words & {"left", "right"} or {{"l": "left", "r": "right"}[w] for w in words & {"l", "r"}}
    return next(iter(sides)) if len(sides) == 1 else ""


def solenoids(devices):
    """{coil name: PinMAME solenoid}: coils 1-32 keep their number, the others follow from 51."""
    result, extra = {}, 51
    for coil in sorted((d for d in devices if d.kind == COIL), key=lambda d: d.order):
        if 1 <= coil.number <= 32:
            result[coil.name] = coil.number
        else:
            result[coil.name] = extra
            extra += 1
    return result


def pixels(lamps):
    """Group lamps into [(name, {"R": lamp, "G": lamp, "B": lamp})], by first lamp number."""
    found = {}
    for lamp in sorted(lamps, key=lambda d: d.number):
        if match := _CHANNEL.match(lamp.name):
            found.setdefault(match[1].strip(), {})[match[2][0].upper()] = lamp.number
    return sorted(((name, channels) for name, channels in found.items() if len(channels) == 3),
                  key=lambda item: min(item[1].values()))


@dataclass(frozen=True)
class Lighting:
    source: str
    left: tuple = ()  # pixels, bottom first
    right: tuple = ()
    speaker: tuple = ()


def lighting(devices, *, blades_fitted=True):
    """The pixels each strip follows: the side blades, else the speaker lights, else playfield colors.

    VPMU before 1.2.13 never lights the blade boards (*blades_fitted* false).
    """
    lamps = [d for d in devices if d.kind == LED and d.number]
    colored = pixels(lamps)
    blades = {"L": [], "R": []}
    speaker = []
    for name, channels in colored:
        if match := re.match(r"(?i)express\w* lighting\s+([LR])\s*(\d+)", name):
            blades[match[1].upper()].append((int(match[2]), channels))
        elif re.match(r"(?i)speaker\b", name):
            speaker.append(channels)
    speaker = tuple(speaker)
    if blades_fitted and blades["L"] and blades["R"]:
        left, right = (tuple(channels for _, channels in sorted(blades[side], key=lambda item: item[0]))
                       for side in "LR")
        return Lighting("expression lighting", left, right, speaker)
    if speaker:
        return Lighting("speaker lights", speaker, speaker, speaker)
    playfield = [(name, channels) for name, channels in colored if "topper" not in name.casefold()]
    every = tuple(channels for _, channels in playfield)
    left, right = (tuple(c for name, c in playfield if re.search(rf"(?i)\b{side}\b", name))
                   for side in ("left", "right"))
    if every:
        return Lighting("playfield color lamps", left or every, right or every)
    white = tuple({"R": d.number, "G": d.number, "B": d.number} for d in lamps
                  if re.search(r"(?i)\bGI\b", d.name))
    return Lighting("general illumination" if white else "", white, white)


def zone_rules(strip, zones, *, area):
    """DOF settings for one strip column. Zone 0 is the bottom. No commas: DOF splits rows on them."""
    zones = min(zones, len(strip))
    rules = []
    for zone in range(zones):
        first, last = len(strip) * zone // zones, len(strip) * (zone + 1) // zones
        lit = ["+".join(f"L{number}" for number in sorted({pixel[channel] for pixel in strip[first:last]}))
               for channel in "RGB"]
        top, bottom = 100 - 100 * (zone + 1) // zones, 100 - 100 * zone // zones
        where = f" AT{top} AH{bottom - top} AW100" if area else ""
        # White lamps drive all three channels, so only the white rule can ever match them.
        colors = COLORS if len(set(lit)) > 1 else COLORS[-1:]
        for color, wanted in colors:
            parts = dict.fromkeys(f"(({sum_}){'>' if on else '='}0)" for sum_, on in zip(lit, wanted))
            rules.append(f"({' and '.join(parts)}) {color}{where}")
    return "/".join(rules)


@dataclass
class _Ini:
    path: Path
    lines: list
    encoding: str
    end: int  # where a row can be added to the config section
    rows: list  # (line index, rom, cells)
    header: list


def _read_ini(path):
    raw = path.read_bytes()
    try:
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding, text = "cp1252", raw.decode("cp1252", errors="surrogateescape")
    lines = text.splitlines()
    inside, end, rows, header = False, None, [], []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if match := re.match(r"\[([^\]]+)\]", stripped):
            inside = match[1].strip().casefold() in ("config dof", "config outs")
            if inside:
                end = index + 1
            continue
        if not inside or not stripped:
            continue
        if re.match(r'#\s*"Rom"\s*,', stripped, re.I):
            header = [field.strip() for field in next(csv.reader([stripped.lstrip("# ")]))][1:]
        elif not stripped.startswith((";", "#")) and "," in stripped:
            fields = stripped.split(",")
            rows.append((index, fields[0].strip(), [field.strip() for field in fields[1:]]))
            end = index + 1
    return _Ini(path, lines, encoding, end, rows, header) if end is not None else None


def _columns(cabinet, number, ini):
    """{cell index: output name} for one controller's INI, from the cabinet's LedWiz mapping."""
    width = max((len(cells) for _, _, cells in ini.rows), default=len(ini.header))
    rgb = {(toy.findtext("Name") or "").strip().casefold() for toy in cabinet.findall("./Toys/*")
           if re.search(r"(?i)rgb|strip", toy.tag)}
    for node in cabinet.findall("./Toys/LedWizEquivalent"):
        if (node.findtext("LedWizNumber") or "").strip() != str(number):
            continue
        outputs = sorted(
            (int(entry.findtext("LedWizEquivalentOutputNumber")), entry.findtext("OutputName").strip())
            for entry in node.findall("./Outputs/LedWizEquivalentOutput")
            if (entry.findtext("LedWizEquivalentOutputNumber") or "").strip().isdigit()
            and (entry.findtext("OutputName") or "").strip())
        slots = []
        for port, name in outputs:
            if not slots or slots[-1][1].casefold() != name.casefold():
                slots.append([port, name, 1])
            else:
                slots[-1][2] += 1
        if len(slots) == width:
            return {index: name for index, (_, name, _) in enumerate(slots)}
        if all(name.casefold() in rgb and (port - 1) % 3 == 0 for port, name, _ in slots):
            return {(port - 1) // 3: name for port, name, _ in slots if (port - 1) // 3 < width}
        found, expected = {}, 1
        for index, (port, name, count) in enumerate(slots):
            if port != expected or index >= width:
                break
            found[index] = name
            expected += 3 if name.casefold() in rgb else count
        return found
    return dict(enumerate(ini.header))


def _retrigger(cell, trigger, default):
    """Keep the cell's first setting (power, timing, color) but fire it from *trigger*."""
    first = cell.split("/")[0].strip()
    if first in ("", "0") or first.startswith("("):
        return f"{trigger}{default}"
    words = first.split()
    return " ".join([trigger, *words[1:]]) if re.fullmatch(r"(?i)[ESLWG]\d+(\|[ESLWG]\d+)*", words[0]) else (
        f"{trigger}{default}")


def _toy_cell(role, cell, devices, numbers, rgb):
    """The cell for a mechanical or button output, or None to leave it."""
    if role in BUTTONS:
        lamps = [d.number for d in devices if d.kind == LED and d.number
                 and re.match(rf"(?i){BUTTONS[role]}", d.name)]
        if not lamps:
            return None
        return _retrigger(cell, "|".join(f"L{n}" for n in sorted(lamps)), " #FFFFFF" if rgb else "")
    number = next((n for name, n in numbers.items() if re.match(rf"(?i)(?:{COILS[role]})", name)), None)
    if number is not None:
        return _retrigger(cell, f"S{number}", " M70 MAX600" if role == "shaker" else "")
    # Another machine's solenoid number would fire this toy at the wrong moments.
    return "0" if re.match(r"(?i)S\d", cell) else None


def _rows_for(ini, names):
    for name in names:
        for _, rom, cells in ini.rows:
            if rom.casefold() == name.casefold():
                return list(cells)
    return None


def build(destination, base, rom, title, read_devices, *, blades_fitted=True, log=None):
    """Write *destination*/directoutputconfig for one launch of set *rom*.

    *base* is the folder holding the user's directoutputconfig folder. Returns a summary, or an
    empty string when there is nothing to drive. *read_devices* returns the game's lights and
    coils, and is only called when there is a cabinet to drive. DirectOutput writes its own log to *log*,
    which should outlive the launch.
    """
    source = Path(base) / "directoutputconfig"
    files = dof_config.find_ini_files([source])
    cabinet_path = dof_config.find_cabinet([Path(base)])
    if not files or cabinet_path is None:
        return ""
    cabinet = dof_config.xml_root(cabinet_path)
    toys = {(toy.findtext("Name") or "").strip().casefold(): toy.tag.casefold()
            for toy in cabinet.findall("./Toys/*")}
    devices = read_devices()
    numbers = solenoids(devices)
    lights = lighting(devices, blades_fitted=blades_fitted)
    # The set's own row, else the user's row for this game, whose other effects are kept.
    donors = (rom, title, rom.rsplit("_", 1)[0])

    target = Path(destination) / "directoutputconfig"
    target.mkdir(parents=True)
    for extra in source.iterdir():
        if extra.is_file() and (extra.name.casefold().startswith(("tablemappings.", "directoutputshapes."))):
            shutil.copyfile(extra, target / extra.name)
    strips = mechanical = 0
    for number, path in files.items():
        copy = Path(shutil.copyfile(path, target / path.name))
        ini = _read_ini(copy)
        if ini is None:
            continue
        columns = _columns(cabinet, number, ini)
        cells = _rows_for(ini, donors)
        if cells is None:
            cells = []
        width = max([len(cells), *(column + 1 for column in columns),
                     *(len(row) for _, _, row in ini.rows)])
        cells += ["0"] * (width - len(cells))
        for column, name in columns.items():
            kind = toys.get(name.casefold(), "")
            rgb = bool(re.search(r"rgb|strip", kind))
            if role := output_role(name):
                value = _toy_cell(role, cells[column], devices, numbers, rgb)
                if value is not None:
                    mechanical += value != "0"
                    cells[column] = value
            elif rgb and (side := strip_role(name)):
                strip = getattr(lights, side)
                if strip:
                    area = kind in ("ledstrip", "ws2811strip")
                    cells[column] = zone_rules(strip, SIDE_ZONES if area and side != "speaker" else 1, area=area)
                    strips += 1
        row = ",".join([rom, *cells])
        own = [index for index, name, _ in ini.rows if name.casefold() == rom.casefold()]
        if own:
            ini.lines[own[0]] = row
        else:
            ini.lines.insert(ini.end, row)
        copy.write_bytes(("\r\n".join(ini.lines) + "\r\n").encode(ini.encoding, errors="surrogateescape"))
    if not strips and not mechanical:
        return ""

    settings = source / "GlobalConfig_B2SServer.xml"
    if log:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
    root = dof_config.xml_root(settings) if settings.is_file() else ElementTree.Element("GlobalConfig")
    for tag, value in (("IniFilesPath", target), ("CabinetConfigFilePattern", cabinet_path),
                       ("LogFilePattern", log or target / "DirectOutput.log")):
        child = root.find(tag)
        if child is None:
            child = ElementTree.SubElement(root, tag)
        child.text = str(value)
    ElementTree.ElementTree(root).write(target / settings.name, encoding="utf-8", xml_declaration=True)
    return f"{mechanical} toy and button outputs, {strips} light strips from {lights.source or 'no lamps'}"
