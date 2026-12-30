"""Prepare the table-local display files of VPMU games."""

from dataclasses import dataclass
from contextlib import ExitStack
import configparser
from pathlib import Path
import json
import os
import subprocess
import sys
from uuid import uuid4

from spike2_vpx import cabinet, platforms


SMALL_LCD = {"jb60_111h", "jpark_105e", "swars_110e"}
NIX_MARK = b"# SPIKE 2 VPX VPMU primary LCD"
DEFAULT_EMBEDDED = {"rx": 0, "ry": 0, "w": 640, "h": 360}
BACKGLASS_SECTION = "Backglass"
BACKGLASS_KEYS = ("BackglassOutput", "BackglassFullScreen", "BackglassDisplay",
                  "BackglassWndX", "BackglassWndY", "BackglassWidth", "BackglassHeight")


def playfield_size(settings, monitor):
    """Resolve the VPX profile's desktop playfield size in pixels."""
    width, height = monitor["w"], monitor["h"]
    mode = settings.get("PlayfieldFullScreen") or "0"
    if mode == "1":
        return width, height
    if mode != "0":
        raise ValueError("Exclusive fullscreen playfield size cannot be previewed reliably.")
    try:
        w = int(settings.get("PlayfieldWidth") or width)
        h = int(settings.get("PlayfieldHeight") or height)
        if w <= 0 or h <= 0:
            raise ValueError
    except ValueError:
        raise ValueError("The VPX playfield width or height is invalid.") from None
    if w > width:
        h, w = max(1, h * width // w), width
    if h > height:
        w, h = max(1, w * height // h), height
    return w, h


def resize_embedded(rect, width, playfield, lcd):
    """Resize from the top-left, retaining the chosen LCD's aspect ratio."""
    w, h = lcd
    max_width = min(playfield[0] - rect["rx"], (playfield[1] - rect["ry"]) * w // h, 16384)
    min_width = max(160, (120 * w + h - 1) // h)
    if max_width < min_width:
        raise ValueError("Move the LCD to make room for its minimum size.")
    width = max(min_width, min(round(width), max_width))
    return {**rect, "w": width, "h": round(width * h / w)}


DISPLAY_WORKER = r"""
import ctypes
import json
import sys

class Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int),
                ("w", ctypes.c_int), ("h", ctypes.c_int)]

class WinRect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("monitor", WinRect), ("work", WinRect),
                ("flags", ctypes.c_ulong)]

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
sdl = ctypes.CDLL(sys.argv[1])
sdl.SDL_Init.argtypes = [ctypes.c_uint32]
sdl.SDL_Init.restype = ctypes.c_bool
sdl.SDL_GetError.restype = ctypes.c_char_p
sdl.SDL_GetDisplays.argtypes = [ctypes.POINTER(ctypes.c_int)]
sdl.SDL_GetDisplays.restype = ctypes.POINTER(ctypes.c_uint32)
sdl.SDL_GetDisplayName.argtypes = [ctypes.c_uint32]
sdl.SDL_GetDisplayName.restype = ctypes.c_char_p
sdl.SDL_GetDisplayBounds.argtypes = [ctypes.c_uint32, ctypes.POINTER(Rect)]
sdl.SDL_GetDisplayBounds.restype = ctypes.c_bool
sdl.SDL_GetDisplayProperties.argtypes = [ctypes.c_uint32]
sdl.SDL_GetDisplayProperties.restype = ctypes.c_uint32
sdl.SDL_GetPointerProperty.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p]
sdl.SDL_GetPointerProperty.restype = ctypes.c_void_p
sdl.SDL_free.argtypes = [ctypes.c_void_p]
ctypes.windll.user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MonitorInfo)]
if not sdl.SDL_Init(0x20):
    raise RuntimeError(sdl.SDL_GetError().decode("utf-8", "replace"))
count = ctypes.c_int()
displays = sdl.SDL_GetDisplays(ctypes.byref(count))
if not displays:
    raise RuntimeError(sdl.SDL_GetError().decode("utf-8", "replace"))
try:
    rows = []
    for index in range(count.value):
        display = displays[index]
        rect = Rect()
        name = sdl.SDL_GetDisplayName(display)
        if not name or not sdl.SDL_GetDisplayBounds(display, ctypes.byref(rect)):
            raise RuntimeError(sdl.SDL_GetError().decode("utf-8", "replace"))
        row = {"name": name.decode("utf-8"), "x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h}
        handle = sdl.SDL_GetPointerProperty(sdl.SDL_GetDisplayProperties(display),
                                            b"SDL.display.windows.hmonitor", None)
        if handle:
            info = MonitorInfo()
            info.size = ctypes.sizeof(info)
            if not ctypes.windll.user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                raise ctypes.WinError()
            bounds = info.monitor
            row["physical"] = {"x": bounds.left, "y": bounds.top,
                               "w": bounds.right - bounds.left, "h": bounds.bottom - bounds.top}
        rows.append(row)
    print(json.dumps(rows))
finally:
    sdl.SDL_free(displays)
    sdl.SDL_Quit()
"""


def vpx_display(exe, monitor):
    dll = Path(exe).parent / "SDL364.dll"
    if not dll.is_file():
        raise ValueError(f"Cannot identify VPX displays: {dll.name} is missing beside the selected player.")
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    result = subprocess.run([str(python), "-I", "-B", "-c", DISPLAY_WORKER, str(dll)],
                            capture_output=True, encoding="utf-8", errors="replace", timeout=15,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError(f"Cannot identify VPX displays: {result.stderr.strip()}")
    try:
        rows = json.loads(result.stdout)
        matches = [row for row in rows if all(row.get("physical", row)[k] == monitor[k]
                                              for k in ("x", "y", "w", "h"))]
        if len(matches) != 1 or not isinstance(matches[0]["name"], str):
            raise ValueError("the selected screen has no unique VPX display match")
        name = matches[0]["name"]
        if not name or any(c in name for c in "\x00\r\n"):
            raise ValueError("VPX returned an invalid display name")
        return f"{name} [{matches[0]['x']}, {matches[0]['y']}]"
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f"Cannot identify VPX displays: {exc}") from exc


def lcd_size(rom):
    if platforms.machine(rom).get("platform") != "spike2":
        raise ValueError(f"{rom} is not a supported SPIKE 2 VPMU set.")
    return (800, 480) if rom in SMALL_LCD else (1360, 768)


def nix(rom):
    width, height = lcd_size(rom)
    return NIX_MARK + (f"\n"
            f"- ScoreView\n\tWidth: {width}\n\tHeight: {height}\n\tFit: Contain\n\n"
            f"\tVisuals:\n\t\t- Screen:\n\t\t\tSrc: ctrl://VPMU/display?id=0\n"
            f"\t\t\tRect: [0,0,{width},{height}]\n\t\t\tStyle: LCD\n"
            f"\t\t\tSize: [{width}, {height}]\n").encode("utf-8")


@dataclass(frozen=True)
class Change:
    path: Path
    before: bytes | None
    after: bytes | None  # None removes a file this app wrote

    @property
    def replaces(self):
        """Whether this overwrites a file that is the player's own, which needs
        confirmation and a backup. An .ini is only edited, and a .res is only
        changed when this app wrote it."""
        return (self.before is not None and self.path.suffix.lower() == ".nix"
                and not self.before.startswith(NIX_MARK))


def merge_ini(current, expected):
    """Return current with the settings in expected set, everything else as it was."""
    wanted, section = {}, None
    for line in expected.decode("utf-8").splitlines():
        if line.startswith("["):
            section = wanted.setdefault(line[1:-1].casefold(), (line, {}))[1]
        elif "=" in line:
            key, value = line.split("=", 1)
            section[key.strip().casefold()] = (key.strip(), f"{key.strip()} = {value.strip()}")
    bom = b"\xef\xbb\xbf" if current.startswith(b"\xef\xbb\xbf") else b""
    newline = "\r\n" if b"\r\n" in current else "\n"
    lines = current[len(bom):].decode("utf-8", errors="surrogateescape").split("\n")
    lines = [line.removesuffix("\r") for line in lines]
    if lines[-1] == "":
        lines.pop()
    out, name, seen, found = [], None, set(), set()

    def finish():
        if name not in wanted:
            return
        missing = [text for key, (_, text) in wanted[name][1].items() if (name, key) not in seen]
        end = len(out)
        while end and not out[end - 1].strip():
            end -= 1
        out[end:end] = missing
        seen.update((name, key) for key in wanted[name][1])

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            finish()
            name = stripped[1:-1].casefold()
            found.add(name)
        elif name in wanted and "=" in stripped:
            key = stripped.split("=", 1)[0].strip().casefold()
            if key in wanted[name][1]:
                seen.add((name, key))
                line = wanted[name][1][key][1]
        out.append(line)
    finish()
    for name, (header, keys) in wanted.items():
        if name not in found:
            out += [*([""] if out and out[-1].strip() else []), header, *(text for _, text in keys.values())]
    return bom + (newline.join(out) + newline).encode("utf-8", errors="surrogateescape")


def _decode_ini(current):
    bom = b"\xef\xbb\xbf" if current.startswith(b"\xef\xbb\xbf") else b""
    newline = "\r\n" if b"\r\n" in current else "\n"
    lines = current[len(bom):].decode("utf-8", errors="surrogateescape").split("\n")
    lines = [line.removesuffix("\r") for line in lines]
    if lines and lines[-1] == "":
        lines.pop()
    return bom, newline, lines


def _encode_ini(bom, newline, lines):
    if not lines or all(not line.strip() for line in lines):
        return b""
    return bom + (newline.join(lines) + newline).encode("utf-8", errors="surrogateescape")


def remove_ini_keys(current, section, keys):
    """Remove managed keys from a section, keeping unrelated text and formatting."""
    bom, newline, lines = _decode_ini(current)
    wanted_section = section.casefold()
    wanted = {key.casefold() for key in keys}
    blocks, header, body = [], None, []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            blocks.append((header, body))
            header, body = line, []
        else:
            body.append(line)
    blocks.append((header, body))
    changed, out = False, []
    for header, body in blocks:
        if header is not None and header[1:-1].strip().casefold() == wanted_section:
            kept, removed = [], False
            for line in body:
                stripped = line.strip()
                if (stripped and not stripped.startswith((";", "#")) and "=" in stripped
                        and stripped.split("=", 1)[0].strip().casefold() in wanted):
                    changed = removed = True
                    continue
                kept.append(line)
            if removed and all(not line.strip() for line in kept):
                continue
            body = kept
        if header is not None:
            out.append(header)
        out.extend(body)
    return _encode_ini(bom, newline, out) if changed else current


def backglass_ini(screen, display_name):
    """Table-local VPX [Backglass] override selecting *screen* for this table only."""
    if (not isinstance(display_name, str) or not display_name.strip()
            or any(char in display_name for char in "\x00\r\n")):
        raise ValueError("Cannot identify the selected backglass screen in VPX. Refresh screens and try again.")
    return (f"[{BACKGLASS_SECTION}]\n"
            "BackglassOutput = 1\n"
            "BackglassFullScreen = 1\n"
            f"BackglassDisplay = {display_name.strip()}\n"
            "BackglassWndX = 0\n"
            "BackglassWndY = 0\n"
            f"BackglassWidth = {int(screen['w'])}\n"
            f"BackglassHeight = {int(screen['h'])}\n").encode("utf-8")


def ini_matches(current, expected):
    """Compare managed VPX values without treating formatting as a layout change."""
    def parse(data):
        ini = configparser.ConfigParser(interpolation=None, strict=True, delimiters=("=",),
                                        default_section="__spike2_reserved_defaults__")
        ini.read_string(data.decode("utf-8-sig", errors="surrogateescape"))
        sections = {section.casefold(): section for section in ini.sections()}
        if len(sections) != len(ini.sections()) or ini.defaults():
            return None, None
        return ini, sections

    try:
        actual, sections = parse(current)
        wanted, required_sections = parse(expected)
        if actual is None or wanted is None:
            return False
        for section, name in required_sections.items():
            if section not in sections:
                return False
            for key, value in wanted.items(name, raw=True):
                if section == "scoreview" and key == "scoreviewdisplay" and not value:
                    continue
                if actual.get(sections[section], key, raw=True, fallback=None) != value:
                    return False
        return True
    except configparser.Error:
        return False


def plan(table, rom, layout, monitors, display_name=None, *, backglass_screen=None, backglass_display=None):
    """Describe exact writes without changing files."""
    table = Path(table)
    if not table.is_file() or table.suffix.lower() != ".vpx":
        raise ValueError(f"VPMU table is missing: {table}")
    roles = cabinet.resolve(layout, monitors, require_backglass=False)
    lcd = roles.get("lcd")
    embedded = layout.get(cabinet.EMBED_RECT, DEFAULT_EMBEDDED)
    if lcd is None:
        rect = cabinet.lcd_rectangle(embedded)
        mode, fullscreen, display = 2, 0, ""
    else:
        if not display_name:
            raise ValueError("Cannot identify the selected LCD screen in VPX. Refresh screens and try again.")
        rect = cabinet.lcd_rectangle(layout.get(cabinet.LCD_RECT, {
            "rx": 0, "ry": 0, "w": lcd["w"], "h": lcd["h"],
        }))
        mode, fullscreen, display = 1, int(cabinet.LCD_RECT not in layout), display_name
    ini = (f"[Plugin.Nixie]\nEnable = 1\n\n[ScoreView]\nScoreViewOutput = {mode}\n"
           f"ScoreViewFullScreen = {fullscreen}\nScoreViewDisplay = {display}\n"
           f"ScoreViewWndX = {rect['rx']}\nScoreViewWndY = {rect['ry']}\n"
           f"ScoreViewWidth = {rect['w']}\nScoreViewHeight = {rect['h']}\n"
           f"ScoreViewRotation = 0\nPriority.Nixie = 7\nPriority.B2S = 3\n").encode("utf-8")
    if backglass_screen is not None:
        ini += b"\n" + backglass_ini(backglass_screen, backglass_display)
    changes = []
    for path, content in ((table.with_suffix(".ini"), ini), (table.with_suffix(".nix"), nix(rom))):
        old = _read(path)
        if old is not None and path.suffix == ".ini":
            if backglass_screen is not None:
                if ini_matches(old, content):
                    continue
                content = merge_ini(old, content)
            else:
                base = remove_ini_keys(old, BACKGLASS_SECTION, BACKGLASS_KEYS)
                if ini_matches(base, content):
                    if base == old:
                        continue
                    content = base
                else:
                    content = merge_ini(base, content)
        if old != content:
            changes.append(Change(path, old, content))
    return tuple(changes)


def _read(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Refusing to replace non-regular display file: {path}")
    return path.read_bytes() if path.exists() else None


def backglass_res_plan(table, layout, monitors):
    """Place the table's B2S Server .res, or take back the one this app wrote."""
    table = Path(table)
    path = table.with_suffix(".res")
    old = _read(path)
    if old is not None and not cabinet.own_res(old):
        return ()
    wanted = None
    if layout.get("backglass") and table.with_suffix(".directb2s").is_file():
        screen = cabinet.backglass_screen(layout, monitors)
        wanted = cabinet.backglass_res(table, screen, monitors)
    return () if old == wanted else (Change(path, old, wanted),)


def backglass_ini_plan(table, layout, monitors, display_name=None):
    """Override VPX's global B2S screen in this table's .ini, or take it back."""
    table = Path(table)
    path = table.with_suffix(".ini")
    old = _read(path)
    target = None
    if layout.get("backglass") and table.with_suffix(".directb2s").is_file():
        screen = cabinet.backglass_screen(layout, monitors)
        target = backglass_ini(screen, display_name)
    if target is not None:
        if old is not None and ini_matches(old, target):
            return ()
        content = merge_ini(old, target) if old is not None else target
    else:
        if old is None:
            return ()
        content = remove_ini_keys(old, BACKGLASS_SECTION, BACKGLASS_KEYS)
        if content == old:
            return ()
        _, _, lines = _decode_ini(content)
        if not lines or all(not line.strip() for line in lines):
            content = None
    return (Change(path, old, content),) if content != old else ()


def backglass_plan(table, layout, monitors, display_name=None):
    """Place the B2S backglass (.res and table .ini override), or take both back."""
    return (*backglass_res_plan(table, layout, monitors),
            *backglass_ini_plan(table, layout, monitors, display_name))


def apply(changes, *, replace_existing=False):
    """Lock existing files, verify the reviewed bytes, then write them.

    A replaced file of the player's own is backed up first. The backups are returned."""
    with ExitStack() as stack:
        opened = {}
        for change in changes:
            if change.before is None:
                if change.path.exists() or change.path.is_symlink():
                    raise ValueError(f"Display file changed since review: {change.path}")
                continue
            if change.replaces and not replace_existing:
                raise ValueError(f"Confirm replacement of the existing display file: {change.path}")
            if sys.platform != "win32":
                raise ValueError("Replacing display files requires Windows to lock them safely.")
            if change.path.is_symlink() or not change.path.is_file():
                raise ValueError(f"Display file is no longer a regular file: {change.path}")
            import ctypes
            import msvcrt
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            create = kernel.CreateFileW
            create.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p,
                               ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
            create.restype = ctypes.c_void_p
            handle = create(str(change.path), 0xC0000000, 0, None, 3, 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
            except OSError:
                kernel.CloseHandle(ctypes.c_void_p(handle))
                raise
            file = stack.enter_context(os.fdopen(fd, "r+b"))
            if os.fstat(file.fileno()).st_nlink != 1:
                raise ValueError(f"Refusing to replace a hard-linked display file: {change.path}")
            if change.path.is_symlink() or file.read() != change.before:
                raise ValueError(f"Display file changed since review: {change.path}")
            opened[change.path] = file
        backups = []
        touched = []  # (change, open file) for every file this call may have modified
        try:
            for change in changes:
                if change.replaces:
                    backup = change.path.with_name(change.path.name + ".spike2-backup-" + uuid4().hex)
                    backups.append(backup)
                    with backup.open("xb") as file:
                        file.write(change.before)
                        file.flush()
                        os.fsync(file.fileno())
            for change in sorted(changes, key=lambda change: change.after is None):
                if change.after is None:
                    touched.append((change, opened[change.path]))
                    opened[change.path].close()  # Windows cannot delete an open file.
                    change.path.unlink()
                    continue
                if change.before is None:
                    file = stack.enter_context(change.path.open("xb"))
                    touched.append((change, file))
                else:
                    file = opened[change.path]
                    touched.append((change, file))
                    file.seek(0)
                file.write(change.after)
                file.truncate()
                file.flush()
                os.fsync(file.fileno())
        except BaseException as error:
            stuck = _roll_back(touched)
            if stuck:
                raise ValueError("Could not restore every display file after a failed update: "
                                 f"{', '.join(map(str, stuck))}. {error}") from error
            for backup in backups:
                backup.unlink(missing_ok=True)
            raise
        return backups


def _roll_back(touched):
    """Return the paths that could not be restored. Created files are removed again."""
    stuck = []
    for change, file in reversed(touched):
        try:
            if change.before is None:
                file.close()  # Windows cannot delete an open file.
                change.path.unlink(missing_ok=True)
            elif change.after is None:
                if not change.path.exists():
                    change.path.write_bytes(change.before)
            else:
                file.seek(0)
                file.write(change.before)
                file.truncate()
                file.flush()
                os.fsync(file.fileno())
        except (OSError, ValueError):
            stuck.append(change.path)
    return stuck
