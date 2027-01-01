"""Give one launch a private DOF configuration driven by the game's own lights and coils.

VPMU reports every light as a lamp and every coil as a solenoid, and VPX's DOF plugin receives
both. For machines outside SPIKE 2 only the light strips are changed. The user's DirectOutput folder is copied, a row for the ROM set is added to the copy, and
only the private launch profile points at it. Tables, VPX settings and DOF files are not changed.
"""

import csv
from dataclasses import dataclass, replace
import glob
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

from spike2_vpx import dof_config, dof_matrix
from spike2_vpx.spike2_devices import COIL, LED

# The colors the cabinet strip plugin picks between, in the order of a zone's E numbers.
COLORS = ("#FF0000", "#FF8000", "#FFFF00", "#00FF00", "#00FFFF", "#0000FF", "#FF00FF", "#FFFFFF")
FIRST_EVENT = 30000  # above the E numbers of backglasses, PuP packs and DOF files
SIDE_ZONES = 24  # parts of a side strip: the blades' 48 pixels in pairs
RAIL_PERCENT = 100  # side/rail strips at the plugin's full brightness
SPEAKER_PERCENT = 25  # the speaker ring at full level is far brighter than the strips


def _level_percent(value, default):
    """Clamp a per-table LED level to 0..100, or use *default* when it is unusable."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        return min(100, max(0, int(value)))
    except (TypeError, ValueError):
        return default


# A button lamp below this is dark: VPMU gives each lamp a level from 0 to 255.
DARK = 48
_CHANNEL = re.compile(r"^(.*?)(?:\s*[-_]\s*|\s+)(R|G|B|RED|GRN|GREEN|BLU|BLUE)$", re.I)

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
            "left sling": "slingshot left", "right sling": "slingshot right",
            "left pop bumper": "bumper left", "right pop bumper": "bumper right",
            "center pop bumper": "bumper center", "centre pop bumper": "bumper center",
            "bottom pop bumper": "bumper center",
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
    """What a light strip named *name* follows: left, right, speaker, ambient, or empty."""
    words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower()))
    if words & {"flasher", "flashers", "beacon", "beacons", "strobe", "knocker", "button", "gi",
                "matrix", "backglass"}:
        return ""
    if words & {"speaker", "speakers", "ring", "rings"}:
        return "speaker"
    sides = words & {"left", "right"} or {{"l": "left", "r": "right"}[w] for w in words & {"l", "r"}}
    if len(sides) == 1:
        return next(iter(sides))
    if words & {"topper", "back", "rear", "backboard", "backpanel", "backstrip", "backbox",
                "undercab", "undercabinet", "underglow", "under", "apron", "ambient"}:
        return "ambient"
    return "ambient" if words else ""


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
    ambient: tuple = ()  # all other addressable strips


def _pixel(red, green, blue):
    return ({"R": red, "G": green, "B": blue},)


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
    return MACHINES.get(rom.rsplit("_", 1)[0])


def lamp_numbers(rom, devices):
    """VPMU moves Foo Fighters' speaker lights (node 7), whose own numbers are other lamps' too."""
    if rom != "ff" and not rom.startswith("ff_"):
        return devices
    return [replace(d, number=d.number + 600) if d.kind == LED and d.node == 7 and d.number else d
            for d in devices]


_SIDE_BLADE = re.compile(r"(?i)express\w*\s+lighting\s+([LR])\s+(\d+)\s*$")
_PLAIN_BLADE = re.compile(r"(?i)express\w*\s+lighting\s+(\d+)\s*$")
# Classic SPIKE 2 titles that shipped before Stern's Expression Lighting lamps. Their
# playfield RGB inserts or named lamps are used to build temporary cabinet lighting.
FALLBACK_GAMES = frozenset({
    "bm66", "aero", "gotg", "iron", "beastie", "beatles", "munsters", "bksor", "stle", "stp",
    "tmnt", "aiq", "mando",
})
_COLOR_WORDS = (
    (("red",), "R"), (("green", "grn"), "G"), (("blue", "blu"), "B"),
    (("yellow", "yel"), "RG"), (("cyan",), "GB"),
    (("purple", "violet", "vio", "magenta", "pink"), "RB"),
    (("amber", "orange", "org"), "RG"), (("white", "wht", "gi"), "RGB"),
)
_COLOR_CYCLE = ("RGB", "R", "G", "B", "RG", "GB", "RB")


def _fallback_enabled(rom, title):
    base = (rom or "").casefold().rsplit("_", 1)[0]
    if base in FALLBACK_GAMES:
        return True
    words = " ".join(re.findall(r"[a-z0-9]+", (title or "").casefold()))
    return any(word in words for word in (
        "batman 66", "aerosmith", "guardians of the galaxy", "iron maiden", "beatles",
        "munsters", "black knight", "stranger things", "turtles", "avengers", "mandalorian"))


def _is_speaker(name):
    return bool(re.search(r"(?i)\bspeaker\b", name or ""))


def _lamp_side(name):
    # Attached parenthesized letters (BEAT(L)EMANIA, FOU(R)) are insert annotations, not
    # sides. Standalone (L)/(R) tokens remain side cues (e.g. U/P TARGET 1 (L)).
    cleaned = re.sub(r"(?<=\w)\([^)]*\)", " ", name or "")
    cleaned = re.sub(r"\((?!L\)|R\))[^)]*\)", " ", cleaned, flags=re.I)
    plain = " ".join(re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", cleaned).casefold()))
    words = set(plain.split())
    if _is_speaker(cleaned) or words & {"express", "expression", "expressive", "topper",
                                         "backpanel", "backglass"}:
        return ""
    left = "left" in words or bool(re.search(r"(^|[\s_-])l([\s_-]|$)", plain))
    right = "right" in words or bool(re.search(r"(^|[\s_-])r([\s_-]|$)", plain))
    if left and not right:
        return "left"
    if right and not left:
        return "right"
    return ""


def _named_pixel(device, index):
    upper = (device.name or "").upper()
    channels = ""
    for names, mask in _COLOR_WORDS:
        if any(re.search(rf"(?<![A-Z0-9]){re.escape(word.upper())}(?![A-Z0-9])", upper) for word in names):
            channels = mask
            break
    if not channels:
        channels = _COLOR_CYCLE[index % len(_COLOR_CYCLE)]
    return {channel: device.number if channel in channels else 0 for channel in "RGB"}


def _auxiliary_light(name):
    return bool(re.search(r"(?i)\b(?:action button|lockdown button|topper|backpanel|shooter illum)", name or ""))


def _fallback_lighting(devices, rom, title):
    if not _fallback_enabled(rom, title):
        return Lighting("")
    lamps = [d for d in devices if d.kind == LED and d.number]
    complete = [(name, channels) for name, channels in pixels(lamps) if not _auxiliary_light(name)]
    used = {number for _, channels in complete for number in channels.values()}
    centered, left_rgb, right_rgb = [], [], []
    for name, channels in complete:
        side = _lamp_side(name)
        if side == "left":
            left_rgb.append(channels)
        elif side == "right":
            right_rgb.append(channels)
        else:
            centered.append(channels)
    unused = list({d.number: d for d in reversed(lamps) if d.number not in used}.values())[::-1]
    singles = [(device, _named_pixel(device, index)) for index, device in enumerate(unused)]
    speaker_single = [pixel for device, pixel in singles
                      if _is_speaker(device.name) and not _auxiliary_light(device.name)]
    left_single = [pixel for device, pixel in singles
                   if _lamp_side(device.name) == "left" and not _auxiliary_light(device.name)]
    right_single = [pixel for device, pixel in singles
                    if _lamp_side(device.name) == "right" and not _auxiliary_light(device.name)]
    center_single = [pixel for device, pixel in singles
                     if not _is_speaker(device.name) and not _lamp_side(device.name)
                     and not _auxiliary_light(device.name)
                     and re.search(r"(?i)\b(?:center|centre|gi|flash|bumper|jackpot|target)\b", device.name)]
    left = [*left_rgb, *left_single]
    right = [*right_rgb, *right_single]
    if not left and not right:
        if centered:
            split = centered[: max(1, len(centered) // 2)]
            right = centered[max(1, len(centered) // 2):] or split
            left = split or right
        else:
            playfield = [pixel for device, pixel in singles if not _auxiliary_light(device.name)]
            split = playfield[: max(1, len(playfield) // 2)]
            right = playfield[max(1, len(playfield) // 2):] or split
            left = split or right
    elif not left:
        left = right
    elif not right:
        right = left
    source = "playfield RGB lights" if (left_rgb or right_rgb or centered) else "playfield lamps"
    playfield_complete = [channels for _, channels in complete]
    center_rgb = [channels for name, channels in complete if not _lamp_side(name)]
    if speaker_single:
        speaker = tuple(speaker_single)
    elif len(center_rgb) >= 3:
        speaker = tuple(center_rgb)
    elif playfield_complete:
        speaker = tuple(playfield_complete)
    elif center_rgb:
        speaker = tuple(center_rgb)
    elif center_single:
        speaker = tuple(center_single)
    else:
        speaker = tuple(left + right)
    playfield_singles = [pixel for device, pixel in singles if not _auxiliary_light(device.name)]
    ambient = tuple(playfield_complete) + tuple(playfield_singles)
    if not (left or right or speaker or ambient):
        return Lighting("")
    return Lighting(source, tuple(left), tuple(right), speaker, ambient)

def _playfield_ambient(devices):
    """A combined playfield show for undercab/topper/backboard strips on any SPIKE 2 table."""
    lamps = [d for d in devices if d.kind == LED and d.number]
    complete = [(name, channels) for name, channels in pixels(lamps) if not _auxiliary_light(name)]
    used = {number for _, channels in complete for number in channels.values()}
    unused = list({d.number: d for d in reversed(lamps) if d.number not in used}.values())[::-1]
    singles = [_named_pixel(device, index) for index, device in enumerate(unused)
               if not _auxiliary_light(device.name)]
    ambient = tuple(channels for _, channels in complete) + tuple(singles)
    if not ambient:
        return (), ""
    return ambient, "playfield RGB lights" if complete else "playfield lamps"


def lighting(devices, *, blades_fitted=True, rom="", title=""):
    """The pixels each strip follows: the side blades, else the speaker lights.

    A game with neither leaves the user's own strip rules in place. VPMU before 1.2.13 never
    lights the blade boards (*blades_fitted* false). Continuous numbered blade chains are
    split into left and right halves.
    """
    lamps = [d for d in devices if d.kind == LED and d.number]
    blades = {"L": [], "R": []}
    continuous = []
    speaker = []
    for name, channels in pixels(lamps):
        if match := _SIDE_BLADE.fullmatch(name):
            blades[match[1].upper()].append((int(match[2]), channels))
        elif match := _PLAIN_BLADE.fullmatch(name):
            continuous.append((int(match[1]), channels))
        elif _is_speaker(name):
            speaker.append(channels)
    if continuous and not (blades["L"] and blades["R"]) and len(continuous) >= 2 and len(continuous) % 2 == 0:
        ordered = sorted(continuous, key=lambda item: item[0])
        half = len(ordered) // 2
        blades["L"] = ordered[:half]
        blades["R"] = ordered[half:]
    speaker = tuple(speaker)
    if blades_fitted and blades["L"] and blades["R"]:
        left, right = (tuple(channels for _, channels in sorted(blades[side], key=lambda item: item[0]))
                       for side in "LR")
        return Lighting("expression lighting", left, right, speaker, left + right)
    if speaker:
        return Lighting("speaker lights", speaker, speaker, speaker, speaker)
    fallback = _fallback_lighting(devices, rom, title)
    if fallback.source:
        return fallback
    if rom:
        ambient, source = _playfield_ambient(devices)
        if ambient:
            return Lighting(source, (), (), (), ambient)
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


def _channel_condition(lamps, lit):
    numbers = sorted({pixel for pixel in lamps if pixel})
    if not numbers:
        return "0" if lit else "1"
    joiner = " or " if lit else " and "
    op = ">" if lit else "<="
    terms = [f"L{number}{op}{DARK}" for number in numbers]
    return terms[0] if len(terms) == 1 else "(" + joiner.join(terms) + ")"


class LampZones:
    """Direct Native DOF RGB rules using VPMU lamp events instead of synthetic events."""

    @staticmethod
    def rules(strip, parts, *, area, percent=100):
        parts = min(parts, len(strip))
        alpha = round(percent * 255 / 100)
        suffix = f"{max(0, min(255, alpha)):02X}" if percent != 100 else ""
        rules = []
        for part in range(parts):
            first, last = len(strip) * part // parts, len(strip) * (part + 1) // parts
            group = strip[first:last]
            channels = {name: [pixel[name] for pixel in group] for name in "RGB"}
            top, bottom = 100 - 100 * (part + 1) // parts, 100 - 100 * part // parts
            where = f" AT{top} AH{bottom - top} AW100" if area else ""
            for mask in range(1, 8):
                conditions = []
                for bit, name in ((1, "R"), (2, "G"), (4, "B")):
                    if not any(channels[name]):
                        if mask & bit:
                            break  # this channel has no lamps, so the combination cannot be lit
                        continue
                    conditions.append(_channel_condition(channels[name], bool(mask & bit)))
                else:
                    if not conditions:
                        continue
                    condition = conditions[0] if len(conditions) == 1 else "(" + " and ".join(conditions) + ")"
                    color = "#" + "".join("FF" if mask & bit else "00" for bit in (1, 2, 4)) + suffix
                    rules.append(f"{condition} {color}{where} F120")
        return "/".join(rules)


@dataclass
class _Ini:
    path: Path
    lines: list
    encoding: str
    end: int  # where a row can be added to the config section
    rows: list  # (line index, rom, cells)
    header: list
    variables: dict
    table_variables: dict


def _parse_table_variables(text, target):
    pos, text = 0, text.strip()
    while pos < len(text):
        while pos < len(text) and text[pos] in " /":
            pos += 1
        equals = text.find("=", pos)
        if equals < 0:
            break
        key = text[pos:equals].strip()
        pos = equals + 1
        if pos < len(text) and text[pos] == "{":
            close = text.find("}", pos + 1)
            if close < 0:
                break
            value = text[pos + 1:close]
            pos = close + 1
            while pos < len(text) and text[pos] == " ":
                pos += 1
            if pos < len(text) and text[pos] == "/":
                pos += 1
        else:
            slash = text.find("/", pos)
            end = len(text) if slash < 0 else slash
            value = text[pos:end].strip()
            pos = end if slash < 0 else slash + 1
        if key:
            target[key] = value


def _read_ini(path):
    raw = path.read_bytes()
    try:
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding, text = "cp1252", raw.decode("cp1252", errors="surrogateescape")
    lines = text.splitlines()
    inside, mode, end, rows, header = False, None, None, [], []
    variables, table_variables = {}, {}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if match := re.match(r"\[([^\]]+)\]", stripped):
            name = match[1].strip().casefold()
            inside = name in ("config dof", "config outs")
            mode = ("rows" if inside else "variables" if name == "variables dof"
                    else "tablevariables" if name == "tablevariables" else None)
            if inside:
                end = index + 1
            continue
        if not stripped:
            continue
        if stripped.startswith((";", "#")):
            if inside:
                match = re.match(r'#\s*"Rom"\s*,', stripped, re.I)
                if match:
                    header = [field.strip() for field in next(csv.reader([stripped.lstrip("# ")], skipinitialspace=True))][1:]
            continue
        if mode == "variables" and "=" in stripped:
            key, value = stripped.split("=", 1)
            if key.strip():
                variables[key.strip()] = value.strip()
            continue
        if mode == "tablevariables" and "," in stripped:
            table, rest = stripped.split(",", 1)
            if table.strip():
                _parse_table_variables(rest, table_variables.setdefault(table.strip().casefold(), {}))
            continue
        if not inside:
            continue
        if "," in stripped:
            fields = stripped.split(",")
            rows.append((index, fields[0].strip(), [field.strip() for field in fields[1:]]))
            end = index + 1
    return _Ini(path, lines, encoding, end, rows, header, variables, table_variables) if end is not None else None


def _resolve_cell(cell, table, ini):
    if not cell or "@" not in cell:
        return cell

    def replace(mapping, text):
        def get(match):
            name = match[1]
            if name in mapping:
                return mapping[name]
            for key, value in mapping.items():
                if key.casefold() == name.casefold():
                    return value
            return match[0]
        return re.sub(r"@([^@\r\n]+)@", get, text)

    resolved = replace(ini.table_variables.get((table or "").casefold(), {}), cell)
    return replace(ini.variables, resolved)


def _row_slots(cabinet, number, cells, *, fresh=False):
    """{first cell index: (output name, filler cell indices)} for one row, or None.

    Some DOF Config Tool rows write a filled RGB output as one cell but an empty
    RGB output as three "0" cells (one per channel). When walking outputs that
    occupy three controller ports (for example 1, 4, 7, ...), a row can only be
    aligned by counting an empty RGB output as three cells. The filler indices
    are the two extra "0" cells that must be removed when that output is filled,
    so later outputs do not shift. A *fresh* row starts with every RGB output
    empty, so each one initially gets those three cells.
    """
    rgb = {(toy.findtext("Name") or "").strip().casefold() for toy in cabinet.findall("./Toys/*")
           if re.search(r"(?i)rgb|strip", toy.tag)}
    for node in cabinet.findall("./Toys/LedWizEquivalent"):
        if (node.findtext("LedWizNumber") or "").strip() != str(number):
            continue
        names = {}
        for entry in node.findall("./Outputs/LedWizEquivalentOutput"):
            port = (entry.findtext("LedWizEquivalentOutputNumber") or "").strip()
            name = (entry.findtext("OutputName") or "").strip()
            if port.isdigit() and name:
                names.setdefault(int(port), name)
        if not names or not any(name.casefold() in rgb for name in names.values()):
            return None
        slots, index, port, last = {}, 0, 1, max(names)
        while port <= last:
            name = names.get(port)
            if name and name.casefold() in rgb:
                empty = fresh or all(index + offset < len(cells)
                                     and cells[index + offset].strip() == "0"
                                     for offset in range(3))
                slots[index] = (name, [index + 1, index + 2] if empty else [])
                index += 3 if empty else 1
                port += 3
            else:
                if name:
                    slots[index] = (name, [])
                index += 1
                port += 1
        # Dense layouts (one controller port per toy, including tests/synthetic cabinets)
        # do not follow the 3-port RGB stride. Leave those to the legacy mapper.
        if not slots or {name for name, _ in slots.values()} != set(names.values()):
            return None
        return slots
    return None


def _columns(cabinet, number, ini, cells=None):
    """{cell index: output name} for one controller's INI, from the cabinet's LedWiz mapping."""
    rows = [cells] if cells is not None else [row_cells for _, _, row_cells in ini.rows]
    for row_cells in rows:
        if (slots := _row_slots(cabinet, number, row_cells)) is not None:
            return {index: name for index, (name, _) in slots.items()}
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


def _condition_inverted(condition):
    tokens = list(dict.fromkeys(re.findall(r"(?i)\b[ESLWG]\d+\b", condition)))
    if not tokens:
        return False
    for token in tokens:
        if re.search(rf"(?i)\bNOT\s*\(?\s*{re.escape(token)}\b", condition):
            return True
    positive = any(re.search(rf"(?i)\b{re.escape(token)}\s*(?:>|>=|=\s*(?:1|TRUE))", condition)
                   for token in tokens)
    negative = any(re.search(rf"(?i)\b{re.escape(token)}\s*(?:<=?|=?\s*(?:0|FALSE))", condition)
                   for token in tokens)
    return negative and not positive


def _retrigger(cell, trigger, default, *, inverse=None):
    """Keep the cell's first setting (power, timing, color, polarity) but fire it from *trigger*."""
    first = cell.split("/")[0].strip() if cell else ""
    if not first:
        return f"{trigger}{default}"
    if first.startswith("("):
        depth, closing = 0, None
        for index, character in enumerate(first):
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth == 0:
                    closing = index
                    break
        if closing is not None:
            condition, rest = first[:closing + 1], first[closing + 1:].strip()
            if trigger.startswith("("):
                new_condition = (inverse or f"(NOT {trigger})") if _condition_inverted(condition) else trigger
            else:
                tokens = re.findall(r"(?i)\b[ESLWG]\d+\b", condition)
                new_condition = re.sub(r"(?i)\b[ESLWG]\d+\b", lambda _: trigger, condition) if tokens else trigger
            if rest:
                return f"{new_condition} {rest}"
            return new_condition + (default if default.startswith(" ") else f" {default.strip()}" if default else "")
    words = first.split()
    if words and re.fullmatch(r"(?i)[ESLWG]\d+(?:\|[ESLWG]\d+)*", words[0]):
        options = words[1:]
    elif words and words[0].upper() in ("ON", "OFF", "1", "B", "BLINK"):
        options = words[1:]
    else:
        options = words
    if not options and default:
        return f"{trigger}{default}"
    return " ".join([trigger, *options])


