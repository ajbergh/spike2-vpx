"""Read the installed VPMU plugin's supported games and ROM metadata.

VPMU's libpinmame exports PinmameGetGames, PinmameGetGameSourceFile and
PinmameGetGameRoms. Querying the selected player's vpmu64.dll lets a VPMU
update add new ROM sets without a new SPIKE 2 VPX build. Results are cached
by the DLL's SHA-256; the bundled catalog remains the offline fallback.
"""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re

from spike2_vpx import platforms, standalone, support, vpx

CACHE_NAME = "vpmu-library.json"
_NOT_A_DRIVER = 0x4000
_DLL_DIRS = []
_ACTIVE = None


class _Config(ctypes.Structure):
    # libpinmame.h PinmameConfig, with no callbacks set: only lists games and ROM definitions.
    _fields_ = ([("audioFormat", ctypes.c_int), ("sampleRate", ctypes.c_int),
                 ("vpmPath", ctypes.c_char * 512)]
                + [(f"callback{i}", ctypes.c_void_p) for i in range(12)])


class _Game(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("clone_of", ctypes.c_char_p),
                ("description", ctypes.c_char_p), ("year", ctypes.c_char_p),
                ("manufacturer", ctypes.c_char_p), ("flags", ctypes.c_uint32),
                ("found", ctypes.c_int32)]


class _Rom(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("flags", ctypes.c_uint32),
                ("expLength", ctypes.c_uint32), ("expChecksum", ctypes.c_uint32),
                ("length", ctypes.c_uint32), ("checksum", ctypes.c_uint32),
                ("state", ctypes.c_int32)]


def _text(value):
    if not value:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _source_platform(source, manufacturer):
    source = (source or "").casefold()
    if "spike3" in source:
        return "spike3"
    if source == "spike2.c":
        return "spike2"
    if source == "spike1.c":
        return "spike1"
    if source.startswith("cgc"):
        if source in ("cgcfh2.c", "cgcww.c"):
            return "pedretti"
        if source == "cgctotan.c":
            return "totan"
        return "cgc"
    if source == "fast.c":
        return "mpf" if "haggis" in (manufacturer or "").casefold() else "fast"
    if source == "spooky.c":
        return "spooky"
    if source == "proc.c":
        return "proc"
    if source == "pb.c":
        return "pb"
    return ""


def _title(description, name):
    title = re.sub(r",\s*Spike 3 experimental\)\s*$", ")", (description or "").strip())
    title = re.sub(r"\s*\([^()]*Spike 3 experimental[^()]*\)\s*$", "", title).strip()
    return title or name


def _version(description):
    description = description or ""
    for part in re.findall(r"\(([^()]*)\)", description):
        versions = re.findall(r"(?<![A-Za-z0-9])v?(\d+(?:\.\d+)+[A-Za-z0-9.]*)", part)
        if versions:
            return versions[-1]
    versions = re.findall(r"(?<![A-Za-z0-9])v?(\d+(?:\.\d+)+[A-Za-z0-9.]*)", description)
    return versions[-1] if versions else ""


def _files(roms):
    files = {}
    for item in roms or ():
        name = item.get("name")
        if not isinstance(name, str) or not name:
            continue
        length, checksum = item.get("length", 0), item.get("crc", 0)
        if isinstance(length, int) and length > 0:
            files[name] = [length, checksum if isinstance(checksum, int) else 0]
    return files


def build_catalog(games, existing=None):
    """Turn queried VPMU game records into platform and ROM-builder catalog additions.

    *existing* is the bundled catalog's ``sets`` mapping; its entries are left untouched.
    """
    existing = existing or {}
    platform_sets, rom_sets = {}, {}
    for game in games:
        name = (game.get("name") or "").strip()
        if (not re.fullmatch(r"[a-z0-9_]+", name) or name in existing or name in platform_sets
                or (game.get("flags", 0) or 0) & _NOT_A_DRIVER):
            continue
        platform = _source_platform(game.get("source"), game.get("manufacturer"))
        if not platform:
            continue
        title = _title(game.get("description"), name)
        version = _version(game.get("description"))
        files = _files(game.get("roms"))
        if platform == "spike3":
            platform_sets[name] = {"platform": "spike3", "title": title, "files": {},
                                   "version": version, "dynamic": True}
            continue
        if platform == "spike2":
            if "game" not in files:
                continue
            platform_sets[name] = {"platform": "spike2", "title": title, "files": {},
                                   "version": version, "dynamic": True}
            rom_sets[name] = {"name": name, "title": title, "version": version, "files": files}
            continue
        if platform == "spike1":
            platform_sets[name] = {"platform": "spike1", "title": title, "files": files,
                                   "version": version, "dynamic": True}
            continue
        entry = {"platform": platform, "title": title, "files": files,
                 "version": version, "dynamic": True}
        if game.get("manufacturer"):
            entry["manufacturer"] = game["manufacturer"]
        platform_sets[name] = entry
    return {"platforms": platform_sets, "roms": rom_sets}


