"""Manual Auto POV fitting for a table's cabinet view, with a saved revert."""

import configparser
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from spike2_vpx import standalone, support, vpx

VPXTOOL_SETTING = "auto_pov_vpxtool"
COMMON_VPXTOOL = Path(r"C:\vPinball\vpxtool\vpxtool.exe")
POV_SECTION = "TableOverride"
PLAYER_SECTION = "Player"
POV_KEYS = {
    PLAYER_SECTION: (
        "CabinetAutofitMode", "ScreenWidth", "ScreenHeight", "ScreenInclination",
        "ScreenPlayerX", "ScreenPlayerY", "ScreenPlayerZ",
    ),
    POV_SECTION: (
        "ViewCabMode", "ViewCabScaleX", "ViewCabScaleY", "ViewCabScaleZ", "ViewCabRotation",
        "ViewCabHOfs", "ViewCabVOfs", "ViewCabWindowTop", "ViewCabWindowBot",
    ),
}


def find_vpxtool(settings):
    """An existing vpxtool.exe: configured, common install location, then PATH."""
    configured = settings.get(VPXTOOL_SETTING) if isinstance(settings, dict) else None
    candidates = []
    if isinstance(configured, str) and configured.strip():
        candidates.append(Path(configured.strip()))
    candidates.append(COMMON_VPXTOOL)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        found = []
        for path in (Path(local) / "VPXTableTools").glob("*/vpxtool.exe"):
            try:
                found.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
        candidates.extend(path for _, path in sorted(found, reverse=True))
    for name in ("vpxtool.exe", "vpxtool"):
        if executable := shutil.which(name):
            candidates.append(Path(executable))
    return next((path for path in candidates if path.is_file()), None)


def profile_ini(setup, arguments=""):
    exe = setup.vpx_executable()
    if not exe:
        raise ValueError("Choose Visual Pinball X in Setup before using Auto POV.")
    path = standalone.source_ini(setup.data, exe, arguments)
    if not path.is_file():
        raise ValueError("The VPX profile was not found. Open VPX once, then try Auto POV again.")
    return path