def _toy_cell(role, cell, devices, numbers, rgb):
    """The cell for a mechanical or button output, or None to leave it."""
    text = (cell or "").strip()
    if text == "0":
        return None  # an explicit 0 in an authored row disables this output
    if role in BUTTONS:
        lamps = [d.number for d in devices if d.kind == LED and d.number
                 and re.match(rf"(?i){BUTTONS[role]}", d.name)]
        if not lamps:
            return None
        lit = "(" + " or ".join(f"L{n}>{DARK}" for n in sorted(lamps)) + ")"
        dark = "(" + " and ".join(f"L{n}<={DARK}" for n in sorted(lamps)) + ")"
        return _retrigger(text, lit, " #FFFFFF" if rgb else "", inverse=dark)
    number = next((n for name, n in numbers.items() if re.match(rf"(?i)(?:{COILS[role]})", name)), None)
    if number is not None:
        return _retrigger(text, f"S{number}", " M70 MAX600" if role == "shaker" else "")
    # Another machine's solenoid number would fire this toy at the wrong moments.
    return "0" if re.match(r"(?i)S\d", text) else None


def _rows_for(ini, names):
    for name in names:
        for _, rom, cells in ini.rows:
            if rom.casefold() == name.casefold():
                return rom, list(cells)
    return None, None


