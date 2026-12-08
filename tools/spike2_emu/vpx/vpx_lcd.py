"""Place the native Stern LCD on the cabinet or desktop."""

from pathlib import Path
import sys

import padisplay
import padlaunch


def placement_target(board=None):
    if sys.platform != "win32":
        return None
    setting = padisplay.load(Path(board or padlaunch.BOARD) / "display.conf")
    if setting["mode"] not in ("fullscreen", "region"):
        return None
    monitor = next((screen for screen in padisplay.monitors() if screen["n"] == setting["monitor"]), None)
    if monitor:
        x, y, width, height = (monitor[key] for key in ("x", "y", "w", "h"))
        if setting["mode"] == "region":
            if not all(key in setting for key in ("rx", "ry", "w", "h")):
                return None
            x += setting["rx"]
            y += setting["ry"]
            width, height = setting["w"], setting["h"]
        return x, y, x + width, y + height
    return None


def legacy_native_target(board=None):
    """Place the native LCD on the cabinet display or in a desktop corner."""
    target = placement_target(board)
    if target:
        return target
    setting = padisplay.load(Path(board or padlaunch.BOARD) / "display.conf")
    monitors = padisplay.monitors()
    if setting["mode"] == "window":
        monitor = next((m for m in monitors if m["n"] == setting["monitor"]), None)
        if monitor and all(key in setting for key in ("rx", "ry", "w", "h")):
            x, y = monitor["x"] + setting["rx"], monitor["y"] + setting["ry"]
            return x, y, x + setting["w"], y + setting["h"]
    playfield = padlaunch.kit_load().get("player") or {}
    monitor = next((m for m in monitors if m["n"] == playfield.get("monitor")), monitors[0])
    width = max(1, min(480, monitor["w"] // 3, monitor["h"] * 16 // 27))
    height = max(1, width * 9 // 16)
    right, top = monitor["x"] + monitor["w"] - 16, monitor["y"] + 16
    return right - width, top, right, top + height
