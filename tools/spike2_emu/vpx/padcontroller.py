#!/usr/bin/env python3
"""padcontroller.py - Spike2Vpx.Controller: the Spike 2 emulator as a Visual
Pinball controller, in the shape of VPinMAME.Controller. (Pinball Asset
Decryptor calls its copy PAD.Controller; controller_id.py says why this one
has its own name.)

    python padcontroller.py --register      once, as the user (HKCU; no admin)
    python padcontroller.py --unregister
    python padcontroller.py --status        is a run up, what the map says
    python padcontroller.py --selftest      drive it through COM from Python

A VPX table script does `Set Controller = CreateObject("Spike2Vpx.Controller")`
(PADSPIKE2.vbs does it inside LoadVPM) and core.vbs then talks to it exactly
as it talks to VPinMAME: `Controller.Switch(n) = 1` when a ball closes a
switch, `Controller.ChangedSolenoids` and `Controller.ChangedLamps` every
timer tick for what the game did, `Controller.Solenoid(n)` from cvpmMagnet,
`Run`/`Stop`/`Pause` around the session.

The Windows-native runtime exposes shared lamp, coil and switch blocks.
The controller attaches to the session that owns the VPX player.

NUMBERING, shared with PADSPIKE2.vbs and the .vpxmap.json files:

    switch   1000 + <Spike 2 switch id>          switch_list.txt `id`
    solenoid 1000 + <node> * 16 + <coil index>   device_xy coil (group->node)
    lamp     1000 + <node> * 100 + <LED index>   led_io.txt

A number below 1000 is a table's ORIGINAL number and goes through the map
(`switch_rewrite`, `solenoids`, `lamps`), so a table can be driven with its
script left on its old numbering while the map is being built.

    service  9000 + <node 0 bit>                 SERVICE below

The coin door's four service buttons sit on the same wire on every Spike 2
machine (node 0, bits 8-11) but under a different switch id per title
(Godzilla's 28 is Batman's Service Select), so a table names the button and
this resolves it through the run's switch_list.txt (PAD-882).

WHICH MAP: `Controller.GameName` names the title (`godzilla_le`), and
`<title>.vpxmap.json` beside this file is loaded on `Run`. No map = the
1000+ convention alone, which is enough to start.

COM. One out-of-process server (pythonw.exe, LocalServer32 under HKCU):
Visual Pinball is 64-bit and this Python need not be. Generated scripts can
batch state and switch calls to reduce synchronous COM round trips. DynamicPolicy
answers every name, so a VPinMAME member this does not model (DIP, NVRAM,
the DMD) is a no-op rather than a script error - the table scripts wrap
those in On Error Resume Next anyway.
"""
import atexit
from collections import OrderedDict, deque
import json
import os
from pathlib import Path
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.dirname(HERE)
APP = os.path.dirname(os.path.dirname(RIG))
for _p in (RIG, APP):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import coilmap    # noqa: E402  offsets into padled, the drive decoder
import padsw      # noqa: E402  offsets into padsw
import padlaunch  # noqa: E402
import padcabinet  # noqa: E402
import native_dof_extra_toys  # noqa: E402
try:
    from spike2_vpx import dof_config, dof_migration, native_dof_overlay  # noqa: E402
except ImportError:
    dof_config = None
    dof_migration = None
    native_dof_overlay = None

try:
    import pythoncom
    import winerror
    from win32com.server import policy as _policy, register as _reg, util as _util
    from win32com.server.exception import COMException
except ImportError:            # a Linux test run; the COM half is Windows only
    pythoncom = None


def _anything():
    """A COM object that takes any property (Games(...).Settings.Value(...))."""
    return _util.wrap(_Anything(), usePolicy=_policy.DynamicPolicy)

from controller_id import CLSID, PROGID  # noqa: E402
VERSION = "03060000"            # what core.vbs compares; modulated solenoids off

POLL_S = 0.008                  # Default interval for a file-backed poll
READ_N = max(coilmap.HI_READ, coilmap.MAG_MODE_READ)   # one read takes every plane
COIL_COUNT = coilmap.NODES * coilmap.COIL_N
COIL_UNTIL = struct.Struct("<%dI" % COIL_COUNT)
COIL_TICKS = struct.Struct("<%dH" % COIL_COUNT)
LAMP_ON = int(os.environ.get("PAD_VPX_LAMP_ON", "1"))   # LED level that is "lit"
SPEAKER_EXPRESSION_BRIGHTNESS_PERCENT = 25  # Relative to the ROM level, speakers only.
MIN_PULSE_MS = 40               # a coil pulse shorter than a poll still shows
FRONT_WATCH_S = 300             # how long after Run a started run's windows are watched
FRONT_SETTLE_S = 10.0           # after the game is up, its windows' grabs are still undone (PAD-949)
FRONT_TRIES = 10                # hand-backs Windows refused before a window is left alone
#: the coin door's service buttons by number: {number: (node, bit)}
SERVICE = {9008: (0, 8),        # Service Select
           9009: (0, 9),        # Service Plus
           9010: (0, 10),       # Service Minus
           9011: (0, 11)}       # Service Back
#: PAD-952: a map's cabinet can name the coin door's buttons itself (a
SERVICE_KEYS = {9008: "service_select", 9009: "service_plus", 9010: "service_minus",
                9011: "service_back"}
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

DISPATCH_METHOD, DISPATCH_PROPERTYGET, DISPATCH_PROPERTYPUT = 1, 2, 4

LOG = padlaunch.LOG


# The log is written by one daemon thread, never by the caller: set_switch
# logs every flipper press inside Visual Pinball's synchronous COM call (its
# main thread) and _sol_set logs holding the bridge lock, so an open+append
# there put file I/O in the flipper's path. Lines are queued and written in
# batches; whatever is still queued at exit is flushed by atexit.
_LOGQ = queue.Queue()
_LOG_THREAD = None
_LOG_START = threading.Lock()


def _log_write(lines):
    try:
        try:
            output = open(LOG, "a", encoding="utf-8")
        except FileNotFoundError:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            output = open(LOG, "a", encoding="utf-8")
        with output:
            output.write("".join(lines))
    except OSError:
        pass


def _log_drain():
    lines = []
    try:
        while True:
            lines.append(_LOGQ.get_nowait())
    except queue.Empty:
        pass
    return lines


def _log_writer():
    while True:
        lines = [_LOGQ.get()] + _log_drain()
        _log_write(lines)


def _log_flush():
    lines = _log_drain()
    if lines:
        _log_write(lines)


atexit.register(_log_flush)


def log(msg):
    global _LOG_THREAD
    _LOGQ.put("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    if _LOG_THREAD is None:
        with _LOG_START:
            if _LOG_THREAD is None:
                _LOG_THREAD = threading.Thread(target=_log_writer, daemon=True, name="padlog")
                _LOG_THREAD.start()


# ---------------------------------------------------------------- the map --

#: where the user's own maps go (vpxgen.py writes a generated table's there)
USER_MAPS = padlaunch.USER_MAPS

#: the game's LCD is 16:9 (1360x768 on Spike 2)
LCD_ASPECT = 16.0 / 9.0


def lcd_rect(setting, mons, aspect=LCD_ASPECT):
    """(x, y, w, h) for the LCD window: the kit's `lcd` setting against the
    monitors [(left, top, right, bottom), ...] (the first is the main one).
    A `monitor` n (1-based) fills that screen; `x y w h` is taken as is;
    otherwise the upper middle of the main screen, 40% of its width."""
    setting = setting or {}
    if not mons:
        mons = [(0, 0, 1920, 1080)]
    if all(k in setting for k in ("x", "y", "w", "h")):
        return int(setting["x"]), int(setting["y"]), int(setting["w"]), int(setting["h"])
    n = setting.get("monitor")
    if n and 1 <= int(n) <= len(mons):
        l, t, r, b = mons[int(n) - 1]
        return l, t, r - l, b - t
    l, t, r, b = mons[0]
    w = int((r - l) * 0.4)
    h = int(w / aspect)
    return l + ((r - l) - w) // 2, t, w, h


def monitors():
    """Physical rectangles in the same order as Cabinet settings."""
    import padisplay

    return [(m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]) for m in padisplay.monitors()]


def find_lcd_window():
    """Find the native engine's LCD window for the loading overlay."""
    import ctypes
    user = ctypes.windll.user32
    found = []
    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def one(hwnd, _):
        if user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if is_lcd_window(title.value):
                found.append(hwnd)
                return False
        return True

    user.EnumWindows(callback(one), 0)
    return found[0] if found else 0


def window_pid(hwnd):
    import ctypes
    pid = ctypes.c_ulong(0)
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return pid.value


def hand_foreground(hwnd, fg):
    """The foreground to `hwnd`, from the window `fg` that has it, with
    the input of fg's thread attached (Windows lets a thread that shares
    the foreground's input take it). True only when hwnd is in front after:
    SetForegroundWindow says yes when it only flashed the taskbar button."""
    import ctypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    fg_tid = u.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)
    me = k.GetCurrentThreadId()
    attached = bool(fg_tid) and fg_tid != me and u.AttachThreadInput(me, fg_tid, True)
    try:
        u.ShowWindow(ctypes.c_void_p(hwnd), 9)              # SW_RESTORE, if it was minimised
        u.SetForegroundWindow(ctypes.c_void_p(hwnd))
        u.BringWindowToTop(ctypes.c_void_p(hwnd))
    finally:
        if attached:
            u.AttachThreadInput(me, fg_tid, False)
    return u.GetForegroundWindow() == hwnd


#: B2S.Server's own windows, by how B2SScreen.vb titles them: the backglass
#: ("B2S Backglass" / "B2S Backglass Server") and its DMD ("B2S DMD")
B2S_TITLES = ("B2S Backglass", "B2S DMD")


def b2s_window(title):
    """Whether a window is the backglass's (PAD-893)."""
    return title.startswith(B2S_TITLES)


#: Visual Pinball's player window by its title: on the desktop, and VPX 10.9's
#: in VR, where the headset shows the playfield and this window mirrors it.
#: Without the VR one, the LCD window keeps the focus it takes there and
#: NativeRig discovery cannot match tables without GetPlayerHWnd.
PLAYER_TITLES = ("Visual Pinball Player", "Visual Pinball Desktop Display")
VR_PLAYER_TITLE = "Visual Pinball Desktop Display"
NATIVE_LCD_TITLE = "SPIKE 2 VPX - LCD"


def is_player_title(title):
    return title.startswith(PLAYER_TITLES)


def is_vr_player_title(title):
    return title.startswith(VR_PLAYER_TITLE)


def is_lcd_window(title):
    return title.startswith(NATIVE_LCD_TITLE)


def find_player_window(*, unique=False):
    """Visual Pinball's playfield: the visible top-level player window
    (PLAYER_TITLES), as B2S.Server finds it - for a table that ran the
    controller without GetPlayerHWnd."""
    import ctypes
    u = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        if u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            if is_player_title(buf.value):
                found.append(h)
        return True
    u.EnumWindows(proc(cb), 0)
    return found[0] if found and (not unique or len(found) == 1) else 0


def kit_window_in_front():
    """Whether the foreground window is one of the kit's run's own."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        u = ctypes.windll.user32
        fg = u.GetForegroundWindow()
        if not fg:
            return False
        buf = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(fg, buf, 256)
        return is_lcd_window(buf.value)
    except Exception:                                       # noqa: BLE001
        return False


def windows_overlap(a, b):
    """Whether two windows' rectangles share any of the screen (one on
    another monitor hides nothing of the other, whatever the z-order)."""
    import ctypes
    import ctypes.wintypes as wt
    ra, rb = wt.RECT(), wt.RECT()
    u = ctypes.windll.user32
    if not (u.GetWindowRect(ctypes.c_void_p(a), ctypes.byref(ra))
            and u.GetWindowRect(ctypes.c_void_p(b), ctypes.byref(rb))):
        return True                       # unknown: treat as covering
    return ra.left < rb.right and rb.left < ra.right and ra.top < rb.bottom and rb.top < ra.bottom


def is_topmost(hwnd):
    """Whether a window has the WS_EX_TOPMOST extended style."""
    import ctypes
    return bool(ctypes.windll.user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20) & 0x8)


def window_above(a, b):
    """Whether window `a` is above window `b` in the z-order: `a` is met
    walking up from `b` (GW_HWNDPREV)."""
    import ctypes
    u = ctypes.windll.user32
    u.GetWindow.restype = ctypes.c_void_p
    h = b
    for _ in range(4096):
        h = u.GetWindow(ctypes.c_void_p(h), 3)
        if not h:
            return False
        if h == a:
            return True
    return False


def mouse_held():
    """Whether a mouse button (left, right, middle) is down right now."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        u = ctypes.windll.user32
        return any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))
    except Exception:                                       # noqa: BLE001
        return False


def dpi_aware():
    """Use physical coordinates for Windows display placement."""
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:                                       # noqa: BLE001
        pass


def place_window(hwnd, rect, topmost=True):
    import ctypes
    u = ctypes.windll.user32
    x, y, w, h = rect
    HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
    SWP_SHOWWINDOW, SWP_NOACTIVATE = 0x0040, 0x0010
    u.ShowWindow(hwnd, 9)                                   # SW_RESTORE
    u.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(HWND_TOPMOST if topmost else HWND_NOTOPMOST),
                   x, y, w, h, SWP_SHOWWINDOW | SWP_NOACTIVATE)
    return window_rect(hwnd)


def raise_window(hwnd, topmost=True):
    """Change window z-order without moving or activating it."""
    import ctypes
    HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
    ctypes.windll.user32.SetWindowPos(
        ctypes.c_void_p(hwnd), ctypes.c_void_p(HWND_TOPMOST if topmost else HWND_NOTOPMOST),
        0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)


def window_rect(hwnd):
    import ctypes
    r = (ctypes.c_long * 4)()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), r)
    return r[0], r[1], r[2] - r[0], r[3] - r[1]


def keep_proportions(before, now, aspect):
    """The playfield picture's size after a resize, in the table's own
    proportions (PAD-845): the side the user dragged wins. A side edge
    changes the width, so the height follows; a top or bottom edge only the
    height, so the width follows (keeping the width put a bottom-edge drag
    straight back); a corner, whichever changed more."""
    cw, ch = now
    if before and before[0] and before[1]:
        dw, dh = abs(cw - before[0]) / float(before[0]), abs(ch - before[1]) / float(before[1])
        if dh > dw:
            return int(round(ch / aspect)), ch
    return cw, int(round(cw * aspect))


def fit_on_monitor(rect, aspect, mons):
    """The saved playfield place, made to fit its monitor (PAD-851). The
    place is saved as a WIDTH, the height following each table's own
    proportions, so a width filled by a wide table (Iron Maiden, 2881) made
    a tall one (JAWS) 4322 high on a 2160 screen, half of it off the
    bottom. Scaled down to the monitor the window's middle is on (the main
    one when none), in proportion, and moved inside it."""
    x, y, w, h = rect
    if not mons:
        return rect
    cx, cy = x + w // 2, y + h // 2
    m = next((m for m in mons if m[0] <= cx < m[2] and m[1] <= cy < m[3]),
             next((m for m in mons if m[0] <= x < m[2] and m[1] <= y < m[3]), mons[0]))
    mw, mh = m[2] - m[0], m[3] - m[1]
    if w > mw or h > mh:
        w = min(mw, int(mh / aspect))
        h = int(round(w * aspect))
    x = min(max(x, m[0]), m[2] - w)
    y = min(max(y, m[1]), m[3] - h)
    return x, y, w, h


def fill_monitor(win, client, mon):
    """The largest window on monitor `mon` (left, top, right, bottom) whose
    picture keeps its proportions, centred: the maximize box or a title-bar
    double-click (PAD-845). `win` and `client` are (x, y, w, h)."""
    fw, fh = win[2] - client[2], win[3] - client[3]
    mw, mh = mon[2] - mon[0], mon[3] - mon[1]
    aspect = client[3] / float(client[2]) if client[2] else 1.0
    ncw = min(mw - fw, int((mh - fh) / aspect))
    nw, nh = ncw + fw, int(round(ncw * aspect)) + fh
    return mon[0] + (mw - nw) // 2, mon[1] + (mh - nh) // 2, nw, nh


def _stern_dof_maps():
    with open(os.path.join(HERE, "stern_dof_maps.json"), encoding="utf-8") as stream:
        return json.load(stream)