def _digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plugin_dll(exe, args=()):
    """The selected player's VPMU library and plugin version, or (None, "")."""
    if not exe or not vpx.native_player_supported(exe):
        return None, ""
    plugin = standalone.plugins(exe, args).get("vpmu")
    if not plugin or not plugin.available:
        return None, ""
    dll = plugin.path / "vpmu64.dll"
    if not dll.is_file():
        return None, ""
    return dll, plugin.version


def query_dll(path):
    """Load vpmu64.dll and return its games with source names and expected ROM entries."""
    if os.name != "nt":
        raise OSError("VPMU library queries require Windows.")
    directory = str(Path(path).parent)
    if hasattr(os, "add_dll_directory"):
        _DLL_DIRS.append(os.add_dll_directory(directory))
    library = ctypes.CDLL(str(path))
    for symbol in ("PinmameSetConfig", "PinmameGetGames", "PinmameGetGameSourceFile", "PinmameGetGameRoms"):
        if not hasattr(library, symbol):
            raise ValueError("The installed vpmu64.dll does not expose the VPMU library API.")
    library.PinmameSetConfig.argtypes = [ctypes.POINTER(_Config)]
    library.PinmameSetConfig.restype = None
    config = _Config()
    config.sampleRate = 44100
    try:
        config.vpmPath = os.fsencode(directory)[:511]
    except (TypeError, ValueError):
        config.vpmPath = str(directory).encode("mbcs", "replace")[:511]
    library.PinmameSetConfig(ctypes.byref(config))
    game_callback = ctypes.CFUNCTYPE(None, ctypes.POINTER(_Game), ctypes.c_void_p)
    rom_callback = ctypes.CFUNCTYPE(None, ctypes.POINTER(_Rom), ctypes.c_void_p)
    library.PinmameGetGameSourceFile.argtypes = [ctypes.c_char_p]
    library.PinmameGetGameSourceFile.restype = ctypes.c_char_p
    library.PinmameGetGames.argtypes = [game_callback, ctypes.c_void_p]
    library.PinmameGetGames.restype = ctypes.c_int
    library.PinmameGetGameRoms.argtypes = [ctypes.c_char_p, rom_callback, ctypes.c_void_p]
    library.PinmameGetGameRoms.restype = ctypes.c_int
    games = []

    @game_callback
    def on_game(pointer, _user):
        game = pointer.contents
        name = _text(game.name)
        if not re.fullmatch(r"[a-z0-9_]+", name) or (game.flags & _NOT_A_DRIVER):
            return
        games.append({"name": name, "description": _text(game.description),
                      "manufacturer": _text(game.manufacturer), "flags": int(game.flags)})

    if library.PinmameGetGames(on_game, None) != 0:
        raise ValueError("The VPMU library did not list its games.")
    for game in games:
        name = game["name"].encode("ascii")
        source = library.PinmameGetGameSourceFile(name)
        game["source"] = _text(source) if source else ""
        roms = []

        @rom_callback
        def on_rom(pointer, _user, _roms=roms):
            rom = pointer.contents
            _roms.append({"name": _text(rom.name), "length": int(rom.expLength),
                          "crc": int(rom.expChecksum)})

        if library.PinmameGetGameRoms(name, on_rom, None) == 0:
            game["roms"] = roms
        else:
            game["roms"] = []
    return games


def _cache_path(setup):
    return Path(setup.data) / CACHE_NAME


def _load_cache(path, digest):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if (not isinstance(data, dict) or not isinstance(data.get("source"), dict)
            or data["source"].get("sha256") != digest
            or not isinstance(data.get("platforms"), dict) or not isinstance(data.get("roms"), dict)):
        return None
    return data


def _deactivate():
    global _ACTIVE
    _ACTIVE = None
    platforms.set_library_catalog({}, {}, None)


def refresh(setup, *, query=None):
    """Query the selected player's VPMU library and apply its extra sets in memory."""
    exe = setup.vpx_executable()
    if not exe:
        _deactivate()
        return False
    try:
        args = setup.dof_arguments()
        dll, version = plugin_dll(exe, args)
    except (OSError, ValueError, RuntimeError):
        dll, version = None, ""
    if not dll:
        _deactivate()
        return False
    try:
        digest = _digest(dll)
    except OSError:
        _deactivate()
        return False
    global _ACTIVE
    if _ACTIVE == digest:
        return True
    cached = _load_cache(_cache_path(setup), digest)
    if cached is None:
        try:
            games = (query or query_dll)(dll)
            catalog = build_catalog(games, platforms.bundled_sets())
        except Exception as error:  # A bad DLL/API must never block startup or playback.
            try:
                setup.log.warning("Could not query the installed VPMU library: %s", error)
            except (AttributeError, OSError):
                pass
            _deactivate()
            return False
        cached = {"source": {"dll": str(dll), "sha256": digest, "version": version}, **catalog}
        try:
            support.atomic_write(_cache_path(setup), json.dumps(cached, indent=2).encode())
        except OSError:
            pass
    platforms.set_library_catalog(cached["platforms"], cached["roms"], digest)
    _ACTIVE = digest
    return True


def reset():
    """Clear the runtime overlay (used by tests and when no player is selected)."""
    _deactivate()
