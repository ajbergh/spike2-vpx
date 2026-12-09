"""Add ROM-driven display rules to the detected panel in a Native DOF snapshot."""

from collections import Counter
import json
import re

from . import dof_config

CAPTIONS = {
    8901: ("EXTRA BALL", "#70FF94"),
    8902: ("SHOOT AGAIN", "#80D9FF"),
    8903: ("MUMMY MULTIBALL", "#62DFFF"),
    8904: ("CYBORG MULTIBALL", "#48AFFF"),
    8905: ("SHARK ENCOUNTER", "#C7E7FF"),
    8906: ("BATTLE", "#FF5428"),
    8907: ("FINAL BATTLE", "#FFD052"),
    8908: ("READY BARREL", "#75DFFF"),
    8909: ("LOCK LIT", "#FFAC4B"),
}
PROGRESS = {
    "metallica_spike": ("METALLICA", 901, "#FFBF00"),
    "iron_maiden_le": ("MUMMY", 911, "#00FFFF"),
}
TOKENS = re.compile(r"\b[EL]\d+\b", re.I)
DURATION = "M1 1500"
FULL_PANEL = "#000000FF M1 AT0 AH100 AL0 AW100"


MANAGED_PREFIX = "# SPIKE2-MATRIX "


def managed_row(lines, rom):
    prefix = MANAGED_PREFIX + rom.casefold() + " "
    for index, line in enumerate(lines):
        if not line.startswith(prefix):
            continue
        try:
            column, rules = json.loads(line[len(prefix):])
            if type(column) is int and column >= 0 and isinstance(rules, list) and all(
                    isinstance(rule, str) for rule in rules):
                return index, column, rules
        except (ValueError, TypeError):
            continue
    return None


def without_rules(cell, owned):
    counts = Counter(owned)
    remaining = []
    for rule in cell.split("/"):
        if counts[rule]:
            counts[rule] -= 1
        else:
            remaining.append(rule)
    return "/".join(remaining) or "0"


def panel_widths(cabinet):
    if cabinet is None or not cabinet.path.is_file():
        return {}
    widths = {}
    for panel in dof_config.xml_root(cabinet.path).findall("./Toys/*"):
        if panel.tag.casefold() not in ("ledstrip", "ws2811strip"):
            continue
        try:
            width = int(panel.findtext("Width", "0"))
            height = int(panel.findtext("Height", "0"))
        except ValueError:
            continue
        name = panel.findtext("Name", "").strip().casefold()
        if name and width > 1 and height > 1:
            widths[name] = width
    return widths