class VpxMap:
    """A title's .vpxmap.json, reduced to the three lookups the server makes."""

    def __init__(self, title=None):
        self.title = title
        self.game = title                   # variants may share one native game
        self.switch_rewrite = {}            # old table number -> Spike 2 id
        self.solenoids = {}                 # number -> (node, index)
        self.coil_aliases = {}
        self.lamp_groups = {}               # number -> [(node, index), ...]
        self.raw_lamp_rewrite = {}          # legacy number -> one LED read as its raw level
        self.raw_coil_rewrite = {}          # number -> (node, coil): the coil's drive level (PAD-2023)
        self.rgb_groups = set()             # numbers whose LEDs are an insert's R, G, B
        self.rgb_order = {}                 # number -> "BGR" etc. when not listed R, G, B (PAD-1097)
        self.fakes = {}                     # name -> dict (switch_fakes)
        self.game_on = None                 # (number, [coils]) "flippers armed"
        self.cabinet = {}                   # cabinet switch names -> 1000+id
        self.mechs = {}                     # GetMech(n) -> (node, motor) of a stepper (PAD-1228)
        self.magnet_mode_mech = None
        self.platform = "spike2"            # which rig the title runs on (PAD-943)
        # core.vbs indexes SolCallback(68) and friends by the number it is
        # handed, so ChangedSolenoids may only carry numbers up to this; a
        # coil's 1000+ name still answers Controller.Solenoid(n).
        self.sol_max = 68
        self._load_dof({})
        # a rebuilt table's map (<title>.vpxmap.json) or a shadow-patched
        # tribute's (<title>.shadow.json, vpxshadow.py): same keys where
        # they overlap - solenoids, game_on, cabinet, solenoid_max. The
        # Look in the player's writable map folder before the bundled maps.
        self.base_dof_events = frozenset()
        self.path = None
        for d in (USER_MAPS, HERE):
            for suffix in (".vpxmap.json", ".shadow.json"):
                path = os.path.join(d, "%s%s" % (title, suffix)) if title else None
                if path and os.path.exists(path):
                    self.load(path)
                    self.path = path
                    break
            if self.path:
                break

    def load(self, path):
        mapping = padlaunch.read_table_map(path)
        self.load_mapping(mapping)
        self.base_dof_events = self.existing_dof_events()
        session_dir = os.environ.get("PAD_NATIVE_SESSION")
        if session_dir and padlaunch.kit_load().get("native_stern_dof", True):
            from native_session import dof_context

            if dof_context(session_dir)[2] == "native":
                key = Path(path).name.split(".", 1)[0]
                try:
                    maps = _stern_dof_maps()
                    game = self.game or self.title or key
                    portable = maps.get(key) or maps.get(game)
                    if portable and (portable.get("game") or (key if key in maps else game)) == game:
                        self._extend_dof(portable)
                except (OSError, ValueError, TypeError) as exc:
                    log(f"Stern DOF map skipped for {key}: {exc}")

    def _extend_dof(self, portable):
        """Keep existing event bindings and add only previously missing numbers."""
        extra = VpxMap()
        extra._load_dof(portable)
        for number, leds in extra.dof_lamps.items():
            self.dof_lamps.setdefault(number, leds)
        for number in extra.dof_sols.keys() | extra.dof_flashers.keys():
            if number in self.dof_sols or number in self.dof_flashers:
                continue
            if number in extra.dof_sols:
                coil = extra.dof_sols[number]
                self.dof_sols[number] = coil
                self.dof_coils.setdefault(coil, []).append(number)
            if number in extra.dof_flashers:
                self.dof_flashers[number] = extra.dof_flashers[number]
        known_switches = {number for numbers in self.dof_switches.values() for number in numbers}
        for switch, numbers in extra.dof_switches.items():
            missing = [number for number in numbers if number not in known_switches]
            if missing:
                self.dof_switches.setdefault(switch, []).extend(missing)
                known_switches.update(missing)

    def existing_dof_events(self):
        switches = {number for numbers in self.dof_switches.values() for number in numbers}
        return frozenset({f"L{number}" for number in self.dof_lamps}
                         | {f"S{number}" for number in self.dof_sols.keys() | self.dof_flashers.keys()}
                         | {f"W{number}" for number in switches})


    def load_mapping(self, m):
        game = m.get("game")
        self.game = game if isinstance(game, str) and game else self.title
        if (m.get("platform") or "spike2").lower() != "spike2":
            return
        g = m.get("game_on") or {}
        self.game_on = (int(g["number"]), [tuple(c) for c in g["coils"]]) if g else None
        self.cabinet = {k: int(v) for k, v in m.get("cabinet", {}).items()
                        if k != "_" and isinstance(v, int)}
        for k, v in m.get("switch_rewrite", {}).items():
            if k != "_":
                self.switch_rewrite[int(k)] = int(v)
        self.sol_max = int(m.get("solenoid_max", 68))
        self.raw_lamp_rewrite = {}
        for k, v in m.get("raw_lamp_rewrite", {}).items():
            if k == "_":
                continue
            # a legacy number (below 1000: 1000+ is already every LED's own
            # number) -> one [node, index]; anything else would be set twice
            # a poll and report a change every frame
            if not (0 < int(k) < 1000 and isinstance(v, list) and len(v) == 2):
                raise ValueError("raw_lamp_rewrite %r: want a number 1-999 -> [node, index], got %r" % (k, v))
            self.raw_lamp_rewrite[int(k)] = (int(v[0]), int(v[1]))
        # PAD-2023: a coil the game drives as a position, not on/off (TMNT
        # LE's GLIDER DIVERTER SERVO: 150 left, 190 centre, 230 right): the
        # number reads that coil's drive level, 0..255, like a raw lamp
        self.raw_coil_rewrite = {}
        for k, v in m.get("raw_coil_rewrite", {}).items():
            if k == "_":
                continue
            if not (0 < int(k) < 1000 and isinstance(v, list) and len(v) == 2
                    and all(isinstance(x, int) and 0 <= x < 16 for x in v)):
                raise ValueError("raw_coil_rewrite %r: want a number 1-999 -> [node, coil], got %r"
                                 % (k, v))
            self.raw_coil_rewrite[int(k)] = (v[0], v[1])
        for k, v in m.get("solenoids", {}).items():
            if k != "_":
                self.solenoids[int(k)] = tuple(v["coil"])
        self.index_coil_aliases()
        for sect in ("lamps", "lamp_calls", m.get("retrofit_lights", {}).get("lights", {})):
            table = m.get(sect, {}) if isinstance(sect, str) else sect
            for name, v in table.items():
                if name == "_" or not isinstance(v, dict) or "raw" in v:
                    continue    # `raw`: the call reads a raw_lamp_rewrite or raw_coil_rewrite level (PAD-2023)
                leds = [tuple(x) for x in v["leds"]]
                self.lamp_groups[lamp_number(*leds[0])] = leds
                # an insert's R, G and B LEDs; or ONE LED that is all three
                # (a Spooky or BoF board's, PAD-952 / PAD-1305: its colour is in the slot)
                if v.get("rgb") and len(leds) == 3:
                    self.rgb_groups.add(lamp_number(*leds[0]))
                    if isinstance(v["rgb"], str):
                        self.rgb_order[lamp_number(*leds[0])] = v["rgb"]
        self.fakes = {k: v for k, v in m.get("switch_fakes", {}).items() if k != "_"}
        # PAD-1228: a node board's stepper the table shows (Rush LE's drum
        # clock): Controller.GetMech(n) answers its place in steps from home
        self.mechs = {}
        for k, v in m.get("mechs", {}).items():
            if k != "_":
                self.mechs[int(k)] = (int(v["stepper"][0]), int(v["stepper"][1]))
        self.magnet_mode_mech = m.get("magnet_mode_mech")
        self.b2s_name = m.get("b2s_name")
        self._load_dof(m)

    def index_coil_aliases(self):
        aliases = {}
        for number, coil in self.solenoids.items():
            if number != sol_number(*coil):
                aliases.setdefault(coil, []).append(number)
        self.coil_aliases = aliases

    def _load_dof(self, m):
        """What DOF hears, in the ORIGINAL ROM's numbers (PAD-879): the
        table's DOF config (the B2S name, PadB2SName) is keyed by the S/L/W
        numbers VPinMAME reported through B2S.Server, so each is the map's
        own key read backwards - a solenoid's number (or its `dof`, where the
        key is core.vbs's flipper Const: null = not sent), a light named
        l<n> (lamp n) or f<n> (the flasher solenoid n), and every table
        switch number the rewrite sends to a Spike 2 id."""
        self.dof_sols = {}                  # S number -> (node, index)
        self.dof_coils = {}                 # (node, index) -> S numbers
        self.dof_lamps = {}                 # L number -> [(node, index), ...]
        self.dof_flashers = {}              # S number -> [(node, index), ...]
        self.dof_switches = {}              # Spike 2 id -> [W numbers]
        for k, v in m.get("solenoids", {}).items():
            if k == "_" or not isinstance(v, dict):
                continue
            n = v["dof"] if "dof" in v else int(k)
            if n is not None and 0 < int(n) < 1000:
                self.dof_sols[int(n)] = tuple(v["coil"])
        for name, v in m.get("lamps", {}).items():
            hit = re.match(r"^([lf])(\d+)[a-z]?$", name, re.I)
            if not hit or not isinstance(v, dict) or not v.get("leds"):
                continue
            table = self.dof_lamps if hit.group(1).lower() == "l" else self.dof_flashers
            leds = table.setdefault(int(hit.group(2)), [])
            leds.extend(tuple(x) for x in v["leds"] if tuple(x) not in leds)
        for key, led in m.get("dof_only_lamps", {}).items():
            if key == "_":
                continue
            number = int(key)
            if (not 0 < number < 1000 or number in self.dof_lamps
                    or not isinstance(led, list) or len(led) != 2
                    or not all(type(index) is int for index in led)
                    or not 0 <= led[0] < coilmap.NODES or not 0 <= led[1] < coilmap.HI_IDX):
                raise ValueError(f"Invalid or conflicting DOF-only lamp L{number}: {led!r}")
            self.dof_lamps[number] = [tuple(led)]
        for k, v in m.get("switch_rewrite", {}).items():
            if k != "_" and int(v) > 0:
                self.dof_switches.setdefault(int(v), []).append(int(k))
        # Cabinet-only aliases bypass the table's legacy animation and sound callbacks.
        for key, coil in m.get("dof_only_solenoids", {}).items():
            if key == "_":
                continue
            number = int(key)
            if (not 0 < number < 1000 or number in self.dof_sols or number in self.dof_flashers
                    or not isinstance(coil, list) or len(coil) != 2
                    or not all(type(index) is int for index in coil)
                    or not 0 <= coil[0] < coilmap.NODES or not 0 <= coil[1] < coilmap.COIL_N):
                raise ValueError(f"Invalid or conflicting DOF-only solenoid S{number}: {coil!r}")
            self.dof_sols[number] = tuple(coil)
        native_dof_extra_toys.load_switches(self, m)
        for n, coil in self.dof_sols.items():
            self.dof_coils.setdefault(coil, []).append(n)

    # -- resolution. A VBScript Empty arrives as None: VPinMAME reads that as
    # switch 0 and ignores it (core.vbs's classes hand one over for a slot
    # they never configured), so this does the same rather than raise.
    def switch_id(self, n):
        n = int(n or 0)
        if n >= 1000:
            return n - 1000
        return self.switch_rewrite.get(n, 0)

    def coil(self, n):
        n = int(n or 0)
        if n in self.solenoids:
            return self.solenoids[n]
        if n >= 1000:
            return ((n - 1000) // 16, (n - 1000) % 16)
        return None

    def leds(self, n):
        n = int(n or 0)
        if n in self.lamp_groups:
            return self.lamp_groups[n]
        if n >= 1000:
            return [((n - 1000) // 100, (n - 1000) % 100)]
        return []


def lamp_number(node, index):
    return 1000 + node * 100 + index


def rgb_value(r, g, b):
    """A lit RGB insert's lamp value (PAD-859): its colour as VBScript's RGB()
    makes it, brightest channel at 255, so a mode's shot colour reaches the
    table - never 0 or 1, which a table reads as off / on."""
    top = max(r, g, b, 1)
    r, g, b = (min(255, c * 255 // top) for c in (r, g, b))
    return max(r | g << 8 | b << 16, 2)


RGB_CHANNEL = re.compile(r"^(.*?\S)(?:-|\s+)(R|G|B|RED|GRN|GREEN|BLU|BLUE)$", re.I)


def rgb_channels(names):
    """The channel order of an RGB insert's three LED names, as "RGB", "BGR",
    ... (PAD-1097: Aerosmith lists LOVE IN AN ELEVATOR-BLU, -GRN, -RED; Rush
    names "SHOOT ME VUK R"), or None when they are not one insert's red,
    green and blue."""
    if len(names) != 3:
        return None
    parts = [RGB_CHANNEL.match((n or "").strip()) for n in names]
    if not all(parts) or len({p.group(1).upper() for p in parts}) != 1:
        return None
    order = "".join(p.group(2)[0].upper() for p in parts)
    return order if sorted(order) == ["B", "G", "R"] else None


def rgb_levels(levels, order):
    """An rgb light's three levels as R, G, B: its map's `rgb` is True (the
    LEDs listed R, G, B) or the order they are listed in ("BGR"). The LEDs
    themselves keep their order, so the light keeps its number (its first
    LED's) and a table patched before stays wired."""
    if isinstance(order, str) and sorted(order.upper()) == ["B", "G", "R"]:
        order = order.upper()
        return [levels[order.index(c)] for c in "RGB"]
    return list(levels)


def sol_number(node, index):
    return 1000 + node * 16 + index


def read_block(path, n):
    """One fresh read of `n` bytes, or None (no run, or a 9p hiccup)."""
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return None


# ---------------------------------------------------------------- the bridge

#: how far inside the playfield's edge a press grabs it to resize (the game
#: display's DISP_EDGE, padglhost.c)
GRIP_EDGE = 16
PLAYER_MIN_W = 240


def grip_edge(pt, client, edge=GRIP_EDGE):
    """Which edges of the playfield picture `pt` is within `edge` pixels of
    ("l", "br", ...), or None: the grip ring (PAD-845). `client` is the
    picture's (x, y, w, h) on the screen."""
    x, y = pt
    cx, cy, cw, ch = client
    if not (cx <= x < cx + cw and cy <= y < cy + ch):
        return None
    edges = ("t" if y < cy + edge else "b" if y >= cy + ch - edge else "") \
        + ("l" if x < cx + edge else "r" if x >= cx + cw - edge else "")
    return edges or None


def resized(edges, win, client, start, pt, min_w=PLAYER_MIN_W):
    """The window rectangle after dragging `edges` from `start` to `pt`, the
    picture in its proportions: a side edge sets the width, a top or bottom
    edge the height, and the edges opposite the dragged ones stay put."""
    wx, wy, ww, wh = win
    cw, ch = client[2], client[3]
    aspect = ch / float(cw) if cw else 1.0
    dx, dy = pt[0] - start[0], pt[1] - start[1]
    if "l" in edges or "r" in edges:
        ncw = cw + (dx if "r" in edges else -dx)
    else:
        ncw = (ch + (dy if "b" in edges else -dy)) / aspect
    ncw = max(int(round(ncw)), min_w)
    nw, nh = ncw + (ww - cw), int(round(ncw * aspect)) + (wh - ch)
    return (wx + ww - nw if "l" in edges else wx), (wy + wh - nh if "t" in edges else wy), nw, nh


class PlayerGrips:
    """The playfield window by hand, the way the game display is (PAD-845).
    David: "I wish it worked more like the display where you could loosely
    grab 16 pixels from the edge", "we should be able to double click it to
    fill the screen and it should be borderless". Visual Pinball's window
    procedure is its own, so a window of ours lies over the whole picture,
    all but invisible (alpha 1, which still takes the mouse) and owned by the
    player so it stays just above it:

      * within GRIP_EDGE px of an edge or corner the cursor is that resize
        arrow, and a drag resizes the player in the table's proportions
        (resized());
      * anywhere else a drag moves it;
      * a press becomes a drag only after GRIP_SLOP px, so a click stays a
        click, and a double-click anywhere fills the monitor and the next
        puts it back (Bridge._fill_player).

    It never takes the focus (WS_EX_NOACTIVATE, MA_NOACTIVATE): Visual
    Pinball pauses the moment it loses it. And a press on it hands the
    keyboard to the player (PAD-851): the window covers the whole picture,
    so the click that used to activate Visual Pinball lands here, and with
    the game display in front the flippers went to the display instead
    ("i can't do the flippers with left and right shift"). The click is
    input to this process, so Windows lets it set the foreground. The cost: the table gets no mouse
    of its own while this is up (`padvpx player frame on` brings back the
    frame instead). One thread with its own message loop, following the
    player every 50 ms."""

    CLASS = "PADPlayerGrips"
    GRIP_SLOP = 4
    CURSORS = {"l": 32644, "r": 32644, "t": 32645, "b": 32645,          # IDC_SIZEWE, IDC_SIZENS
               "tl": 32642, "br": 32642, "tr": 32643, "bl": 32643,      # IDC_SIZENWSE, IDC_SIZENESW
               None: 32512}                                            # IDC_ARROW

    def __init__(self, bridge):
        self.bridge = bridge
        self.hwnd = 0
        self.player = 0
        self.placed = None
        self.press = None
        self.drag = None
        self.aside = False                  # hidden while Visual Pinball is paused
        self.tid = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        import ctypes
        if self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)     # WM_QUIT
        self.thread.join(timeout=2)

    def _run(self):
        import ctypes
        from ctypes import wintypes
        import win32api
        import win32gui
        u = self.u = ctypes.windll.user32
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))     # physical pixels, as the player's
        u.LoadCursorW.restype = ctypes.c_void_p
        u.SetCursor.argtypes = [ctypes.c_void_p]
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        wc = win32gui.WNDCLASS()
        wc.lpszClassName = self.CLASS
        wc.lpfnWndProc = self._proc
        wc.style = 0x0008                                    # CS_DBLCLKS
        wc.hInstance = self.hinst = win32api.GetModuleHandle(None)
        try:
            win32gui.RegisterClass(wc)
        except win32gui.error:
            pass                                             # this process registered it already
        u.SetTimer(None, 0, 50, None)
        msg = wintypes.MSG()
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0113 and not msg.hWnd:   # WM_TIMER, the thread's own
                    self._tick()
                    continue
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:                            # noqa: BLE001
            log("player grips stopped: %s" % exc)
        finally:
            if self.hwnd:
                win32gui.DestroyWindow(self.hwnd)
                self.hwnd = 0

    def _tick(self):
        import ctypes
        import win32gui
        u = self.u
        try:
            b = self.bridge
            player = getattr(b, "player_hwnd", 0) if b.running else 0
            if player and not (u.IsWindow(ctypes.c_void_p(player)) and u.IsWindowVisible(ctypes.c_void_p(player))
                               and not u.IsIconic(ctypes.c_void_p(player))):
                player = 0
            if player:
                # Never attach borderless drag/resize grips over VPX 10.9's VR Desktop Display mirror.
                title_buf = ctypes.create_unicode_buffer(256)
                u.GetWindowTextW(ctypes.c_void_p(player), title_buf, 256)
                if is_vr_player_title(title_buf.value):
                    player = 0
            if player != self.player:
                if self.hwnd:
                    win32gui.DestroyWindow(self.hwnd)
                    self.hwnd = 0
                self.player, self.placed = player, None
                if player:
                    # WS_EX_LAYERED | TOOLWINDOW | NOACTIVATE, WS_POPUP owned by the player
                    self.hwnd = win32gui.CreateWindowEx(0x00080000 | 0x00000080 | 0x08000000, self.CLASS,
                                                        "PAD grips", 0x80000000, 0, 0, 1, 1, player, 0,
                                                        self.hinst, None)
                    u.SetLayeredWindowAttributes(ctypes.c_void_p(self.hwnd), 0, 1, 2)    # alpha 1: there, unseen
                    log("player grips on: drag the playfield to move it, %d px from an edge to resize it, "
                        "double-click it to fill the screen" % GRIP_EDGE)
            if self.hwnd and not self.drag:
                if getattr(b, "paused", False):
                    self._stand_aside()
                else:
                    if self.aside:
                        self.aside = False
                        log("player grips back: Visual Pinball plays on")
                    self._follow()
        except Exception as exc:                            # noqa: BLE001
            log("player grips: %s" % exc)

    def _stand_aside(self):
        """Out of the way while Visual Pinball is paused (PAD-882): Esc opens
        its menu (Resume, Quit to editor...) INSIDE the picture this window
        covers, and the menu's buttons took no click. Back, over the whole
        picture again, the moment VPX plays on (_follow, placed forgotten)."""
        import ctypes
        if not self.aside:
            self.aside = True
            self.placed = None
            self.u.ShowWindow(ctypes.c_void_p(self.hwnd), 0)            # SW_HIDE
            log("player grips aside: Visual Pinball is paused, its menu takes the mouse")

    @staticmethod
    def _covers_monitor(hwnd, client):
        """True when *client* (x, y, w, h) fills its monitor (VPX 10.9 BGFX borderless fullscreen)."""
        import ctypes
        from ctypes import wintypes

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        u = ctypes.windll.user32
        u.MonitorFromWindow.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        u.MonitorFromWindow.restype = ctypes.c_void_p
        u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]
        u.GetMonitorInfoW.restype = wintypes.BOOL
        hmon = u.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return False
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not u.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info)):
            return False
        x, y, w, h = client
        rc = info.rcMonitor
        return x <= rc.left and y <= rc.top and x + w >= rc.right and y + h >= rc.bottom

    def _follow(self):
        """Over the whole picture, wherever the player is (windowed only)."""
        import ctypes
        u = self.u
        c = Bridge._client_on_screen(self.player)
        if c == self.placed:
            return
        self.placed = c
        # Hide over maximized or borderless-fullscreen playfields: a visible
        # WS_EX_LAYERED overlay over a DXGI flip-model swapchain forces DWM
        # composition (+1-2 frames display latency) and breaks Independent Flip.
        if (u.IsZoomed(ctypes.c_void_p(self.player)) or c[2] < 2 * GRIP_EDGE or c[3] < 2 * GRIP_EDGE
                or self._covers_monitor(self.player, c)):
            u.ShowWindow(ctypes.c_void_p(self.hwnd), 0)
            return
        # SWP_NOACTIVATE | SWP_SHOWWINDOW; an owned window stays over its owner
        u.SetWindowPos(ctypes.c_void_p(self.hwnd), None, *c, 0x0010 | 0x0040)

    def _point(self):
        import ctypes
        from ctypes import wintypes
        p = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _proc(self, hwnd, msg, wparam, lparam):
        import ctypes
        import win32gui
        u = self.u
        try:
            if msg == 0x0021:                                # WM_MOUSEACTIVATE
                return 3                                     # MA_NOACTIVATE: the player keeps the focus
            if msg == 0x0020:                                # WM_SETCURSOR
                edge = (self.drag or self.press or (grip_edge(self._point(), Bridge._client_on_screen(self.player)),))[0]
                edge = None if edge == "move" else edge
                u.SetCursor(u.LoadCursorW(None, ctypes.c_void_p(self.CURSORS[edge])))
                return 1
            if msg == 0x0201:                                # WM_LBUTTONDOWN: only remembered
                if u.GetForegroundWindow() != self.player:
                    ok = u.SetForegroundWindow(ctypes.c_void_p(self.player))
                    log("player window clicked: it has the keyboard%s" % ("" if ok else " (Windows refused)"))
                p = self._point()
                client = Bridge._client_on_screen(self.player)
                self.press = (grip_edge(p, client) or "move", window_rect(self.player), client, p)
                u.SetCapture(ctypes.c_void_p(hwnd))
                return 0
            if msg == 0x0200 and (self.press or self.drag):  # WM_MOUSEMOVE with the button down
                p = self._point()
                if not self.drag:
                    s = self.press[3]
                    if abs(p[0] - s[0]) < self.GRIP_SLOP and abs(p[1] - s[1]) < self.GRIP_SLOP:
                        return 0
                    self.drag, self.press = self.press, None
                edge, win, client, start = self.drag
                if edge == "move":
                    to = (win[0] + p[0] - start[0], win[1] + p[1] - start[1], win[2], win[3])
                else:
                    to = resized(edge, win, client, start, p)
                if to != window_rect(self.player):
                    u.SetWindowPos(ctypes.c_void_p(self.player), None, *to, 0x4 | 0x10)   # NOZORDER | NOACTIVATE
                    self.placed = None
                    self._follow()
                return 0
            if msg in (0x0202, 0x0215):                      # WM_LBUTTONUP, WM_CAPTURECHANGED
                if self.drag:
                    log("player window %s by hand: %s" % ("moved" if self.drag[0] == "move" else
                                                          "resized from its %s edge" % self.drag[0],
                                                          window_rect(self.player)))
                self.press = self.drag = None
                if msg == 0x0202:
                    u.ReleaseCapture()
                self.placed = None
                return 0
            if msg == 0x0203:                                # WM_LBUTTONDBLCLK: fill the screen, or back
                self.press = self.drag = None
                u.ReleaseCapture()
                self.bridge._fill_player(self.player)
                self.placed = None
                return 0
        except Exception as exc:                            # noqa: BLE001
            log("player grips: %s" % exc)
            self.press = self.drag = None
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)


DOF_DLL = "DirectOutputComObject.dll"


def _dof_shells():
    """(64-bit, 32-bit) Windows PowerShell; a 32-bit Python sees the 64-bit
    one as Sysnative."""
    root = os.environ.get("SystemRoot", r"C:\Windows")
    ps = r"WindowsPowerShell\v1.0\powershell.exe"
    native = os.path.join(root, "Sysnative", ps)
    if not os.path.exists(native):
        native = os.path.join(root, "System32", ps)
    return native, os.path.join(root, "SysWOW64", ps)


def _has_dof_configs(folder):
    for sub in ("", "Config", "directoutputconfig"):
        base = os.path.join(folder, sub) if sub else folder
        if not os.path.isdir(base):
            continue
        for name in ("GlobalConfig_B2SServer.xml", "Cabinet.xml"):
            if os.path.isfile(os.path.join(base, name)):
                return True
        try:
            for entry in os.listdir(base):
                low = entry.lower()
                if low.endswith(".ini") and low.startswith(("directoutputconfig", "ledcontrol")):
                    return True
        except OSError:
            pass
    return False


def _setup_settings():
    setup_path = os.path.join(padlaunch.DATA_ROOT, "setup.json")
    try:
        with open(setup_path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _dof_backend_preference():
    settings = _setup_settings()
    val = settings.get("dof_backend")
    if not val:
        try:
            val = padlaunch.kit_load().get("dof_backend")
        except Exception:                                   # noqa: BLE001
            val = None
    clean = str(val or "").strip().lower()
    return clean if clean in ("auto", "native", "legacy", "disabled") else "auto"


def _dof_allow_legacy_writes():
    settings = _setup_settings()
    if "dof_allow_legacy_writes" in settings:
        return bool(settings["dof_allow_legacy_writes"])
    try:
        return bool(padlaunch.kit_load().get("dof_allow_legacy_writes", False))
    except Exception:                                       # noqa: BLE001
        return False


def _vpx_10_9_info():
    """Return (vpx_dirs, ini_path, plugin_dof_enable, plugin_dof_path, plugin_b2s_enable)."""
    vpx_dirs = []
    seen = set()

    def add_dir(folder):
        if not folder:
            return
        norm = os.path.normpath(folder)
        key = norm.lower()
        if key not in seen and os.path.isdir(norm):
            seen.add(key)
            vpx_dirs.append(norm)

    import vpxsetup

    setup_data = _setup_settings()
    explicit_selected = False
    player = setup_data.get("vpx_exe")
    legacy_selected = vpxsetup.vpx_player(player) and not vpxsetup.vpx_is_bgfx(player)
    vpx_exe, vpx_args = vpxsetup.dof_bgfx_selection(player, setup_data, setup_data.get("vpx_arguments"))
    if vpx_exe:
        add_dir(os.path.dirname(str(vpx_exe)))
        explicit_selected = True
    if not legacy_selected and setup_data.get("vpx_dir"):
        add_dir(setup_data.get("vpx_dir"))
        explicit_selected = True
    if not explicit_selected and sys.platform != "win32" and os.environ.get("PAD_VPX_DIR"):
        add_dir(os.environ["PAD_VPX_DIR"])      # Linux: the VPX the plugin runs in
        explicit_selected = True
    if not explicit_selected:
        try:
            kit_vpx = padlaunch.kit_load().get("vpx")
            if kit_vpx:
                add_dir(kit_vpx)
                explicit_selected = True
        except Exception:                                   # noqa: BLE001
            pass
    if not explicit_selected:
        for candidate in (
            r"C:\vPinball\VisualPinbal",
            r"C:\Visual Pinball",
            os.path.join(os.environ.get("ProgramFiles", ""), "Visual Pinball"),
            os.path.join(os.path.expanduser("~"), "Visual Pinball"),
        ):
            add_dir(candidate)

    if legacy_selected:
        vpx_dirs = [d for d in vpx_dirs if os.path.isfile(os.path.join(d, vpxsetup.VPX_BGFX))]
    prefs_ini = os.path.join(_vpx_10_9_pref_dir(), "VPinballX.ini")
    ini_path = ""
    if isinstance(vpx_args, str) and vpx_args.strip() and dof_migration is not None:
        cli_ini = dof_migration.extract_cli_ini_override(vpx_args)
        if cli_ini is not None:
            ini_path = str(cli_ini)
    if not ini_path:
        ini_path = prefs_ini if os.path.isfile(prefs_ini) else ""
    if not ini_path:
        for d in vpx_dirs:
            portable = os.path.join(d, "VPinballX.ini")
            if os.path.isfile(portable):
                ini_path = portable
                break

    dof_enable, dof_path, b2s_enable = "", "", ""
    if ini_path and os.path.isfile(ini_path):
        try:
            import padvpx
            dof_vals = padvpx.vpx_ini_get(("Enable", "DOFPath"), section="Plugin.DOF", path=ini_path)
            dof_enable = (dof_vals.get("Enable") or "").strip()
            dof_path = (dof_vals.get("DOFPath") or "").strip()
            b2s_vals = padvpx.vpx_ini_get(("Enable",), section="Plugin.B2S", path=ini_path)
            b2s_enable = (b2s_vals.get("Enable") or "").strip()
        except Exception:                                   # noqa: BLE001
            pass
    return vpx_dirs, ini_path or prefs_ini, dof_enable, dof_path, b2s_enable


def _normalize_dof_base(raw_path):
    if not raw_path:
        return ""
    norm = os.path.normpath(os.path.expandvars(str(raw_path)))
    if os.path.basename(norm).lower() == "directoutputconfig":
        return os.path.dirname(norm)
    return norm


def _vpx_10_9_pref_dir():
    if sys.platform != "win32" and not os.environ.get("APPDATA"):
        # Linux: the folder the VPX plugin reports, else VPX's default
        pref = os.environ.get("PAD_VPX_PREF") or os.path.join(
            os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"),
            "VPinballX", "10.9")
        return os.path.normpath(pref)
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.normpath(os.path.join(appdata, "VPinballX", "10.9"))


def _native_dof_base_dir(ini_path, dof_path):
    """Resolve the effective VPX 10.9 libdof base directory (parent of directoutputconfig\\).

    Matches VPX 10.9 DOFPlugin.cpp: explicit DOFPath overrides prefPath; empty DOFPath
    resolves to %APPDATA%\\VPinballX\\10.9 (falling back to dirname(ini_path) only if
    directoutputconfig exists there and not in prefPath).
    """
    if dof_path:
        return _normalize_dof_base(dof_path)
    pref_dir = _vpx_10_9_pref_dir()
    if os.path.isdir(os.path.join(pref_dir, "directoutputconfig")):
        return pref_dir
    ini_dir = os.path.dirname(ini_path) if ini_path else ""
    if ini_dir and os.path.isdir(os.path.join(ini_dir, "directoutputconfig")):
        return ini_dir
    return pref_dir if os.path.isdir(pref_dir) else ini_dir


def _native_dof_eligible(backend=None, *, base=None):
    """Return (use_native, native_base) shared by DofHost and Expression Lighting isolation."""
    pref = backend if backend is not None else _dof_backend_preference()
    if pref in ("disabled", "legacy"):
        return False, ""
    if base is None:
        _vpx_dirs, ini_path, _enable, dof_path, _b2s = _vpx_10_9_info()
        base = _native_dof_base_dir(ini_path, dof_path)
    if pref == "native":
        return True, base
    if not (base and os.path.isdir(os.path.join(base, "directoutputconfig"))):
        return False, base
    if dof_migration is not None and dof_config is not None:
        try:
            cab = dof_config.find_cabinet([base])
            if cab is not None:
                compat = dof_migration.analyze_cabinet_compatibility(cab)
                if compat.has_unsupported:
                    return False, base
        except Exception:                                   # noqa: BLE001
            pass
    return True, base


def _dof_dirs(*, b2s_only=False):
    """DOF's install/config folders, best first: VPX 10.9 Plugin.DOF path (when
    configured), legacy DirectOutput paths, and VPX 10.9's default config dir.
    With b2s_only, return only directories found in B2S's plugin folders."""
    out = []
    vpx_base = ""
    if not b2s_only:
        _vpx_dirs, ini_path, dof_enable, dof_path, _b2s_enable = _vpx_10_9_info()
        if dof_path:
            out.append(_normalize_dof_base(dof_path))
        vpx_base = _native_dof_base_dir(ini_path, dof_path)
        if dof_enable == "1" and vpx_base and _has_dof_configs(vpx_base) and vpx_base not in out:
            out.append(vpx_base)
    try:
        import winreg
    except ImportError:
        winreg = None
    if winreg is not None:
        if not b2s_only:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\DirectOutput\DirectOutput") as k:
                    out.append(winreg.QueryValueEx(k, "InstallPath")[0])
            except OSError:
                pass
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"B2S.Server\CLSID") as k:
                    clsid = winreg.QueryValueEx(k, "")[0]
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"CLSID\%s\InprocServer32" % clsid,
                                    0, winreg.KEY_READ | view) as k:
                    code = winreg.QueryValueEx(k, "CodeBase")[0]
            except OSError:
                continue
            b2s = os.path.dirname(code.replace("file:///", "").replace("/", "\\"))
            for sub in ("Plugins64", "Plugins"):
                d = os.path.join(b2s, sub, "DirectOutput")
                if os.path.isdir(d):
                    out.append(d)
                elif os.path.isfile(d + ".lnk"):
                    try:
                        import win32com.client
                        out.append(win32com.client.Dispatch("WScript.Shell").CreateShortcut(d + ".lnk").TargetPath)
                    except Exception:                       # noqa: BLE001
                        pass
    if not b2s_only:
        out.append(os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "DirectOutput"))
    if vpx_base and os.path.isdir(vpx_base) and vpx_base not in out:
        out.append(vpx_base)
    return out


