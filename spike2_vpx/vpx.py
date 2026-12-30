"""Visual Pinball X discovery, preferences, launch arguments, tables and screens."""

import json
import mmap
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import re
import struct
import sys

from spike2_vpx.vpxfile import biff_records
from spike2_vpx.vpxole import VpxOleFile

VPX_BGFX = "VPinballX_BGFX64.exe"
MIN_BUILD = (10, 9, 0, 7092)
PLAYER_REQUIREMENT = "VPX 10.9 BGFX x64 (build 7092+)"


def openxr_runtime():
    """The active OpenXR runtime's name (its manifest's, else its file's), or
    "" when Windows names none or the manifest is gone. Checks XR_RUNTIME_JSON
    first per the Khronos OpenXR loader specification, then HKLM 64-bit."""
    manifest = os.environ.get("XR_RUNTIME_JSON") or ""
    if not manifest:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Khronos\OpenXR\1",
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as key:
                manifest = winreg.QueryValueEx(key, "ActiveRuntime")[0]
        except (ImportError, OSError):
            return ""
    if not manifest or not os.path.isfile(manifest):
        return ""
    try:
        name = (json.load(open(manifest, encoding="utf-8")).get("runtime") or {}).get("name")
    except (OSError, ValueError, AttributeError):
        name = ""
    return name or "OpenXR (%s)" % os.path.basename(manifest)


def vpx_is_bgfx(exe):
    """Whether *exe* is named like the supported VPX player."""
    return os.path.basename(str(exe or "")).casefold() == VPX_BGFX.casefold()


def native_player_supported(exe):
    if not vpx_is_bgfx(exe):
        return False
    version = vpx_file_version(exe)
    if not version or version[:2] != (10, 9) or version < MIN_BUILD:
        return False
    return _is_amd64_pe(exe)


def vpx_exe_for(folder):
    """The VPX player in *folder*, or None."""
    exe = Path(folder) / VPX_BGFX if folder else None
    return exe if exe and exe.is_file() else None


def _windows_file_version(exe):
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.windll.version
        n = ver.GetFileVersionInfoSizeW(exe, None)
        buf = ctypes.create_string_buffer(n)
        if not n or not ver.GetFileVersionInfoW(exe, 0, n, buf):
            return None
        p, size = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(size)):
            return None
        # VS_FIXEDFILEINFO: signature, struct version, then FileVersionMS/LS
        ms, ls = ctypes.cast(p, ctypes.POINTER(wintypes.DWORD * 4)).contents[2:4]
    except Exception:                                       # noqa: BLE001
        return None
    return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


_BGFX_BETA_VERSION = re.compile(
    rb"v10\.9\.(\d{1,5}) Beta \(Rev\. (\d{1,5}) \([0-9a-f]{7,40}\), windows BGFX 64bits\)\x00"
)


def vpx_file_version(exe):
    """Read the version resource, with a fallback for resource-less BGFX betas."""
    exe = str(exe or "")
    if not exe or not os.path.isfile(exe) or sys.platform != "win32":
        return None
    version = _windows_file_version(exe)
    if version and any(version):
        return version
    if not vpx_is_bgfx(exe) or not _is_amd64_pe(exe):
        return None

    # The 10.9 Windows standalone beta embeds its About text without a Windows version resource.
    try:
        with open(exe, "rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
            match = _BGFX_BETA_VERSION.search(image)
            if match:
                patch, build = map(int, match.groups())
                return (10, 9, patch, build)
    except (OSError, ValueError):
        pass
    return None


def dotted(v):
    return ".".join(str(x) for x in v) if v else ""


def _is_amd64_pe(exe):
    try:
        with open(exe, "rb") as player:
            if player.read(2) != b"MZ":
                return False
            player.seek(0x3C)
            offset, = struct.unpack("<I", player.read(4))
            player.seek(offset)
            return player.read(6) == b"PE\0\0\x64\x86"  # IMAGE_FILE_MACHINE_AMD64
    except (OSError, struct.error):
        return False


def vpx_ini_path():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "VPinballX", "VPinballX.ini")


