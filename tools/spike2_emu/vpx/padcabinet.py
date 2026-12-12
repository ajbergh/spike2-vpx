"""A three-screen cabinet's extras for a patched Spike 2 table (PAD-1304).

On a cabinet the game's own screen takes the backglass monitor, so B2S's
backglass has to go elsewhere, and the cabinet's own lights - the backbox's
BACKBOX GI, the START and LOCKDOWN (or ACTION) buttons - have nothing to
follow under Visual Pinball. This module is everything about that which is
not the controller's live poll:

* the kit's `cabinet` settings in the app's vpx.json, with their defaults;
* `cabinet_leds`: where each of those lights is on the title's boards, read
  from the rig's device_xy.txt (the game's own device table, with the group
  -> node map coilmap derives), led_io.txt when that has none;
* `write_res`: `<table>.res` beside a patched table - B2S.Server's own
  table-specific ScreenRes.txt - with the backglass put on the screen chosen,
  and the B2S DMD hidden through B2STableSettings.xml when asked;
* `bulb_names`: the named bulbs of a .directb2s for BACKBOX GI mappings
  (B2SSetIllumination sets a bulb by name).

The controller (padcontroller.py) reads the settings and the lights, sends
the buttons, the shaker and the light strips (`strip_events`, PAD-1571) to
DOF as E events and BACKBOX GI to the bulbs named.
"""
import colorsys
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
for _p in (HERE, RIG):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import coilmap    # noqa: E402

#: the cabinet lights the controller follows: key -> what the game's tables
#: call them. LOCKDOWN BUTTON is an RGB LED (-R/-G/-B); a title with an
#: ACTION BUTTON of its own (the Home editions) has that in its place.
LIGHTS = {
    "backbox_gi": re.compile(r"^BACKBOX GI\b", re.I),
    "start": re.compile(r"^START BUTTON\b", re.I),
    "lockdown": re.compile(r"^(LOCKDOWN|ACTION) BUTTON\b", re.I),
    "tournament_start": re.compile(r"^TOURNAMENT START\b", re.I),
}

AUTO_BUTTON_EVENTS = {"lockdown": 908, "start": 909, "tournament_start": 910}
# Stern driver references use these cabinet-board channels on the supported cards.
AUTO_BUTTON_CHANNELS = {"lockdown": ((1, 4), (1, 5), (1, 7)),
                        "start": ((1, 2),), "tournament_start": ((1, 3),)}
ACTION_LIGHT_GAMES = frozenset("""
    aerosmith batman deadpool_pro deadpool_pro_mod deadpool_pro_v7 deadpool_pro_v701
    dungeons_and_dragons_le foo_fighters_le foo_fighters_pro godzilla_le godzilla_le_70th
    guardians guardians_le iron_maiden_le james_bond_le james_bond_pro jaws_le
    john_wick_le john_wick_pro jurassic_park_le jurassic_park_pro jurassic_park_30th_le
    jurassic_park_30th_pro mando_le metallica_spike munsters_pro munsters_pro_mod
    rush_le star_wars_pro sword_of_rage_le turtles_le turtles_pro
""".split())


def automatic_buttons(title):
    if title in ACTION_LIGHT_GAMES:
        return AUTO_BUTTON_EVENTS
    if title == "beatles":
        return {"start": AUTO_BUTTON_EVENTS["start"]}
    return {}


#: DOF events for the buttons and the shaker motor (PAD-1460): off (0) until
#: the person picks numbers, so a table's DOF config never hears an event it
#: uses for something else. E190 / E191 / E192 are the numbers the tab suggests.
SUGGESTED_DOF = {"start": 190, "lockdown": 191, "shaker": 192, "strips": 200}