def _isolated_dof_dirs(backend=None):
    """Return (dirs, allowed_write_root, sync_allowed) respecting the active DOF backend.

    When VPX 10.9 native DOF is active, config discovery and Expression Lighting
    writes stay strictly inside the isolated VPX 10.9 base directory and never
    fall back to or modify a legacy VPX 10.8 DirectOutput folder. When legacy
    DirectOutput is active, VPX 10.9 native directories are excluded so
    Expression Lighting targets the same legacy config that DofHost runs.
    """
    backend = backend or _dof_backend_preference()
    if backend == "disabled":
        return [], None, False
    use_native, native_base = _native_dof_eligible(backend)
    if use_native and (backend == "native" or bool(libdof_dll_candidates())):
        return ([native_base] if native_base else []), (native_base or None), True
    all_dirs = _dof_dirs()
    exclude = set()
    _vpx_dirs, ini_path, _en, dof_path, _b2s = _vpx_10_9_info()
    for candidate in (native_base, _vpx_10_9_pref_dir(), os.path.dirname(ini_path) if ini_path else "",
                      _normalize_dof_base(dof_path) if dof_path else ""):
        if candidate:
            exclude.add(os.path.normcase(os.path.abspath(candidate)))
    legacy_dirs = [
        d for d in all_dirs
        if d and os.path.normcase(os.path.abspath(str(d))) not in exclude
    ]
    if not legacy_dirs:
        return [], None, True
    return legacy_dirs, None, _dof_allow_legacy_writes()


# VPX's libdof: Linux's builds ship libdof.so, Windows' dof64.dll
LIBDOF_FILES = ("dof64.dll",) if sys.platform == "win32" else ("libdof.so", "dof64.dll")


def libdof_dll_candidates(dirs=None):
    """VPX 10.9's bundled libdof (plugins/dof/dof64.dll; libdof.so on Linux) candidates."""
    search = []
    if dirs is not None:
        search.extend(dirs)
    vpx_dirs, ini_path, _en, _path, _b2s = _vpx_10_9_info()
    search.extend(vpx_dirs)
    pref_dir = _vpx_10_9_pref_dir()
    if os.path.isdir(pref_dir):
        search.append(pref_dir)
    if ini_path:
        search.append(os.path.dirname(ini_path))
    seen, out = set(), []
    for d in search:
        d = os.path.normpath(str(d)) if d else ""
        if not d:
            continue
        for candidate in (
            os.path.join(folder, name)
            for name in LIBDOF_FILES
            for folder in (os.path.join(d, "plugins", "dof"), os.path.join(d, "dof"), d)
        ):
            key = candidate.lower()
            if key not in seen and os.path.isfile(candidate):
                seen.add(key)
                out.append(candidate)
    return out


def libdof_base_dir(dirs=None):
    """BasePath for libdof (expects <BasePath>/directoutputconfig/)."""
    _vpx_dirs, ini_path, _en, dof_path, _b2s = _vpx_10_9_info()
    if dof_path:
        normalized = _normalize_dof_base(dof_path)
        if os.path.isdir(normalized):
            return normalized
    base = _native_dof_base_dir(ini_path, dof_path)
    if base and os.path.isdir(os.path.join(base, "directoutputconfig")):
        return base
    for d in (dirs if dirs is not None else _dof_dirs()):
        if not d:
            continue
        norm = os.path.normpath(str(d))
        if os.path.basename(norm).lower() == "directoutputconfig" and os.path.isdir(norm):
            return os.path.dirname(norm)
        sub = os.path.join(norm, "directoutputconfig")
        if os.path.isdir(sub):
            return norm
    if base and os.path.isdir(base):
        return base
    return ""


def dof_dll_candidates(dirs=None):
    """[(DirectOutputComObject.dll, [PowerShell to load it in])]: the x64
    build in a 64-bit PowerShell, the x86 one in a 32-bit one, and an older
    install's single folder in whichever loads it."""
    ps64, ps32 = _dof_shells()
    seen, out = set(), []
    for d in (dirs if dirs is not None else _dof_dirs()):
        d = os.path.normpath(d) if d else ""
        if not d or d.lower() in seen:
            continue
        seen.add(d.lower())
        if os.path.basename(d).lower() in ("x64", "x86"):
            d = os.path.dirname(d)
        for sub, shells in (("x64", [ps64]), ("x86", [ps32]), ("", [ps64, ps32])):
            dll = os.path.join(d, sub, DOF_DLL) if sub else os.path.join(d, DOF_DLL)
            if os.path.isfile(dll) and dll.lower() not in seen:
                seen.add(dll.lower())
                out.append((dll, shells))
    return out


#: VPinMAME clone ROMs a table may name whose DOF table config (the config
#: tool's) is keyed by the parent ROM (PAD-948: "The Beatles" plays the free
#: play Seawitch, seawitfp; DOF's configs know Seawitch as seawitch). DOF
#: itself only matches a name, its "<name>_" prefix or its plain prefix.
DOF_PARENT_ROMS = {"seawitfp": ("seawitch",)}


def dof_config_dirs(table_file="", dirs=None):
    """Where DOF reads its table configs (GlobalConfig.GetIniFilesDictionary):
    the global config's IniFilesPath, the table's folder, the global config's
    folder (DOF's Config or directoutputconfig) and DOF's own folder."""
    out = []
    for d in (dirs if dirs is not None else _dof_dirs()):
        d = os.path.normpath(d) if d else ""
        if os.path.basename(d).lower() in ("x64", "x86"):
            d = os.path.dirname(d)
        if not d:
            continue
        for sub in ("directoutputconfig", "Config"):
            cfg = os.path.join(d, sub)
            try:
                xml = open(os.path.join(cfg, "GlobalConfig_B2SServer.xml"), encoding="utf-8",
                           errors="replace").read()
                hit = re.search(r"<IniFilesPath>([^<]*)</IniFilesPath>", xml)
                if hit and hit.group(1).strip():
                    out.append(hit.group(1).strip())
            except OSError:
                pass
            out.append(cfg)
        out.append(d)
    if table_file:
        out.insert(1 if out else 0, os.path.dirname(table_file))
    return out


def dof_config_names(dirs):
    """Every table name DOF's configs (directoutputconfig*.ini, ledcontrol*.ini)
    in these folders have a row for: the first field of each [Config ...] row."""
    names = set()
    for d in dirs:
        try:
            files = os.listdir(d)
        except OSError:
            continue
        for f in files:
            low = f.lower()
            if not low.endswith(".ini") or not low.startswith(("directoutputconfig", "ledcontrol")):
                continue
            try:
                lines = open(os.path.join(d, f), encoding="utf-8", errors="replace").read().splitlines()
            except OSError:
                continue
            section = ""
            for line in lines:
                line = line.strip()
                if line.startswith("["):
                    section = line.lower()
                elif section.startswith("[config") and "," in line:
                    name = line.split(",", 1)[0].strip()
                    if name:
                        names.add(name)
    return names


def dof_knows(rom, names):
    """DOF's own match (LedControlConfigList.GetTableConfigDictionary): the
    name, then "<name>_" as a prefix, then the name as a plain prefix."""
    up = rom.upper()
    return any(up == n.upper() or up.startswith(n.upper() + "_") or rom.startswith(n)
               for n in names)


def dof_rom_for(rom, table_file="", dirs=None):
    """The name to Init DOF with: the table's ROM name, unless DOF's configs
    have no row for it but do for its parent ROM. Configs unreadable: as is."""
    parents = DOF_PARENT_ROMS.get((rom or "").lower())
    if not parents:
        return rom
    names = dof_config_names(dof_config_dirs(table_file, dirs))
    if not names or dof_knows(rom, names):
        return rom
    for p in parents:
        if dof_knows(p, names):
            log("DOF: no table config for %s; using its parent ROM's, %s" % (rom, p))
            return p
    return rom


#: run by _DofProcess: DOF's ComObject loaded from its DLL, Init'ed from the
#: environment, then one "<kind> <number> <value>" line per event on stdin
_DOF_PS = r"""
$ErrorActionPreference = 'Stop'
$d = $null
try {
  $a = [Reflection.Assembly]::LoadFrom($env:PAD_DOF_DLL)
  $d = $a.CreateInstance('DirectOutputCom.ComObject')
  $d.Init($env:PAD_DOF_HOST, $env:PAD_DOF_TABLE, $env:PAD_DOF_ROM)
} catch {
  $why = $_.Exception.GetBaseException().Message
  if ($null -ne $d) {
    try { $d.Finish() } catch { $why += '; cleanup failed: ' + $_.Exception.GetBaseException().Message }
  }
  [Console]::Out.WriteLine('PADDOF ERR ' + $why)
  exit 1
}
[Console]::Out.WriteLine('PADDOF UP')
[Console]::Out.Flush()
$reply = [Console]::Out
[Console]::SetOut([IO.TextWriter]::Null)
$in = [Console]::In
while ($true) {
  $l = $in.ReadLine()
  if ($l -eq $null -or $l -eq 'END') { break }
  $p = $l.Split(' ')
  try {
    $d.UpdateTableElement($p[0], [int]$p[1], [int]$p[2])
    $reply.WriteLine('PADDOF OK')
  } catch {
    $why = $_.Exception.GetBaseException().Message -replace '[\r\n]+', ' '
    $reply.WriteLine('PADDOF ERR ' + $why)
  }
  $reply.Flush()
}
$d.Finish()
"""


class _DofProcess:
    """DOF's ComObject without its COM registration (PAD-909): a PowerShell
    helper loads DirectOutputComObject.dll itself and takes the events on
    its stdin. Same three methods DofHost calls on the COM object."""

    INIT_WAIT_S = 15
    UPDATE_WAIT_S = 2

    def __init__(self, dll, shell):
        self.dll = dll
        self.shell = shell
        self.proc = None
        self._replies = queue.Queue()

    def Init(self, host, table_file, rom):                 # noqa: N802  DOF's own name
        import base64
        if not os.path.isfile(self.shell):
            raise RuntimeError("no %s" % self.shell)
        env = dict(os.environ, PAD_DOF_DLL=self.dll, PAD_DOF_HOST=host,
                   PAD_DOF_TABLE=table_file or "", PAD_DOF_ROM=rom or "")
        cmd = [self.shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-EncodedCommand", base64.b64encode(_DOF_PS.encode("utf-16-le")).decode("ascii")]
        # DOF's log (.\DirectOutput.log) lands in DOF's main folder, not x64
        cwd = os.path.dirname(self.dll)
        if os.path.basename(cwd).lower() in ("x64", "x86"):
            cwd = os.path.dirname(cwd)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, cwd=self.cwd or cwd,
                                     creationflags=_CREATE_NO_WINDOW)
        def read():
            try:
                for raw in self.proc.stdout:
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("PADDOF "):
                        self._replies.put(line[7:])
            finally:
                self._replies.put(None)
        threading.Thread(target=read, daemon=True).start()
        try:
            self._expect_reply("UP", self.INIT_WAIT_S)
        except RuntimeError:
            self._kill()
            raise

    def _expect_reply(self, expected, timeout):
        try:
            reply = self._replies.get(timeout=timeout)
        except queue.Empty:
            self._kill()   # A later reply could otherwise be mistaken for the next command's reply.
            raise RuntimeError("DOF helper did not respond in %g s" % timeout) from None
        if reply != expected:
            raise RuntimeError(reply or "DOF helper exited without replying")

    def UpdateTableElement(self, kind, number, value):     # noqa: N802
        self.proc.stdin.write(b"%s %d %d\n" % (kind.encode("ascii"), number, value))
        self.proc.stdin.flush()
        self._expect_reply("OK", self.UPDATE_WAIT_S)

    def Finish(self):                                       # noqa: N802
        try:
            self.proc.stdin.write(b"END\n")
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:                                   # noqa: BLE001
            self._kill()

    def _kill(self):
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass


_LIBDOF_PY = r"""
import ctypes, os, sys
dll = os.environ["PAD_LIBDOF_DLL"]
base = os.environ.get("PAD_LIBDOF_BASE", "")
table_file = os.environ.get("PAD_DOF_TABLE", "")
rom = os.environ.get("PAD_DOF_ROM", "")
reply = sys.stdout
sys.stdout = open(os.devnull, "w", encoding="utf-8")
try:
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(os.path.dirname(dll))
    lib = ctypes.CDLL(dll)
    windows = os.name == "nt"
    text = "mbcs" if windows else "utf-8"
    names = ({"get_inst": "?GetInstance@Config@DOF@@SAPEAV12@XZ",
              "set_base": "?SetBasePath@Config@DOF@@QEAAXPEBD@Z",
              "ctor": "??0DOF@0@QEAA@XZ", "dtor": "??1DOF@0@QEAA@XZ",
              "init": "?Init@DOF@1@QEAAXPEBD0@Z", "recv": "?DataReceive@DOF@1@QEAAXDHH@Z",
              "finish": "?Finish@DOF@1@QEAAXXZ"} if windows else
             {"get_inst": "_ZN3DOF6Config11GetInstanceEv",
              "ctor": "_ZN3DOF3DOFC1Ev", "dtor": "_ZN3DOF3DOFD1Ev",
              "init": "_ZN3DOF3DOF4InitEPKcS2_", "recv": "_ZN3DOF3DOF11DataReceiveEcii",
              "finish": "_ZN3DOF3DOF6FinishEv"})
    get_inst = lib[names["get_inst"]]
    get_inst.restype = ctypes.c_void_p
    if windows:
        set_base = lib[names["set_base"]]
    else:
        # DOF/Config.h: SetBasePath is inline (m_basePath = basePath), so
        # Linux's libdof.so has no symbol for it. m_basePath is Config's first
        # member, a std::string: assign it through libstdc++, which is what
        # the inline function compiles to.
        set_base = ctypes.CDLL("libstdc++.so.6")[
            "_ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEaSEPKc"]
    set_base.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    set_base.restype = None
    log_path = os.environ.get("PAD_LIBDOF_LOG", "")
    if log_path and not windows:
        # libdof's own log (DOF/Config.h's m_logLevel and m_logCallback,
        # after m_basePath): the callback gets a va_list, which on x86-64
        # Linux is a pointer vsnprintf takes as it is
        libc = ctypes.CDLL(None)
        vsnprintf = libc.vsnprintf
        vsnprintf.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_void_p]
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        LEVELS = ("INFO", "WARN", "ERROR", "DEBUG")
        def on_log(level, fmt, args):
            text = ctypes.create_string_buffer(2048)
            vsnprintf(text, len(text), fmt, args)
            log_file.write("%s %s\n" % (LEVELS[level] if 0 <= level < 4 else level,
                                        text.value.decode("utf-8", "replace")))
        LOG_CB = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p)(on_log)
        class _Config(ctypes.Structure):
            _fields_ = [("base", ctypes.c_char * 32), ("level", ctypes.c_int), ("callback", ctypes.c_void_p)]
        config = _Config.from_address(get_inst())
        config.level = 3 if os.environ.get("PAD_LIBDOF_DEBUG") == "1" else 0
        config.callback = ctypes.cast(LOG_CB, ctypes.c_void_p).value
    ctor = lib[names["ctor"]]
    ctor.argtypes = [ctypes.c_void_p]
    ctor.restype = ctypes.c_void_p
    dtor = lib[names["dtor"]]
    dtor.argtypes = [ctypes.c_void_p]
    dtor.restype = None
    init_fn = lib[names["init"]]
    init_fn.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    init_fn.restype = None
    recv_fn = lib[names["recv"]]
    recv_fn.argtypes = [ctypes.c_void_p, ctypes.c_char, ctypes.c_int, ctypes.c_int]
    recv_fn.restype = None
    finish_fn = lib[names["finish"]]
    finish_fn.argtypes = [ctypes.c_void_p]
    finish_fn.restype = None
    if base:
        set_base(get_inst(), base.encode(text, errors="replace"))
    buf = ctypes.create_string_buffer(64)
    ctor(buf)
    init_fn(buf, table_file.encode(text, errors="replace"), rom.encode(text, errors="replace"))
except Exception as exc:
    reply.write("PADDOF ERR " + str(exc).replace("\r", " ").replace("\n", " ") + "\n")
    reply.flush()
    sys.exit(1)
reply.write("PADDOF UP\n")
reply.flush()
for raw in sys.stdin:
    line = raw.strip()
    if not line or line == "END":
        break
    if line.startswith("BATCH "):
        try:
            count = int(line.split()[1])
            items = []
            for _ in range(count):
                sub = sys.stdin.readline().strip()
                if not sub:
                    raise EOFError("truncated batch")
                parts = sub.split()
                items.append((parts[0].encode("ascii")[:1], int(parts[1]), int(parts[2])))
            for kind, num, val in items:
                recv_fn(buf, kind, num, val)
            reply.write("PADDOF OK\n")
        except Exception as exc:
            reply.write("PADDOF ERR " + str(exc).replace("\r", " ").replace("\n", " ") + "\n")
        reply.flush()
        continue
    parts = line.split()
    try:
        recv_fn(buf, parts[0].encode("ascii")[:1], int(parts[1]), int(parts[2]))
        reply.write("PADDOF OK\n")
    except Exception as exc:
        reply.write("PADDOF ERR " + str(exc).replace("\r", " ").replace("\n", " ") + "\n")
    reply.flush()
try:
    finish_fn(buf)
finally:
    dtor(buf)
"""


def _python_console_exe():
    exe = sys.executable or "python.exe"
    name = os.path.basename(exe).lower()
    if name == "pythonw.exe":
        console = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.isfile(console):
            return console
    return exe


class _LibDofProcess:
    """Host VPX 10.9's libdof (dof64.dll) in a clean child Python process."""

    INIT_WAIT_S = 15
    UPDATE_WAIT_S = 2

    def __init__(self, dll, base_dir="", *, cwd=None):
        self.cwd = cwd
        self.dll = dll
        self.base_dir = base_dir
        self.proc = None
        self._replies = queue.Queue()

    def Init(self, _host, table_file, rom):                # noqa: N802
        env = dict(os.environ, PAD_LIBDOF_DLL=self.dll, PAD_LIBDOF_BASE=self.base_dir or "",
                   PAD_DOF_TABLE=table_file or "", PAD_DOF_ROM=rom or "")
        cmd = [_python_console_exe(), "-I", "-c", _LIBDOF_PY]
        cwd = os.path.dirname(self.dll)
        if self.base_dir and os.path.isdir(self.base_dir):
            sub = os.path.join(self.base_dir, "directoutputconfig")
            if os.path.isdir(sub) and not os.path.isfile(os.path.join(sub, "GlobalConfig_B2SServer.xml")):
                cwd = sub
            else:
                cwd = self.base_dir
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, cwd=self.cwd or cwd,
                                     creationflags=_CREATE_NO_WINDOW)

        def read():
            try:
                for raw in self.proc.stdout:
                    line = raw.decode("utf-8", "replace").strip()
                    if line.startswith("PADDOF "):
                        self._replies.put(line[7:])
            finally:
                self._replies.put(None)

        threading.Thread(target=read, daemon=True).start()
        try:
            self._expect_reply("UP", self.INIT_WAIT_S)
        except RuntimeError:
            self._kill()
            raise

    def _expect_reply(self, expected, timeout):
        try:
            reply = self._replies.get(timeout=timeout)
        except queue.Empty:
            self._kill()
            raise RuntimeError("libdof helper did not respond in %g s" % timeout) from None
        if reply != expected:
            raise RuntimeError(reply or "libdof helper exited without replying")

    def UpdateTableElement(self, kind, number, value):     # noqa: N802
        self.proc.stdin.write(b"%s %d %d\n" % (kind.encode("ascii"), number, value))
        self.proc.stdin.flush()
        self._expect_reply("OK", self.UPDATE_WAIT_S)

    def UpdateTableElements(self, batch):                  # noqa: N802
        if len(batch) == 1:
            return self.UpdateTableElement(*batch[0])
        payload = [b"BATCH %d\n" % len(batch)]
        payload.extend(b"%s %d %d\n" % (kind.encode("ascii"), number, value) for kind, number, value in batch)
        self.proc.stdin.write(b"".join(payload))
        self.proc.stdin.flush()
        self._expect_reply("OK", self.UPDATE_WAIT_S)

    def Finish(self):                                       # noqa: N802
        try:
            self.proc.stdin.write(b"END\n")
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:                                   # noqa: BLE001
            self._kill()

    def _kill(self):
        try:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass


class _DofEvent:
    __slots__ = ("args", "key", "stateful", "supersedable", "delivered", "final_retry", "release")

    def __init__(self, args, stateful):
        self.args = args
        self.key = args[:-1]
        self.stateful = stateful
        self.supersedable = False
        self.delivered = False
        self.final_retry = False
        self.release = False


class _DofOutput:
    """One worker's ordered events, with retries and backpressure for levels."""

    BRIGHTNESS_BACKLOG = 64
    RETRY_S = 0.05

    def __init__(self):
        self._ready = threading.Condition()
        self._pending = OrderedDict()
        self._ordered = OrderedDict()
        self._desired = {}
        self._brightness = {}
        self._retries = OrderedDict()
        self._closing = False
        self._release_before_close = None

    def put(self, args, *, stateful=False, brightness=False, repeat=False):
        key = args[:-1]
        with self._ready:
            if self._closing:
                return None
            if stateful and not repeat:
                previous = self._desired.get(key)
                if previous is not None and previous.args == args:
                    return previous
            self._retries.pop(key, None)
            event = _DofEvent(args, stateful)
            prior = self._brightness.pop(key, None)
            if brightness:
                if prior is not None:
                    event.supersedable = True
                    # Keep the first value and the latest value for a backed-up light.
                    if prior.supersedable and len(self._pending) >= self.BRIGHTNESS_BACKLOG:
                        self._pending.pop(prior, None)
                self._brightness[key] = event
            else:
                self._ordered[event] = None
            if stateful:
                self._desired[key] = event
            else:
                self._desired.pop(key, None)
            self._pending[event] = None
            self._ready.notify()
            return event

    def release(self, kind=None):
        """Discard undelivered game events and prioritize OFF for their outputs."""
        with self._ready:
            if self._closing:
                return ()
            releases = {}
            for key, event in self._desired.items():
                if kind is not None and key[0] != kind:
                    continue
                if event.args[-1]:
                    event = _DofEvent((*key, 0), stateful=True)
                    self._desired[key] = event
                    self._pending[event] = None
                    self._retries.pop(key, None)
                if not event.delivered:
                    # Keep any OFF already in flight or waiting for a retry.
                    event.release = True
                    releases[key] = event
            for event in tuple(self._pending):
                if kind is not None and event.key[0] != kind:
                    continue
                self._brightness.pop(event.key, None)
                if releases.get(event.key) is not event:
                    del self._pending[event]
                    self._ordered.pop(event, None)
            for event in reversed(releases.values()):
                if event in self._pending:
                    self._pending.move_to_end(event, last=False)
                    self._ordered[event] = None
                    self._ordered.move_to_end(event, last=False)
            self._ready.notify()
            return tuple(releases.values())

    def unreleased(self, kind):
        with self._ready:
            active = set()
            for event in self._desired.values():
                call, number, level = event.args
                if call == kind and (level or not event.delivered):
                    active.add(number)
            return active

    def _pop_pending_locked(self):
        if self._ordered:
            # Always prioritize tactile/control events ahead of unrelated brightness
            # updates while preserving strict FIFO order on the same output key.
            priority = next(iter(self._ordered))
            event = next(queued for queued in self._pending if queued.key == priority.key)
            del self._pending[event]
        else:
            event, _ = self._pending.popitem(last=False)
        self._ordered.pop(event, None)
        if self._brightness.get(event.key) is event:
            del self._brightness[event.key]
        return event

    def take(self):
        with self._ready:
            while True:
                if self._release_before_close is not None and all(
                        event.delivered for event in self._release_before_close):
                    self._closing = True
                    self._release_before_close = None
                delay = None
                if self._retries and not (self._pending and next(iter(self._pending)).release):
                    key = next(iter(self._retries))
                    event, at = self._retries[key]
                    delay = at - time.monotonic()
                    if delay <= 0 or self._closing:
                        del self._retries[key]
                        event.final_retry = self._closing
                        return event
                if self._pending:
                    return self._pop_pending_locked()
                if self._closing:
                    return None
                self._ready.wait(delay)

    def take_batch(self, max_items=64):
        """Block for the first event, then drain up to max_items ready events."""
        first = self.take()
        if first is None:
            return []
        batch = [first]
        if max_items <= 1:
            return batch
        with self._ready:
            while len(batch) < max_items and self._pending:
                batch.append(self._pop_pending_locked())
        return batch

    def failed(self, event):
        with self._ready:
            if event.stateful and not event.final_retry and self._desired.get(event.key) is event:
                self._retries[event.key] = event, time.monotonic() + self.RETRY_S
                if event.release:
                    self._retries.move_to_end(event.key, last=False)

    def close(self):
        with self._ready:
            self._closing = True
            self._ready.notify()

    def close_after_release(self, events):
        with self._ready:
            self._release_before_close = events
            self._ready.notify()