def cabinet(ini_path, playfield=None):
    """Cabinet values from the VPX [Player] profile, as the solver expects them.

    *playfield* is the active (width, height) resolved from the selected
    playfield monitor and PlayfieldFullScreen setting. Without it, fullscreen
    profiles cannot be resolved reliably.
    """
    path = Path(ini_path)
    if not path.is_file():
        raise ValueError("The VPX profile was not found. Open VPX once, then try Auto POV again.")
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str
    try:
        ini.read_string(path.read_text(encoding="utf-8-sig", errors="surrogateescape"))
        player = {key.casefold(): value for key, value in ini[PLAYER_SECTION].items()}
        keys = ("screenwidth", "screenheight", "screeninclination",
                "screenplayerx", "screenplayery", "screenplayerz")
        if any(not player.get(key, "").strip() for key in keys):
            raise ValueError("Set the cabinet Screen Width, Height, Inclination and Player X/Y/Z in VPX first.")
        values = [float(player[key]) for key in keys]
        mode = (player.get("playfieldfullscreen", "") or "0").strip()
        if mode not in ("0", "1"):
            raise ValueError("Exclusive fullscreen playfield size cannot be used by Auto POV.")
        if playfield is None:
            if mode != "0":
                raise ValueError("Auto POV needs the active playfield resolution; run it from the SPIKE 2 VPX window.")
            width = int(float(player.get("playfieldwidth", "") or 3840))
            height = int(float(player.get("playfieldheight", "") or 2160))
        else:
            try:
                width, height = int(playfield[0]), int(playfield[1])
            except (TypeError, ValueError, IndexError) as exc:
                raise ValueError("The active playfield resolution is invalid.") from exc
    except (configparser.Error, KeyError, TypeError, OverflowError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith((
                "Set the cabinet", "Exclusive fullscreen", "Auto POV needs", "The active playfield")):
            raise
        raise ValueError("The VPX cabinet dimensions or playfield resolution are invalid.") from exc
    if not all(map(math.isfinite, values)) or min(values[0], values[1], values[5], width, height) <= 0:
        raise ValueError("The VPX cabinet dimensions or playfield resolution are invalid.")
    if width == height:
        raise ValueError("Auto POV needs a landscape or portrait (non-square) playfield resolution.")
    # VPX reports portrait/vertical cabinet monitors as (width < height); the solver's
    # RES_LONG/RES_SHORT are the long and short edges of the rotated playfield.
    return values + [max(width, height), min(width, height)]


def _log(log, level, message):
    if log is not None:
        getattr(log, level, log.info)(message)


def _python_command():
    executable = Path(sys.executable)
    if executable.name.casefold() == "pythonw.exe" and executable.with_name("python.exe").is_file():
        executable = executable.with_name("python.exe")
    return [str(executable)]


def _run_worker(command, timeout):
    """Run the solver worker, terminating its vpxtool children on timeout."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if os.name == "nt":
        flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace", creationflags=flags)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.SubprocessError):
                process.kill()
        else:
            process.kill()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        raise ValueError("Auto POV timed out while reading the table geometry.") from exc
    return process.returncode, stdout, stderr


def solve(table, vpxtool, physical, *, python=None, timeout=150):
    """Run the geometry solver in a temporary process; never modifies *table*."""
    table = Path(table)
    vpxtool = Path(vpxtool)
    if not table.is_file() or table.suffix.casefold() != ".vpx":
        raise ValueError("Choose an existing .vpx table.")
    if not vpxtool.is_file():
        raise ValueError("Select vpxtool.exe in Auto POV.")
    worker = Path(__file__).with_name("pov_fit") / "worker.py"
    with TemporaryDirectory(prefix="auto-pov-", ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        request = work / "request.json"
        reply = work / "result.json"
        request.write_text(json.dumps({
            "table": str(table), "vpxtool": str(vpxtool), "physical": list(physical),
            "work": str(work / "geometry"),
        }), encoding="utf-8")
        try:
            returncode, stdout, stderr = _run_worker(
                [*(python or _python_command()), "-B", str(worker), str(request), str(reply)], timeout)
        except OSError as exc:
            raise ValueError(f"Auto POV could not start its solver: {exc}") from exc
        if returncode:
            message = (stderr or stdout or "Auto POV solver exited without a result").strip()
            raise ValueError(message[:600])
        try:
            result = json.loads(reply.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Auto POV solver returned an unreadable result: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("ini"), dict):
        raise ValueError("Auto POV solver returned an incomplete view.")
    missing = [key for key in POV_KEYS[POV_SECTION] if key not in result["ini"]]
    if missing:
        raise ValueError("Auto POV solver returned an incomplete view: " + ", ".join(missing))
    return result


def _table_key(table):
    return str(Path(table).resolve()).replace("\\", "/").casefold()


def _backup_path(data, table):
    token = hashlib.sha256(_table_key(table).encode("utf-8")).hexdigest()
    return Path(data) / "auto-pov" / (token + ".json")


def has_backup(data, table):
    try:
        return _backup_path(data, table).is_file()
    except OSError:
        return False


def _decode_ini(raw):
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw[len(bom):].decode("utf-8", "surrogateescape").replace("\r\n", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return bom, newline, lines


def _encode_ini(bom, newline, lines):
    return bom + (newline.join(lines) + newline).encode("utf-8", "surrogateescape")


def _read_values(raw, keys_by_section):
    _, _, lines = _decode_ini(raw)
    section = None
    found = {name: {key: None for key in keys} for name, keys in keys_by_section.items()}
    wanted = {name.casefold(): {key.casefold(): key for key in keys} for name, keys in keys_by_section.items()}
    sections = set()
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().casefold()
            sections.add(section)
        elif section in wanted and "=" in line and not stripped.startswith((";", "#")):
            key, value = line.split("=", 1)
            match = wanted[section].get(key.strip().casefold())
            if match:
                found[next(name for name in keys_by_section if name.casefold() == section)][match] = value.strip()
    return found, sections


def _update_ini(raw, updates):
    """Set/remove managed INI keys, keeping unrelated text, ordering and line endings."""
    bom, newline, lines = _decode_ini(raw)
    wanted = {section.casefold(): (section, {key.casefold(): (key, value) for key, value in values.items()})
              for section, values in updates.items()}
    out, seen_sections, seen_keys, current = [], set(), set(), None

    def finish():
        if current in wanted:
            _, keys = wanted[current]
            end = len(out)
            while end and not out[end - 1].strip():
                end -= 1
            missing = [f"{key} = {value}" for k, (key, value) in keys.items()
                       if (current, k) not in seen_keys and value is not None]
            out[end:end] = missing

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            finish()
            current = stripped[1:-1].strip().casefold()
            seen_sections.add(current)
            out.append(line)
        elif current in wanted and "=" in line and not stripped.startswith((";", "#")):
            key = line.split("=", 1)[0].strip()
            folded = key.casefold()
            if folded in wanted[current][1]:
                seen_keys.add((current, folded))
                value = wanted[current][1][folded][1]
                if value is not None:
                    out.append(f"{key} = {value}")
                continue
            out.append(line)
        else:
            out.append(line)
    finish()
    for section, (canonical, keys) in wanted.items():
        if section in seen_sections:
            continue
        missing = [f"{key} = {value}" for key, value in keys.values() if value is not None]
        if missing:
            out.extend(["", f"[{canonical}]", *missing])
    return _encode_ini(bom, newline, out)


def _prune_sections(raw, sections):
    names = {section.casefold() for section in sections}
    if not names:
        return raw
    bom, newline, lines = _decode_ini(raw)
    out, index = [], 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().casefold()
            if section in names:
                end = index + 1
                while end < len(lines):
                    following = lines[end].strip()
                    if following.startswith("[") and following.endswith("]"):
                        break
                    end += 1
                block = lines[index + 1:end]
                if not any(line.strip() for line in block):
                    while out and not out[-1].strip():
                        out.pop()
                    index = end
                    continue
        out.append(lines[index])
        index += 1
    return _encode_ini(bom, newline, out)


def _has_values(raw):
    _, _, lines = _decode_ini(raw)
    return any(line.strip() for line in lines)


def _backup_record(data, table):
    path = _backup_path(data, table)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("The saved Auto POV backup is unreadable. Revert it again or restore the table .ini manually.") from exc
    recorded = record.get("table") if isinstance(record, dict) else None
    before = record.get("before") if isinstance(record, dict) else None
    sections = record.get("sections") if isinstance(record, dict) else None
    valid_before = (isinstance(before, dict)
                    and all(isinstance(section, str) and isinstance(keys, dict)
                            and all(isinstance(key, str) and (value is None or isinstance(value, str))
                                    for key, value in keys.items())
                            for section, keys in before.items()))
    valid_sections = (isinstance(sections, dict)
                      and all(isinstance(section, str) and type(present) is bool
                              for section, present in sections.items()))
    if (not isinstance(recorded, str) or _table_key(recorded) != _table_key(table)
            or not valid_before or not valid_sections or type(record.get("existed")) is not bool):
        raise ValueError("The saved Auto POV backup is unreadable or does not match this table.")
    return record


def _unchanged(table_ini, existed, raw):
    try:
        if table_ini.is_symlink() or table_ini.exists() != existed:
            return False
        return not existed or table_ini.read_bytes() == raw
    except OSError:
        return False


def apply(data, table, ini_path, vpxtool, *, playfield_size=None, python=None, log=None):
    """Fit *table* and update its .ini POV settings; the old values stay saved for revert."""
    table = Path(table)
    if not table.is_file() or table.suffix.casefold() != ".vpx":
        raise ValueError("Choose an existing .vpx table.")
    table_ini = table.with_suffix(".ini")
    if table_ini.is_symlink() or (table_ini.exists() and not table_ini.is_file()):
        raise ValueError(f"Refusing to replace non-regular table settings: {table_ini}")
    physical = cabinet(ini_path, playfield=playfield_size)
    existed = table_ini.exists()
    before_bytes = table_ini.read_bytes() if existed else b""
    result = solve(table, vpxtool, physical, python=python)
    if result.get("warnings"):
        raise ValueError("Auto POV kept the existing view: " + "; ".join(map(str, result["warnings"])))
    if not _unchanged(table_ini, existed, before_bytes):
        raise ValueError("The table settings changed while Auto POV was running. Try again.")
    width, height, tilt, eye_x, eye_y, eye_z, _, _ = physical
    updates = {
        PLAYER_SECTION: {
            "CabinetAutofitMode": "0", "ScreenWidth": str(width), "ScreenHeight": str(height),
            "ScreenInclination": str(tilt), "ScreenPlayerX": str(eye_x), "ScreenPlayerY": str(eye_y),
            "ScreenPlayerZ": str(eye_z),
        },
        POV_SECTION: {str(key): str(value) for key, value in result["ini"].items()},
    }
    backup = _backup_path(data, table)
    created_backup = False
    if backup.is_file():
        _backup_record(data, table)
    else:
        before, sections = _read_values(before_bytes, POV_KEYS)
        record = {"table": str(table.resolve()), "ini": str(table_ini), "existed": existed,
                  "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "sections": {section: section.casefold() in sections for section in POV_KEYS},
                  "before": before}
        backup.parent.mkdir(parents=True, exist_ok=True)
        support.atomic_write(backup, json.dumps(record, indent=2).encode("utf-8"))
        created_backup = True
    updated = _update_ini(before_bytes, updates)
    if not _unchanged(table_ini, existed, before_bytes):
        raise ValueError("The table settings changed before Auto POV could write them. Try again.")
    try:
        support.atomic_write(table_ini, updated)
    except OSError:
        if created_backup:
            backup.unlink(missing_ok=True)
        raise
    stretch = result.get("stretch")
    axis = result.get("stretch_axis") or "none"
    detail = (f"stretch axis {axis}" + (f", extra scale {stretch * 100:.1f}%" if isinstance(stretch, (int, float)) else "")
              + f"; unused space {result.get('unused_px')}")
    _log(log, "info", f"Auto POV applied to {table.name}: {detail}")
    for note in result.get("notices") or ():
        _log(log, "info", f"Auto POV detail for {table.name}: {note}")
    return {"table": str(table), "summary": detail, "backup": str(backup), "result": result}


def revert(data, table, *, log=None):
    """Restore the POV settings saved before Auto POV last changed *table*."""
    table = Path(table)
    if not table.is_file() or table.suffix.casefold() != ".vpx":
        raise ValueError("Choose an existing .vpx table.")
    record = _backup_record(data, table)
    table_ini = table.with_suffix(".ini")
    if table_ini.is_symlink() or (table_ini.exists() and not table_ini.is_file()):
        raise ValueError(f"Refusing to replace non-regular table settings: {table_ini}")
    current_exists = table_ini.exists()
    current = table_ini.read_bytes() if current_exists else b""
    updates = {section: {key: value for key, value in keys.items()} for section, keys in record["before"].items()}
    updated = _update_ini(current, updates)
    missing_sections = [section for section, present in (record.get("sections") or {}).items() if not present]
    updated = _prune_sections(updated, missing_sections)
    if not _unchanged(table_ini, current_exists, current):
        raise ValueError("The table settings changed before Auto POV could revert them. Try again.")
    if not record.get("existed") and not _has_values(updated):
        if table_ini.exists():
            table_ini.unlink()
    else:
        support.atomic_write(table_ini, updated)
    _backup_path(data, table).unlink(missing_ok=True)
    _log(log, "info", f"Auto POV reverted for {table.name}")
    return {"table": str(table), "summary": "previous POV restored"}


def revert_all(data, *, log=None):
    """Best-effort restore of every saved table POV before app data is removed."""
    folder = Path(data) / "auto-pov"
    if not folder.is_dir():
        return []
    restored = []
    for backup in sorted(folder.glob("*.json")):
        try:
            record = json.loads(backup.read_text(encoding="utf-8"))
            table = record.get("table") if isinstance(record, dict) else None
            if not isinstance(table, str):
                raise ValueError("the record has no table path")
            candidate = Path(table)
            if candidate.suffix.casefold() != ".vpx" or not candidate.is_file():
                raise ValueError("the table is missing")
            revert(data, candidate, log=log)
            restored.append(str(candidate))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            _log(log, "warning", f"Auto POV could not restore {backup.name}: {exc}")
    return restored