#: PAD-1571: the cabinet's light strips to DOF. A DOF E event carries one
#: number, and the colour it lights is the one the DOF config gives it, so a
#: strip's colour goes as a choice among these: each part of each side has an
#: E event per colour, the one nearest what the game shows lit at its
#: brightness and the rest 0. Hex, because DOF reads #rrggbb whatever colour
#: names its config defines.
STRIP_COLOURS = (("red", "#FF0000"), ("orange", "#FF8000"), ("yellow", "#FFFF00"),
                 ("green", "#00FF00"), ("cyan", "#00FFFF"), ("blue", "#0000FF"),
                 ("purple", "#FF00FF"), ("white", "#FFFFFF"))
#: how many parts a side may be cut into, bottom to top: 24 (PAD-1730), as the
#: Expression Lighting blades' 48 pixels a side light in pairs (Mike St P:
#: "Spike 2 Expression sends 24 individually controlled lights")
STRIP_PARTS_MAX = 24
STRIP_MODES = ("auto", "manual", "off")
STRIP_BRIGHTNESS_DEFAULT = 100
SPEAKER_BRIGHTNESS_DEFAULT = 25

RES_KEYS = ("pf_w", "pf_h", "bg_w", "bg_h", "bg_screen", "bg_x", "bg_y",
            "dmd_w", "dmd_h", "dmd_x", "dmd_y", "dmd_flip")


# ---------------------------------------------------------------- settings --

def settings(kit):
    """The kit's cabinet settings, every key present:

    backglass   0 = where B2S puts it (no .res written), else the monitor
                number (padisplay's numbering: the main one 1) it fills
    hide_dmd    hide B2S's own DMD window (the game's screen is the DMD)
    dof_start, dof_lockdown   the DOF E event each button's LED is sent as,
                0 = not sent
    dof_shaker  the DOF E event the machine's SHAKER MOTOR is sent as, on
                while the game drives it (PAD-1460), 0 = not sent
    dof_strips  the first DOF E event of the cabinet's light strips
                (PAD-1571), 0 = not sent; strip_numbers numbers the rest
    strip_parts how many parts each side's strip is cut into, 1..24
    gi_bulbs   {title: [bulb name, ...]} that follow BACKBOX GI
    """
    c = kit.get("cabinet") if isinstance(kit.get("cabinet"), dict) else {}

    def num(k):
        try:
            v = int(c.get(k) or 0)
        except (TypeError, ValueError):
            return 0
        return v if v > 0 else 0
    bulbs = c.get("gi_bulbs") if isinstance(c.get("gi_bulbs"), dict) else {}
    return {"backglass": num("backglass"), "hide_dmd": bool(c.get("hide_dmd")),
            "dof_start": num("dof_start"), "dof_lockdown": num("dof_lockdown"),
            "dof_shaker": num("dof_shaker"), "dof_strips": num("dof_strips"),
            "strip_parts": min(STRIP_PARTS_MAX, num("strip_parts") or 1),
            "gi_bulbs": {str(t): [str(b) for b in v if str(b)]
                         for t, v in bulbs.items() if isinstance(v, list)}}


def update(kit, **changes):
    """Copy the kit with updated cabinet settings. Use set_bulbs for GI bulbs."""
    c = settings(kit)
    old_c = kit.get("cabinet") if isinstance(kit.get("cabinet"), dict) else {}
    if old_c.get("dof_strips_mode") in STRIP_MODES:
        c["dof_strips_mode"] = old_c["dof_strips_mode"]
    for bkey in ("expression_brightness", "speaker_brightness"):
        if bkey in old_c and not isinstance(old_c[bkey], bool):
            try:
                c[bkey] = min(100, max(1, int(old_c[bkey])))
            except (TypeError, ValueError):
                pass
    for k, v in changes.items():
        if k not in c or k == "gi_bulbs":
            raise KeyError(k)
        c[k] = bool(v) if k == "hide_dmd" else max(0, int(v or 0))
        if k == "strip_parts":
            c[k] = min(STRIP_PARTS_MAX, max(1, c[k]))
    kit = dict(kit)
    kit["cabinet"] = c
    return kit


