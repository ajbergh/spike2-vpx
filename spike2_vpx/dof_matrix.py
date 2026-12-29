"""Native DOF matrix words and lamp captions driven by the ROM's own lamp states."""

from dataclasses import dataclass
import math
import re

from spike2_vpx.spike2_devices import LED


@dataclass(frozen=True)
class MatrixText:
    label: str
    triggers: tuple
    color: str


PROGRESS_POSITIONS = {
    # Metallica Remastered's nine cabinet matrix letters: node 9, positions 46..54.
    "metallica_spike": ("METALLICA", "#FFBF00", tuple((9, position) for position in range(46, 55))),
    "mtlr": ("METALLICA", "#FFBF00", tuple((9, position) for position in range(46, 55))),
}
CAPTIONS = {
    "EXTRA BALL": "#70FF94",
    "SHOOT AGAIN": "#80D9FF",
    "MUMMY MULTIBALL": "#62DFFF",
    "CYBORG MULTIBALL": "#48AFFF",
    "SHARK ENCOUNTER": "#C7E7FF",
    "BATTLE": "#FF5428",
    "FINAL BATTLE": "#FFD052",
    "READY BARREL": "#75DFFF",
    "LOCK LIT": "#FFAC4B",
}
_NAMED_LETTER = re.compile(r"\(([A-Z])\)")


def panel(cabinet):
    """The single configured matrix panel as (name, pixel width), or None."""
    panels = {}
    for toy in cabinet.findall("./Toys/*"):
        if toy.tag.casefold() not in ("ledstrip", "ws2811strip"):
            continue
        name = (toy.findtext("Name") or "").strip()
        try:
            width, height = int(toy.findtext("Width") or 0), int(toy.findtext("Height") or 0)
        except ValueError:
            continue
        if name and width > 1 and height > 1:
            panels[name.casefold()] = (name, width)
    named = {key: value for key, value in panels.items() if "matrix" in key}
    if len(named) == 1:
        return named.popitem()[1]
    if len(panels) == 1:
        return panels.popitem()[1]
    return None


def _named_words(devices):
    """Callback: words whose *letter inserts* are named with the matching letter in parentheses."""
    groups = {}
    for device in devices:
        if device.kind != LED or not device.number:
            continue
        name = device.name.strip().upper()
        matches = list(_NAMED_LETTER.finditer(name))
        if len(matches) != 1:
            continue
        match = matches[0]
        letter = match[1]
        word = name[:match.start()] + letter + name[match.end():]
        if not re.fullmatch(r"[A-Z]{3,}", word):
            continue
        groups.setdefault(word, {})[match.start()] = device.number
    found = []
    for word, positions in sorted(groups.items()):
        if len(positions) != len(word) or not all(index in positions for index in range(len(word))):
            continue
        found.append(MatrixText(word, tuple(positions[index] for index in range(len(word))), "#FFFFFF"))
    return found


def _position_lamps(devices, positions):
    by_position = {(device.node, device.position): device.number
                   for device in devices if device.kind == LED and device.number}
    if all(position in by_position for position in positions):
        return tuple(by_position[position] for position in positions)
    return ()


def texts(devices, rom, title, shape_names):
    """Supported words/captions whose letter shapes are installed."""
    available = {name.casefold() for name in shape_names}
    candidates = []
    keys = [(title or "").casefold(), rom.casefold(), (rom.rsplit("_", 1)[0]).casefold()]
    for key in keys:
        if key in PROGRESS_POSITIONS:
            word, color, positions = PROGRESS_POSITIONS[key]
            numbers = _position_lamps(devices, positions)
            if numbers:
                candidates.append(MatrixText(word, numbers, color))
            break
    else:
        candidates.extend(_named_words(devices))
    seen = set()
    for device in devices:
        if device.kind != LED or not device.number:
            continue
        name = re.sub(r"\s*\([^)]*\)\s*$", "", device.name.strip()).upper()
        name = " ".join(name.split())
        if name in CAPTIONS and name not in seen:
            lamps = sorted({d.number for d in devices if d.kind == LED and d.number
                            and " ".join(re.sub(r"\s*\([^)]*\)\s*$", "", d.name.strip()).upper().split()) == name})
            if lamps:
                seen.add(name)
                candidates.append(MatrixText(name, tuple(lamps), CAPTIONS[name]))
    result = []
    for item in candidates:
        letters = [character for character in item.label if character != " "]
        if not letters or not all(("letter" + character).casefold() in available for character in letters):
            continue
        result.append(item)
    return result


def _glyph_rules(item, width):
    words = item.label.split()
    letters = [character for character in item.label if character != " "]
    triggers = list(item.triggers)
    if len(triggers) == len(letters):
        triggered = [f"L{number}" for number in triggers]
    elif len(triggers) == 1:
        triggered = [f"L{triggers[0]}"] * len(letters)
    elif triggers:
        alternative = "|".join(f"L{number}" for number in dict.fromkeys(triggers))
        triggered = [alternative] * len(letters)
    else:
        return []
    gaps = len(letters) - len(words) + 2 * (len(words) - 1)
    glyph = min(6, (width - gaps) // len(letters))
    if glyph < 2:
        return []
    span = glyph * len(letters) + gaps
    cursor = (width - span) // 2
    rules = []
    index = 0
    for part in words:
        for character in part:
            left = math.ceil(100 * cursor / width)
            right = math.ceil(100 * (cursor + glyph - 1) / width)
            if right <= left:
                right = left + 1
            rules.append(f"{triggered[index]} {item.color} AT0 AH100 AL{left} AW{right - left} "
                         f"SHPLetter{character}")
            cursor += glyph + 1
            index += 1
        cursor += 1
    return rules


def rules(cabinet, devices, rom, title, shape_names):
    """Matrix rules (unlayered) for the cabinet's matrix panel, and their labels."""
    target = panel(cabinet)
    if target is None:
        return [], []
    _, width = target
    found = texts(devices, rom, title, shape_names)
    all_rules = []
    for item in found:
        all_rules.extend(_glyph_rules(item, width))
    return all_rules, [item.label for item in found]