def _text(word, color, width, triggers, timing):
    # Use exact pixel boundaries where DOF's integer percentages allow it.
    words = word.split()
    letter_count = sum(map(len, words))
    gaps = letter_count - len(words) + 2 * (len(words) - 1)
    glyph = min(6, (width - gaps) // letter_count)
    if glyph < 2:
        return []
    span = glyph * letter_count + gaps
    cursor = (width - span) // 2
    rules = []
    events = iter(triggers)
    for part in words:
        for letter in part:
            left = -(-100 * cursor // width)
            right = -(-100 * (cursor + glyph - 1) // width)
            # A very wide matrix cannot address every pixel via percentages.
            if right <= left:
                right = left + 1
            rules.append(f"{next(events)} {color} {timing} AT0 AH100 AL{left} AW{right-left} SHPLetter{letter}")
            cursor += glyph + 1
        cursor += 1
    return rules


def panel_targets(files, docs, cabinet):
    widths = panel_widths(cabinet)
    named = {name: width for name, width in widths.items() if "matrix" in name}
    if len(named) == 1:
        widths = named
    if len(widths) != 1:
        return [], widths
    columns = dof_config.resolve_strip_targets(cabinet, files, parsed_inis=docs, only_toys=widths)
    return columns, widths


def stage(files, docs, rows, cabinet, shapes, title, captions, reserved):
    """Yield routes for timed captions and progress letters."""
    if not shapes:
        return {}, {}, {}
    columns, widths = panel_targets(files, docs, cabinet)
    columns = [column for column in columns if column.ini_path in rows]
    if len(columns) != 1:
        return {}, {}, {}
    target = columns[0]
    path, index = target.ini_path, target.col - 1
    cells = rows[path][2]
    if index >= len(cells):
        return {}, {}, {}
    width = widths[target.toy.name.casefold()]
    shape_names = {node.text.casefold() for node in dof_config.xml_root(shapes).iter("Name") if node.text}
    current = cells[index]
    settings = [rule for rule in current.split("/") if rule.strip() and rule.strip() != "0"]
    outside = " ".join(cell for other, (_, _, values) in rows.items() for column, cell in enumerate(values)
                       if (other, column) != (path, index))
    events_in_use = set(TOKENS.findall((outside + " " + current).upper())) | reserved
    new_rules = []
    progress = {}

    def free_event(start):
        for candidate in range(start, 10000):
            trigger = f"E{candidate}"
            if trigger not in events_in_use:
                events_in_use.add(trigger)
                return trigger
        return None

    if title in PROGRESS:
        word, start, color = PROGRESS[title]
        letters = [f"L{start + i}" for i in range(len(word))]
        # Replace only the known glyph rules and the mask produced by this fix.
        canonical_mask = "(" + "+".join(letters) + ">0)"
        progress_glyphs = {token: shape for token, shape in zip(letters, word)}
        def own_progress(rule):
            trigger = rule.split()[0].upper()
            if trigger == canonical_mask:
                return bool(re.fullmatch(
                    r"\S+ #000000FF M1 AT0 AH100 AL0 AW100 L\d+", rule, re.I))
            shape = progress_glyphs.get(trigger)
            return bool(shape and re.search(r"\bSHPLetter" + shape + r"\b", rule, re.I))

        remaining = [rule for rule in settings if not own_progress(rule)]
        relevant = set(TOKENS.findall((outside + " " + "/".join(remaining)).upper()))
        if all("letter" + char.lower() in shape_names for char in word):
            triggers = [free_event(8920) if letter in relevant else letter for letter in letters]
            if all(triggers):
                glyphs = _text(word, color, width, triggers, "M1")
                if glyphs:
                    settings = remaining
                    # Progress can stay on for most of the ball. Leave legacy
                    # effects visible underneath and between the letter shapes.
                    new_rules.extend(glyphs)
                    progress = {int(letter[1:]): (trigger[0], int(trigger[1:]))
                                for letter, trigger in zip(letters, triggers)}

    routes = {}
    for logical in sorted(captions):
        label, color = CAPTIONS[logical]
        if not all("letter" + char.lower() in shape_names for char in label if char != " "):
            continue
        legacy = f"E{logical}"
        # A known complete caption in the requested cell can be reused,
        # provided its trigger is exclusive to this output.
        old = [rule for rule in settings if rule.split()[0].upper() == legacy]
        old_letters = [match[1].upper() for rule in old
                       if (match := re.search(r"\bSHPLetter([A-Z])\b", rule, re.I))]
        if (legacy not in reserved and legacy not in TOKENS.findall(outside.upper())
                and "".join(old_letters) == label.replace(" ", "")
                and len(old) == len(old_letters) + 1
                and any(f"{legacy} #000000FF {DURATION} " in rule.upper() for rule in old)):
            settings = [rule for rule in settings if rule not in old]
            number = logical
        else:
            available = free_event(logical)
            if available is None:
                continue
            number = int(available[1:])
        trigger = f"E{number}"
        glyphs = _text(label, color, width, [trigger] * len(label.replace(" ", "")), DURATION)
        if not glyphs:
            settings.extend(rule for rule in old if rule not in settings)
            continue
        routes[logical] = number
        events_in_use.add(trigger)
        new_rules += [f"{trigger} {FULL_PANEL.replace('M1', DURATION)}", *glyphs]

    if not new_rules:
        return routes, progress, {}
    old_layers = [int(match[1]) for rule in settings if (match := re.search(r"\sL(\d+)\s*$", rule, re.I))]
    top_layer = max(1000, len(settings) + 1, max(old_layers, default=0) + 1)
    generated = [f"{rule} L{top_layer+n}" for n, rule in enumerate(new_rules)]
    cells[index] = "/".join(settings + generated)
    return routes, progress, {path: (index, generated)}
