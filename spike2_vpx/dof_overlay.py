"""Give one launch a private DOF configuration driven by the game's own lights and coils.

VPMU reports every light as a lamp and every coil as a solenoid, and VPX's DOF plugin receives
both. For machines outside SPIKE 2 only the light strips are changed. The user's DirectOutput folder is copied, a row for the ROM set is added to the copy, and
only the private launch profile points at it. Tables, VPX settings and DOF files are not changed.
"""

import csv
from dataclasses import dataclass, replace
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

from spike2_vpx import dof_config, platforms
from spike2_vpx.spike2_devices import COIL, LED

# The colors the cabinet strip plugin picks between, in the order of a zone's E numbers.
COLORS = ("#FF0000", "#FF8000", "#FFFF00", "#00FF00", "#00FFFF", "#0000FF", "#FF00FF", "#FFFFFF")
FIRST_EVENT = 30000  # above the E numbers of backglasses, PuP packs and DOF files
SIDE_ZONES = 24  # parts of a side strip: the blades' 48 pixels in pairs
SPEAKER_PERCENT = 25  # the speaker ring at full level is far brighter than the strips
# A button lamp below this is dark: VPMU gives each lamp a level from 0 to 255.
DARK = 48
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


def _pixel(red, green, blue):
    return ({"R": red, "G": green, "B": blue},)


def _pixels(start, count):
    """Consecutive RGB light callouts: each pixel is R, G, B in the game's manual numbering."""
    return tuple({"R": start + index * 3, "G": start + index * 3 + 1, "B": start + index * 3 + 2}
                 for index in range(count))


# Spike 3's netbridge WS2812 strips appear as lamps by the game's manual callouts:
# speaker rings 1000+N (Speaker L 1-20 then Speaker R 1-20) and cabinet strips 1500+N:
# L-In Upper 1-24, L-In Lower 25-48, R-In Lower 49-72, R-In Upper 73-96, L-Out 97-120,
# R-Out 121-144. VPMU's spike3-support branch routes the strip frames there.
# Lighting pixels are bottom-first: left and right both put Lower before Upper, then Out.
SPIKE3_LIGHTING = Lighting(
    "expression lighting",
    _pixels(1572, 24) + _pixels(1500, 24) + _pixels(1788, 24),
    _pixels(1644, 48) + _pixels(1860, 24),
    _pixels(1000, 40),
)

# RGB lights of machines outside SPIKE 2, numbered as VPMU 1.4.1's drivers report them (src/cgc, src/wpc).
# Only lights whose place VPMU documents are listed. A number starting with "s" is a solenoid's.
MACHINES = {
    # the averages of the side strips and of the speakers
    "totanr": Lighting("side strips", _pixel(738, 741, 742), _pixel(743, 744, 745), _pixel(762, 763, 764)),
    # the playfield's RGB GI, L98 on the left and L97 on the right
    "pulpf": Lighting("playfield GI", _pixel(164, 163, 165), _pixel(161, 160, 162)),
    # GI1 on the left, GI2 on the right
    "ccr": Lighting("playfield GI", _pixel(118, 117, 116), _pixel(115, 114, 113)),
    "rickmorty": Lighting("speaker lights", speaker=_pixel("s32", "s31", "s30")),
}
# The rows a remake can take its other effects from: the original machine's.
ORIGINALS = {"totanr": "totan", "ccr": "cc"}


def follows(rom):
    """The lights listed for a machine outside SPIKE 2, or None."""
    if lighting := MACHINES.get(rom.rsplit("_", 1)[0]):
        return lighting
    return SPIKE3_LIGHTING if platforms.machine(rom).get("platform") == "spike3" else None


def lamp_numbers(rom, devices):
    """VPMU moves Foo Fighters' speaker lights (node 7), whose own numbers are other lamps' too."""
    if rom != "ff" and not rom.startswith("ff_"):
        return devices
    return [replace(d, number=d.number + 600) if d.kind == LED and d.node == 7 and d.number else d
            for d in devices]


def lighting(devices, *, blades_fitted=True):
    """The pixels each strip follows: the side blades, else the speaker lights.

    A game with neither leaves the user's own strip rules in place. VPMU before 1.2.13 never
    lights the blade boards (*blades_fitted* false).
    """
    lamps = [d for d in devices if d.kind == LED and d.number]
    blades = {"L": [], "R": []}
    speaker = []
    for name, channels in pixels(lamps):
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
    return Lighting("")