def vpx_ini_get(keys, section="Player", path=None):
    """The values of `keys` in a section of Visual Pinball's ini, as written
    there (None for a key that has no line)."""
    path = path or vpx_ini_path()
    got = {k: None for k in keys}
    try:
        with open(path, encoding="utf-8-sig", errors="surrogateescape") as file:
            lines = file.read().split("\n")
    except OSError:
        return got
    in_sect = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            in_sect = s[1:-1].lower() == section.lower()
        elif in_sect and "=" in s:
            k, v = (part.strip() for part in s.split("=", 1))
            for want in keys:
                if k.lower() == want.lower():
                    got[want] = v
    return got


def vpx_ini_values(path):
    """Every `Key = Value` line of an ini, as {(section, key) in lower case:
    (section, key, value) as written}; {} when it can't be read."""
    values, section = {}, ""
    try:
        with open(path, encoding="utf-8-sig", errors="surrogateescape") as file:
            lines = file.read().split("\n")
    except OSError:
        return values
    for ln in lines:
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]
        elif section and "=" in s:
            k, v = (part.strip() for part in s.split("=", 1))
            values[(section.lower(), k.lower())] = (section, k, v)
    return values


def vpx_ini_set(keys, section="Player", path=None):
    """Set `keys` in a section of Visual Pinball's ini (`Key = Value` lines
    under `[Section]`), keeping everything else as it is. A value of None
    removes the key's line, as vpx_ini_get reports a key that has none."""
    return vpx_ini_merge({section: keys}, path=path)


def vpx_ini_merge(changes, path=None):
    """Apply edits for one or more sections, preserving comments and line endings."""
    path = path or vpx_ini_path()
    target = Path(path)
    newline, encoding = "\n", "utf-8"
    try:
        raw = target.read_bytes()
        newline = "\r\n" if b"\r\n" in raw else "\n"
        encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        lines = raw.decode("utf-8-sig", errors="surrogateescape").replace("\r\n", "\n").split("\n")
    except OSError:
        lines = []
    wanted = {}
    for section, keys in changes.items():
        if not isinstance(keys, dict):
            continue
        wanted[section.casefold()] = (
            section, {key.casefold(): (key, value) for key, value in keys.items()})
    out, current, found, seen = [], None, set(), set()

    def finish():
        if current not in wanted:
            return
        _, keys = wanted[current]
        for folded, (key, value) in keys.items():
            if (current, folded) not in seen and value is not None:
                out.append(f"{key} = {value}")
                seen.add((current, folded))

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            finish()
            current = stripped[1:-1].strip().casefold()
            found.add(current)
            out.append(line)
            continue
        if current in wanted and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            folded = key.casefold()
            if folded in wanted[current][1]:
                seen.add((current, folded))
                value = wanted[current][1][folded][1]
                if value is None:
                    continue
                line = f"{wanted[current][1][folded][0]} = {value}"
        out.append(line)
    finish()
    for folded, (section, keys) in wanted.items():
        if folded in found:
            continue
        missing = [f"{key} = {value}" for key, value in keys.values() if value is not None]
        if missing:
            out.extend([f"[{section}]", *missing])
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(out)
    if newline == "\r\n":
        text = text.replace("\n", "\r\n")
    data = text.encode(encoding, errors="surrogateescape")
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def split_vpx_arguments(text):
    """Split a single line of custom arguments with CommandLineToArgvW."""
    if not isinstance(text, str) or any(char in text for char in "\x00\r\n"):
        raise ValueError("Enter VPX command-line arguments on a single line.")
    if not text.strip():
        return []

    import ctypes

    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    count = ctypes.c_int()
    arguments = split("vpx " + text, ctypes.byref(count))
    if not arguments:
        raise ctypes.WinError()
    try:
        return arguments[1:count.value]
    finally:
        free(arguments)


