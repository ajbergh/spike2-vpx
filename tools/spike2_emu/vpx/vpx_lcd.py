"""Place the native Stern LCD on the cabinet or desktop."""

from contextlib import contextmanager
from pathlib import Path
import sys

import padisplay
import padlaunch


def vr_target(board):
    """Keep VPX 10.8's screen capture entirely on one physical monitor."""
    setting = padisplay.load(Path(board) / "display.conf")
    monitors = padisplay.monitors()
    number = setting.get("monitor") if setting["mode"] != "free" else None
    screen = next((m for m in monitors if m["n"] == number), None)
    if not screen:
        screen = next((m for m in monitors if m.get("primary")), monitors[0])
    scale = min(1, screen["w"] * .9 / 1360, screen["h"] * .9 / 768)
    w, h = int(1360 * scale) // 2 * 2, int(768 * scale) // 2 * 2
    x = screen["x"] + (screen["w"] - w) // 2
    y = screen["y"] + (screen["h"] - h) // 2
    return x, y, x + w, y + h


@contextmanager
def capture_target(rect):
    """VPX finds Virtual DMD by title and captures the desktop at its bounds.

    Keep a black window under the topmost native LCD. Give it its own message
    pump so it stays responsive while the launcher waits for the engine.
    """
    import ctypes
    from concurrent.futures import Future
    from threading import Event, Thread
    import win32con
    import win32gui

    ready, stop = Future(), Event()
    dpi = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
    dpi.restype = ctypes.c_void_p
    dpi.argtypes = [ctypes.c_void_p]

    def run():
        try:
            dpi(-4)  # per-monitor aware, as in padisplay.monitors()
            x, y, right, bottom = rect
            hwnd = win32gui.CreateWindowEx(
                win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE, "STATIC", "Virtual DMD",
                win32con.WS_POPUP | win32con.WS_VISIBLE | win32con.SS_BLACKRECT,
                x, y, right - x, bottom - y, 0, 0, 0, None)
        except Exception as exc:
            ready.set_exception(exc)
            return
        ready.set_result(hwnd)
        try:
            while not stop.wait(.025):
                win32gui.PumpWaitingMessages()
        finally:
            win32gui.DestroyWindow(hwnd)

    thread = Thread(target=run, name="VPX VR capture", daemon=True)
    thread.start()
    previous = dpi(-4)  # place_display must use the same physical coordinates
    try:
        yield ready.result(timeout=5)
    finally:
        dpi(previous)
        stop.set()
        thread.join(timeout=2)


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
