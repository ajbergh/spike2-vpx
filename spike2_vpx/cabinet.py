"""Validate the Stern LCD screen assignment used for VPMU display files."""

from pathlib import Path

ROLES = {"lcd": "Stern LCD"}
DEFAULTS = {"lcd": "Automatic (spare screen)"}
# Screens an earlier release gave the playfield and backglass. Automatic must not cover them.
RESERVED = ("playfield", "backglass")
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


def resolve(layout, monitors):
    screens = {screen_key(monitor): monitor for monitor in monitors}
    roles = {}
    key = layout.get("lcd")
    if key and key != WINDOWED_LCD:
        if key not in screens:
            raise ValueError(f"The saved {ROLES['lcd']} screen is disconnected. Reconnect it or update Settings.")
        roles["lcd"] = screens[key]
    elif not key:
        reserved = {layout.get(role) for role in RESERVED}
        spare = next((monitor for monitor in monitors
                      if not monitor["primary"] and screen_key(monitor) not in reserved), None)
        if spare:
            roles["lcd"] = spare
    if LCD_RECT in layout:
        lcd_bounds(roles.get("lcd"), layout[LCD_RECT])
    return roles


def saved_layout(settings, monitors):
    layout = settings.get("cabinet_layout")
    if isinstance(layout, dict):
        return {role: value for role, value in layout.items()
                if (role in (*ROLES, *RESERVED) and isinstance(value, str))
                or (role in (LCD_RECT, EMBED_RECT) and isinstance(value, dict))}
    # Preserve the LCD-only setting from previous app versions.
    legacy = settings.get("lcd_monitor")
    if legacy:
        return {"lcd": next((screen_key(m) for m in monitors if m["n"] == legacy),
                            f"previous monitor {legacy}")}
    if legacy == 0:
        return {"lcd": WINDOWED_LCD}
    return {}