def _cli_ini_path(vpx_arguments):
    if not vpx_arguments:
        return None
    tokens = split_vpx_arguments(vpx_arguments) if isinstance(vpx_arguments, str) else list(vpx_arguments)
    for idx, token in enumerate(tokens):
        if token.casefold() in ("-ini", "/ini") and idx + 1 < len(tokens) and tokens[idx + 1].strip():
            return Path(tokens[idx + 1].strip())
    return None


def cli_pref_path(exe, vpx_arguments):
    tokens = split_vpx_arguments(vpx_arguments) if isinstance(vpx_arguments, str) else vpx_arguments
    for option, value in zip(tokens, tokens[1:]):
        if option.casefold() in ("-prefpath", "/prefpath") and value.strip():
            return (exe.parent / value).resolve()
    return None


def strip_ini_args(args):
    out = []
    skip = False
    for token in args:
        if skip:
            skip = False
            continue
        if token.casefold() in ("-ini", "/ini"):
            skip = True
            continue
        out.append(token)
    return out


def bgfx_ini(exe):
    """Locate the 10.9 preferences, including VPX's portable INI fallback."""
    preferences = Path(vpx_ini_path()).parent / "10.9" / "VPinballX.ini"
    portable = exe.parent / "VPinballX.ini"
    return portable if not preferences.is_file() and portable.is_file() else preferences


def effective_ini(exe, vpx_arguments=""):
    override = _cli_ini_path(vpx_arguments)
    if override is not None:
        return (exe.parent / override).resolve()
    preferences = cli_pref_path(exe, vpx_arguments)
    return preferences / "VPinballX.ini" if preferences is not None else bgfx_ini(exe)


def embedded_script(table, errors="replace"):
    # Only the embedded script is needed. Skip the table's other streams.
    with VpxOleFile(str(table)) as ole:
        data = ole.openstream("GameStg/GameData").read()
    return next((body[4:].decode("utf-8", errors)
                 for tag, body, _ in biff_records(data) if tag == "CODE"), "")


def monitors():
    """Every monitor as {"n", "x", "y", "w", "h", "primary"} in physical
    pixels, numbered: the main one 1, then left to right, top to bottom.
    ctypes only, so the app's Python needs nothing installed."""
    if sys.platform != "win32":
        return [{"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    # physical pixels on EVERY monitor: an unaware process sees scaled ones,
    # and a system-aware one (the app's, pywebview's) still sees a monitor
    # whose DPI differs from the main one's scaled. Per-monitor v2 for this
    # thread only, put back after.
    old = None
    try:
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:                                       # noqa: BLE001
        try:
            u.SetProcessDPIAware()
        except Exception:                                   # noqa: BLE001
            pass

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", wintypes.WCHAR * 32)]

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("name", wintypes.WCHAR * 32),
                    ("description", wintypes.WCHAR * 128), ("flags", wintypes.DWORD),
                    ("device_id", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

    def cb(hmon, _hdc, _rect, _data):
        mi = MONITORINFOEX()
        mi.cbSize = ctypes.sizeof(MONITORINFOEX)
        if u.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
            r = mi.rcMonitor
            device = DISPLAY_DEVICE()
            device.cb = ctypes.sizeof(DISPLAY_DEVICE)
            u.EnumDisplayDevicesW(mi.szDevice, 0, ctypes.byref(device), 1)
            display_number = mi.szDevice.rsplit("DISPLAY", 1)[-1]
            found.append({"x": r.left, "y": r.top, "w": r.right - r.left,
                          "h": r.bottom - r.top, "primary": bool(mi.dwFlags & 1),
                          "device": device.device_id or mi.szDevice,
                          "display_number": int(display_number) if display_number.isdecimal() else None})
        return 1
    u.EnumDisplayMonitors(None, None, proc(cb), None)
    if old:
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    found.sort(key=lambda m: (not m["primary"], m["x"], m["y"]))
    for i, m in enumerate(found):
        m["n"] = i + 1
    return found or [{"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]


def native_players(folder):
    """The supported player in an installation folder, as a list."""
    exe = vpx_exe_for(folder)
    return [exe] if exe and native_player_supported(exe) else []