def strip_mode(kit):
    """Return 'auto', 'manual', or 'off' for cabinet light strip DOF events."""
    c = kit.get("cabinet") if isinstance(kit.get("cabinet"), dict) else {}
    mode = c.get("dof_strips_mode")
    if mode in STRIP_MODES:
        return mode
    return "manual" if settings(kit)["dof_strips"] > 0 else "auto"


def set_strip_mode(kit, mode, *, dof_strips=None, strip_parts=None):
    """Copy *kit* with an explicit DOF strip mode ('auto', 'manual', 'off')."""
    if mode not in STRIP_MODES:
        raise ValueError("Unsupported DOF strip mode: %r" % (mode,))
    changes = {}
    if mode == "off":
        changes["dof_strips"] = 0
    elif dof_strips is not None:
        changes["dof_strips"] = dof_strips
    if strip_parts is not None:
        changes["strip_parts"] = strip_parts
    updated = update(kit, **changes) if changes else update(kit)
    updated["cabinet"]["dof_strips_mode"] = mode
    return updated


def expression_brightness(kit):
    """Return (strip_percent, speaker_percent) in 1..100 for Expression Lighting."""
    c = kit.get("cabinet") if isinstance(kit.get("cabinet"), dict) else {}

    def pct(key, default):
        raw = c.get(key)
        if raw is None or isinstance(raw, bool):
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return default
        return min(100, max(1, value))

    return pct("expression_brightness", STRIP_BRIGHTNESS_DEFAULT), pct("speaker_brightness", SPEAKER_BRIGHTNESS_DEFAULT)


def set_expression_brightness(kit, *, strip=None, speaker=None):
    """Copy *kit* with updated Expression Lighting brightness percentages (1..100)."""
    current_strip, current_speaker = expression_brightness(kit)
    updated = update(kit)
    updated["cabinet"]["expression_brightness"] = (
        min(100, max(1, int(strip))) if strip is not None else current_strip
    )
    updated["cabinet"]["speaker_brightness"] = (
        min(100, max(1, int(speaker))) if speaker is not None else current_speaker
    )
    return updated


def set_bulbs(kit, title, names):
    c = settings(kit)
    names = [str(n) for n in names if str(n)]
    if names:
        c["gi_bulbs"][title] = names
    else:
        c["gi_bulbs"].pop(title, None)
    kit = dict(kit)
    kit["cabinet"] = c
    return kit


# ------------------------------------------------------------------ lights --

def _lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


#: led_io.txt's row: node, index, the name, then x and y
_LED_ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\S.*?)\s{2,}-?\d+\s+-?\d+(\s|$)")


#: where the lights are on every Spike 2 title whose device table names them
#: (17 of 17 on the rigs, 2026-11-14): the backbox board is node 0, the
#: cabinet board node 1. Used for a title whose device table could not be
#: read (no rows at all); one that reads but names no such light has none.
SPIKE2_PLACES = {"backbox_gi": [(0, 0)], "start": [(1, 2)], "lockdown": [(1, 4), (1, 5), (1, 7)]}


def cabinet_leds(tables_dir):
    """Map cabinet light keys to (node, index) pairs.

    Prefer device_xy.txt and use led_io.txt for any keys still missing.
    Use the standard SPIKE 2 positions when the device table has no rows
    and led_io.txt yields no cabinet lights.
    """
    out = {}
    dev = os.path.join(tables_dir, "device_xy.txt")
    rows = [r for r in coilmap.parse_rows(_lines(dev)) if r.get("kind") == "led"]
    if rows:
        gn = coilmap.group_node_for(dev, dev_rows=coilmap.parse_rows(_lines(dev)))
        for r in rows:
            node = gn.get(r["group"])
            if node is None or not 0 <= node < coilmap.NODES:
                continue
            for key, rx in LIGHTS.items():
                if rx.match(r["name"].strip()):
                    leds = out.setdefault(key, [])
                    if (node, r["index"]) not in leds:
                        leds.append((node, r["index"]))
    io = {}
    for line in _lines(os.path.join(tables_dir, "led_io.txt")):
        mo = None if line.startswith("#") else _LED_ROW.match(line)
        if not mo:
            continue
        for key, rx in LIGHTS.items():
            a = (int(mo.group(1)), int(mo.group(2)))
            if key not in out and rx.match(mo.group(3).strip()) and a not in io.get(key, []):
                io.setdefault(key, []).append(a)
    out.update(io)
    if not out and not coilmap.parse_rows(_lines(dev)):
        return {k: list(v) for k, v in SPIKE2_PLACES.items()}
    return out


