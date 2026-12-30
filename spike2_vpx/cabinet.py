"""Validate the cabinet's screen assignments: the Stern LCD and the B2S backglass."""

import os
from pathlib import Path
import sys

ROLES = {"lcd": "Stern LCD", "backglass": "B2S backglass"}
DEFAULTS = {"lcd": "Automatic (spare screen)", "backglass": "B2S default"}
# The screen an earlier release gave the playfield. Automatic must not cover it.
RESERVED = ("playfield",)
# The first line of a .res this app wrote, now or in an earlier release. Any other
# .res is the player's own and is never touched.
RES_MARK = "# written by SPIKE 2 VPX (Cabinet: B2S backglass)"
OLD_RES_MARKS = ("# written by PAD (Visual Pinball tab: Backglass screen)",)
WINDOWED_LCD = "windowed"
LCD_RECT = "lcd_rect"
EMBED_RECT = "vpmu_embedded_rect"
LCD_RECT_FIELDS = {"rx": "X offset", "ry": "Y offset", "w": "Width", "h": "Height"}


def parse_screenres(text):
    """The values of a ScreenRes.txt / .res as B2S.Server reads them: lines
    starting '#' are skipped and trailing comments removed."""
    values = [line.split("#")[0].strip() for line in text.splitlines() if not line.strip().startswith("#")]
    return [value for value in values if value]


def screen_key(monitor):
    return monitor.get("device") or "{x},{y}:{w}x{h}".format(**monitor)


def screen_name(monitor):
    number = monitor["n"]
    native = monitor.get("display_number")
    return f"Screen {number} (Windows {native})" if native and native != number else f"Screen {number}"


def lcd_rectangle(rect):
    try:
        if not isinstance(rect, dict) or set(rect) != LCD_RECT_FIELDS.keys():
            raise ValueError
        if any(type(value) not in (int, str) for value in rect.values()):
            raise ValueError
        pixels = {key: int(value) for key, value in rect.items()}
    except ValueError:
        raise ValueError("Enter whole pixel values for the Stern LCD width, height and offsets.") from None
    if not 160 <= pixels["w"] <= 16384 or not 120 <= pixels["h"] <= 16384:
        raise ValueError("Set the Stern LCD width from 160 to 16384 and height from 120 to 16384 pixels.")
    if pixels["rx"] < 0 or pixels["ry"] < 0:
        raise ValueError("Set Stern LCD offsets to zero or more pixels from the screen's top-left corner.")
    return pixels


def lcd_bounds(lcd, rect):
    pixels = lcd_rectangle(rect)
    if lcd is None:
        raise ValueError("Choose a Stern LCD screen for the borderless region.")
    rx, ry, width, height = (pixels[key] for key in LCD_RECT_FIELDS)
    if rx + width > lcd["w"] or ry + height > lcd["h"]:
        raise ValueError(f"The Stern LCD region must fit inside {screen_name(lcd)} ({lcd['w']} × {lcd['h']}).")
    return {**lcd, "x": lcd["x"] + rx, "y": lcd["y"] + ry, "w": width, "h": height}


def screenres_backglass(selector, monitors):
    ordered = sorted(monitors, key=lambda screen: screen["x"])
    try:
        if selector.startswith("="):
            index = int(selector[1:])
            left = ordered[index - 1]["x"] if 1 <= index <= len(ordered) else None
            matches = [screen for screen in ordered if screen["x"] == left]
        elif selector.startswith("@"):
            left = int(selector[1:])
            matches = [screen for screen in ordered if screen["x"] == left]
        else:
            number = int(selector.upper().removeprefix(r"\\.\DISPLAY"))
            matches = [screen for screen in ordered if screen.get("display_number") == number]
    except ValueError:
        matches = []
    if len(matches) != 1:
        raise ValueError("The ScreenRes backglass screen is missing or ambiguous. "
                         "Use its Windows display number in the file.")
    return matches[0]


def import_screenres(path, monitors):
    values = parse_screenres(Path(path).read_text(encoding="utf-8-sig", errors="replace"))
    if len(values) < 12:
        raise ValueError("Choose a ScreenRes file with DMD width, height and offsets.")
    backglass = screenres_backglass(values[4], monitors)

    def pixels(value, extent):
        return round(float(value[:-1]) * extent / 100) if value.endswith("%") else int(value)

    bw, bh = backglass["w"], backglass["h"]
    try:
        bx, by, width, height, dx, dy = (pixels(value, extent)
                                         for value, extent in zip(values[5:11], (bw, bh) * 3))
    except (ValueError, OverflowError):
        raise ValueError("The ScreenRes backglass offsets or DMD coordinates are invalid.") from None
    if width <= 0 or height <= 0:
        raise ValueError("The ScreenRes file has no explicit DMD size. Set its size or enter the LCD region manually.")

    # B2S places the DMD relative to the configured backglass window.
    x, y = backglass["x"] + bx + dx, backglass["y"] + by + dy
    screen = next((m for m in monitors if m["x"] <= x <= m["x"] + m["w"] - width
                   and m["y"] <= y <= m["y"] + m["h"] - height), None)
    if screen is None:
        raise ValueError("The ScreenRes DMD rectangle does not fit inside any connected screen.")
    rect = lcd_rectangle({"rx": x - screen["x"], "ry": y - screen["y"], "w": width, "h": height})
    return {"lcd": screen_key(screen), LCD_RECT: rect}