def _pattern_matches(pattern, folder, variables):
    raw = (pattern or "").strip()
    if not raw:
        return []
    expanded = re.sub(r"\{([^{}]+)\}", lambda match: variables.get(match[1].casefold(), match[0]), raw)
    candidate = Path(expanded)
    if not candidate.is_absolute():
        candidate = Path(folder) / candidate
    if any(character in expanded for character in "*?["):
        return sorted(Path(item) for item in glob.glob(str(candidate)) if Path(item).is_file())
    return [candidate] if candidate.is_file() else []


def _pattern_path(pattern, folder, variables):
    matches = _pattern_matches(pattern, folder, variables)
    return matches[0] if len(matches) == 1 else None


def _dof_variables(source, base):
    root = Path(base).parent if Path(base).name.casefold() in ("x86", "x64") else Path(base)
    return {"globalconfigdir": str(source), "bindir": str(base), "dlldir": str(root)}


def _shapes_path(source, base):
    settings = source / "GlobalConfig_B2SServer.xml"
    root = dof_config.xml_root(settings) if settings.is_file() else ElementTree.Element("GlobalConfig")
    found = _pattern_path(root.findtext("ShapeDefinitionFilePattern", ""), source, _dof_variables(source, base))
    if found is None and source.is_dir():
        found = next((item for item in source.iterdir()
                      if item.is_file() and item.name.casefold() == "directoutputshapes.xml"), None)
    return found