class _DofInitAttemptError(RuntimeError):
    """Raised when a DOF backend attempted hardware Init() and failed; forbids silent fallback."""


class DofHost:
    """DOF for a table PAD drives (PAD-879). Under VPinMAME a table's DOF is
    B2S.Server's DOF plugin hearing every solenoid, lamp and switch the ROM
    reports (S/L/W); here B2S.Server runs BESIDE PAD.Controller (PAD-852) and
    a released one passes another controller only the script's own `DOF n`
    calls (E). So this hosts DOF itself, through VPX 10.9's libdof helper
    (_LibDofProcess) or legacy DirectOutput (DirectOutput.ComObject /
    _DofProcess), under B2S's host name - the same GlobalConfig_B2SServer.xml,
    cabinet and table configs - and is started before B2S.Server, so it is the
    single DOF hardware owner for SPIKE 2 sessions.

    One thread owns the object (its own apartment); send() only queues."""

    PROGID = "DirectOutput.ComObject"
    CLSID = "{A23BFDBC-9A8A-46C0-8672-60F23D54FFB6}"   # DOF's ComObject.ClassId
    HOST = "B2SServer"
    INIT_WAIT_S = 20
    FINISH_WAIT_S = 5

    def __init__(self, rom, table_file, factory=None, dlls=None, libdof_dlls=None, backend=None,
                 *, native_cabinet=None, native_coils=None, native_events=None):
        self._native_cabinet = native_cabinet
        self._native_coils = native_coils
        self._native_events = native_events
        self._overlay_folder = None
        self.spike2_events = frozenset()
        self.button_events = {}
        self.legacy_lights = {}
        self.legacy_gi_seen = False
        self.caption_events = {} if native_cabinet is not None else None
        self.progress_lamps = {}
        self.existing_events = None
        self.base_dof_events = frozenset()
        self.expression_plan = None
        self.rom = rom
        self.up = False
        self.why = ""
        self.how = ""
        self.sent = 0
        self.cabinet_snapshot = None
        self.cabinet_state = {}
        self.cabinet_releases = {}
        self.lamp_source = None
        self.switch_source = None
        self.flashers = {}
        self._dlls = dlls
        self._libdof_dlls = () if (dlls is not None and libdof_dlls is None) else libdof_dlls
        self._backend = (
            backend if backend is not None
            else ("auto" if (factory is not None or dlls is not None or libdof_dlls is not None)
                  else _dof_backend_preference())
        )
        self._output = _DofOutput()
        self._start_lock = threading.Lock()
        self._startup_done = threading.Event()
        self._factory = factory
        if self._backend == "disabled" and self._factory is None:
            self.why = "DOF disabled by user preference"
            self._startup_done.set()
            self._thread = None
            log("DOF for %s: off - %s" % (rom, self.why))
            return
        self._thread = threading.Thread(target=self._run, args=(rom, table_file), daemon=True)
        self._thread.start()
        if not self._startup_done.wait(self.INIT_WAIT_S):
            with self._start_lock:
                if not self._startup_done.is_set():
                    self.why = "DOF did not finish starting in %d s" % self.INIT_WAIT_S
                    self._startup_done.set()
        log("DOF for %s: %s" % (rom, ("up" + (" (%s)" % self.how if self.how else ""))
                                if self.up else "off - " + self.why))

    def _prefer_libdof(self):
        if self._dlls is not None:
            return False
        use_native, _base = _native_dof_eligible(self._backend)
        return use_native

    def _open_libdof(self, table_file, rom, tried):
        libdofs = self._libdof_dlls if self._libdof_dlls is not None else libdof_dll_candidates()
        if not libdofs:
            tried.append("no VPX 10.9 dof64.dll found")
            return None
        base_dir = libdof_base_dir()
        for dll in libdofs:
            if self._startup_done.is_set():
                raise RuntimeError("DOF startup timed out")
            try:
                dof = self._libdof_process(dll, base_dir, table_file, rom)
                dof.Init(self.HOST, table_file, rom)
            except Exception as exc:                        # noqa: BLE001
                tried.append("%s: %s" % (dll, exc))
                # Init() was attempted inside the libdof helper; never silently fall back
                # to a second hardware owner after a backend may have touched physical devices.
                raise _DofInitAttemptError("; ".join(tried)) from exc
            self.how = "VPX 10.9 libdof (%s, base %s)" % (dll, base_dir or "auto")
            if tried:
                self.how += " after " + "; ".join(tried)
            return dof
        return None

    def _libdof_process(self, dll, base_dir, table_file, rom):
        if self._native_cabinet is None or native_dof_overlay is None:
            return _LibDofProcess(dll, base_dir)
        title, kit, expression_source, selected_base = self._native_cabinet
        base_dir = selected_base or base_dir
        if not base_dir:
            return _LibDofProcess(dll, base_dir)
        config = os.path.join(base_dir, "directoutputconfig")
        cwd = config if os.path.isdir(config) and not os.path.isfile(
            os.path.join(config, "GlobalConfig_B2SServer.xml")) else base_dir
        folder = tempfile.TemporaryDirectory(prefix="spike2-dof-")
        try:
            overlay = native_dof_overlay.build(folder.name, base_dir, cwd, table_file, rom,
                                               title, kit, speaker_source=expression_source,
                                               expression_source=expression_source, native_coils=self._native_coils,
                                               native_events=self._native_events)
        except (OSError, ValueError, SyntaxError) as exc:
            log(f"Native DOF configuration overlay skipped: {exc}")
            overlay = None
        if overlay is None:
            folder.cleanup()
            return _LibDofProcess(dll, base_dir)
        self._overlay_folder = folder
        self.spike2_events = overlay.events
        self.button_events = overlay.button_events
        self.legacy_lights = overlay.legacy_lights
        self.caption_events = overlay.captions
        self.existing_events = overlay.existing_events
        if overlay.progress:
            try:
                lamps = _stern_dof_maps().get(title, {}).get("lamps", {})
                self.progress_lamps = {
                    route: tuple(map(tuple, lamps[f"l{logical}"]["leds"]))
                    for logical, route in overlay.progress.items()
                    if lamps.get(f"l{logical}", {}).get("leds")
                }
            except (OSError, ValueError, TypeError) as exc:
                log(f"Native DOF progress lamps could not be loaded for {title}: {exc}")
        if title in ("metallica_spike", "iron_maiden_le"):
            log(f"Native DOF matrix progress for {title}: {len(self.progress_lamps)} ROM lamps")
        self.expression_plan = overlay.expression
        log(f"Native DOF configuration staged for {rom}, with {len(overlay.events)} cabinet event bindings")
        if self.button_events:
            bindings = ", ".join(f"{role} E{number}" for role, number in self.button_events.items())
            log(f"Native DOF cabinet button lights follow the ROM for {rom}: {bindings}")
        if self.legacy_lights:
            numbers = ", ".join(f"S{number}" for number in self.legacy_lights)
            log(f"Native DOF legacy lighting follows the ROM for {rom}: {numbers}")
        log(f"Native DOF expression lighting: {'plan ' + str(overlay.expression) if overlay.expression else 'none'}"
            f" - {overlay.note or 'no reason recorded'}")
        return _LibDofProcess(dll, folder.name, cwd=cwd)

    def _open_legacy(self, table_file, rom, tried):
        try:
            from win32com.client import Dispatch
        except ImportError as exc:
            tried.append("COM activation unavailable: %s" % exc)
        else:
            for name in (self.PROGID, self.CLSID):
                if self._startup_done.is_set():
                    raise RuntimeError("DOF startup timed out")
                try:
                    dof = Dispatch(name)
                except Exception as exc:                    # noqa: BLE001
                    tried.append("activation of %s failed: %s" % (name, exc))
                    continue
                if self._startup_done.is_set():
                    raise RuntimeError("DOF startup timed out")
                try:
                    dof.Init(self.HOST, table_file, rom)
                except Exception as exc:                    # noqa: BLE001
                    tried.append("Init through %s failed: %s" % (name, exc))
                    try:
                        dof.Finish()
                    except Exception as cleanup:            # noqa: BLE001
                        tried.append("cleanup of %s failed: %s" % (name, cleanup))
                        raise _DofInitAttemptError("; ".join(tried)) from cleanup
                    del dof
                    continue
                if tried:
                    self.how = "by its class id after " + "; ".join(tried)
                return dof
        dlls = self._dlls if self._dlls is not None else dof_dll_candidates()
        if not dlls:
            tried.append("no DirectOutputComObject.dll in DOF's folder either")
        for dll, shells in dlls:
            for shell in shells:
                if self._startup_done.is_set():
                    raise RuntimeError("DOF startup timed out")
                try:
                    dof = _DofProcess(dll, shell)
                    dof.Init(self.HOST, table_file, rom)
                except Exception as exc:                    # noqa: BLE001
                    tried.append("%s: %s" % (dll, exc))
                    raise _DofInitAttemptError("; ".join(tried)) from exc
                self.how = "DOF's own %s after %s" % (dll, "; ".join(tried))
                return dof
        return None

    def _open(self, table_file, rom):
        """DOF's object, Init'ed: VPX 10.9 libdof or legacy COM/DirectOutputComObject.dll.

        Never silently falls back to a second hardware owner after Init() was
        attempted and failed on the first backend.
        """
        tried = []
        if self._backend == "native":
            dof = self._open_libdof(table_file, rom, tried)
            if dof is not None:
                return dof
            raise RuntimeError("; ".join(tried))
        if self._backend == "legacy":
            dof = self._open_legacy(table_file, rom, tried)
            if dof is not None:
                return dof
            raise RuntimeError("; ".join(tried))

        prefer_libdof = self._prefer_libdof()
        if prefer_libdof:
            dof = self._open_libdof(table_file, rom, tried)
            if dof is not None:
                return dof
        dof = self._open_legacy(table_file, rom, tried)
        if dof is not None:
            return dof
        if not prefer_libdof:
            dof = self._open_libdof(table_file, rom, tried)
            if dof is not None:
                return dof
        raise RuntimeError("; ".join(tried))

    def _run(self, rom, table_file):
        if pythoncom:
            pythoncom.CoInitialize()
        try:
            self._serve(rom, table_file)
        finally:
            if self._overlay_folder is not None:
                self._overlay_folder.cleanup()
            if pythoncom:
                pythoncom.CoUninitialize()

    def _serve(self, rom, table_file):
        try:
            if self._factory:
                try:
                    dof = self._factory()
                except Exception as exc:                    # noqa: BLE001
                    raise RuntimeError("no %s (%s)" % (self.PROGID, exc))
                dof.Init(self.HOST, table_file, rom)
            else:
                dof = self._open(table_file, rom)
        except Exception as exc:                            # noqa: BLE001
            with self._start_lock:
                if not self._startup_done.is_set():
                    self.why = str(exc)
                    self._startup_done.set()
            return
        with self._start_lock:
            # A timed-out caller may have started B2S. Release any devices Init opened late.
            serve = self.up = not self._startup_done.is_set()
            self._startup_done.set()
        failed = set()
        batch_fn = getattr(dof, "UpdateTableElements", None)
        while serve:
            if batch_fn is not None:
                events = self._output.take_batch(64)
                if not events:
                    break
                try:
                    batch_fn([event.args for event in events])
                    for event in events:
                        event.delivered = True
                        self.sent += 1
                        failed.discard(event.key)
                except Exception as exc:                    # noqa: BLE001
                    for event in events:
                        if event.key not in failed:
                            log("DOF UpdateTableElement%r failed: %s" % (event.args, exc))
                        failed.add(event.key)
                        self._output.failed(event)
                continue
            event = self._output.take()
            if event is None:
                break
            try:
                dof.UpdateTableElement(*event.args)
                event.delivered = True
                self.sent += 1
                failed.discard(event.key)
            except Exception as exc:                        # noqa: BLE001
                if event.key not in failed:
                    log("DOF UpdateTableElement%r failed: %s" % (event.args, exc))
                failed.add(event.key)
                self._output.failed(event)
        try:
            dof.Finish()
        except Exception as exc:                            # noqa: BLE001
            log("DOF Finish failed: %s" % exc)
        log("DOF for %s finished after %d events" % (rom, self.sent))

    def send(self, kind, number, value):
        if self.up:
            # Preserve explicit script events and retain the last level for
            # cleanup if the game exits before the script sends its OFF.
            self._output.put((kind, int(number), int(value)), stateful=True, repeat=True)

    def send_state(self, kind, number, value, *, brightness=False):
        if self._native_cabinet is not None and (
                (kind == "S" and (891 <= number <= 895 or number in (900, 901))) or (kind == "W" and number == 905)
                or (kind == "L" and 901 <= number <= 915)):
            event = f"{kind}{number}"
            if event not in self.spike2_events and not (
                    event in self.base_dof_events and
                    (self.existing_events is None or event in self.existing_events)):
                return None
        if self.up:
            return self._output.put((kind, int(number), int(value)), stateful=True, brightness=brightness)

    def data(self, number, value, *, brightness=False):
        return self.send_state("E", number, value, brightness=brightness)

    def finish(self):
        if self.up:
            self.up = False
            self._output.close()
            if self._thread is not None:
                self._thread.join(timeout=self.FINISH_WAIT_S)
        return self.closed

    @property
    def closed(self):
        return self._thread is None or not self._thread.is_alive()


class B2SHost:
    """B2S.Server's bulbs, set by name (PAD-1304): PADSPIKE2.vbs hands the
    B2S.Server it started over (Controller.PadB2S), and BACKBOX GI lights the
    bulbs the kit names for the title through B2SSetIllumination. The object
    lives in Visual Pinball's process, so the calls go from a thread of their
    own (the poll never waits on Visual Pinball's) with the object marshalled
    to it; *direct* hands a plain object over as it is (the tests')."""

    DISCONNECTED = {
        0x80010108,  # RPC_E_DISCONNECTED
        0x800401FD,  # CO_E_OBJNOTCONNECTED
        0x80010007,  # RPC_E_SERVER_DIED
        0x80010012,  # RPC_E_SERVER_DIED_DNE
    }

    def __init__(self, obj, direct=False):
        self._output = _DofOutput()
        self.up = True
        self.disconnected = False
        self.sent = 0
        self.why = ""
        self.cabinet_snapshot = None
        self.cabinet_state = {}
        self.cabinet_releases = {}
        self.gi_state = {}
        self.gi_seen = False
        self._obj = obj
        self._stream = None
        if not direct and pythoncom:
            self._stream = pythoncom.CoMarshalInterThreadInterfaceInStream(pythoncom.IID_IDispatch, obj)
            self._obj = None
        self._thread = threading.Thread(target=self._run, name="b2s", daemon=True)
        self._thread.start()

    def _run(self):
        if self._stream is None:
            self._serve()
            return
        pythoncom.CoInitialize()
        try:
            self._serve()
        finally:
            pythoncom.CoUninitialize()

    def _serve(self):
        b2s = self._obj
        if self._stream is not None:
            try:
                import win32com.client
                stream, self._stream = self._stream, None
                b2s = win32com.client.Dispatch(pythoncom.CoGetInterfaceAndReleaseStream(
                    stream, pythoncom.IID_IDispatch))
            except Exception as exc:                        # noqa: BLE001
                self.up = False
                self.why = "B2S.Server could not be reached: %s" % exc
                log(self.why)
                return
        failed = set()
        while True:
            event = self._output.take()
            if event is None:
                break
            call, *args = event.args
            try:
                getattr(b2s, call)(*args)
                event.delivered = True
                self.sent += 1
                failed.discard(call)
            except Exception as exc:                        # noqa: BLE001
                info = getattr(exc, "excepinfo", None)
                codes = (getattr(exc, "hresult", None), info[-1] if info else None)
                if any(isinstance(code, int) and (code & 0xFFFFFFFF) in self.DISCONNECTED for code in codes):
                    self.disconnected = True
                    self.up = False
                    self._output.close()
                    log("B2S.Server disconnected during %s: %s" % (call, exc))
                    break
                if call not in failed:
                    log("%s%r failed: %s" % (call, args, exc))
                failed.add(call)
                self._output.failed(event)
        b2s = None
        self.up = False

    def set(self, name, value):
        if self.up:
            self._output.put(("B2SSetIllumination", str(name), int(value)), stateful=True, brightness=True)

    def data(self, number, value, *, brightness=False, repeat=False):
        """A DOF E event through B2S.Server (PAD-1480): B2SSetData with a
        number is what controller.vbs's own DOF sub sends, and B2S.Server's
        DOF plugin takes it as E<number>."""
        if self.up:
            return self._output.put(("B2SSetData", int(number), int(value)), stateful=True,
                                    brightness=brightness, repeat=repeat)

    def finish(self):
        if self.up:
            self.up = False
            self._output.close()
            self._thread.join(timeout=5)
        return self.closed

    @property
    def closed(self):
        return not self._thread.is_alive()