def b2s_dirs():
    """B2S.Server's folder, where its own ScreenRes.txt is, from its COM registration."""
    if sys.platform != "win32":
        return []
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"B2S.Server\CLSID") as key:
            clsid = winreg.QueryValue(key, None)
        for view in ("CLSID", r"WOW6432Node\CLSID"):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, view + "\\" + clsid + r"\InprocServer32") as key:
                    code = winreg.QueryValueEx(key, "CodeBase")[0]
                return [os.path.dirname(code.replace("file:///", "").replace("/", "\\"))]
            except OSError:
                continue
    except OSError:
        pass
    return []


def backglass_screen(layout, monitors):
    """The screen chosen for the B2S backglass, or None to leave B2S in charge."""
    key = layout.get("backglass")
    if not key:
        return None
    screen = next((monitor for monitor in monitors if screen_key(monitor) == key), None)
    if screen is None:
        raise ValueError(f"The saved {ROLES['backglass']} screen is disconnected. Reconnect it or update Settings.")
    if not screen.get("display_number") and sum(m["x"] == screen["x"] for m in monitors) > 1:
        raise ValueError("B2S needs a unique horizontal position for the backglass screen. "
                         "Move it sideways in Windows Display settings or use B2S default.")
    return screen


def own_res(data):
    """Whether these .res bytes were written by this app."""
    first = data.decode("utf-8-sig", errors="replace").splitlines()[:1]
    return bool(first) and first[0] in (RES_MARK, *OLD_RES_MARKS)


def backglass_res(table, screen, monitors, folders=None):
    """The table's .res: the backglass filling the chosen screen, everything else
    taken from the ScreenRes.txt B2S would otherwise read for this table."""
    folders = [Path(table).parent, *map(Path, b2s_dirs() if folders is None else folders)]
    source = next((folder / "ScreenRes.txt" for folder in folders if (folder / "ScreenRes.txt").is_file()), None)
    text = source.read_text(encoding="utf-8-sig", errors="replace") if source else ""
    values = parse_screenres(text)
    if len(values) < 12:
        main = next((monitor for monitor in monitors if monitor.get("primary")), monitors[0])
        values = [str(main["w"]), str(main["h"]), "0", "0", "1", "0", "0", "0", "0", "0", "0", "0"]
    values[2], values[3] = str(screen["w"]), str(screen["h"])
    # "@<left x>" cannot tell vertically stacked screens apart.
    number = screen.get("display_number")
    alone = sum(monitor["x"] == screen["x"] for monitor in monitors) == 1
    values[4] = str(number) if not alone and number else f"@{screen['x']}"
    values[5] = values[6] = "0"
    # B2S reads the background lines of a "# V2" file differently, so keep it one.
    v2 = any(line.replace(" ", "").startswith("#V2") for line in text.splitlines())
    return ("\r\n".join([RES_MARK, *(["# V2"] if v2 else []), *values]) + "\r\n").encode("utf-8")


def current_choices(layout):
    """A saved layout without values that only an earlier release used."""
    if not isinstance(layout, dict) or layout.get("backglass") != "disabled":
        return layout
    return {role: value for role, value in layout.items() if role != "backglass"}


def resolve(layout, monitors, *, require_backglass=True):
    """The screen for each role. Launches pass require_backglass=False: a missing
    backglass screen then only matters to a table that has a backglass."""
    screens = {screen_key(monitor): monitor for monitor in monitors}
    roles = {}
    key = layout.get("lcd")
    if key and key != WINDOWED_LCD:
        if key not in screens:
            raise ValueError(f"The saved {ROLES['lcd']} screen is disconnected. Reconnect it or update Settings.")
        roles["lcd"] = screens[key]
    elif not key:
        reserved = {layout.get(role) for role in (*RESERVED, "backglass")}
        spare = next((monitor for monitor in monitors
                      if not monitor["primary"] and screen_key(monitor) not in reserved), None)
        if spare:
            roles["lcd"] = spare
    try:
        backglass = backglass_screen(layout, monitors)
    except ValueError:
        if require_backglass:
            raise
        backglass = None
    if backglass:
        lcd = roles.get("lcd")
        if lcd and screen_key(lcd) == screen_key(backglass) and LCD_RECT not in layout:
            raise ValueError("A fullscreen Stern LCD would cover the backglass. "
                             "Choose another screen or use a borderless region.")
        roles["backglass"] = backglass
    if LCD_RECT in layout:
        lcd_bounds(roles.get("lcd"), layout[LCD_RECT])
    return roles


def saved_layout(settings, monitors):
    layout = settings.get("cabinet_layout")
    if isinstance(layout, dict):
        result = {}
        for role, value in current_choices(layout).items():
            if role in (*ROLES, *RESERVED) and isinstance(value, str):
                result[role] = value
            elif role in (LCD_RECT, EMBED_RECT) and isinstance(value, dict):
                try:
                    result[role] = lcd_rectangle(value)
                except ValueError:
                    continue
        return result
    # Preserve the LCD-only setting from previous app versions.
    legacy = settings.get("lcd_monitor")
    if legacy:
        return {"lcd": next((screen_key(m) for m in monitors if m["n"] == legacy),
                            f"previous monitor {legacy}")}
    if legacy == 0:
        return {"lcd": WINDOWED_LCD}
    return {}