# ------------------------------------------------------- strips (PAD-1571) --

def _rgb_domes(rows, group_node, boards):
    """Mirror the game's named RGB dome chain on both cabinet strips."""
    by_node = {}
    for row in rows:
        if row["kind"] != "led":
            continue
        match = re.fullmatch(r"INTELLIGENT DOME ([1-9][0-9]*)-([RGB])", row["name"], re.I)
        if not match:
            continue
        node = group_node.get(row["group"])
        board = boards.get(node, {})
        if (board.get("type") != "ws2812node" or not 0 <= node < coilmap.NODES
                or not 0 <= row["index"] < 96 + coilmap.HI_IDX):
            continue
        number, colour = match.groups()
        domes = by_node.setdefault(node, {})
        domes.setdefault(int(number), {})[colour.upper()] = (node, row["index"])
    if len(by_node) != 1:
        return None
    node, domes = next(iter(by_node.items()))
    pixels = [rgb for _, rgb in sorted(domes.items()) if set(rgb) == {"R", "G", "B"}]
    if not pixels:
        return None
    return {"source": "dome lamps", "node": node, "sides": [pixels, list(pixels)]}


def cabinet_strips(tables_dir, *, allow_rom_fallbacks=False):
    """The cabinet's light strips as DOF sees them: {"source", "node",
    "sides": [left, right]}, each side a list of pixels BOTTOM FIRST, a pixel
    {colour letter: (node, channel)}; None when the title has neither.

    The blades (node 2, "Cabinet Lights": 48 RGB pixels a side) where the
    title has them; else its backbox speaker lights (node 7: one ring of 23),
    which then light both sides alike, in ring order - "use node 2 for
    cabinet lights and for games lacking it, use node 7" (Mike St P). Read as
    the virtual playfield's cabinet column reads them (cablights).
    Native DOF can fall back to an identified RGB dome chain or Expression topper."""
    import cablights
    dev = os.path.join(tables_dir, "device_xy.txt")
    rows = coilmap.parse_rows(_lines(dev))
    if not rows:
        return None
    gn = coilmap.group_node_for(dev, dev_rows=rows)
    boards = cablights.boards(cablights.nodedir_for(dev))
    secs, _left = cablights.sections(rows, gn, boards)

    def px(P):
        return {c: tuple(a) for c, a in P["channels"].items() if c in ("R", "G", "B")}
    for S in secs:
        if S["role"] == cablights.EXPRESSION and S["pixels"]:
            bars = S["bars"] or [list(range(len(S["pixels"])))]
            sides = [[px(S["pixels"][k]) for k in bar] for bar in bars]
            if len(sides) == 1:                 # one unsided bar: both sides
                sides = sides * 2
            return {"source": "blades", "node": S["node"], "sides": sides[:2]}
    for S in secs:
        if S["role"] == cablights.SPEAKER and S["pixels"]:
            ring = [px(P) for P in S["pixels"]]
            return {"source": "speakers", "node": S["node"], "sides": [ring, list(ring)]}
    if not allow_rom_fallbacks:
        return None
    if domes := _rgb_domes(rows, gn, boards):
        return domes
    for section in secs:
        if section["role"] != cablights.TOPPER or section["node"] != cablights.EXPRESSION_TOPPER_NODE:
            continue
        pixels = [channels for pixel in section["pixels"] if (channels := px(pixel)).keys() == {"R", "G", "B"}]
        if pixels:
            return {"source": "expression topper", "node": section["node"], "sides": [pixels, list(pixels)]}
    return None


