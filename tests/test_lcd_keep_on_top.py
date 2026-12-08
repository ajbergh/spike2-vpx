"""Regression tests for overlap-aware separate LCD window z-order keeping."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX_DIR = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX_DIR) not in sys.path:
    sys.path.insert(0, str(VPX_DIR))

import padcontroller as pc  # noqa: E402


def test_keep_on_top_raises_only_when_overlapping_and_not_dragging(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows z-order")
    monkeypatch.setattr(pc, "log", lambda _s: None)
    kit = {}
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: kit)
    lcd_hwnd = [104]
    monkeypatch.setattr(pc, "find_lcd_window", lambda: lcd_hwnd[0])
    monkeypatch.setattr(pc, "find_player_window", lambda: 0)
    top = [True]
    over = [True]
    overlap = [True]
    monkeypatch.setattr(pc, "is_topmost", lambda _h: top[0])
    monkeypatch.setattr(pc, "window_above", lambda a, h: a == 7 and over[0])
    monkeypatch.setattr(pc, "windows_overlap", lambda _a, _b: overlap[0])
    held = [False]
    monkeypatch.setattr(pc, "mouse_held", lambda: held[0])
    raised = []
    monkeypatch.setattr(pc, "raise_window", lambda h, on=True: raised.append((h, on)))

    def run(**kw):
        b = pc.Bridge()
        b.external_start = "native engine"
        b.player_hwnd = 7
        for k, v in kw.items():
            setattr(b, k, v)
        del raised[:]
        b._keep_on_top()
        return list(raised)

    assert run() == [(104, True)]                   # player jumped above overlapping LCD
    over[0] = False
    assert run() == []                              # already above player
    top[0] = False
    assert run() == [(104, True)]                   # lost topmost style: restore it
    top[0] = True
    over[0] = True
    overlap[0] = False
    assert run() == []                              # LCD on another monitor: leave alone
    overlap[0] = True
    held[0] = True
    assert run() == []                              # mouse drag in progress: hands off
    held[0] = False
    assert run(launch=None, external_start="") == []  # not started by bridge
    kit["lcd"] = {"topmost": False}
    assert run() == []                              # topmost explicitly off
    kit["lcd"] = {}
    lcd_hwnd[0] = 0
    assert run() == []                              # VPX 10.9 headless (no separate LCD window)


def test_keep_on_top_backs_off_when_player_keeps_covering_lcd(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows z-order")
    logs = []
    monkeypatch.setattr(pc, "log", logs.append)
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(pc, "find_lcd_window", lambda: 104)
    monkeypatch.setattr(pc, "find_player_window", lambda: 0)
    monkeypatch.setattr(pc, "is_topmost", lambda _h: True)
    monkeypatch.setattr(pc, "window_above", lambda _a, _h: True)
    overlap = [False]
    monkeypatch.setattr(pc, "windows_overlap", lambda _a, _b: overlap[0])
    raised = []
    monkeypatch.setattr(pc, "raise_window", lambda h, on=True: raised.append(h))
    monkeypatch.setattr(pc, "mouse_held", lambda: False)
    clock = [100.0]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])

    b = pc.Bridge()
    b.launch, b.player_hwnd = object(), 7

    def ticks(n):
        for _ in range(n):
            b._keep_on_top()
            clock[0] += 0.25

    ticks(8)
    assert raised == [] and logs == []
    overlap[0] = True
    ticks(40)
    assert len(raised) == pc.Bridge.TOP_TRIES
    assert [x for x in logs if "back on top" in x] == ["lcd window back on top of the table"]
    assert [x for x in logs if "keeps covering" in x] == [
        "lcd window: Visual Pinball keeps covering it, so it is raised again only every %d s"
        % pc.Bridge.TOP_PAUSE_S
    ]
    clock[0] += pc.Bridge.TOP_PAUSE_S
    ticks(1)
    assert len(raised) == pc.Bridge.TOP_TRIES + 1
    monkeypatch.setattr(pc, "window_above", lambda _a, _h: False)
    ticks(4)
    assert len(raised) == pc.Bridge.TOP_TRIES + 1 and "lcd" not in b._top_fight


def test_keep_player_front_triggers_keep_on_top(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows z-order")
    b = pc.Bridge()
    b.player_hwnd = 7
    b.external_start = "native engine"
    calls = []
    monkeypatch.setattr(pc, "log", lambda _s: None)
    monkeypatch.setattr(pc, "window_pid", lambda _fg: 1234)
    monkeypatch.setattr(pc, "hand_foreground", lambda _hwnd, _fg: True)
    monkeypatch.setattr(b, "_hand_back_from", lambda _fg, _title, _pid=0: True)
    monkeypatch.setattr(b, "_handed_back", lambda _fg, _title, _ok: None)
    monkeypatch.setattr(b, "_keep_on_top", lambda: calls.append(1))

    import ctypes
    user32 = ctypes.windll.user32
    with patch.object(user32, "GetForegroundWindow", return_value=99), \
            patch.object(user32, "GetWindowTextW", return_value=0):
        b._keep_player_front()
    assert calls == [1]


def test_windows_overlap_handles_multi_monitor_and_unknown_rects():
    if sys.platform != "win32":
        pytest.skip("Windows RECT")
    import ctypes

    rects = {1: (0, 0, 1920, 1080), 2: (1920, 0, 3840, 1080), 3: (100, 100, 500, 325)}

    def fake_get_rect(hwnd_ptr, rect_ptr):
        hwnd = hwnd_ptr.value if hasattr(hwnd_ptr, "value") else int(hwnd_ptr)
        if hwnd not in rects:
            return 0
        l, t, r, b = rects[hwnd]
        rect = ctypes.cast(rect_ptr, ctypes.POINTER(ctypes.wintypes.RECT)).contents
        rect.left, rect.top, rect.right, rect.bottom = l, t, r, b
        return 1

    with patch.object(ctypes.windll.user32, "GetWindowRect", side_effect=fake_get_rect):
        assert pc.windows_overlap(1, 3) is True
        assert pc.windows_overlap(1, 2) is False
        assert pc.windows_overlap(1, 999) is True