class Bridge:
    """Everything that is not COM: the poll thread, the state, the pipe.
    Testable on its own (see --selftest and tests/test_vpx_bridge.py)."""

    OUTPUT_LOSS_GRACE_S = 0.25

    def __init__(self):
        self.lock = threading.Lock()
        self._dof_lock = threading.RLock()
        self._cabinet_lock = threading.RLock()
        self._retiring_dof = self._retiring_b2s = None
        self._cabinet_host = self._cabinet_release = None
        self._shadow_owns_dof = False
        self._dof_disabled = False
        self._cabinet_reset = set()
        self._cabinet_reset_events = None
        self._switch_echoes = {}
        self._input_lock = threading.Lock()
        self._input_queue = None
        self._input_thread = None
        self._held_input = {}
        self._pause_lock = threading.Lock()
        self.map = VpxMap()
        self.title = ""
        self.rig = None
        self.pipe = None
        self.launch = None                 # the run this bridge started, if any
        self.external_start = ""
        self.attached = False              # the run is up and its tables read
        self.front_done = False            # the started run's LCD window was handed back once
        self.b2s_handed = set()            # ... and each backglass window, once (PAD-893)
        self.front_tries = {}              # hand-backs tried per window (PAD-949)
        self.attached_t = 0.0
        self.ready_t = 0.0                 # ... and when it got there (PAD-963)
        self.lcd_placed = False            # ... and put where the kit says, on top, once
        self.player_placed = False         # Visual Pinball's own window moved where the kit says, once
        self.start_t = 0.0
        self.running = False
        self.paused = False
        self._pending_pause = None
        self._pause_retry_at = 0.0
        self._pause_inflight = None
        self._thread = None
        # lamps: number -> 0/1, as last published; pending: numbers changed
        self.lamp_state = {}
        self.lamp_pending = set()
        # solenoids: number -> 0/1; pending likewise
        self.sol_state = {}
        self.sol_pending = set()
        self.sol_unread_on = set()         # went ON since the table last read them
        self._coil_seen = {}               # (node, idx) -> (fires, until)
        self._coil_off_at = {}             # (node, idx) -> monotonic s
        self.sw_ids = {}                   # (node, input bit) -> switch id
        self._button_coils = {}            # (node, idx) -> button input bit
        # PAD-1304: the cabinet's own lights (BACKBOX GI, the START and
        # LOCKDOWN buttons) where the title's tables put them, the kit's
        # cabinet settings, and the backglass handed over for BACKBOX GI
        self.cab_leds = {}
        self.cab_strips = None             # PAD-1571: padcabinet.cabinet_strips
        self._strip_layout = None
        self._strip_planes = ()
        self._strip_pixels = None
        self._strip_output = ()
        self.cab_shaker = None             # PAD-1460: (node, idx) of the SHAKER MOTOR, None = none
        self.cab = padcabinet.settings({})
        self._dof_rom = ""
        self._dof_table_file = ""
        self._auto_strips = None
        self._cab_speaker_base = 0
        self._strip_brightness = padcabinet.STRIP_BRIGHTNESS_DEFAULT
        self._speaker_brightness = SPEAKER_EXPRESSION_BRIGHTNESS_PERCENT
        self.b2s = None
        # switch id -> [((node, idx), release_now)]: the board-fired coils
        # each switch fires, from the last poll, so set_switch can turn the
        # coil on (and off) at once instead of a poll later
        self._rule_coils = {}
        self.mrg = bytes(padsw.MAX_ID)     # the guest's merged switch truth
        self.mech_pos = {}                 # GetMech number -> steps (PAD-1228)
        self._frame_mechs = {}
        self.frame_lamps = None
        self.max_id = padsw.MAX_ID         # one past the highest switch id (set_game)
        self.polls = 0
        self.poll_fail = 0
        self._native_poll_mark = None
        self._lamp_block = None
        self._coil_block = None
        self._mech_block = None
        self._coil_data = None
        self._coil_generation = None      # (guest clock origin, total fire count)
        self._coil_time = 0.0
        self._coil_input_mark = 0
        self._input_revision = 0
        self._output_missing_since = None
        self._outputs_cleared = False
        self._next_table_read = time.monotonic() + 2.0
        self.last_poll_ms = 0.0
        self._fake = {}                    # name -> state for switch_fakes
        self._early = {}                   # switch id -> level the table set before the run was up
        self.dof = None                    # DofHost, when the table asked for DOF
        self.own_sols = {}                 # number -> (node, index) the table's script gave (PAD-1303)

    # -- lifecycle
    def set_game(self, title):
        mapping = VpxMap(title)
        # a coil number the table's own script gave (padvpx stubs, PAD-1303)
        # outlives the map: tables name their game in Table_Init, after the
        # stubs' top-level code has said its numbers
        with self.lock:
            self.title = title
            self.map = mapping
            if self.dof is not None:
                self.dof.base_dof_events = mapping.base_dof_events
            self.map.solenoids.update(self.own_sols)
            self.map.index_coil_aliases()
            self._lamp_block = self._coil_block = self._mech_block = None
            self._frame_mechs.clear()
            self._switch_echoes.clear()
        self.max_id = padsw.MAX_ID
        log("game %s: map %s (%s): switches=%d solenoids=%d lamp groups=%d"
            % (title, self.map.path or "NONE", self.map.platform, len(self.map.switch_rewrite),
               len(self.map.solenoids), len(self.map.lamp_groups)))

    @property
    def native_title(self):
        return getattr(self.map, "game", None) or self.title

    def own_solenoid(self, n, coil):
        """`Controller.PadSolenoid(n) = Array(node, index)` (PAD-1303): the
        table's script names a coil the map has no number for, so core.vbs's
        SolCallback(n) hears it. False (and a log line) when n is not 1 to
        the map's solenoid_max, or `coil` is not two numbers."""
        try:
            n = int(n)
            node, idx = (int(v) for v in coil)
        except (TypeError, ValueError):
            log("PadSolenoid %r = %r: want a number and Array(node, index)" % (n, coil))
            return False
        if not 0 < n <= self.map.sol_max or not (0 <= node < 16 and 0 <= idx < 16):
            log("PadSolenoid %d = (%d, %d): outside 1..%d or not a coil" % (n, node, idx, self.map.sol_max))
            return False
        with self.lock:
            self.own_sols[n] = (node, idx)
            self.map.solenoids[n] = (node, idx)
            self.map.index_coil_aliases()
            primary = self._sol_number(node, idx)
            if primary in self.sol_state:
                self._sol_set(n, self.sol_state[primary])
        log("table: coil (%d, %d) is solenoid %d" % (node, idx, n))
        return True

    def _sol_number(self, node, idx):
        return sol_number(node, idx)

    def _rig_up(self, data):
        """A fresh read of the run's output block says the game is up."""
        return bool(data) and coilmap.has_magic(data)

    def dof_init(self, rom, table_file, factory=None, *, native_run="", backend=None):
        """Start DOF for the table's ROM name (PADSPIKE2.vbs, before it
        starts B2S.Server). True when DOF is up; a second call for the same
        name keeps the one that is up (the table's Reset key). A clone ROM
        whose config DOF keys by its parent gets the parent's (PAD-948)."""
        from native_session import CABINET_TABLES, dof_context, dof_settings

        session_title, selected_base, session_backend, player_dir = dof_context(native_run)
        backend = backend or session_backend or None
        self._dof_disabled = factory is None and (backend == "disabled" or _dof_backend_preference() == "disabled")
        if self._dof_disabled:
            log("DOF disabled by user preference; skipping DOF initialization for %s" % rom)
            return False
        if factory is None and not native_run:
            _vpx_dirs, _ini, dof_enable, _dof_path, b2s_enable = _vpx_10_9_info()
            if dof_enable == "1" and b2s_enable == "1":
                log("DOF ownership warning: direct VPX launch with both [Plugin.DOF] and [Plugin.B2S] enabled "
                    "may cause VPX's native DOF plugin to contend for cabinet hardware. Launch via SPIKE 2 VPX "
                    "or an exported launch script for session-scoped Plugin.DOF isolation.")

        original_table, prepared_strips = dof_settings(native_run)
        if backend == "native" and not original_table:
            log("DOF for %s: off - no original table in the native launch session" % rom)
            return False
        table_file = original_table or table_file
        orig_rom = rom
        rom = (dof_rom_for(rom, table_file, dirs=[selected_base]) if backend == "native" and selected_base
               else dof_rom_for(rom, table_file))
        native_cabinet = None
        if factory is None and backend == "native" and native_dof_overlay is not None:
            title = self.native_title or session_title
            if title:
                kit = padlaunch.kit_load()
                if selected_base and (
                        title in native_dof_overlay.ALIASES_BY_TITLE
                        or native_dof_overlay._base_title(title) in native_dof_overlay.ALIASES_BY_TITLE):
                    try:
                        selected_rom = native_dof_overlay.resolve_rom(selected_base, table_file, rom, title)
                    except (OSError, ValueError, SyntaxError) as exc:
                        log(f"Native DOF ROM profile check skipped: {exc}")
                    else:
                        if selected_rom != rom:
                            log(f"Native DOF ROM profile: {rom} uses existing cabinet rules for {selected_rom}")
                            rom = selected_rom
                tables = os.path.join(native_run, CABINET_TABLES, title)
                if not os.path.isfile(os.path.join(tables, "device_xy.txt")):
                    tables = os.path.join(native_run, "volatile", "dump", "tables", title)
                expression_source = padcabinet.cabinet_strips(tables, allow_rom_fallbacks=True) is not None
                native_cabinet = title, kit, expression_source, selected_base
        self._dof_rom = rom
        self._dof_table_file = table_file
        loaded_kit = padlaunch.kit_load()
        self._strip_brightness, self._speaker_brightness = padcabinet.expression_brightness(loaded_kit)
        if factory is None and dof_config is not None and backend != "native":
            if padcabinet.strip_mode(loaded_kit) == "auto":
                try:
                    if prepared_strips is None:
                        dirs, write_root, sync_allowed = _isolated_dof_dirs(backend)
                        roms = [rom] if not orig_rom or rom == orig_rom else [rom, orig_rom]
                        plan = dof_config.auto_configure(
                            dirs, loaded_kit, table_file=table_file, roms=roms,
                            sync=sync_allowed, allowed_write_root=write_root,
                        )
                        prepared_strips = dof_config.prepared_expression_plan(plan)
                        log("DOF auto strips: %s" % plan.status)
                    self._apply_expression_plan(prepared_strips)
                except Exception as exc:                    # noqa: BLE001
                    log("DOF auto strips skipped: %s" % exc)
        with self._dof_lock:
            if self.dof and self.dof.up and self.dof.rom == rom:
                return True
            if not self.dof_finish():
                log("DOF for %s is waiting for the previous host to release its devices" % rom)
                return False
            if self._retiring_b2s is not None and not self._retiring_b2s.closed:
                log("DOF for %s is waiting for the previous B2S output worker" % rom)
                return False
            if backend is None:
                self.dof = DofHost(rom, table_file, factory=factory)
            else:
                options = {"native_cabinet": native_cabinet,
                           "native_coils": dict(self.map.dof_sols),
                           "native_events": self.map.existing_dof_events()} if native_cabinet is not None else {}
                if backend == "native" and player_dir:
                    options["libdof_dlls"] = libdof_dll_candidates([player_dir])
                self.dof = DofHost(rom, table_file, factory=factory, backend=backend, **options)
            self.dof.base_dof_events = self.map.base_dof_events
            if backend == "native" and self.dof.up and padcabinet.strip_mode(padlaunch.kit_load()) == "auto":
                expression_plan = getattr(self.dof, "expression_plan", None)
                if session_backend != "native":
                    expression_plan = expression_plan or prepared_strips
                self._apply_expression_plan(expression_plan or (0, 1))
            return self.dof.up

    def shadow_dof_init(self, native_run="", *, legacy_player=False, rom=""):
        """Start a host for scripted tables when B2S does not supply DOF."""
        from native_session import b2s_plugins_off, configured_runtime, dof_context

        self._shadow_owns_dof = False
        if not native_run and configured_runtime() is None:
            return False
        self._dof_disabled = _dof_backend_preference() == "disabled"
        if self._dof_disabled:
            return False
        # The session owns DOF only where its launch actually turned B2S's
        # plugins off: a B2STableSettings.xml it could not change leaves a
        # classic B2S loading DirectOutput, and two hosts would fight over it.
        session_owns = bool(native_run and dof_context(native_run)[2]
                            and b2s_plugins_off(native_run))
        if self.b2s and self.b2s.up and not session_owns:
            modern_b2s = not legacy_player and _vpx_10_9_info()[-1] == "1"
            if not modern_b2s and any(
                os.path.isfile(os.path.join(folder, arch, "DirectOutput.dll"))
                for folder in _dof_dirs(b2s_only=True) for arch in ("", "x64")
            ):
                # A classic B2S backglass can load DirectOutput itself.
                # Keep forwarding through that existing route.
                return False
        rom = rom or getattr(self.map, "b2s_name", None) or self.title
        self._shadow_owns_dof = self.dof_init(rom, "", native_run=native_run)
        return self._shadow_owns_dof

    def dof_send(self, kind, number, value):
        with self.lock:
            host = self.dof
            if host and not self._outputs_cleared:
                host.send(kind, number, value)

    def dof_finish(self):
        with self._dof_lock:
            if self.dof is not None:
                self._retiring_dof, self.dof = self.dof, None
                if self._retiring_dof.finish() is not False:
                    self._retiring_dof = None
            if self._retiring_dof is not None and self._retiring_dof.closed:
                self._retiring_dof = None
            return self._retiring_dof is None

    def _poll_dof(self, data, *, cabinet=True):
        """The machine's coils and lights, as the ROM's S and L for DOF: a
        coil on its state (the board-fired ones included), a lamp lit when
        any of its LEDs is, a flasher at its LED's level."""
        host = self.dof
        if host is None or not host.up:
            return
        if host.how.startswith("VPX 10.9 libdof") and getattr(self, "_stern_award_host", None) is not host:
            if padlaunch.kit_load().get("native_stern_captions"):
                from spike2_metallica_awards import attach
                attach(self, host, log)
            else:
                self._stern_award_host = host
        m = self.map
        if self._poll_dof_lamps(host, m, data):
            # Coil edges already go through _coil_set. Reconcile when a host
            # first sees the frame or the flasher levels may have changed.
            with self.lock:
                for n, key in m.dof_sols.items():
                    level = max(host.flashers.get(n, 0), int(bool(self.sol_state.get(sol_number(*key)))))
                    host.send_state("S", n, level)
        if cabinet:
            fixed, strips = self._cab_snapshot(data)
            for role, number in getattr(host, "button_events", {}).items():
                if self.cab.get(f"dof_{role}"):
                    continue
                level = self._cab_light_level(data, role, fallback=padcabinet.AUTO_BUTTON_CHANNELS[role])
                if level is not None:
                    fixed += ((number, level),)
            self._apply_cabinet_events(host, (fixed, strips))
            if host.cabinet_snapshot is not None:
                self._note_strips("PAD's own DOF", host.cabinet_snapshot[1])

    def _poll_dof_lamps(self, host, mapping, data):
        source = (mapping, data[20:coilmap.COIL_OFF],
                  data[coilmap.HI_OFF:coilmap.HI_READ] if len(data) >= coilmap.HI_READ else b"")
        previous = host.lamp_source
        if source == previous:
            return False
        if previous is not None and previous[0] is not mapping:
            old = previous[0]
            for n in old.dof_lamps.keys() - mapping.dof_lamps.keys():
                host.send_state("L", n, 0, brightness=True)
            for n in (old.dof_sols.keys() | old.dof_flashers.keys()) - (mapping.dof_sols.keys() | mapping.dof_flashers.keys()):
                host.send_state("S", n, 0)
        progress = getattr(host, "progress_lamps", {})
        for n, leds in mapping.dof_lamps.items():
            if ("L", n) not in progress:
                on = any(self._led_level(data, node, index) >= LAMP_ON for node, index in leds)
                host.send_state("L", n, on, brightness=True)
        for (kind, number), leds in progress.items():
            on = any(self._led_level(data, node, index) >= LAMP_ON for node, index in leds)
            host.send_state(kind, number, on, brightness=True)
        for n, (leds, inverted) in getattr(host, "legacy_lights", {}).items():
            on = any(self._led_level(data, node, index) >= LAMP_ON for node, index in leds)
            if inverted:
                # An all-zero frame at boot cannot distinguish boot from a
                # playfield blackout. Wait until the game has lit its GI once.
                host.legacy_gi_seen |= on
                if not host.legacy_gi_seen:
                    continue
                on = not on
            host.send_state("S", n, on)
        flashers = {}
        for n, leds in mapping.dof_flashers.items():
            level = max(self._led_level(data, node, index) for node, index in leds)
            flashers[n] = level if level >= LAMP_ON else 0
            if n not in mapping.dof_sols:
                host.send_state("S", n, flashers[n], brightness=True)
        host.lamp_source, host.flashers = source, flashers
        return True

    #: how often the controller log says what the strips sent DOF (PAD-1603)
    STRIP_LOG_S = 30.0

    def _note_strips(self, route, events, now=None):
        """The light strips in the controller log (PAD-1603): the first time
        they light, and every STRIP_LOG_S what they showed and how many
        changes went to DOF, or that the game kept them dark. Mike St P's
        report after a minute of Jaws named the strips' E numbers and nothing
        of what was sent on them, so it could not say whether PAD or the DOF
        config left his side LEDs dark."""
        base, parts = self.cab.get("dof_strips"), self.cab.get("strip_parts", 1)
        if not base or not getattr(self, "cab_strips", None):
            return
        now = time.monotonic() if now is None else now
        top = base + 2 * parts * len(padcabinet.STRIP_COLOURS)
        sl = getattr(self, "_strip_log", None)
        if sl is None:
            sl = self._strip_log = {"t": now, "prev": {}, "sent": 0, "polls": 0, "lit": 0,
                                    "shown": [], "first": True, "events": None, "lights": []}
        if sl["events"] is not events or sl.get("range") != (base, parts):
            st = {n: v for n, v in events if base <= n < top}
            sl["sent"] += sum(1 for n, v in st.items() if sl["prev"].get(n) != v)
            sl["prev"] = st
            sl["range"] = base, parts
            sl["lights"] = padcabinet.strip_lit(base, parts, sorted(st.items()))
            sl["events"] = events if isinstance(events, tuple) else None
        sl["polls"] += 1
        lit = sl["lights"]
        if lit:
            sl["lit"] += 1
            for _n, w, _v in lit:
                if w not in sl["shown"]:
                    sl["shown"].append(w)
            if sl["first"]:
                sl["first"] = False
                log("DOF strips: first lit, %s, to %s" % (
                    ", ".join("E%d = %d (%s)" % (n, v, w) for n, w, v in lit), route))
        if now - sl["t"] < self.STRIP_LOG_S:
            return
        secs = now - sl["t"]
        if sl["lit"]:
            log("DOF strips, last %.0f s, to %s: %d changes sent, lit in %d of %d polls, showed %s; now %s"
                % (secs, route, sl["sent"], sl["lit"], sl["polls"], ", ".join(sl["shown"]),
                   ", ".join("E%d = %d (%s)" % (n, v, w) for n, w, v in lit) or "dark"))
        else:
            source = self.cab_strips["source"]
            if source == "speakers":
                source = "speaker lights"
            log("DOF strips, last %.0f s, to %s: the game lit none of its %s, so E%d-E%d stayed 0"
                % (secs, route, source, base, top - 1))
        sl.update(t=now, sent=0, polls=0, lit=0, shown=[])

    def _cab_events(self, data):
        buttons_and_shaker, strips = self._cab_snapshot(data)
        return [*buttons_and_shaker, *strips]

    def _cab_light_level(self, data, key, *, fallback=()):
        leds = self.cab_leds.get(key) or fallback
        if not leds:
            return None
        level = max(self._led_level(data, node, index) for node, index in leds)
        return level if level >= LAMP_ON else 0

    def _cab_snapshot(self, data):
        """[(E number, value)] of the cabinet's own DOF events: the buttons'
        LEDs (PAD-1304) and the machine's shaker motor, on while the game
        drives it (PAD-1460; the board stops a timed shake itself)."""
        out = []
        for key, n in (("start", self.cab["dof_start"]), ("lockdown", self.cab["dof_lockdown"])):
            if n:
                level = self._cab_light_level(data, key)
                if level is not None:
                    out.append((n, level))
        n = self.cab["dof_shaker"]
        if n and self.cab_shaker:
            out.append((n, 1 if self.sol_state.get(self._sol_num(self.cab_shaker)) else 0))
        return tuple(out), self._cab_strip_events(data)

    def _apply_expression_plan(self, prepared):
        self._auto_strips = prepared
        self.cab["dof_strips"], self.cab["strip_parts"] = prepared[:2]
        # The old unmarked third item could also drive the matrix and undercab.
        self._cab_speaker_base = prepared[2] if prepared[3:] == ("speakers",) else 0

    def _cab_strip_events(self, data):
        base, parts = self.cab.get("dof_strips"), self.cab.get("strip_parts", 1)
        speaker_base = self._cab_speaker_base
        strips = self.cab_strips
        if not (base or speaker_base) or not strips:
            return ()
        layout_key = (base, parts, speaker_base)
        if self._strip_layout is None or self._strip_layout[0] is not strips or self._strip_layout[1:] != layout_key:
            # Compare complete LED banks for each node used by the strip.
            # Slices compare in bulk and unrelated nodes can animate freely.
            banks = {(node, idx >= 96) for side in strips["sides"][:2] for pixel in side
                     for node, idx in pixel.values()}
            self._strip_planes = tuple(
                (coilmap.HI_OFF + node * coilmap.HI_IDX, coilmap.HI_IDX) if high else (20 + node * 96, 96)
                for node, high in sorted(banks))
            self._strip_layout = (strips, *layout_key)
            self._strip_pixels = None
        pixels = (len(data) >= coilmap.HI_READ, *(data[start:start + size] for start, size in self._strip_planes))
        if pixels != self._strip_pixels:
            level = lambda node, index: self._led_level(data, node, index)
            strip_pct = getattr(self, "_strip_brightness", padcabinet.STRIP_BRIGHTNESS_DEFAULT)
            speaker_pct = getattr(self, "_speaker_brightness", SPEAKER_EXPRESSION_BRIGHTNESS_PERCENT)
            events = padcabinet.strip_events(base, parts, strips, level, LAMP_ON)
            if strip_pct != 100:
                events = [(number, (value * strip_pct + 50) // 100) for number, value in events]
            speaker_events = padcabinet.summary_strip_events(speaker_base, strips, level, LAMP_ON)
            events.extend(
                (number, (value * speaker_pct + 50) // 100)
                for number, value in speaker_events
            )
            self._strip_output = tuple(events)
            self._strip_pixels = pixels
        return self._strip_output

    def _poll_b2s_dof(self, data):
        """The cabinet's E events through B2S.Server when PAD hosts no DOF of
        its own (PAD-1480): an original table PAD drives (vpxshadow) keeps the
        DOF its controller.vbs started inside B2S.Server, and Mike St P's Jaws
        shaker never reached it."""
        host = self.b2s
        if host is None or not host.up:
            return
        snapshot = self._cab_snapshot(data)
        if not host.cabinet_state and any(snapshot):
            log("DOF: the cabinet's E events (start E%s, lockdown E%s, shaker E%s, strips %s) go to"
                " the DOF in B2S.Server" % (self.cab["dof_start"] or "-", self.cab["dof_lockdown"] or "-",
                                            self.cab["dof_shaker"] or "-", self._strips_words()))
        self._apply_cabinet_events(host, snapshot)
        if host.cabinet_snapshot is not None:
            self._note_strips("the DOF in B2S.Server", host.cabinet_snapshot[1])

    def _apply_cabinet_events(self, host, snapshot, *, release=False):
        with self._cabinet_lock:
            if not release and (snapshot == host.cabinet_snapshot or host not in (self.dof, self.b2s)):
                return ()
            previous = host.cabinet_state
            fixed, strips = snapshot
            strip_levels = dict(strips)
            levels = dict(fixed)
            levels.update(strip_levels)
            retired = {n: event for n, event in host.cabinet_releases.items() if not event.delivered}
            for n, v in previous.items():
                if (v or release) and n not in levels:
                    event = host.data(n, 0)
                    if event is not None and not event.delivered:
                        retired[n] = event
            for n, v in levels.items():
                retired.pop(n, None)
                if previous.get(n) != v:
                    host.data(n, v, brightness=n in strip_levels)
            host.cabinet_releases = retired
            host.cabinet_state = levels
            host.cabinet_snapshot = snapshot
            return tuple(retired.values())

    def _tell_no_e_route(self):
        if self._cab_speaker_base or any(
            self.cab.get(key) for key in ("dof_start", "dof_lockdown", "dof_shaker", "dof_strips")
        ):
            log("DOF cabinet events have no active host. Check DirectOutput and B2S, "
                "or prepare a new copy of an older scripted table.")

    def b2s_attach(self, obj, direct=False):
        """PADSPIKE2.vbs's B2S.Server, once it runs (PAD-1304). A second
        call (the table's Reset) replaces the first."""
        with self._dof_lock:
            if self._retiring_b2s is not None and not self._retiring_b2s.closed:
                log("B2S.Server is waiting for the previous output worker")
                return False
            try:
                replacement = B2SHost(obj, direct=direct)
            except Exception as exc:                        # noqa: BLE001
                log("B2S.Server not taken: %s" % exc)
                return False
            with self._cabinet_lock:
                self._retiring_b2s, self.b2s = self.b2s, replacement
                if self._retiring_b2s is not None:
                    releases = self._release_outputs(self._retiring_b2s, "B2SSetData")
                    self._retiring_b2s._output.close_after_release(releases)
        log("B2S.Server handed over; BACKBOX GI bulbs for %s: %s"
            % (self.title, ", ".join(self.cab["gi_bulbs"].get(self.title, [])) or "none named"))
        return True

    def b2s_dof(self, number, value):
        """Queue an E event from the table's B2S fallback route."""
        if self._dof_disabled:
            return
        if self._shadow_owns_dof:
            self.dof_send("E", number, value)
            return
        with self._cabinet_lock:
            host = self.b2s
            if host is None:
                return
            with self.lock:
                if (not self._outputs_cleared and host.up and not (self.dof and self.dof.up)
                        and self._cabinet_route_ready(host)):
                    host.data(number, value, repeat=True)

    def _release_outputs(self, host, kind=None):
        with self._cabinet_lock:
            releases = host._output.release(kind)
            host.cabinet_snapshot = ((), ())
            host.cabinet_state.clear()
            host.cabinet_releases = {event.key[1]: event for event in releases
                                     if event.key[0] == (kind or "E")}
            return releases

    def b2s_finish(self):
        with self._dof_lock:
            retiring = self._retiring_b2s
            if retiring is not None and retiring.finish():
                self._retiring_b2s = None
            if self.b2s is not None:
                with self._cabinet_lock:
                    host, self.b2s = self.b2s, None
                    self._release_outputs(host, "B2SSetData")
                if host.finish() is False and self._retiring_b2s is None:
                    self._retiring_b2s = host
            if self._retiring_b2s is not None and self._retiring_b2s.closed:
                self._retiring_b2s = None
            return self._retiring_b2s is None

    def _poll_b2s(self, data):
        """BACKBOX GI on the backglass: each bulb the kit names for the
        title lit while the backbox's GI is, out while it is out. Not before
        the run has shown it lit once: jaws_le's attract never lit it under
        the emulator (node 0 dark throughout, 2026-11-14), and a backglass
        put dark by a light the run does not drive would be worse than one
        left as B2S shows it."""
        host = self.b2s
        if host is None or not host.up:
            return
        bulbs = self.cab["gi_bulbs"].get(self.title)
        leds = self.cab_leds.get("backbox_gi")
        if not bulbs or not leds:
            return
        on = 1 if max(self._led_level(data, nd, ix) for nd, ix in leds) >= LAMP_ON else 0
        if on:
            host.gi_seen = True
        elif not host.gi_seen:
            return
        for name in bulbs:
            if host.gi_state.get(name) != on:
                host.gi_state[name] = on
                host.set(name, on)

    def run(self):
        """Attach to the title's run, or START one (padlaunch) when none is
        up and a card for the title is known: Run returns at once, the poll
        thread attaches when the game is up, and the table plays from then
        on - switches before that are kept and handed over at attach (the
        table's trough, set once at its Init), Visual Pinball never waits."""
        from native_rig import NativeRig
        from native_session import NativeLaunch, configured_runtime, open_player, registered_card

        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("Wait for the previous Stern runtime to stop.")
        log(f"{padlaunch.CONTROLLER_RUN} {self.title or self.native_title}")
        self._find_player(unique=True)
        self.rig = NativeRig.discover(self.native_title, getattr(self, "player_hwnd", 0))
        native = configured_runtime()
        direct = self.rig is None
        if direct and native is not None and sys.platform != "win32":
            # Linux (the VPX plugin's sidecar): no player window to check;
            # the session ends with Visual Pinball, the sidecar's parent
            import native_posix

            card = registered_card(self.title)
            if not card:
                raise RuntimeError(f"No SPIKE 2 card is known for {self.native_title}: padvpx card <title> <image>.")
            direct_launch = NativeLaunch(self.title, card, runtime=native, owner=native_posix.owner())
        elif direct:
            if native is None:
                raise RuntimeError("The Windows-native SPIKE 2 runtime is not configured. Open Setup for details.")
            from padvpx import require_table_player

            import vpxsetup

            if not getattr(self, "player_hwnd", 0):
                raise RuntimeError("Could not identify Visual Pinball X. Open the table through SPIKE 2 VPX.")
            player, owner = open_player(self.player_hwnd)
            try:
                legacy_player = vpxsetup.legacy_native_player_supported(player)
                if not legacy_player and not (vpxsetup.native_player_supported(player)
                                              and vpxsetup.native_lcd_installed(player)):
                    raise RuntimeError(f"Use {vpxsetup.NATIVE_PLAYER_REQUIREMENT}. "
                                       "VPX 10.9 also requires the SPIKE 2 LCD plugin.")
                require_table_player(padlaunch.table_map(self.title), player)
                card = registered_card(self.title)
                if not card:
                    raise RuntimeError(f"Import a Windows-local SPIKE 2 card for {self.native_title} first.")
                direct_launch = NativeLaunch(self.title, card, runtime=native, owner=owner)
                if legacy_player:
                    import vpx_lcd

                    direct_launch.display_rect = vpx_lcd.legacy_native_target()
            except BaseException:
                owner.Close()
                raise
        self.external_start = "native engine"
        self.pipe = None
        self._pending_pause = None
        self._pause_inflight = None
        self.launch = None
        self.attached = False
        self._lamp_block = self._coil_block = self._mech_block = None
        self._coil_generation = None
        self._native_poll_mark = None
        self._output_missing_since = None
        self._outputs_cleared = False
        self._coil_seen.clear()
        self._coil_off_at.clear()
        self._frame_mechs.clear()
        self._next_table_read = time.monotonic() + 2.0
        self.ready_t = 0.0
        self.start_t = time.monotonic()
        self.front_done = False            # the LCD window's first grab is undone once, never again
        self.b2s_handed = set()            # backglass windows whose first grab was undone (PAD-893)
        self.front_tries = {}
        self._on_top = None
        self._top_hwnd = 0
        self._top_fight = {}
        self.lcd_placed = False
        self.lcd_tries = 0
        self.lcd_stable = 0
        self.player_placed = False
        self.player_aspect = None
        self._player_seen = self._player_settled = None
        self._player_client = self._player_unfill = self._player_filled = None
        if direct:
            self.launch = direct_launch
        else:
            log("rig: %s -> %s" % (self.rig.how, self.rig.dump))
        if direct:
            log("starting the native engine for %s" % self.native_title)
        else:
            log("waiting for the launcher's native engine readiness")
        self.running = True
        self._start_input_worker()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        if sys.platform == "win32" and not getattr(self, "_grips", None):
            try:
                self._grips = PlayerGrips(self)
            except Exception as exc:                        # noqa: BLE001
                log("player grips not started: %s" % exc)
        log("run")

    def _attach(self, data, pipe):
        """Publish the native input connection and read the game tables."""
        # PAD-878: what the table said while the game booted. A table sets its
        # trough once, at Init - Star Wars' physical trough by PadTroughSync,
        # the others by bsTrough.Balls - long before a run it started is up,
        # and those edges used to be dropped. The renderer's own boot fill
        # covered for it only where the slot had the title's switch list: on
        # Star Wars Pro's first run (its list cannot be read from the binary)
        # the game came up on an empty trough and searched for its balls.
        # Publish the pipe only after replay so a live edge cannot overtake
        # an older boot input. Preserve levels already written on the pipe.
        with self._input_lock:
            early = {sid: level for sid, level in sorted(self._early.items()) if sid not in pipe.held}
            for sid, level in early.items():
                pipe.set(sid, level)
            with self.lock:
                self.pipe = pipe
                self._early = {}
        if early:
            log("handed the game %d switch(es) the table set while it booted: %s"
                % (len(early), " ".join("%d=%d" % kv for kv in early.items())))
        self._read_tables(data)
        for name, f in self.map.fakes.items():
            if f.get("kind") == "latch":
                # PAD-968: a latched post starts down (open), as the game leaves it
                self._fake[name] = {"up": 0, "was": (0, 0)}
                self.pipe.set(f["switch"], 0)
                self._sol_set(int(f["solenoid"]), 0)
                continue
            self._fake[name] = {"open": 0}
            self.pipe.set(f["closed"], 1)
            self.pipe.set(f["open"], 0)
        self.attached = True
        self.attached_t = self.ready_t = time.monotonic()
        log("attached to %s after %.0f s" % (self.rig.how, self.attached_t - self.start_t))

    # -- PAD-940: the loading window, while a run this bridge started comes up
    def _loading_start(self):
        """padloading.py where the game's screen goes, for a run this bridge
        starts: a minute and more of nothing read as broken. Its own
        process (Tk), so nothing here waits on it; Windows only."""
        self._loading = None
        if sys.platform != "win32":
            return
        self._loading_file = os.path.join(os.path.dirname(LOG), "padloading-%s.txt" % (self.title or "game"))
        try:
            os.remove(self._loading_file)
        except OSError:
            pass
        exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = exe if os.path.isfile(exe) else sys.executable
        try:
            at = os.path.getsize(self.launch.logfile)       # this run's lines start here (PAD-964)
        except OSError:
            at = 0
        cmd = [exe, os.path.join(HERE, "padloading.py"), self.title or "", self.launch.logfile,
               self._loading_file, "--parent", str(os.getpid()), "--from", str(at)]
        took = (padlaunch.kit_load().get("start_s") or {}).get(self.title)
        if took:
            cmd += ["--expect", "%d" % took]
        try:
            self._loading = subprocess.Popen(cmd, cwd=HERE, creationflags=0x08000000)
            log("loading window up for %s%s" % (self.title, " (%d s last time)" % took if took else ""))
        except OSError as exc:
            log("loading window not started: %s" % exc)

    @staticmethod
    def _loading_kill(proc):
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:                                   # noqa: BLE001
            pass

    def _loading_end(self, word, took=None):
        """`up` closes it; `failed <why>` shows why, then closes it. The time
        a start took paces the next one's bar."""
        if not getattr(self, "_loading", None):
            return
        proc, self._loading = self._loading, None
        try:
            with open(self._loading_file, "w", encoding="utf-8") as f:
                f.write(word)
        except OSError as exc:
            log("loading window not told %s: %s" % (word, exc))
        wait = {"up": 0.0, "stop": 2.0}.get(word, 10.0)
        kill = threading.Timer(wait, self._loading_kill, (proc,))
        kill.daemon = True
        kill.start()
        if took:
            try:
                kit = padlaunch.kit_load()
                kit.setdefault("start_s", {})[self.title] = int(round(took))
                padlaunch.kit_save(kit)
            except (OSError, ValueError) as exc:
                log("start time not kept: %s" % exc)

    def _read_tables(self, data):
        """The run's switch table (the rig writes it a little after the game
        is up, so a run this bridge started may be read again) and the
        flipper buttons' coils for a run without the rule plane."""
        self.sw_ids = self.rig.switch_ids(self.native_title)
        ver = struct.unpack_from("<I", data, 4)[0]
        log("switch table: %d ids; padled version %d%s"
            % (len(self.sw_ids), ver, "" if ver >= 7 else
               " (no coil-rule plane: button coils assumed live)"))
        # the flipper buttons' coils, for a run without the rule plane:
        # {coil: the board input of its button}, from the map's cabinet ids
        self._button_coils = {}
        cab = self.map.cabinet
        by_id = {v: k for k, v in self.sw_ids.items()}       # id -> (node, bit)
        for coil, key in ((self.map.coil(48), "left_flipper"),
                          (self.map.coil(46), "right_flipper"),
                          (self.map.coil(36), "up_left_flipper")):
            sid = cab.get(key, 0) - 1000
            if coil and sid in by_id:
                self._button_coils[coil] = by_id[sid][1]
        try:
            self._read_cabinet()
        except Exception as exc:                        # noqa: BLE001
            log("cabinet lights not read: %s" % exc)

    def _read_cabinet(self, tables_dir=None, kit=None, *, dof_dirs=None):
        """The cabinet's lights on this title's boards and the kit's cabinet
        settings (PAD-1304), read with the run's tables."""
        from native_rig import NativeRig

        if tables_dir is None:
            if isinstance(self.rig, NativeRig):
                tables_dir = self.rig.cabinet_tables_dir(self.native_title)
            elif hasattr(self.rig, "tables_dir"):
                tables_dir = self.rig.tables_dir(self.native_title)
        if tables_dir is None:
            tables_dir = os.path.join(self.rig.dump, "tables", self.native_title or "")
        self.cab_leds = padcabinet.cabinet_leds(tables_dir)
        loaded_kit = padlaunch.kit_load() if kit is None else kit
        self.cab = padcabinet.settings(loaded_kit)
        self._strip_brightness, self._speaker_brightness = padcabinet.expression_brightness(loaded_kit)
        try:                                # PAD-1460: the shaker, for DOF
            self.cab_shaker = coilmap.shaker_address(os.path.join(tables_dir, "device_xy.txt"))
        except Exception:                                   # noqa: BLE001
            self.cab_shaker = None
        try:                                # PAD-1571: the light strips, for DOF
            dof = self.dof
            allow_rom_fallbacks = (isinstance(self.rig, NativeRig) and dof is not None
                               and dof.up and dof._backend == "native")
            self.cab_strips = padcabinet.cabinet_strips(tables_dir, allow_rom_fallbacks=allow_rom_fallbacks)
        except Exception as exc:                            # noqa: BLE001
            self.cab_strips = None
            log("DOF strip source could not be read: %s" % exc)
        if self.cab_strips is None:
            device_table = os.path.join(tables_dir, "device_xy.txt")
            if not os.path.isfile(device_table):
                log("DOF strip source: device table missing at %s" % device_table)
        self._cab_speaker_base = 0
        if (padcabinet.strip_mode(loaded_kit) == "auto" and self.cab_strips is not None
                and (kit is None or dof_dirs is not None) and dof_config is not None):
            prepared_strips = getattr(self.rig, "dof_strips", None)
            if prepared_strips is not None and (not allow_rom_fallbacks or self._auto_strips is None):
                self._auto_strips = prepared_strips
            if self._auto_strips is not None:
                self._apply_expression_plan(self._auto_strips)
            else:
                try:
                    if dof_dirs is None:
                        dirs, write_root, sync_allowed = _isolated_dof_dirs()
                        # The native host owns its session-local rule files.
                        if isinstance(self.rig, NativeRig) and write_root:
                            self._apply_expression_plan((0, 1))
                            dirs, write_root, sync_allowed = [], None, False
                    else:
                        dirs, write_root, sync_allowed = dof_dirs, None, True
                    roms = [r for r in (self._dof_rom, getattr(self.map, "b2s_name", None), self.title) if r]
                    table_file = getattr(self.rig, "original_table", "") or self._dof_table_file
                    plan = dof_config.auto_configure(
                        dirs, loaded_kit, table_file=table_file, roms=roms,
                        sync=sync_allowed, allowed_write_root=write_root,
                    )
                    self._apply_expression_plan(dof_config.prepared_expression_plan(plan))
                    log("DOF auto strips: %s" % plan.status)
                except Exception as exc:                    # noqa: BLE001
                    log("DOF auto strips skipped: %s" % exc)
        self._strip_log = None              # PAD-1603: a fresh strip log a run
        bulbs = self.cab["gi_bulbs"].get(self.title, [])
        log("cabinet lights: %s; DOF start E%s, lockdown E%s, shaker E%s (%s), strips %s; BACKBOX GI bulbs: %s"
            % (", ".join("%s %s" % (k, v) for k, v in sorted(self.cab_leds.items())) or "none named",
               self.cab["dof_start"] or "-", self.cab["dof_lockdown"] or "-", self.cab["dof_shaker"] or "-",
               ("node %d coil %d" % self.cab_shaker) if self.cab_shaker else "no shaker",
               self._strips_words(), ", ".join(bulbs) or "none"))

    def _strips_words(self):
        """The light strips' DOF events in words, for the log (PAD-1571)."""
        base, st = self.cab.get("dof_strips"), getattr(self, "cab_strips", None)
        if not st:
            return "- (no blades or speaker lights on this title)"
        what = "%s, node %d, %d+%d pixels" % (st["source"], st["node"], len(st["sides"][0]), len(st["sides"][1]))
        speaker_base = self._cab_speaker_base
        if not (base or speaker_base):
            return "off (%s)" % what
        parts = self.cab.get("strip_parts", 1)
        colours = len(padcabinet.STRIP_COLOURS)
        side_words = ("E%d-E%d (%d parts/side)" % (base, base + 2 * parts * colours - 1, parts)) if base else ""
        speaker_words = ("E%d-E%d (speakers)" % (speaker_base, speaker_base + colours - 1)) if speaker_base else ""
        return "%s from %s" % (" + ".join(filter(None, (side_words, speaker_words))), what)

    #: how long a run started for a table may take to come up (a card copied
    #: into the cache first, then the boot)
    START_TIMEOUT_S = 420

    def _poll_native_starting(self, launch):
        from native_rig import NativeRig

        try:
            if launch.process is None:
                launch.start()
                if self.running:
                    self._loading_start()
            if launch.cancelled.is_set() or not self.running:
                launch.stop()
                return
            if launch.poll_ready():
                if launch.display_rect:
                    launch.place_display()
                self.rig = NativeRig(launch.record)
                self._attach_native()
                self._loading_end("up", time.monotonic() - self.start_t)
            elif not launch.alive() or time.monotonic() - self.start_t > self.START_TIMEOUT_S:
                raise RuntimeError(f"Native startup did not complete. See {launch.logfile}.")
        except Exception as exc:
            log(f"native startup: {exc}")
            self._loading_end(f"failed {exc}")
            launch.stop()
            self.launch = None
            self.running = False

    def _attach_native(self):
        data, _ = self.rig.blocks(READ_N)
        if not self._rig_up(data):
            self.rig.close()
            raise RuntimeError("The native engine's shared blocks disappeared during startup.")
        self._attach(data, pipe=self.rig)

    def _poll_starting(self):
        """Wait for a bridge-owned or launcher-owned run and attach when ready."""
        from native_rig import NativeRig
        from native_session import NativeLaunch

        if isinstance(self.launch, NativeLaunch):
            self._poll_native_starting(self.launch)
            return
        if isinstance(self.rig, NativeRig):
            try:
                if self.rig.connect():
                    self._attach_native()
            except (OSError, RuntimeError) as exc:
                log(f"native startup: {exc}")
                raise
            return

    def stop(self):
        from native_rig import NativeRig
        from native_session import NativeLaunch

        self.running = False
        direct = self.launch if isinstance(self.launch, NativeLaunch) else None
        if direct:
            direct.cancelled.set()
        pending = False
        if self._thread:
            self._thread.join(timeout=2)
            pending = self._thread.is_alive()
            if not pending or not direct:
                self._thread = None
        if direct or isinstance(self.rig, NativeRig):
            self._output_loss(immediate=True)
        if getattr(self, "_grips", None):
            self._grips.stop()
            self._grips = None
        self._stop_inputs()
        log("stop after %d polls (%d failed)" % (self.polls, self.poll_fail))
        self._loading_end("up")                  # the table closed while the game started
        if self.launch is not None:
            self.launch.stop()
            self.launch = None

    INPUT_DRAIN_S = 2.0
    INPUT_CLOSE_S = 3.0

    def _stop_inputs(self):
        from native_rig import NativeRig

        writer = self._input_thread
        if writer is not None:
            self._input_queue.put(None)
            writer.join(timeout=self.INPUT_DRAIN_S)
        with self.lock:
            self._input_queue = self._input_thread = None
            self._held_input.clear()
            self._early.clear()
            pending_rig = self.rig if self.pipe is None and isinstance(self.rig, NativeRig) else None
            pipes = (self.pipe or pending_rig,) if self.pipe is not None or pending_rig is not None else ()
            self.pipe = None
        if not pipes:
            return

        def abort_pipes():
            for pipe in pipes:
                pipe.abort()

        def close_pipes():
            if writer is not None:
                writer.join()
            for pipe in pipes:
                pipe.close()

        if writer is not None and writer.is_alive():
            log("switch writer did not drain; terminating the input helpers")
            abort_pipes()
        closer = threading.Thread(target=close_pipes, name="switch-cleanup", daemon=True)
        closer.start()
        closer.join(timeout=self.INPUT_CLOSE_S)
        if closer.is_alive():
            log("switch transport did not close; terminating the input helpers")
            abort_pipes()

    def set_pause(self, want):
        """Translate VPX's desired pause level into a rig toggle when needed."""
        with self._pause_lock:
            self.paused = bool(want)
            self._pending_pause = None
            if not self.attached or not self.pipe or not self.rig:
                return
            if want:
                self._release_buttons()
                if kit_window_in_front():
                    log("pause from the kit's own window in front: the game runs on")
                    return
            self._pending_pause = int(self.paused)
            self._pause_retry_at = 0.0

    def _read_pause_status(self):
        from native_rig import NativeRig

        if isinstance(self.pipe, NativeRig):
            return self.pipe.pause_status
        if getattr(self.pipe, "state", None) == "up":
            reading = self.pipe.pause_status
            if reading is not None:
                return reading
        if not getattr(self.rig, "share", True):
            return None
        return padsw.pause_status(read_block(self.rig.sw_path(), padsw.PAUSE_STATUS_SIZE))

    def _retry_pause(self):
        if (self._pending_pause is None or time.monotonic() < self._pause_retry_at
                or not self._pause_lock.acquire(blocking=False)):
            return
        try:
            if self._pending_pause is not None and time.monotonic() >= self._pause_retry_at:
                self._apply_pause()
        finally:
            self._pause_lock.release()

    def _apply_pause(self):
        """Apply the latest request once a previous toggle has settled."""
        want = self._pending_pause
        self._pause_retry_at = time.monotonic() + 0.25
        reading = self._read_pause_status()
        if reading is None:
            return
        paused, requests, handled = reading
        if handled is not None and handled != requests:
            return
        if self._pause_inflight is not None:
            process, target, previous_requests = self._pause_inflight
            # Older renderers can only confirm a successful state change.
            settled = requests != previous_requests if handled is not None else paused == target
            if not settled and (process.poll() is None or requests != previous_requests):
                return
            self._pause_inflight = None
        if paused == want:
            self._pending_pause = None
            log("pause -> %d confirmed" % want)
            return
        if self._input_queue is not None and self._input_queue.unfinished_tasks:
            self._pause_retry_at = time.monotonic() + self.LINK_MIN_S
            return
        with self._input_lock:
            process = self.pipe.pause()
        if process is not None:
            self._pause_inflight = process, want, requests

    #: the cabinet buttons a player holds down with a key
    BUTTONS = ("start", "launch", "left_flipper", "right_flipper",
               "up_left_flipper", "up_right_flipper", "tilt")

    def _release_buttons(self):
        """Visual Pinball delivers a key's release only while its window has
        the focus, so a key held as the focus goes (David clicked the game's
        display to drag it) stays pressed in the game for good: TMNT's
        launch button stuck down and every ball was launched the moment it
        reached the shooter lane, a game nobody could play (PAD-811). Losing
        the focus lets go of every cabinet button, as letting go of the keys
        would."""
        cab = getattr(self.map, "cabinet", None) or {}
        for key in self.BUTTONS:
            n = cab.get(key)
            if not n or not self.pipe:
                continue
            sid = self.map.switch_id(int(n))
            if sid > 0 and self._held_level(sid) == 1:
                self.set_switch(int(n), 0)
                log("focus lost: %s (switch %d) let go" % (key, sid))
        for n in SERVICE if self.pipe else ():
            sid = self.switch_id(n)
            if sid > 0 and self._held_level(sid) == 1:
                self.set_switch(n, 0)
                log("focus lost: service %d (switch %d) let go" % (n, sid))

    # -- switches
    def switch_id(self, n):
        """The map's switch id for table number `n`; a SERVICE button by its
        wire in this run's switch table (0 until the table is read)."""
        if n is not None and int(n) in SERVICE:
            own = self.map.cabinet.get(SERVICE_KEYS[int(n)])
            if own:
                return own - 1000
            return (getattr(self, "sw_ids", None) or {}).get(SERVICE[int(n)], 0)
        return self.map.switch_id(n)

    def set_switch(self, n, level):
        sid = self.switch_id(n)
        if not 0 < sid < getattr(self, "max_id", padsw.MAX_ID):
            return
        self._set_switch_id(sid, level, n)

    def _start_input_worker(self):
        if self._input_queue is not None:
            return
        self._input_queue = queue.Queue()
        self._input_thread = threading.Thread(target=self._send_inputs, args=(self._input_queue,),
                                              name="switch-writer", daemon=True)
        self._input_thread.start()

    def _send_inputs(self, pending):
        while True:
            first = pending.get()
            batch = [first]
            if first is not None:
                while True:
                    try:
                        nxt = pending.get_nowait()
                    except queue.Empty:
                        break
                    batch.append(nxt)
                    if nxt is None:
                        break
            try:
                stop = False
                with self._input_lock:
                    if self._input_queue is not pending:
                        return
                    for edge in batch:
                        if edge is None:
                            stop = True
                            break
                        self._deliver_switch(*edge)
                if stop:
                    return
            except Exception as exc:                            # noqa: BLE001
                log("switch writer: %s" % exc)
            finally:
                for _ in batch:
                    pending.task_done()

    def _deliver_switch(self, sid, level):
        # The caller owns the transport lock. Startup and reconnect replay
        # finish before any later input can be written to the helper.
        pipe = self.pipe
        if pipe is None:
            self._early[sid] = int(bool(level))
        else:
            pipe.set(sid, level)

    def _held_level(self, sid):
        if sid in self._held_input:
            return self._held_input[sid]
        early, pipe = self._early, self.pipe
        return (pipe.held if pipe is not None else early).get(sid)

    def _set_switch_id(self, sid, level, number):
        with self.lock:
            self._dof_script_switch(sid, level)
            if self._input_queue is not None:
                if self._queue_switch(sid, level):
                    log("sw %s -> id %d = %d" % (number, sid, bool(level)))
                self._follow_switch(sid, level)
                return
        with self._input_lock:
            if self.pipe is None:
                self._deliver_switch(sid, level)
                return
            if self._held_level(sid) != int(bool(level)):
                log("sw %s -> id %d = %d" % (number, sid, bool(level)))
            self._deliver_switch(sid, level)
        with self.lock:
            self._follow_switch(sid, level)

    def _dof_script_switch(self, sid, level):
        host = self.dof
        numbers = self.map.dof_switches.get(sid)
        if not numbers or not host or not host.up or self._outputs_cleared:
            return
        level = int(bool(level))
        if self._held_level(sid) != level:
            self._switch_echoes.setdefault(sid, deque()).append((level, time.monotonic() + padsw.CONFIRM_S))
            for number in numbers:
                host.send_state("W", number, level)

    def _pending_switch_echoes(self, sid, observed_at):
        pending = self._switch_echoes.get(sid)
        if pending is not None:
            while pending and observed_at >= pending[0][1]:
                pending.popleft()
            if not pending:
                del self._switch_echoes[sid]
                return None
        return pending

    def _poll_dof_switches(self, merged, now, edges):
        host = self.dof
        if host is None or not host.up or merged is None:
            return
        mapping = self.map
        source = mapping, merged
        if source == host.switch_source and not self._switch_echoes and not edges:
            return
        with self.lock:
            old_source = host.switch_source
            old_merged = old_source[1] if old_source and old_source[0] is mapping else b""
            if old_source and old_source[0] is not mapping:
                old_numbers = {n for numbers in old_source[0].dof_switches.values() for n in numbers}
                new_numbers = {n for numbers in mapping.dof_switches.values() for n in numbers}
                for number in old_numbers - new_numbers:
                    host.send_state("W", number, 0)
            edge_ids = set()
            for sid, level, observed_at in edges:
                edge_ids.add(sid)
                # The reader may have received echoes well before this poll drained them.
                pending = self._pending_switch_echoes(sid, observed_at)
                if pending is not None:
                    if level == pending[0][0]:
                        pending.popleft()
                        if not pending:
                            del self._switch_echoes[sid]
                    continue  # Preserve the script's transitions while their echoes are pending.
                for number in mapping.dof_switches.get(sid, ()):
                    host.send_state("W", number, level)
            for sid, numbers in mapping.dof_switches.items():
                if not 0 < sid < len(merged):
                    continue
                level = int(bool(merged[sid]))
                pending = self._pending_switch_echoes(sid, now)
                if pending is not None:
                    wanted = pending[-1][0]
                    changed = sid >= len(old_merged) or merged[sid] != old_merged[sid]
                    if sid not in edge_ids and changed and level == wanted:
                        del self._switch_echoes[sid]
                    else:
                        # The script edge went to DOF immediately. Wait out older guest echoes.
                        level = wanted
                for number in numbers:
                    host.send_state("W", number, level)
            host.switch_source = source

    def _queue_switch(self, sid, level):
        if self._held_level(sid) == int(bool(level)):
            return False
        self._held_input[sid] = int(bool(level))
        self._input_revision += 1
        self._input_queue.put((sid, level))
        return True

    def _set_fake_switch(self, sid, level):
        if self._input_queue is not None:
            self._queue_switch(sid, level)
        else:
            self.pipe.set(sid, level)

    def _follow_switch(self, sid, level):
        # A board-fired coil (a flipper) follows its switch NOW, not on the
        # next poll of the native runtime: the same answer
        # _poll_coils gives from pipe.held, so the next poll agrees with it.
        rc = self._rule_coils.get(sid)
        if rc:
            now = time.monotonic()
            for key, release_now in rc:
                if level:
                    self._coil_set(key, 1)
                elif release_now and self._coil_off_at.get(key, 0) <= now:
                    self._coil_set(key, 0)

    def get_switch(self, n):
        sid = self.switch_id(n)
        if sid <= 0:
            return False
        held = self._held_level(sid)
        merged = self.mrg
        got = bool(held) if held is not None else sid < len(merged) and bool(merged[sid])
        # PAD-1225: what the table READ, each time it changes - Batman 66's
        # turntable and crane follow the machine by reading its position
        # switches, and a report of a turntable that never moved could not
        # say whether the table read them at all, or what it was told
        seen = self.__dict__.setdefault("_reads", {})
        if seen.get(sid) is not got:
            seen[sid] = got
            log("table reads switch %d = %d%s" % (sid, got, "" if self.attached
                                                    else " (before the game is up)"))
        return got

    # -- the poll
    @staticmethod
    def _timer_period_1ms(enable):
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            fn = ctypes.windll.winmm.timeBeginPeriod if enable else ctypes.windll.winmm.timeEndPeriod
            return fn(1) == 0
        except Exception:                                   # noqa: BLE001
            return False

    def _poll_loop(self):
        from native_rig import NativeRig
        from native_session import NativeLaunch

        direct = self.launch if isinstance(self.launch, NativeLaunch) else None
        is_native = bool(direct or isinstance(self.rig, NativeRig))
        high_res_timer = self._timer_period_1ms(True) if is_native else False
        try:
            self._poll_running(direct)
        finally:
            if high_res_timer:
                self._timer_period_1ms(False)
            if direct or isinstance(self.rig, NativeRig):
                try:
                    if self.running:
                        log("native session ended before VPX called Stop")
                        self.running = False
                        self._output_loss(immediate=True)
                        self._stop_inputs()
                        self._loading_end("up")
                finally:
                    if direct:
                        direct.stop()

    def _poll_running(self, direct=None):
        from native_rig import NativeRig

        last_front = 0.0
        while self.running:
            if direct and (not direct.owner_alive() or (self.attached and not direct.alive())):
                return
            now = time.monotonic()
            # PAD-893: the backglass's grab is undone for any run, not only
            # one this bridge started, so the watch runs for every Run
            if now - last_front >= 1.0 and now - self.start_t < FRONT_WATCH_S:
                last_front = now
                self._find_player()
                self._keep_player_front()
                if not self.player_placed:
                    self._place_player()
            if not self.attached:
                if isinstance(self.rig, NativeRig) and not self.rig.alive():
                    return
                self._poll_starting()
                time.sleep(0.25 if self.external_start else 1.0)
                continue
            t0 = time.monotonic()
            self._poll_once()
            if self._outputs_cleared and isinstance(self.rig, NativeRig):
                return
            if now - getattr(self, "_front_check", 0.0) >= 0.25:
                self._front_check = now
                self._watch_focus()
                self._watch_player()
            self.last_poll_ms = (time.monotonic() - t0) * 1000.0
            self._poll_wait()

    def _poll_wait(self):
        time.sleep(getattr(self.pipe, "poll_s", POLL_S))

    def _find_player(self, *, unique=False):
        """The player window of a table that ran the controller without
        GetPlayerHWnd (PAD-933: The Beatles' and TMNT's `Controller.Run`, as
        their ROM scripts had it): found by its title, as B2S.Server finds it,
        so the grips, the placing and the size watch follow it as they do a
        handed one - the Beatles' playfield could not be moved or resized."""
        if sys.platform != "win32" or getattr(self, "player_hwnd", 0):
            return
        try:
            hwnd = find_player_window(unique=unique)
        except Exception:                                   # noqa: BLE001
            return
        if hwnd:
            self.player_hwnd = hwnd
            log("player window found by its title (the table ran the controller without it)")

    def _watch_focus(self):
        """Not every table tells the controller it lost the focus (TMNT's
        never said Pause), so the foreground itself is watched: the moment
        Visual Pinball's player is not the window in front, the held
        buttons are let go (_release_buttons)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(u.GetForegroundWindow(), buf, 256)
            front = is_player_title(buf.value)
        except Exception:                                   # noqa: BLE001
            return
        if getattr(self, "_player_front", True) and not front:
            self._release_buttons()
        self._player_front = front
        self._keep_on_top()

    TOP_UNDONE_S = 1.0
    TOP_TRIES = 4
    TOP_PAUSE_S = 30

    def _keep_on_top(self):
        """PAD-1912 / PAD-1963: keep the separate LCD window (VPX 10.8 /
        non-in-table LCD) above Visual Pinball's playfield when they overlap
        and Always on top is enabled, without stealing keyboard focus, never
        during a mouse drag, and backing off after TOP_TRIES undone raises."""
        if sys.platform != "win32" or (self.launch is None and not self.external_start) or mouse_held():
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            if getattr(self, "_on_top", None) is None:
                kit = padlaunch.kit_load()
                self._on_top = bool((kit.get("lcd") or {}).get("topmost", True))
                self._top_hwnd = 0
                self._top_fight = {}
            if not self._on_top:
                return
            player = getattr(self, "player_hwnd", 0) or find_player_window()
            if not player:
                return
            hwnd = getattr(self, "_top_hwnd", 0)
            if not hwnd or not u.IsWindow(ctypes.c_void_p(hwnd)):
                hwnd = self._top_hwnd = find_lcd_window()
            if not hwnd:
                return
            if is_topmost(hwnd) and not (window_above(player, hwnd) and windows_overlap(player, hwnd)):
                self._top_fight.pop("lcd", None)
                return
            now = time.monotonic()
            n, last, paused = self._top_fight.get("lcd", (0, 0.0, 0.0))
            if now < paused:
                return
            n = n + 1 if now - last < self.TOP_UNDONE_S else 1
            if n > self.TOP_TRIES:
                self._top_fight["lcd"] = (0, now, now + self.TOP_PAUSE_S)
                log("lcd window: Visual Pinball keeps covering it, so it is raised again only every %d s"
                    % self.TOP_PAUSE_S)
                return
            self._top_fight["lcd"] = (n, now, 0.0)
            raise_window(hwnd, True)
            if n == 1:
                log("lcd window back on top of the table")
        except Exception as exc:                            # noqa: BLE001
            log("keeping the lcd window on top failed: %s" % exc)

    def _place_player(self):
        """Visual Pinball's own playfield window, where the kit's `player`
        says (padvpx player): borderless in windowed mode, so the user
        cannot drag it, and 10.8 ignores WindowPosX/Y in its ini. Moved
        once per Run, for any run (not only one this bridge started); its
        size stays Visual Pinball's own unless the kit gives one."""
        if sys.platform != "win32":
            self.player_placed = True
            return
        hwnd = getattr(self, "player_hwnd", 0)
        if not hwnd:
            return
        setting = padlaunch.kit_load().get("player")
        try:
            import ctypes
            u = ctypes.windll.user32
            # Do not move or reframe VPX 10.9's VR Desktop Display mirror.
            title_buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(ctypes.c_void_p(hwnd), title_buf, 256)
            if is_vr_player_title(title_buf.value):
                self.player_placed = True
                return
            # A minimized player has an icon rectangle (often at -32000),
            # not its playfield's proportions. Wait until it is restored.
            if u.IsIconic(ctypes.c_void_p(hwnd)):
                return
            dpi_aware()
            # THE TABLE'S OWN PROPORTIONS (PAD-811): Visual Pinball scales its
            # picture to the window, so a window forced to the kit's 1440x2160
            # squeezed a table that opens at 2000x1500 (JAWS, Metallica: "way
            # too stretched vertically"). Read before the frame goes on (the
            # borderless window IS the picture); a saved width scales it, the
            # height follows; a saved height is not used.
            cur = window_rect(hwnd)
            aspect = cur[3] / float(cur[2]) if cur[2] else 1.0
            self.player_aspect = aspect
            framed = self._frame_player(hwnd)
            if not setting:
                self.player_placed = True
                log("player window left where Visual Pinball put it (%s)%s"
                    % (cur, ", framed" if framed else ""))
                return
            if "monitor" in setting:
                mx, my, mw, mh = lcd_rect(setting, monitors())
                w = min(mw, int(mh / aspect))
                h = int(w * aspect)
                x, y = mx + (mw - w) // 2, my + (mh - h) // 2
            else:
                x, y = int(setting["x"]), int(setting["y"])
                w = int(setting.get("w", cur[2]))
                h = int(round(w * aspect))
                x, y, w, h = fit_on_monitor((x, y, w, h), aspect, monitors())
            ow, oh = self._outer_for_client(hwnd, w, h) if framed else (w, h)
            place_window(hwnd, (x, y, ow, oh), False)
            self.player_placed = True
            log("player window placed at %s, picture %dx%d (was %s)" % ((x, y, ow, oh), w, h, cur))
        except Exception as exc:                            # noqa: BLE001
            log("player window not placed: %s" % exc)
            self.player_placed = True

    # ---- the playfield window, by hand (PAD-811) ------------------------
    #
    # David: "i just need to be able to move them around and resize those
    # windows like we do for the display" - Visual Pinball's windowed player
    # has no frame, so it could not be moved at all. It gets a title bar and
    # resize edges (WS_CAPTION | WS_THICKFRAME; Visual Pinball draws on into
    # the smaller client area), and after a resize the client area is snapped
    # back to the table's own proportions: Visual Pinball scales its picture
    # to the window, so any other shape stretches it. Where it is left is not
    # saved: the kit's `player` is set by the cabinet layout or `padvpx
    # player`. `padvpx player frame off` turns the frame off again.
    #
    # PAD-845: the snap kept the WIDTH and set the height from it, so a drag
    # of the top or bottom edge (only the height changes) was put straight
    # back - "i want to be able to resize the virtual pinball display". The
    # side the user dragged now wins (keep_proportions). And a maximize box:
    # its button, or a double-click on the title bar, fills the monitor at the
    # table's proportions (a maximized window would stretch it), and doing it
    # again puts the window back, as the game's display does.
    _WS_FRAME = 0x00C00000 | 0x00040000 | 0x00020000 | 0x00010000   # caption, thickframe, min + max box

    def _frame_player(self, hwnd):
        import ctypes
        u = ctypes.windll.user32
        if not padlaunch.kit_load().get("player_frame", False):
            return False          # borderless, as the game display (PAD-845): PlayerGrips moves and resizes it
        style = u.GetWindowLongW(ctypes.c_void_p(hwnd), -16)
        if style & self._WS_FRAME != self._WS_FRAME:
            u.SetWindowLongW(ctypes.c_void_p(hwnd), -16, style | self._WS_FRAME)
            # SWP_FRAMECHANGED | NOMOVE | NOSIZE | NOZORDER | NOACTIVATE
            u.SetWindowPos(ctypes.c_void_p(hwnd), None, 0, 0, 0, 0, 0x20 | 0x2 | 0x1 | 0x4 | 0x10)
            log("player window framed: drag it by its title bar, resize from its edges")
        return True

    @staticmethod
    def _client_on_screen(hwnd):
        """The picture's (x, y, w, h) on the screen."""
        import ctypes
        from ctypes import wintypes
        cw, ch = Bridge._client_size(hwnd)
        pt = wintypes.POINT(0, 0)
        ctypes.windll.user32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(pt))
        return pt.x, pt.y, cw, ch

    @staticmethod
    def _client_size(hwnd):
        import ctypes
        r = (ctypes.c_long * 4)()
        ctypes.windll.user32.GetClientRect(ctypes.c_void_p(hwnd), r)
        return r[2], r[3]

    def _outer_for_client(self, hwnd, cw, ch):
        """The window size that gives a cw x ch client area with its frame."""
        ww, wh = window_rect(hwnd)[2:]
        ow, oh = self._client_size(hwnd)
        return cw + (ww - ow), ch + (wh - oh)

    def _watch_player(self):
        """After the user moves or resizes the playfield window: the picture's
        proportions put back (once the mouse is up and the window has been
        still for half a second)."""
        hwnd = getattr(self, "player_hwnd", 0)
        aspect = getattr(self, "player_aspect", None)
        if sys.platform != "win32" or not hwnd or not aspect or not self.player_placed:
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            if not u.IsWindow(ctypes.c_void_p(hwnd)) or u.IsIconic(ctypes.c_void_p(hwnd)):
                return
            if u.IsZoomed(ctypes.c_void_p(hwnd)):
                self._fill_player(hwnd)
                return
            rect = window_rect(hwnd)
            now = time.monotonic()
            if rect != getattr(self, "_player_seen", None):
                self._player_seen, self._player_seen_t = rect, now
                return
            if rect == getattr(self, "_player_settled", None) or now - self._player_seen_t < 0.5:
                return
            if u.GetAsyncKeyState(0x01) & 0x8000:            # the left button is still down
                return
            cw, ch = self._client_size(hwnd)
            tw, th = keep_proportions(getattr(self, "_player_client", None), (cw, ch), aspect)
            if cw > 0 and (abs(ch - th) > 2 or abs(cw - tw) > 2):
                ow, oh = self._outer_for_client(hwnd, tw, th)
                u.SetWindowPos(ctypes.c_void_p(hwnd), None, 0, 0, ow, oh, 0x2 | 0x4 | 0x10)
                log("player window kept to the table's proportions: %dx%d" % (tw, th))
                rect = window_rect(hwnd)
                self._player_seen = rect
                cw, ch = self._client_size(hwnd)
            self._player_settled, self._player_client = rect, (cw, ch)
            filled = getattr(self, "_player_filled", None)
            if filled and max(abs(a - b) for a, b in zip(rect, filled)) > 4:
                self._player_unfill = self._player_filled = None    # resized by hand since: forget it
        except Exception as exc:                            # noqa: BLE001
            log("player window watch failed: %s" % exc)

    def _fill_player(self, hwnd):
        """Maximized (its button, or a double-click on the title bar): fill
        the monitor at the table's proportions instead - or, when it already
        fills it, go back to where it was before."""
        import ctypes
        u = ctypes.windll.user32
        u.ShowWindow(ctypes.c_void_p(hwnd), 9)               # SW_RESTORE: back to its own rectangle
        back = getattr(self, "_player_unfill", None)
        if back:
            to, self._player_unfill = back, None
            log("player window put back: %s" % (to,))
        else:
            win, client = window_rect(hwnd), self._client_size(hwnd)
            mons = monitors() or [(0, 0, 1920, 1080)]
            mx, my = win[0] + win[2] // 2, win[1] + win[3] // 2
            mon = next((m for m in mons if m[0] <= mx < m[2] and m[1] <= my < m[3]), mons[0])
            to = fill_monitor(win, (0, 0) + tuple(client), mon)
            self._player_unfill, self._player_filled = win, to
            log("player window fills its monitor: %s" % (to,))
        u.SetWindowPos(ctypes.c_void_p(hwnd), None, *to, 0x4 | 0x10)  # NOZORDER | NOACTIVATE

    def _keep_player_front(self):
        """A run this bridge started opens the game's LCD window, and that
        window takes the foreground - and Visual Pinball pauses the moment it
        loses it, so the table sat frozen until the player clicked it. While
        the run comes up, the foreground is handed back to the player from a
        window of the native session (its LCD title, or
        it is the loading window) or the backglass's (_hand_back_from): never
        from anything else the user has in front.

        PAD-949: one hand-back was not enough. Windows refuses it now and
        then (1 in 3 with stand-in windows, the loading window up), and the
        LCD window or the loading window can take the foreground again while
        the run comes up - either way the table played on with the keyboard
        in the game's window until Alt+Tab (Mike's Beatles). So it
        counts only when the player really is in front after it, and the
        run's own windows are handed back from every time until
        FRONT_SETTLE_S after the game is up - in attract, not merely
        attached (PAD-963)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = getattr(self, "player_hwnd", 0) or find_player_window()
            fg = u.GetForegroundWindow()
            if not hwnd or not fg or fg == hwnd:
                return
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(fg, buf, 256)
            if not self._hand_back_from(fg, buf.value, window_pid(fg)):
                return
            ok = hand_foreground(hwnd, fg)
            self._handed_back(fg, buf.value, ok)
            if ok:
                log("foreground: [%s] -> the player again" % buf.value)
                self._keep_on_top()
            else:
                log("foreground: [%s] kept it, Windows refused the player (try %d of %d)"
                    % (buf.value, self.front_tries.get(fg, 0), FRONT_TRIES))
        except Exception as exc:                            # noqa: BLE001
            log("foreground hand-back failed: %s" % exc)

    def _starting(self):
        """A run this bridge started that is not up yet, or only just."""
        return (self.launch is not None or bool(self.external_start)) and (
            not self.attached or not self.ready_t or time.monotonic() - self.ready_t < FRONT_SETTLE_S)

    def _hand_back_from(self, fg, title, pid=0):
        """Whether the window in front is one whose grab is undone. The
        started run's own windows (the LCD window, the loading window): every
        time while it starts (_starting) - the loading window by its process
        (Tk's windows are not all titled) - and the LCD window's first grab
        after that once. THE BACKGLASS (PAD-893): PADSPIKE2.vbs starts
        B2S.Server from LoadVPM, and its window takes the foreground as it
        opens; B2S hands it back only to a VISIBLE "Visual Pinball Player"
        window, at the moment it shows and 2 s later (formBackglass.vb
        SetFocusToVPPlayer), so a backglass that opened before the playfield
        did - later since DOF opens the cabinet first (PAD-879) - kept it,
        and Metallica sat paused. Each backglass window (the backglass, its
        DMD) is undone once, for any run: a later click on it is the user's
        own. A window Windows refused FRONT_TRIES times is left alone."""
        if self.front_tries.get(fg, 0) >= FRONT_TRIES:
            return False
        if b2s_window(title):
            return fg not in self.b2s_handed
        loading = getattr(self, "_loading", None)
        if self._starting() and pid and loading and pid == loading.pid:
            return True
        if self.external_start:
            is_ours = is_lcd_window(title)
            return is_ours and (self._starting() or not self.front_done)
        if self.launch is None:
            return False
        if self._starting() and is_lcd_window(title):
            return True
        return not self.front_done and is_lcd_window(title)

    def _handed_back(self, fg, title, ok):
        """Marks a hand-back: a refused one is tried again next second, a
        done one makes a later grab of that window the user's own."""
        if not ok:
            self.front_tries[fg] = self.front_tries.get(fg, 0) + 1
            return
        self.front_tries.pop(fg, None)
        if b2s_window(title):
            self.b2s_handed.add(fg)
        elif is_lcd_window(title):
            self.front_done = True       # after the start, a click on the LCD window is the user's own

    def _poll_once(self):
        from native_rig import NativeRig

        native = isinstance(self.rig, NativeRig)
        self._retry_pause()
        if native:
            self.rig.tick_inputs()
            data, mrg = self.rig.blocks(READ_N)
        else:
            data = read_block(self.rig.led_path(), READ_N)
            mrg = None
        if not data or len(data) < coilmap.DRIVE_READ or not coilmap.has_magic(data):
            self.poll_fail += 1
            self._native_poll_mark = None
            self._output_loss(immediate=native)
            return
        self.polls += 1
        now = time.monotonic()
        if native:
            native_mark = (data, mrg, self._input_revision, self.dof, self.b2s, self.map)
            if (native_mark == self._native_poll_mark and self.sw_ids
                    and not self._outputs_cleared
                    and self._output_missing_since is None
                    and not self._switch_echoes
                    and not self._coil_due(now)
                    and not any(st.get("moving") for st in self._fake.values())):
                return
            self._native_poll_mark = native_mark
        if not self.sw_ids and now >= self._next_table_read:
            self._read_tables(data)
            self._coil_block = None
            self._next_table_read = now + 2.0
            if self.sw_ids:
                log("switch table arrived: %d ids" % len(self.sw_ids))
        elif self.sw_ids:
            self._next_table_read = float("inf")
        if mrg is None:
            sw = read_block(self.rig.sw_path(), padsw.OFF_MRG + padsw.MAX_ID)
            if sw and len(sw) >= padsw.OFF_MRG + padsw.MAX_ID:
                mrg = sw[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
        mapping = self.map
        header = (len(data), data[:8])
        version = struct.unpack_from("<I", data, 4)[0]
        origin, rate = struct.unpack_from("<II", data, coilmap.DRIVE_T0_OFF)
        total = struct.unpack_from("<I", data, coilmap.COIL_DECODED_OFF)[0]
        origin = origin if version >= 5 and rate and origin else None
        generation = origin, total
        reseed = self._outputs_cleared
        if self._coil_generation is not None:
            old_origin, old_total = self._coil_generation
            if origin is not None and old_origin is not None:
                reseed |= origin != old_origin
            else:
                # The aggregate wraps independently of each coil's one-byte counter.
                advance = (total - old_total) & 0xFFFFFFFF
                reseed |= advance > 0x80000000
        raw_coil_block = (
            data[coilmap.LVL_OFF:coilmap.PADLED_READ]
            if mapping.raw_coil_rewrite and len(data) >= coilmap.PADLED_READ
            else b""
        )
        lamp_block = (header, data[20:coilmap.COIL_OFF], data[coilmap.HI_OFF:coilmap.HI_READ], raw_coil_block)
        coil_block = (header, data[coilmap.COIL_OFF:coilmap.LVL_OFF],
                      data[coilmap.DRIVE_TPS_OFF:coilmap.DRIVE_FIRES_OFF],
                      data[coilmap.RULE_PWR_OFF:coilmap.RULE_SETS_OFF])
        previous_lamps = self._lamp_block
        lamp_changed = lamp_block != previous_lamps
        lamps = self._lamp_updates(mapping, data, previous_lamps) if lamp_changed else ()
        coil_changed = coil_block != self._coil_block
        if coil_changed:
            self._coil_data = self._read_coils(data)
        input_mark = self._input_revision
        switches_changed = mrg and mrg != self.mrg
        coils_due = (reseed or coil_changed or switches_changed or input_mark != self._coil_input_mark
                     or self._coil_due(now))
        mech_block = (header, data[coilmap.STEP_CFG_OFF:coilmap.MAG_MODE_READ])
        if lamp_changed or coils_due or mech_block != self._mech_block:
            with self.lock:
                if mapping is not self.map:
                    return
                if reseed:
                    self._coil_seen.clear()
                    self._coil_off_at.clear()
                    self.sol_unread_on.clear()
                    self._switch_echoes.clear()
                    if mrg is None:
                        self.mrg = bytes(padsw.MAX_ID)
                if switches_changed:
                    self.mrg = mrg
                if lamp_changed:
                    for n, level in lamps:
                        self._lamp_set(n, level)
                    self._lamp_block = lamp_block
                if coils_due:
                    self._poll_coils(data, now, self._coil_data)
                    self._coil_block = coil_block
                    self._coil_time = now
                    self._coil_input_mark = input_mark
                if mech_block != self._mech_block:
                    for n, (node, motor) in mapping.mechs.items():
                        pos = coilmap.stepper(data, node, motor)
                        if pos is not None:
                            self.mech_pos[n] = pos
                    if mapping.magnet_mode_mech is not None:
                        self.mech_pos[mapping.magnet_mode_mech] = coilmap.mag_sensor_mode(data)
                    self._mech_block = mech_block
        self._coil_generation = generation
        self._output_missing_since = None
        self._outputs_cleared = False
        self._poll_dof_switches(mrg, now, ())
        # Cabinet events queue to their own workers. They do not need to hold
        # the lock shared with the table's synchronous state reads.
        self._poll_cabinet(data)

    def _output_loss(self, *, immediate=False):
        now = time.monotonic()
        if self._output_missing_since is None:
            self._output_missing_since = now
        if self._outputs_cleared:
            return
        with self.lock:
            expired = [key for key, until in self._coil_off_at.items() if now >= until]
            for key in expired:
                del self._coil_off_at[key]
                self._coil_set(key, 0)
            if expired:
                self._coil_block = None
            if not immediate and now - self._output_missing_since < self.OUTPUT_LOSS_GRACE_S:
                return
            self._outputs_cleared = True
            # Keep VPX callbacks in sync with cabinet output loss. A script-driven
            # toy such as Foo Fighters' shaker also needs its solenoid OFF edge.
            for number, level in self.sol_state.items():
                if level:
                    self._sol_set(number, 0)
            self.sol_unread_on.clear()
            self._coil_off_at.clear()
            self._rule_coils.clear()
            self._switch_echoes.clear()
        dof, b2s = self.dof, self.b2s
        if dof and dof.up:
            self._release_outputs(dof)
            dof.lamp_source = dof.switch_source = None
            dof.flashers = {}
        if b2s and b2s.up:
            self._release_outputs(b2s, "B2SSetData")

    def _poll_cabinet(self, data):
        dof, b2s = self.dof, self.b2s
        if dof and not dof.up:
            dof = None
        route = dof or (b2s if not self._dof_disabled and b2s and b2s.up else None)
        with self._cabinet_lock:
            ready = self._cabinet_route_ready(route)
        if dof:
            if ready:
                native_dof_extra_toys.poll(self, data, coilmap)
                self._poll_dof(data)
            else:
                self._poll_dof(data, cabinet=False)
        if not (dof and ready):
            native_dof_extra_toys.reset(self)
        if b2s and b2s.up and (self._retiring_b2s is None or self._retiring_b2s.closed):
            self._poll_b2s(data)
            if ready and route is b2s:
                with self._cabinet_lock:
                    if self.b2s is b2s and self._cabinet_host is b2s:
                        self._poll_b2s_dof(data)
        elif self.polls == 1250 and not dof:
            self._tell_no_e_route()

    def _cabinet_route_ready(self, route):
        for retiring in (self._retiring_dof, self._retiring_b2s):
            if retiring is not None and not retiring.closed:
                return False
        dof = self.dof
        if dof is not None and not dof.up and not dof.closed:
            return False
        previous = self._cabinet_host
        if previous is not route or self._cabinet_release is not None:
            if previous is not None and previous.up:
                if self._cabinet_release is None:
                    if isinstance(previous, B2SHost):
                        self._cabinet_release = self._release_outputs(previous, "B2SSetData")
                    else:
                        self._cabinet_release = self._apply_cabinet_events(previous, ((), ()), release=True)
                if previous.up and any(not event.delivered for event in self._cabinet_release):
                    return False
            if isinstance(previous, B2SHost) and previous.disconnected:
                self._cabinet_reset.update(previous._output.unreleased("B2SSetData"))
            self._cabinet_host, self._cabinet_release = route, None
            self._cabinet_reset_events = None
        if route is not None and self._cabinet_reset:
            if self._cabinet_reset_events is None:
                self._cabinet_reset_events = tuple(route.data(n, 0) for n in sorted(self._cabinet_reset))
            if any(event is None or not event.delivered for event in self._cabinet_reset_events):
                return False
            self._cabinet_reset.clear()
            self._cabinet_reset_events = None
        return True

    def _coil_due(self, now):
        return (any(st.get("moving") and st["moving"] <= now for st in self._fake.values())
                or any(self._coil_time < t <= now for t in self._coil_off_at.values()))

    @staticmethod
    def _led_level(data, node, idx):
        """One LED's level: val[] for channels 0..95, the hi plane past that
        (coilmap.hi_level is the same arithmetic; inlined for the poll)."""
        if idx < 96:
            return data[20 + node * 96 + idx]
        if idx < 96 + coilmap.HI_IDX and len(data) >= coilmap.HI_READ:
            return data[coilmap.HI_OFF + node * coilmap.HI_IDX + idx - 96]
        return 0

    def _lamp_updates(self, mapping, data, previous):
        # raw channels (a mechanism's position, a mono level), then the
        # mapped groups, then every LED any table might name directly
        result = []
        m = mapping
        for n, (node, idx) in m.raw_lamp_rewrite.items():
            result.append((n, self._led_level(data, node, idx)))
        if len(data) >= coilmap.PADLED_READ:
            for n, (nd, ix) in m.raw_coil_rewrite.items():
                result.append((n, data[coilmap.LVL_OFF + nd * coilmap.COIL_N + ix]))
        for n, leds in m.lamp_groups.items():
            levels = [self._led_level(data, nd, ix) for nd, ix in leds]
            if max(levels) < LAMP_ON:
                on = 0
            elif n in m.rgb_groups:
                on = rgb_value(*rgb_levels(levels, m.rgb_order.get(n)))
            else:
                on = 1
            result.append((n, on))
        old = previous[1] if previous is not None else None
        for node in range(16):
            base = 20 + node * 96
            offset = node * 96
            if old is not None and old[offset:offset + 96] == data[base:base + 96]:
                continue
            for idx in range(96):
                on = data[base + idx] >= LAMP_ON
                if old is not None and on == (old[offset + idx] >= LAMP_ON):
                    continue
                n = lamp_number(node, idx)
                if n not in m.lamp_groups:
                    result.append((n, int(on)))
        return result

    def _lamp_set(self, n, on):
        if self.lamp_state.get(n) != on:
            self.lamp_state[n] = on
            self.lamp_pending.add(n)

    @staticmethod
    def _read_coils(data):
        """Decode the drive and rule planes once per snapshot."""
        version = struct.unpack_from("<I", data, 4)[0] if coilmap.has_magic(data) else 0
        until = pulse = hold = rule_power = rule_inputs = None
        ticks_per_second = 0
        if version >= 5 and len(data) >= coilmap.DRIVE_READ:
            ticks_per_second = struct.unpack_from("<I", data, coilmap.DRIVE_TPS_OFF)[0]
            until = COIL_UNTIL.unpack_from(data, coilmap.DRIVE_UNTIL_OFF)
            if ticks_per_second:
                pulse = COIL_TICKS.unpack_from(data, coilmap.DRIVE_PULSE_T_OFF)
                hold = COIL_TICKS.unpack_from(data, coilmap.DRIVE_HOLD_T_OFF)
        if version >= 7 and len(data) >= coilmap.RULE_READ:
            rule_power = data[coilmap.RULE_PWR_OFF:coilmap.RULE_IN_OFF]
            rule_inputs = data[coilmap.RULE_IN_OFF:coilmap.RULE_SETS_OFF]
        return until, pulse, hold, ticks_per_second, rule_power, rule_inputs

    def _poll_coils(self, data, now, decoded=None):
        if decoded is None:
            decoded = self._read_coils(data)
        until_plane, pulse, hold, ticks_per_second, rule_power, rule_inputs = decoded
        rule_coils = {}
        for node in range(coilmap.NODES):
            for idx in range(coilmap.COIL_N):
                key = (node, idx)
                offset = node * coilmap.COIL_N + idx
                count = data[coilmap.COIL_OFF + offset]
                until = until_plane[offset] if until_plane is not None else 0
                seen = self._coil_seen.get(key)
                on = self.sol_state.get(self._sol_num(key), 0)
                # A drive command with no pulse or hold time moves nothing on a
                # board. Godzilla sends one to every node 8 and 9 coil while its
                # node boards initialize. Without this check, each one pulsed the
                # table and DOF for MIN_PULSE_MS at every boot.
                zero_length = (seen is not None and count == seen[0] and until and until != seen[1]
                               and pulse is not None and not pulse[offset] and not hold[offset])
                if seen is None:
                    on = 0   # Seed counters without replaying old fires.
                elif zero_length:
                    if on and now >= self._coil_off_at.get(key, 0):
                        on = 0
                elif count != seen[0] or (until and until != seen[1]):
                    # a fire landed: on for the command's pulse + hold
                    length = 0
                    if ticks_per_second:
                        length = (pulse[offset] * 1000 // ticks_per_second
                                  + hold[offset] * 1000 // ticks_per_second)
                    self._coil_off_at[key] = now + max(length, MIN_PULSE_MS) / 1000.0
                    on = 1
                elif until == 0 and seen[1] != 0:
                    # An OFF (cmd 4d) ends the command's time as well: a rule
                    # coil the game held must follow its switch again at once.
                    on = 0
                    self._coil_off_at.pop(key, None)
                elif on and now >= self._coil_off_at.get(key, 0):
                    on = 0
                if seen != (count, until):
                    self._coil_seen[key] = (count, until)
                # A BOARD-FIRED COIL (padled v7): the game installed a rule
                # naming the input that fires it, and the board does the rest
                # - flippers, slingshots, pop bumpers. Nothing crosses the bus
                # per flip, so the coil is ON exactly while that switch is made
                # and the rule is live; the switch is one this bridge wrote.
                if rule_inputs is None:
                    # A run on a shim without the rule plane (padled < 7, the
                    # app's bundled rig until PAD-775 ships): the flippers are
                    # assumed live, so a held button is a held coil.
                    rule_input = self._button_coils.get(key)
                else:
                    raw_input = rule_inputs[offset]
                    rule_input = raw_input & 0x3F if raw_input & 0x40 and rule_power[offset] else None
                if rule_input is not None:
                    sid = self.sw_ids.get((node, rule_input))
                    if sid:
                        rule_coils.setdefault(sid, []).append((key, True))
                        made = self._held_level(sid)
                        if made is None:
                            made = self.mrg[sid] if sid < len(self.mrg) else 0
                        if made:
                            on = 1
                        elif self._coil_off_at.get(key, 0) <= now:
                            on = 0
                self._coil_set(key, on)
        self._rule_coils = rule_coils
        if self.map.game_on:
            num, coils = self.map.game_on
            armed = 0
            for node, idx in coils:
                r = coilmap.rule(data, node, idx)
                if r is None or r["power"]:        # no rule plane = assume live
                    armed = 1
            self._sol_set(num, armed)
        self._fakes_tick(now)

    def _sol_num(self, key):
        return self._sol_number(*key)

    def _sol_set(self, n, on):
        if self.sol_state.get(n) != on:
            self.sol_state[n] = on
            self.sol_pending.add(n)
            if on:
                self.sol_unread_on.add(n)
            if n <= self.map.sol_max:
                log("sol %d -> %d" % (n, on))
            return True
        return False

    def _coil_set(self, key, on):
        changed = self._sol_set(self._sol_num(key), on)
        for n in self.map.coil_aliases.get(key, ()):
            self._sol_set(n, on)
        host = self.dof
        if changed and host and host.up and not self._outputs_cleared:
            flashers = host.flashers if host.lamp_source and host.lamp_source[0] is self.map else {}
            for n in self.map.dof_coils.get(key, ()):
                host.send_state("S", n, max(on, flashers.get(n, 0)))

    def _fakes_tick(self, now):
        """A motor the table has no object for: when its coil fires, the end
        stop it leaves opens at once and the other closes `travel_ms` later
        (the same answer hwshim gives a node-board motor, PAD-237)."""
        for name, f in self.map.fakes.items():
            if f.get("kind") == "latch":
                self._latch_tick(name, f)
                continue
            st = self._fake.setdefault(name, {"open": 0})
            n = self._sol_num(tuple(f["coil"]))
            if self.sol_state.get(n) and not st.get("moving"):
                st["moving"] = now + f.get("travel_ms", 400) / 1000.0
                self._set_fake_switch(f["open" if st["open"] else "closed"], 0)
            if st.get("moving") and now >= st["moving"]:
                st["moving"] = None
                st["open"] = 0 if st["open"] else 1
                self._set_fake_switch(f["open" if st["open"] else "closed"], 1)

    def _latch_tick(self, name, f):
        """A latched post the table has no switch for (PAD-968, Foo Fighters'
        Overlord fork): its `up` coil pops it up (it catches the ball), its
        `down` coil pulls it down onto the latch (the ball goes). The game
        fires both at once to catch - an opto rule, which this bridge sees
        as both coils on while the opto is made - and lets go by clearing
        the up coil's rule while it fires the down coil, so: up coil on =
        up; down coil on, up coil not = down; up coil off while the down
        coil is on = down. The post's state is the map's `switch` (closed =
        up), and the table hears it as the synthetic `solenoid`."""
        st = self._fake.setdefault(name, {"up": 0, "was": (0, 0)})
        up_on = bool(self.sol_state.get(self._sol_num(tuple(f["up"]))))
        down_on = bool(self.sol_state.get(self._sol_num(tuple(f["down"]))))
        was_up, was_down = st["was"]
        state = st["up"]
        if up_on and not was_up:
            state = 1
        elif down_on and not up_on and (not was_down or was_up):
            state = 0
        st["was"] = (up_on, down_on)
        if state != st["up"]:
            st["up"] = state
            self._set_fake_switch(f["switch"], state)
            self._sol_set(int(f["solenoid"]), state)

    # -- what core.vbs asks
    def changed_lamps(self):
        with self.lock:
            if not self.lamp_pending:
                return None
            out = [[n, self.lamp_state[n]] for n in sorted(self.lamp_pending)]
            self.lamp_pending.clear()
        return out

    def lamp_frame(self):
        """One automation reply for generated lamp callbacks and mechanisms."""
        with self.lock:
            lamps = self.lamp_pending if self.frame_lamps is None else self.lamp_pending & self.frame_lamps
            rows = [[n, self.lamp_state[n]] for n in sorted(lamps)]
            self.lamp_pending.clear()
            for n, position in self.mech_pos.items():
                if self._frame_mechs.get(n) != position:
                    rows.append(["mech:%d" % n, position])
            self._frame_mechs.update(self.mech_pos)
        return rows or None

    def changed_solenoids(self):
        """Every coil that changed since the table last asked. A pulse that
        came and went between two reads (Visual Pinball reads once a frame; a
        lock's kick can be 20 ms, PAD-1116) is reported ON now and OFF on the
        next read, so the table's SolCallback still sees it fire."""
        with self.lock:
            if not self.sol_pending:
                return None
            out = []
            again = set()
            for n in sorted(self.sol_pending):
                if n > self.map.sol_max:
                    continue
                on = self.sol_state[n]
                if not on and n in self.sol_unread_on:
                    on = 1
                    again.add(n)
                out.append([n, on])
            self.sol_pending.clear()
            self.sol_pending.update(again)
            self.sol_unread_on.clear()
        return out or None

    def lamp(self, n):
        n = int(n or 0)
        with self.lock:
            if n in self.map.raw_lamp_rewrite or n in self.map.raw_coil_rewrite:   # the level, 0..255
                return int(self.lamp_state.get(n, 0))
            return bool(self.lamp_state.get(n, 0))

    def solenoid(self, n):
        with self.lock:
            return bool(self.sol_state.get(int(n or 0), 0))

    def get_mech(self, n):
        """Controller.GetMech(n): a mapped stepper position or magnet mode, defaulting to 0."""
        try:
            n = int(n or 0)
        except (TypeError, ValueError):
            return 0
        with self.lock:
            return int(self.mech_pos.get(n, 0))

    def status(self):
        return {"title": self.title, "running": self.running, "polls": self.polls,
                "poll_fail": self.poll_fail, "last_poll_ms": round(self.last_poll_ms, 2),
                "rig": self.rig.how if self.rig else None,
                "attached": self.attached,
                "started": str(self.launch.session) if self.launch and self.launch.process else None,
                "held": dict(self.pipe.held) if self.pipe else {},
                "lamps_on": sum(1 for v in self.lamp_state.values() if v),
                "dof": (("up, %d sent" % self.dof.sent) if self.dof.up else self.dof.why)
                if self.dof else "not asked",
                "sols_on": [n for n, v in self.sol_state.items() if v]}


# ---------------------------------------------------------------- COM ------

def _no_result(wFlags, value):
    """What a call hands back to VBScript. VBScript passes a VARIABLE argument
    by reference, and when the caller takes no result (a statement call,
    `Controller.PadB2S PadB2S`, or a put) pywin32 writes the return value
    into the first such variable. PAD-1496: PadB2S, the table's B2S.Server,
    became True, so every DOF call of an original table went to
    PAD.Controller and was dropped; PADSPIKE2.vbs's `Controller.PadDOF "E",
    DOFevent, 1` left DOFevent Null, so a DOF pulse's "off" went to E0 and
    the toy stayed on; a put's None once took `Controller.Switch(sw)`'s sw.
    VBScript asks with DISPATCH_PROPERTYGET set whenever it uses the result
    (`x = Controller.m(v)`, `If Controller.m(v)`); without it, an empty
    tuple is pywin32's "no byrefs to write" and every variable stays as it was."""
    return value if wFlags & DISPATCH_PROPERTYGET else ()


class _Anything:
    """Controller.Games(name).Settings.Value("volume") and friends: a thing
    that accepts any property and answers 0."""

    _public_methods_ = []
    _reg_policy_spec_ = "DynamicPolicy"

    def _dynamic_(self, name, lcid, wFlags, args):
        if wFlags & DISPATCH_PROPERTYPUT:
            return ()                       # no write-back (_no_result)
        if name.lower() in ("settings", "games"):
            return _no_result(wFlags, _anything())
        return _no_result(wFlags, 0)


class PadController:
    _reg_clsid_ = CLSID
    _reg_progid_ = PROGID
    _reg_desc_ = "SPIKE 2 VPX controller for Visual Pinball"
    _reg_policy_spec_ = "DynamicPolicy"
    # no _reg_class_spec_: with it set, pywin32 writes no PythonCOMPath and
    # the COM-launched pythonw.exe cannot import this module ("Unspecified
    # error" at CreateObject); without it, it derives both from this file.
    _public_methods_ = []
    if pythoncom:
        _reg_clsctx_ = pythoncom.CLSCTX_LOCAL_SERVER

    def __init__(self):
        self.bridge = Bridge()
        self.props = {}
        atexit.register(self.bridge.dof_finish)    # DOF turns the toys off as it goes
        atexit.register(self.bridge.b2s_finish)
        log("%s created" % PROGID)

    def __del__(self):
        """Visual Pinball let go of the controller (the table closed). PAD-1496:
        a table that handed B2S.Server over and closed without PadB2SFinish
        (an exit sub that never ran, a TMNT copy patched with none) kept this
        process up for good - the B2S thread's reference to B2S.Server is a
        live COM object, and pywin32's server quits only once none is left -
        and with it any DOF it hosted, holding the cabinet's devices at the
        game's last colours so the next table's DOF could not open them. So
        the last release ends the run, B2S.Server's thread and DOF itself."""
        b = getattr(self, "bridge", None)
        if b is None:
            return
        try:
            if b.running:
                log("released without Stop: stopping the run")
                b.stop()
            if b.b2s or b.dof:
                log("released: B2S.Server and DOF let go")
            b.b2s_finish()
            b.dof_finish()
        except Exception as exc:                            # noqa: BLE001
            log("release: %s" % exc)

    TRACE = os.path.exists(os.path.join(os.path.dirname(LOG), "padvpx_trace"))

    def _dynamic_(self, name, lcid, wFlags, args):
        b = self.bridge
        key = name.lower()
        if self.TRACE and key not in ("changedlamps", "changedsolenoids", "lamp", "solenoid"):
            log("call %s flags=%d args=%r" % (name, wFlags, tuple(args)))
        try:
            if wFlags & DISPATCH_PROPERTYPUT:
                self._put(key, args)
                return ()                   # no write-back (_no_result)
            return _no_result(wFlags, self._get(key, args))
        except Exception as exc:                            # noqa: BLE001
            # One line for the table's MsgBox ("Can't start Game ... " &
            # Err.Description); the traceback stays in the log. A bare Python
            # exception reaches VBScript as the whole traceback in a dialog.
            log("%s%r failed: %s" % (name, tuple(args), exc))
            if pythoncom:
                raise COMException(desc="PAD.Controller: %s" % exc,
                                   scode=winerror.E_FAIL)
            raise

    def _put(self, key, args):
        b = self.bridge
        if key == "switch":
            b.set_switch(args[0], args[1])
        elif key == "gamename":
            b.set_game(str(args[0]))
        elif key == "pause":
            b.set_pause(args[0])
        elif key == "padsolenoid":
            b.own_solenoid(args[0], args[-1])
        elif key == "lamp" or key == "solenoid" or key == "solmask":
            pass
        elif key == "padnote":
            # PAD-1251: a table's own call that failed where the patch runs
            # it under On Error Resume Next (Batman 66's PadMechTimer turning
            # the tribute's turntable and crane), said in the log. The table
            # sends each distinct error once; the cap stops a runaway.
            n = self.props.get("_padnotes", 0)
            if n < 50:
                self.props["_padnotes"] = n + 1
                log("table: %s" % args[-1])
        else:
            self.props[key] = args[-1]
        return None

    def _get(self, key, args):
        b = self.bridge
        # "nothing changed" is VBScript's Empty (IsEmpty), which pywin32 maps
        # from pythoncom.Empty; a bare None would arrive as Null and fail
        # core.vbs's IsEmpty() test.
        empty = pythoncom.Empty if pythoncom else None
        if key == "switch":
            return b.get_switch(args[0])
        if key == "padbatchversion":
            return 1
        if key == "padgetswitches":
            with b.lock:
                return [b.get_switch(n) for n in args[0]]
        if key == "padframelamps":
            b.frame_lamps = {int(n) for group in args for n in group}
            return None
        if key == "padswitchbatch":
            edges = args[0]
            if len(edges) % 2:
                raise ValueError("PadSwitchBatch expects number and level pairs")
            for number, level in zip(edges[::2], edges[1::2]):
                b.set_switch(number, level)
            return None
        if key == "padlampframe":
            chg = b.lamp_frame()
            return empty if chg is None else chg
        if key == "changedlamps":
            chg = b.changed_lamps()
            return empty if chg is None else chg
        if key == "changedsolenoids":
            chg = b.changed_solenoids()
            return empty if chg is None else chg
        if key in ("changedgistrings", "changedleds", "changedpdleds", "changednvram",
                   "rawdmdpixels", "rawdmdcoloredpixels", "nvram"):
            return empty
        if key == "lamp":
            return b.lamp(args[0])
        if key == "solenoid":
            return b.solenoid(args[0])
        if key == "run":
            # Controller.Run GetPlayerHWnd: the player window, so a run this
            # bridge starts can hand the foreground back to it
            try:
                b.player_hwnd = int(args[0]) if args and args[0] is not None else 0
            except (TypeError, ValueError):
                b.player_hwnd = 0
            b.run()
            return None
        if key == "stop":
            b.stop()
            return None
        if key == "pause":
            return b.paused
        if key == "running":
            return b.running
        if key == "version":
            return VERSION
        if key == "gamename":
            return b.title
        if key in ("romname",):
            return b.title
        if key in ("games", "settings"):
            return _anything()
        if key == "getmech":
            return b.get_mech(args[0] if args else 0)
        if key in ("mech", "dip", "solmask", "rawdmdwidth", "rawdmdheight",
                   "timefence"):
            return 0
        if key == "padstatus":
            return json.dumps(b.status())
        if key in ("padnativestartup", "padnativeoverlap"):
            return True
        # DOF (PAD-879): PADSPIKE2.vbs starts it before B2S.Server, sends the
        # script's own DOF calls through it, and finishes it with the table
        if key == "padnativedofinit":
            from native_session import dof_context

            native_run = str(args[1] or "") if len(args) > 1 else ""
            if not native_run:
                return False
            _, _, backend, _ = dof_context(native_run)
            if backend != "native" and (backend or not _native_dof_eligible()[0]):
                return False
            return b.dof_init(str(args[0] or ""), "", native_run=native_run, backend="native")
        if key == "paddofinit":
            return b.dof_init(str(args[0] or ""), str(args[1] or "") if len(args) > 1 else "",
                              native_run=str(args[2] or "") if len(args) > 2 else "")
        if key == "padshadowdofinit":
            return b.shadow_dof_init(str(args[0] or "") if args else "",
                                     legacy_player=bool(args[1]) if len(args) > 1 else False,
                                     rom=str(args[2] or "") if len(args) > 2 else "")
        if key == "paddof":
            b.dof_send(str(args[0] or "E")[:1], int(args[1] or 0), int(args[2] or 0))
            return None
        if key == "paddoffinish":
            b.dof_finish()
            return None
        # the backglass's bulbs (PAD-1304): PADSPIKE2.vbs hands B2S.Server over
        # once it runs, and takes it back before it stops it
        if key == "padb2s":
            return b.b2s_attach(args[0]) if args and args[0] is not None else False
        if key == "padb2sdof":
            b.b2s_dof(int(args[0] or 0), int(args[1] or 0))
            return None
        if key == "padmanagedb2sdof":
            return True
        if key == "padb2sfinish":
            b.b2s_finish()
            return None
        return self.props.get(key, 0)


# ---------------------------------------------------------------- CLI ------

def status():
    from native_session import configured_runtime

    print("runtime:", configured_runtime() or "not configured")
    for f in sorted(os.listdir(HERE)):
        if f.endswith(".vpxmap.json"):
            m = VpxMap(f[:-len(".vpxmap.json")])
            print("map %s: %d switch rewrites, %d solenoids, %d lamp groups, fakes %s"
                  % (m.title, len(m.switch_rewrite), len(m.solenoids),
                     len(m.lamp_groups), sorted(m.fakes)))
    print("log:", LOG)


def selftest():
    import win32com.client
    c = win32com.client.Dispatch(PROGID)
    c.GameName = "godzilla_le"
    print("Version", c.Version, "GameName", c.GameName)
    c.Run(0)
    time.sleep(0.5)
    print("status", c.PadStatus)
    c.Switch(1060, 1)              # left flipper button
    time.sleep(0.3)
    c.Switch(1060, 0)
    chg = c.ChangedSolenoids
    print("ChangedSolenoids", chg if chg is None else [list(r) for r in chg][:8])
    chg = c.ChangedLamps
    print("ChangedLamps", "none" if chg is None else "%d entries" % len(chg))
    print("status", c.PadStatus)
    c.Stop()


def quote_local_server():
    """Put the server's program in quotes (PAD-1229): pywin32 writes it as
    its 8.3 short name with none, and with short names off on the drive that
    is the long path with spaces, which Windows has to guess the end of."""
    import winreg
    import vpxsetup
    key = "CLSID\\%s\\LocalServer32" % CLSID
    try:
        cmd = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, key)
    except OSError:
        return
    fixed = vpxsetup.quoted_server_cmd(cmd)
    if fixed:
        winreg.SetValue(winreg.HKEY_CLASSES_ROOT, key, winreg.REG_SZ, fixed)
        print("LocalServer32 quoted: %s" % fixed)


def main(argv):
    if "--status" in argv:
        status()
        return 0
    if "--selftest" in argv:
        selftest()
        return 0
    if "--register" in argv or "--unregister" in argv:
        # UseCommandLine reads --register / --unregister off sys.argv itself;
        # addnPath lands in the registry as PythonCOMPath, which is how the
        # COM-launched pythonw.exe finds this module.
        # PAD-1229: so it is handed THIS argv, not the caller's: `padvpx.py
        # unregister` (the uninstaller's) has "unregister" with no dashes on
        # sys.argv, and pywin32 registered again instead of removing it.
        # --unattended: an access-denied raises here rather than pywin32
        # opening a second elevation of its own the caller cannot see.
        saved = sys.argv
        # pywin32's RegisterClasses derives PythonCOMPath from sys.argv[0], not addnPath,
        # so always pass padcontroller.py's own path even when invoked from another module
        # such as spike2_vpx.native_cache during installer relocation.
        sys.argv = [os.path.abspath(__file__)] + list(argv) + ["--unattended"]
        try:
            from win32com.server import register as reg
            reg.UseCommandLine(PadController, addnPath=HERE)
        finally:
            sys.argv = saved
        if "--register" in argv:
            quote_local_server()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