def strip_colour(rgb):
    """(STRIP_COLOURS index, brightness 0..255) of a lit colour, or (None, 0)
    for black: white when its channels are near alike, else the hue's."""
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    top = max(r, g, b)
    if top <= 0:
        return None, 0
    if min(r, g, b) >= 0.55 * top:
        return len(STRIP_COLOURS) - 1, top
    h = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)[0] * 360.0
    for i, upto in enumerate((15, 45, 75, 150, 200, 260, 330)):
        if h < upto:
            return i, top
    return 0, top


def _parts(n, parts):
    """Return bottom-first (start, end) slices for one side's pixels.

    When there are more parts than pixels, adjacent slices can share a
    pixel so every part has a source. An empty side gives empty slices.
    """
    parts = max(1, parts)
    if n <= 0:
        return [(0, 0)] * parts
    return [(min(n * k // parts, n - 1), max(n * k // parts + 1, n * (k + 1) // parts)) for k in range(parts)]


def strip_numbers(base, parts):
    """{(side, part, colour index): E number}: side 0 left, 1 right; part 0
    at the bottom. The left side's parts first, eight colours each."""
    out, n = {}, base
    for side in (0, 1):
        for part in range(parts):
            for c in range(len(STRIP_COLOURS)):
                out[(side, part, c)] = n
                n += 1
    return out


def _segment_event(pixels, level, lamp_on):
    red = green = blue = top = 0
    for pixel in pixels:
        r_addr, g_addr, b_addr = pixel.get("R"), pixel.get("G"), pixel.get("B")
        r = level(*r_addr) if r_addr is not None else 0
        g = level(*g_addr) if g_addr is not None else 0
        b_level = level(*b_addr) if b_addr is not None else 0
        red += r if r >= lamp_on else 0
        green += g if g >= lamp_on else 0
        blue += b_level if b_level >= lamp_on else 0
        top = max(top, r, g, b_level)
    mx = max(red, green, blue)
    ci = strip_colour([t * 255.0 / mx for t in (red, green, blue)])[0] if mx else None
    val = 0 if ci is None else max(17, int(round(top / 17.0)) * 17)
    return ci, val


def strip_events(base, parts, strips, level, lamp_on=1):
    """[(E number, value)] for every E event of the strips: in each part
    the colour it shows (the sum of its lit pixels) at its brightest
    pixel's level, every other colour 0. *level(node, channel)* reads one
    channel; a level under *lamp_on* is off. Brightness in 15 steps of 17,
    so a fading strip is not a stream of events DOF cannot show anyway."""
    if not base or not strips:
        return []
    colours = len(STRIP_COLOURS)
    out = []
    for side, pixels in enumerate(strips["sides"][:2]):
        for part, (a, b) in enumerate(_parts(len(pixels), parts)):
            ci, val = _segment_event(pixels[a:b], level, lamp_on)
            first = base + (side * parts + part) * colours
            for c in range(colours):
                out.append((first + c, val if c == ci else 0))
    return out


def summary_strip_events(base, strips, level, lamp_on=1):
    """[(E number, value)] for a single 8-colour combined zone (undercab, back, speaker, topper)."""
    if not base or not strips:
        return []
    pixels = [pixel for side in strips["sides"][:2] for pixel in side]
    ci, val = _segment_event(pixels, level, lamp_on)
    return [(base + c, val if c == ci else 0) for c in range(len(STRIP_COLOURS))]


def strip_lit(base, parts, events):
    """[(E number, "left red", value)] of the strip events lit in *events*
    (PAD-1603: the controller log names them, so a report says whether PAD
    sent the strips anything); "left p2 red" with parts, part 1 the bottom."""
    if not base:
        return []
    colours = len(STRIP_COLOURS)
    width = parts * colours
    out = []
    for n, v in events:
        if v and 0 <= n - base < 2 * width:
            side, offset = divmod(n - base, width)
            part, c = divmod(offset, colours)
            out.append((n, "%s%s %s" % (("left", "right")[side], "" if parts == 1 else " p%d" % (part + 1),
                                        STRIP_COLOURS[c][0]), v))
    return out


def single_strip_dof_line(base, *, addressable=True):
    """The DOF config text for one 8-colour single-segment zone (undercab, back, static RGB)."""
    if not base:
        return ""
    area = " AW100 AH100" if addressable else ""
    return "/".join("E%d %s%s NOBOOL" % (base + c, hexc, area) for c, (_name, hexc) in enumerate(STRIP_COLOURS))


def strip_dof_lines(base, parts, *, addressable=True):
    """The DOF config text for each side's strip toy, {"left", "right"}: an
    effect per part and colour, the part's place given as AT/AH (percent from
    the TOP, so the bottom part is the last), NOBOOL so the value is its
    brightness. A whole strip still names its area (AW100 AH100): DOF only
    plays an effect on an addressable strip when the line gives an area, so
    without one the strip stays dark (PAD-1603, Mike's cabinet). Pasted into the column of an addressable strip in the DOF
    Config Tool (or a directoutputconfig line). Empty with no base."""
    if not base:
        return {"left": "", "right": ""}
    nums = strip_numbers(base, parts)
    out = {}
    for side, key in ((0, "left"), (1, "right")):
        bits = []
        for part, (a, b) in enumerate(_parts(100, parts)):
            if not addressable and parts == 1:
                area = ""
            else:
                area = " AW100 AH100" if parts == 1 else " AT%d AH%d" % (100 - b, b - a)
            for c, (_name, hexc) in enumerate(STRIP_COLOURS):
                bits.append("E%d %s%s NOBOOL" % (nums[(side, part, c)], hexc, area))
        out[key] = "/".join(bits)
    return out


_STRIP_TOKEN_RE = re.compile(r"^E(\d+)\s+#FF0000(?:\s+(?:AW100 AH100|AT\d+ AH\d+))?\s+NOBOOL$", re.I)


def parse_strip_dof_cell(cell):
    """Return (start_e, parts) if *cell* is a Spike 2 strip DOF effect string, else None."""
    text = (cell or "").strip()
    if not text:
        return None
    tokens = text.split("/")
    colours = len(STRIP_COLOURS)
    if len(tokens) % colours != 0:
        return None
    parts = len(tokens) // colours
    if not 1 <= parts <= STRIP_PARTS_MAX:
        return None
    match = _STRIP_TOKEN_RE.match(tokens[0].strip())
    if not match:
        return None
    start_e = int(match.group(1))
    if start_e <= 0:
        return None
    normalized = "/".join(token.strip().upper() for token in tokens)
    for addressable in (True, False):
        expected = strip_dof_lines(start_e, parts, addressable=addressable)["left"]
        if normalized == expected.upper():
            return start_e, parts
        if not addressable and parts > 1:
            break
    return None


# --------------------------------------------------------------- backglass --

def _b2s_dirs():
    """B2S.Server's folder (where its own ScreenRes.txt is), as its COM
    registration names it; none off Windows or without B2S."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"B2S.Server\CLSID") as k:
            clsid = winreg.QueryValue(k, None)
        for view in ("CLSID", r"WOW6432Node\CLSID"):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, view + "\\" + clsid + r"\InprocServer32") as k:
                    code = winreg.QueryValueEx(k, "CodeBase")[0]
                return [os.path.dirname(code.replace("file:///", "").replace("/", "\\"))]
            except OSError:
                continue
    except OSError:
        pass
    return []


def screenres_source(tables_dir, b2s_dirs=None):
    """The ScreenRes.txt B2S would read for a table in *tables_dir*: the
    tables folder's own, else B2S.Server's; None when there is neither."""
    for d in [tables_dir] + list(_b2s_dirs() if b2s_dirs is None else b2s_dirs):
        p = os.path.join(d or "", "ScreenRes.txt")
        if d and os.path.isfile(p):
            return p
    return None


def parse_screenres(text):
    """The values of a ScreenRes.txt / .res as B2S.Server reads them
    (B2SScreen.ReadB2SSettingsFromFile: a line starting '#' is skipped,
    "@<x>" names the screen at that x), comment lines left out:
    playfield size, backglass size, screen, place, the DMD's size, place and
    flip; any past those (the background picture's) kept as they are."""
    vals = [ln.split("#")[0].strip() if not ln.strip().startswith("#") else None
            for ln in text.splitlines()]
    return [v for v in vals if v is not None and v != ""]


def res_values(base, monitor, mons):
    """ScreenRes values with the backglass filling *monitor* (padisplay's
    {"n", "x", "y", "w", "h"}): its screen given as "@<left x>", which B2S
    matches to the screen at that x, whatever Windows numbers it. *base* is
    the ScreenRes.txt's values, or None to start from the main screen as the
    playfield and no DMD."""
    main = next((m for m in mons if m.get("primary")), mons[0])
    vals = list(base or [])
    if len(vals) < 12:
        vals = [str(main["w"]), str(main["h"]), "0", "0", "1", "0", "0",
                "0", "0", "0", "0", "0"]
    vals[2], vals[3] = str(monitor["w"]), str(monitor["h"])
    # B2S's @x selector cannot distinguish vertically stacked screens.
    display_number = monitor.get("display_number")
    separate_x = sum(m["x"] == monitor["x"] for m in mons) == 1
    vals[4] = str(display_number) if not separate_x and display_number else "@%d" % monitor["x"]
    vals[5], vals[6] = "0", "0"
    return vals


def res_path(out_vpx):
    """B2S's table-specific ScreenRes: <table>.res beside the table."""
    return os.path.splitext(out_vpx)[0] + ".res"


#: the first line of a .res the kit wrote: one it did not write is the
#: person's own and is never touched
RES_MARK = "# written by PAD (Visual Pinball tab: Backglass screen)"


def write_res(out_vpx, kit, mons, b2s_dirs=None, game_name=None):
    """Write (or take back) <table>.res for a patched table, as the kit's
    cabinet settings say; hide or show the B2S DMD for *game_name* (the name
    B2S knows the table by, its ROM) in B2STableSettings.xml. Returns what
    was done, in words, for the log; a .res the person wrote is left alone."""
    c = settings(kit)
    path = res_path(out_vpx)
    said = []
    ours = os.path.exists(path) and _lines(path)[:1] == [RES_MARK]
    mon = next((m for m in mons if m["n"] == c["backglass"]), None) if c["backglass"] else None
    if mon is None:
        if ours:
            os.remove(path)
            said.append("backglass: back where B2S puts it (%s removed)" % os.path.basename(path))
    elif os.path.exists(path) and not ours:
        said.append("backglass: %s is your own; left as it is" % os.path.basename(path))
    else:
        src = screenres_source(os.path.dirname(os.path.abspath(out_vpx)), b2s_dirs)
        text = open(src, encoding="utf-8", errors="replace").read() if src else ""
        base = parse_screenres(text) if src else None
        vals = res_values(base, mon, mons)
        # B2S reads a "# V2" file's background lines differently: keep it one
        v2 = any(ln.replace(" ", "").startswith("#V2") for ln in text.splitlines())
        with open(path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(RES_MARK + "\n" + ("# V2\n" if v2 else "") + "\n".join(vals) + "\n")
        said.append("backglass: screen %d (%dx%d), %s" % (
            mon["n"], mon["w"], mon["h"], os.path.basename(path)))
    if game_name:
        changed = set_hide_b2s_dmd(os.path.dirname(os.path.abspath(out_vpx)), game_name, c["hide_dmd"])
        if changed:
            said.append("B2S DMD %s for %s" % ("hidden" if c["hide_dmd"] else "shown", game_name))
    return said


def set_hide_b2s_dmd(tables_dir, game_name, hide):
    """B2STableSettings.xml (B2S.Server's per-table settings, in the tables
    folder): the table's <HideB2SDMD>, 1 to hide B2S's own DMD window, 0 to
    show it. The file is made when there is none and only hiding asks for
    it; everything else in it is kept. True when the file changed."""
    path = os.path.join(tables_dir, "B2STableSettings.xml")
    if not re.match(r"^[A-Za-z_][\w.-]*$", game_name or ""):
        return False
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except FileNotFoundError:
        if not hide:
            return False
        root = ET.Element("B2STableSettings")
        tree = ET.ElementTree(root)
    except (ET.ParseError, OSError):
        return False                                    # never break the person's file
    table = root.find(game_name)
    if table is None:
        if not hide:
            return False
        table = ET.SubElement(root, game_name)
    node = table.find("HideB2SDMD")
    want = "1" if hide else "0"
    if node is not None and (node.text or "").strip() == want:
        return False
    if node is None:
        node = ET.SubElement(table, "HideB2SDMD")
    node.text = want
    tmp = path + ".tmp"
    tree.write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, path)
    return True


def set_b2s_plugins(tables_dir, enabled):
    """Set B2S.Server's per-session plugin switch without changing another file."""
    path = os.path.join(tables_dir, "B2STableSettings.xml")
    want = "1" if enabled else "0"
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except FileNotFoundError:
        root = ET.Element("B2STableSettings")
        tree = ET.ElementTree(root)
    except (ET.ParseError, OSError):
        return False
    node = root.find("ArePluginsOn")
    if node is not None and (node.text or "").strip() == want:
        return False
    if node is None:
        node = ET.SubElement(root, "ArePluginsOn")
    node.text = want
    tmp = path + ".tmp"
    try:
        tree.write(tmp, encoding="utf-8", xml_declaration=True)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return True


def b2s_plugins_on(tables_dir):
    """B2S.Server's per-session plugin switch in *tables_dir*: True or False,
    None when B2STableSettings.xml cannot be read or does not say."""
    try:
        node = ET.parse(os.path.join(tables_dir, "B2STableSettings.xml")).getroot().find("ArePluginsOn")
    except (ET.ParseError, OSError):
        return None
    text = (node.text or "").strip() if node is not None else ""
    return {"1": True, "0": False}.get(text)


def bulb_names(directb2s):
    """The named bulbs of a .directb2s, in its order, each once: what
    B2SSetIllumination can light. [] when the file cannot be read."""
    names = []
    try:
        for _, el in ET.iterparse(directb2s, events=("end",)):
            if el.tag == "Bulb":
                n = (el.get("Name") or "").strip()
                if n and n not in names:
                    names.append(n)
            el.clear()                                  # the pictures are large
    except (ET.ParseError, OSError):
        return []
    return names


def rom_name(out_vpx):
    """The name B2S knows a patched table by: the PadB2SName its script sets
    (the ROM's), else its cGameName. Read from the table's script; None when
    it cannot be read."""
    try:
        from play_spike2 import embedded_script

        script = embedded_script(out_vpx)
    except Exception:                                   # noqa: BLE001
        return None
    for rx in (
        r'(?:^|:)\s*PadB2SName\s*=\s*"([^"]+)"',
        r'(?:^|:)\s*(?:Const\s+)?cGameName\s*=\s*"([^"]+)"',
        r'(?:^|:)\s*(?:\w+\.)?B2SName\s*=\s*"([^"]+)"',
    ):
        mo = re.search(rx, script or "", re.I | re.M)
        if mo:
            return mo.group(1)
    return None