def _shape_names(path):
    if path is None or not Path(path).is_file():
        return set()
    root = dof_config.xml_root(path)
    return {node.text.strip().casefold() for node in root.iter("Name") if node is not None and node.text}


def build(destination, base, rom, title, read_devices, *, blades_fitted=True, strip_plugin=True,
          rom_only=False, log=None, rail_percent=RAIL_PERCENT, speaker_percent=SPEAKER_PERCENT,
          row_rom="", fallbacks=False):
    """Write *destination*/directoutputconfig for one launch of set *rom*.

    *base* is VPX's DOF folder; *fallbacks* says the player's libdof also reads Config and *base*. Returns a summary, or an
    empty string when there is nothing to drive. *read_devices* returns the game's lights and
    coils, and is only called when there is a cabinet to drive. DirectOutput writes its own log to *log*,
    which should outlive the launch. SPIKE 2 strips use the strip plugin's brightness-scaled
    zones by default (direct VPMU lamp conditions are the fallback when it is unavailable);
    external machines require the strip plugin and write their zones to *destination*/lights.txt.
    *rail_percent* and *speaker_percent* are the per-table LED levels for side strips and speaker
    rings; other addressable strips stay at full brightness. *row_rom* names the row written for a
    same-card alias while *rom* keeps the parent set for devices and borrowed rules.
    """
    row_key = row_rom or rom
    rail_percent = _level_percent(rail_percent, RAIL_PERCENT)
    speaker_percent = _level_percent(speaker_percent, SPEAKER_PERCENT)
    source = dof_config.config_folder(base, fallbacks=fallbacks)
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
    lights = machine or lighting(devices, blades_fitted=blades_fitted, rom=rom, title=title)
    # The set's own row, else the user's row for this game, whose other effects are kept.
    prefix = rom.rsplit("_", 1)[0]
    donors = tuple(dict.fromkeys(name for name in (
        row_key, rom, title, prefix, *([ORIGINALS[prefix]] if prefix in ORIGINALS else [])) if name))

    target = Path(destination) / "directoutputconfig"
    target.mkdir(parents=True)
    if not rom_only:
        for extra in source.iterdir():
            if extra.is_file() and extra.name.casefold().startswith("tablemappings."):
                shutil.copyfile(extra, target / extra.name)
    variables = _dof_variables(source, base)
    shape_source = _shapes_path(source, base)
    matrix_rules, matrix_labels = (dof_matrix.rules(cabinet, devices, rom, title, _shape_names(shape_source))
                                   if machine is None else ([], []))
    matrix_panel = dof_matrix.panel(cabinet) if matrix_rules else None
    strips = mechanical = matrix = 0
    zones = Zones()
    for number, path in files.items():
        copy = Path(shutil.copyfile(path, target / path.name))
        ini = _read_ini(copy)
        if ini is None:
            continue
        source_row, cells = (None, None) if rom_only else _rows_for(ini, donors)
        fresh = cells is None
        if cells is None:
            cells = []
        else:
            cells = [_resolve_cell(cell, source_row, ini) for cell in cells]
        slots = _row_slots(cabinet, number, cells, fresh=fresh)
        if slots is not None:
            columns = {index: name for index, (name, _) in slots.items()}
            fillers = {index: extra for index, (_, extra) in slots.items() if extra}
            if fresh:
                last = max([*columns, *(extra for extras in fillers.values() for extra in extras)], default=-1)
                cells = ["0"] * (last + 1)
        else:
            columns = _columns(cabinet, number, ini)
            fillers = {}
        width = max([len(cells), *(column + 1 for column in columns),
                     *(len(row) for _, _, row in ini.rows)])
        while len(cells) < width:
            cells.append(None)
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
            elif matrix_rules and matrix_panel and name.casefold() == matrix_panel[0].casefold():
                current = cells[column] or ""
                existing = [rule for rule in current.split("/") if rule.strip() and rule.strip() != "0"]
                layers = [int(token[1:]) for rule in existing for token in rule.split()[1:]
                          if re.fullmatch(r"(?i)L\d+", token)]
                layer = max(100, len(existing) + len(matrix_rules) + 1, max(layers, default=0) + 1)
                cells[column] = "/".join([*existing, *(f"{rule} L{layer + index}"
                                                         for index, rule in enumerate(matrix_rules))])
                matrix += 1
            elif rgb and (side := strip_role(name)):
                strip = getattr(lights, side)
                if strip and (machine is None or strip_plugin):
                    area = kind in ("ledstrip", "ws2811strip")
                    parts = SIDE_ZONES if area else 1
                    percent = {"speaker": speaker_percent, "left": rail_percent,
                               "right": rail_percent}.get(side, 100)
                    if machine is None and not strip_plugin:
                        cells[column] = LampZones.rules(strip, parts, area=area, percent=percent)
                    else:
                        cells[column] = zones.rules(strip, parts, area=area, percent=percent)
                    strips += 1
        # A filled empty RGB output now takes its three controller outputs in one cell:
        # drop the two extra "0" filler cells so every later output stays aligned.
        if fillers:
            drop = {extra for column, extras in fillers.items()
                    if cells[column] and cells[column].strip() != "0" for extra in extras}
            if drop:
                cells = [cell for index, cell in enumerate(cells) if index not in drop]
        row = ",".join([row_key, *("0" if cell is None else cell for cell in cells)])
        own = [index for index, name, _ in ini.rows if name.casefold() == row_key.casefold()]
        if own:
            ini.lines[own[0]] = row
        else:
            ini.lines.insert(ini.end, row)
        copy.write_bytes(("\r\n".join(ini.lines) + "\r\n").encode(ini.encoding, errors="surrogateescape"))
    if not strips and not mechanical and not matrix:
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
    if rom_only:
        for parent in list(root):
            if parent.tag.casefold() in ("tableconfigfilepattern", "tableconfigfilepatterns"):
                root.remove(parent)
    if shape_source is not None and shape_source.is_file():
        shapes_root = dof_config.xml_root(shape_source)
        shape_vars = {**variables, "dlldir": str(shape_source.parent)}
        asset_tags = ("BitmapFilePattern", "FileName", "Bitmap", "BitmapFile")
        staged_shapes = target / shape_source.name
        staged_any = False
        for node in shapes_root.iter():
            local = node.tag.rsplit("}", 1)[-1]
            if local not in asset_tags or not (node.text or "").strip():
                continue
            raw = node.text.strip()
            matches = _pattern_matches(raw, shape_source.parent, shape_vars)
            if not matches:
                continue
            for match in matches:
                if match.suffix.casefold() not in (".png", ".bmp", ".jpg", ".jpeg", ".gif"):
                    continue
                target_file = target / match.name
                if match.resolve() != target_file.resolve():
                    shutil.copyfile(match, target_file)
                staged_any = True
            usable = [match for match in matches if match.suffix.casefold() in (".png", ".bmp", ".jpg", ".jpeg", ".gif")]
            if len(usable) == 1:
                node.text = str(target / usable[0].name)
            elif usable:
                node.text = str(target / Path(raw.replace("\\", "/")).name)
        if not staged_any:
            companion = shape_source.with_suffix(".png")
            if companion.is_file():
                staged_bitmap = target / companion.name
                shutil.copyfile(companion, staged_bitmap)
                child = shapes_root.find("BitmapFilePattern")
                if child is None:
                    child = ElementTree.SubElement(shapes_root, "BitmapFilePattern")
                child.text = str(staged_bitmap)
                staged_any = True
        ElementTree.ElementTree(shapes_root).write(staged_shapes, encoding="utf-8", xml_declaration=True)
        child = root.find("ShapeDefinitionFilePattern")
        if child is None:
            child = ElementTree.SubElement(root, "ShapeDefinitionFilePattern")
        child.text = str(staged_shapes)
    ElementTree.ElementTree(root).write(target / settings.name, encoding="utf-8", xml_declaration=True)
    detail = f"{mechanical} toy and button outputs, {strips} light strips from {lights.source or 'no lamps'}"
    if matrix and matrix_labels:
        detail += ", matrix " + "/".join(matrix_labels)
    return detail