class Zones:
    """The parts of strips that the plugin colors. Strips that show the same pixels share them."""

    def __init__(self):
        self.found = {}

    def rules(self, strip, parts, *, area, percent=100):
        """DOF settings for one strip column. Zone 0 is the bottom. No commas: DOF splits rows on them."""
        parts = min(parts, len(strip))
        rules = []
        for part in range(parts):
            first, last = len(strip) * part // parts, len(strip) * (part + 1) // parts
            lit = tuple((pixel["R"], pixel["G"], pixel["B"]) for pixel in strip[first:last])
            event = self.found.setdefault((lit, percent), FIRST_EVENT + len(self.found) * len(COLORS))
            top, bottom = 100 - 100 * (part + 1) // parts, 100 - 100 * part // parts
            where = f" AT{top} AH{bottom - top} AW100" if area else ""
            # NOBOOL: the event's value is the color's brightness.
            rules += [f"E{event + index} {color}{where} NOBOOL" for index, color in enumerate(COLORS)]
        return "/".join(rules)

    def text(self):
        lines = [" ".join(["zone", str(event), str(percent), *(",".join(map(str, pixel)) for pixel in lit)])
                 for (lit, percent), event in self.found.items()]
        return "\n".join(lines) + "\n"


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
        lit = "(" + " or ".join(f"(L{n}>{DARK})" for n in sorted(lamps)) + ")"
        return _retrigger(cell, lit, " #FFFFFF" if rgb else "")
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


def build(destination, base, rom, title, read_devices, *, blades_fitted=True, strip_plugin=True, log=None):
    """Write *destination*/directoutputconfig for one launch of set *rom*.

    *base* is the folder holding the user's directoutputconfig folder. Returns a summary, or an
    empty string when there is nothing to drive. *read_devices* returns the game's lights and
    coils, and is only called when there is a cabinet to drive. DirectOutput writes its own log to *log*,
    which should outlive the launch. Strips are only driven when the *strip_plugin* that colors them
    is in place; their zones are written to *destination*/lights.txt.
    """
    source = Path(base) / "directoutputconfig"
    files = dof_config.find_ini_files([source])
    cabinet_path = dof_config.find_cabinet([Path(base)])
    if not files or cabinet_path is None:
        return ""
    cabinet = dof_config.xml_root(cabinet_path)
    toys = {(toy.findtext("Name") or "").strip().casefold(): toy.tag.casefold()
            for toy in cabinet.findall("./Toys/*")}
    machine = follows(rom)
    devices = [] if machine else lamp_numbers(rom, read_devices())
    numbers = solenoids(devices)
    lights = machine or lighting(devices, blades_fitted=blades_fitted)
    # The set's own row, else the user's row for this game, whose other effects are kept.
    prefix = rom.rsplit("_", 1)[0]
    donors = (rom, title, prefix, *([ORIGINALS[prefix]] if prefix in ORIGINALS else []))

    target = Path(destination) / "directoutputconfig"
    target.mkdir(parents=True)
    for extra in source.iterdir():
        if extra.is_file() and (extra.name.casefold().startswith(("tablemappings.", "directoutputshapes."))):
            shutil.copyfile(extra, target / extra.name)
    strips = mechanical = 0
    zones = Zones()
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
                if machine:
                    continue  # the row's own coil numbers are this machine's
                value = _toy_cell(role, cells[column], devices, numbers, rgb)
                if value is not None:
                    mechanical += value != "0"
                    cells[column] = value
            elif strip_plugin and rgb and (side := strip_role(name)):
                strip = getattr(lights, side)
                if strip:
                    area = kind in ("ledstrip", "ws2811strip")
                    ring = side == "speaker"
                    cells[column] = zones.rules(strip, SIDE_ZONES if area and not ring else 1, area=area,
                                                percent=SPEAKER_PERCENT if ring else 100)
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
    if zones.found:
        # The tables of these machines may report their lights as only on or off.
        (Path(destination) / "lights.txt").write_text(zones.text() + ("switched\n" if machine else ""),
                                                      encoding="ascii")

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
