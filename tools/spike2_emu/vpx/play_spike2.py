"""Start a SPIKE 2 session, launch its prepared VPX table, and clean up on exit."""

import argparse
from base64 import b64decode
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import copyfile, copytree, rmtree
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time

# The bundled Windows Python does not add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller_id  # noqa: E402
import padcontroller  # noqa: E402
import padlaunch  # noqa: E402
import padmigrate  # noqa: E402
import vpx_lcd  # noqa: E402


def embedded_script(table):
    import olefile
    from vpxfile import biff_records

    # Only the embedded script is needed. Skip the table's other streams.
    with olefile.OleFileIO(str(table)) as ole:
        data = ole.openstream("GameStg/GameData").read()
    return next((body[4:].decode("utf-8", "replace")
                 for tag, body, _ in biff_records(data) if tag == "CODE"), "")


def patched_script(script):
    # The legacy name too: Play moves those tables to this app's (padmigrate).
    return any(marker.lower() in script.lower() for marker in
               ("padspike2.vbs", controller_id.PROGID, controller_id.LEGACY_PROGID))


def read_title(table, script=None):
    from vpxsetup import script_title

    if script is None:
        script = embedded_script(table)
    title = script_title(script)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", title) or not patched_script(script):
        raise ValueError("The table needs an embedded PAD controller script and title.")
    return title


def prepare_in_place(table, script, title, vr, *, cache_dir=None):
    """Bring the table up to date where it is before a run: this app's
    controller (padmigrate), its own score display hidden because the Stern
    LCD replaces it (scoredisplay) and, for VR, its backbox DMD fitted to the
    LCD as the title's map says (vrfit). Each step changes the table once.
    Returns what was changed or found."""
    import scoredisplay
    import vrfit

    path = str(table)
    steps = [(f"move this table to the {controller_id.PROGID} controller",
              lambda: padmigrate.controller_in_place(path, script, cache_dir=cache_dir)),
             ("hide this table's own score display", lambda: scoredisplay.hide_in_place(path, script))]
    if vr:
        steps.append(("fit this table's VR backbox to the LCD",
                      lambda: vrfit.backbox_in_place(path, padlaunch.table_map(title))))
    lines = []
    for what, step in steps:
        try:
            lines += step()
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Could not {what}. {exc}") from exc
    return lines


_CACHE_MODULES = ("play_spike2", "padmigrate", "vrfit", "scoredisplay", "vpxfile")
_SCOPE_RE = re.compile(r"^[0-9a-f]{24}$")
_SCOPE_META = "source.json"


def native_table_cache(data=None):
    return Path(padlaunch.DATA_ROOT if data is None else data) / "native-tables"


def _cache_app_hash():
    digest = sha256()
    for module in _CACHE_MODULES:
        digest.update(Path(__file__).with_name(module + ".py").read_bytes())
    return digest.hexdigest()


def table_cache_scope(source):
    path = Path(source)
    try:
        resolved = path.resolve()
    except OSError:
        resolved = Path(os.path.abspath(path))
    return sha256(str(resolved).encode("utf-8")).hexdigest()[:24]


def _is_plain_directory(path):
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            return False
    return True


#: The readable parts of a prepared table's cache name, and its key, are
#: kept short: the cache sits under %LOCALAPPDATA%\Spike2Vpx\native-tables\<scope>,
#: and a long user name there must not push the file past MAX_PATH, where
#: reading and writing it fail and every launch prepares the table afresh.
_CACHE_PART_CHARS = 24
_CACHE_KEY_CHARS = 32


def _cache_name_part(value, fallback):
    part = re.sub(r"[^a-z0-9_-]+", "-", str(value).casefold()).strip("-_")
    return part[:_CACHE_PART_CHARS].rstrip("-_") or fallback


def _prepared_table_path(cache_dir, source, script, mapping, title, vr, native_lcd):
    source = source.resolve()
    info = source.stat()
    key = sha256(json.dumps((str(source), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                             info.st_ctime_ns, script, mapping, vr, native_lcd), sort_keys=True).encode("utf-8"))
    for module in _CACHE_MODULES:
        key.update(Path(__file__).with_name(module + ".py").read_bytes())
    scope = sha256(str(source).encode("utf-8")).hexdigest()[:24]
    game = _cache_name_part(title, "game")
    table = _cache_name_part(source.stem, "table")
    mode = "vr" if vr else "desktop"
    return cache_dir / scope / f"{game}-{table}-{mode}-{key.hexdigest()[:_CACHE_KEY_CHARS]}.vpx"


def _write_scope_meta(scope_dir, source, info, title, target_name):
    meta = {
        "source": str(source),
        "size": info.st_size,
        "mtime_ns": info.st_mtime_ns,
        "ctime_ns": info.st_ctime_ns,
        "app_hash": _cache_app_hash(),
        "cache_name": target_name,
        "title": title,
    }
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=scope_dir, delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(meta, stream, sort_keys=True)
            stream.close()
            pending.replace(scope_dir / _SCOPE_META)
        finally:
            pending.unlink(missing_ok=True)


def _read_scope_meta(scope_dir):
    try:
        data = json.loads((scope_dir / _SCOPE_META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _remove_cache_entry(entry):
    try:
        info = entry.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        return
    if stat.S_ISDIR(info.st_mode):
        rmtree(entry, ignore_errors=True)
    else:
        try:
            entry.unlink()
        except OSError:
            pass


def _prune_scope_dir(scope_dir, *, keep_name=None):
    if not _is_plain_directory(scope_dir):
        return
    if keep_name is None:
        _remove_cache_entry(scope_dir)
        return
    keep = {keep_name, _SCOPE_META}
    for entry in list(scope_dir.iterdir()):
        if entry.name not in keep:
            _remove_cache_entry(entry)


def _scope_is_current(scope_dir, expected_source=None, *, allow_unmounted=False):
    meta = _read_scope_meta(scope_dir)
    if meta is None:
        return False
    cache_name = meta.get("cache_name")
    if not isinstance(cache_name, str) or not cache_name.endswith(".vpx") or "/" in cache_name or "\\" in cache_name:
        return False
    if not (scope_dir / cache_name).is_file():
        return False
    if meta.get("app_hash") != _cache_app_hash():
        return False
    source_str = meta.get("source")
    if not isinstance(source_str, str) or not source_str:
        return False
    source = expected_source if expected_source is not None else Path(source_str)
    if source.is_file():
        info = source.stat()
        return (
            info.st_size == meta.get("size")
            and info.st_mtime_ns == meta.get("mtime_ns")
            and info.st_ctime_ns == meta.get("ctime_ns")
        )
    if expected_source is None and not allow_unmounted:
        return False
    return not source.parent.is_dir()


def _saved_library_tables():
    try:
        settings = json.loads((Path(padlaunch.DATA_ROOT) / "setup.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    games = settings.get("games") if isinstance(settings, dict) else None
    if not isinstance(games, list):
        return set()
    tables = set()
    for row in games:
        if isinstance(row, dict) and isinstance(row.get("table"), str) and row["table"]:
            tables.add(table_cache_scope(row["table"]))
    return tables


def prune_table_cache(cache_dir, *, active_tables=None, active_title=None, keep_scope=None):
    cache_dir = Path(cache_dir)
    if not _is_plain_directory(cache_dir):
        return
    active_by_scope = None
    script_keys = set()
    if active_tables is not None:
        active_by_scope = {}
        for table in active_tables:
            if not table:
                continue
            path = Path(table)
            resolved = path.resolve() if path.exists() else Path(os.path.abspath(path))
            active_by_scope[table_cache_scope(resolved)] = resolved
            script_keys.add(sha256(os.fsencode(resolved)).hexdigest())
    protected_scopes = _saved_library_tables() if active_tables is None and active_title else set()
    for entry in list(cache_dir.iterdir()):
        if not _is_plain_directory(entry):
            continue
        if _SCOPE_RE.fullmatch(entry.name):
            if keep_scope is not None and entry.name == keep_scope:
                continue
            if active_by_scope is not None:
                expected = active_by_scope.get(entry.name)
                if expected is None or not _scope_is_current(entry, expected_source=expected):
                    _remove_cache_entry(entry)
                else:
                    meta = _read_scope_meta(entry)
                    _prune_scope_dir(entry, keep_name=meta["cache_name"])
            else:
                meta = _read_scope_meta(entry)
                superseded_cli = (
                    active_title is not None
                    and meta is not None
                    and meta.get("title") == active_title
                    and entry.name not in protected_scopes
                )
                if superseded_cli or not _scope_is_current(entry, allow_unmounted=entry.name in protected_scopes):
                    _remove_cache_entry(entry)
        elif entry.name == "script-upgrades" and active_by_scope is not None:
            for marker in list(entry.iterdir()):
                if marker.name not in script_keys:
                    _remove_cache_entry(marker)
            try:
                if next(entry.iterdir(), None) is None:
                    entry.rmdir()
            except OSError:
                pass


def table_cache_usage(cache_dir):
    """Return (cached_table_count, total_bytes) for managed entries in `cache_dir`."""
    cache_dir = Path(cache_dir)
    if not _is_plain_directory(cache_dir):
        return 0, 0
    count = 0
    total = 0
    for entry in cache_dir.iterdir():
        if not _is_plain_directory(entry):
            continue
        if _SCOPE_RE.fullmatch(entry.name):
            vpx_count = 0
            for child in entry.iterdir():
                try:
                    info = child.lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    total += info.st_size
                    if child.suffix.casefold() == ".vpx":
                        vpx_count += 1
            count += vpx_count
    return count, total


def clear_table_cache(cache_dir):
    """Remove all managed prepared-table scopes and upgrade markers in `cache_dir`."""
    cache_dir = Path(cache_dir)
    if not _is_plain_directory(cache_dir):
        return
    for entry in list(cache_dir.iterdir()):
        if not _is_plain_directory(entry):
            continue
        if _SCOPE_RE.fullmatch(entry.name) or entry.name == "script-upgrades":
            _remove_cache_entry(entry)


def _cache_prepared_table(table, target, *, source=None, info=None, title=""):
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        pending = Path(stream.name)
    try:
        copyfile(table, pending)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    if source is not None and info is not None:
        _write_scope_meta(target.parent, source, info, title, target.name)
    _prune_scope_dir(target.parent, keep_name=target.name)


def _stage_media(source, dest):
    """Keep large media in place when the filesystem can expose it to VPX."""
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(source.resolve()), str(dest))
        else:
            dest.symlink_to(source.resolve(), target_is_directory=True)
    except OSError:
        copytree(source, dest)


def keep_table_settings(staged, ini):
    """What, after VPX has closed, puts the table INI it saved beside a staged
    table (the table's options and view) back as *ini*, beside the player's."""
    before = staged.read_bytes() if staged.is_file() else None

    def put_back():
        try:
            now = staged.read_bytes()
        except FileNotFoundError:
            return
        if now == before:
            return
        pending = None
        try:
            with NamedTemporaryFile(dir=ini.parent, prefix=ini.name + ".", suffix=".conflict", delete=False) as file:
                pending = Path(file.name)
                file.write(now)
            try:
                current = ini.read_bytes()
            except FileNotFoundError:
                current = None
            if current == before:
                pending.replace(ini)
            elif current != now:
                padlaunch.log(f"VPX settings changed during play: kept {ini} and saved the session edits to {pending}")
                pending = None
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
    return put_back


def _shadow_native_dof(script):
    """Connect generated shadow bridges to libdof when B2S is off."""
    marker = "==== PAD: the Spike 2 emulator drives this table (vpxshadow.py) ===="
    if (marker not in script or "PadShadowNativeDOF" in script
            or "Dim PadB2S, PadManagedB2SDOF, PadB2SAttached" in script):
        return script
    newline = "\r\n" if "\r\n" in script else "\n"
    original, _marker, bridge = script.replace("\r\n", "\n").partition(marker)

    # The oldest prepared tables handed B2S calls straight to the backglass.
    route_end = '\tPadB2SText = re.Replace(t, "PadB2SCtl.B2S")\n'
    route = (
        '\tt = re.Replace(t, "PadB2SCtl.B2S")\n'
        '\tre.Pattern = "\\bPadB2SCtl\\.B2SSetData[ \\t]+(?=DOFevent\\b)"\n'
        '\tt = re.Replace(t, "PadSendShadowDOF ")\n'
        '\tre.Pattern = "(\\bSub[ \\t]+DOF[ \\t]*\\([ \\t]*DOFevent[ \\t]*,[ \\t]*State'
        '[ \\t]*\\)[ \\t]*\\r?\\n[ \\t]*If[ \\t]+)B2SOn([ \\t]+Then\\b)"\n'
        '\tPadB2SText = re.Replace(t, "$1(B2SOn Or PadShadowNativeDOF)$2")\n'
        'End Function\n'
        'Sub PadSendShadowDOF(eventNumber, level)\n'
        '\tIf PadShadowNativeDOF Then\n'
        '\t\tController.PadDOF "E", eventNumber, level\n'
        '\tElse\n'
        '\t\tPadB2SCtl.B2SSetData eventNumber, level\n'
        '\tEnd If\n'
        'End Sub\n'
    )
    changes = (
        ("Dim PadB2S\n", "Dim PadB2S, PadShadowNativeDOF\n"),
        (route_end + "End Function\n", route),
        (
            "\tController.Run GetPlayerHWnd\n",
            '\tDim padNativeSession, padNativeRom\n'
            '\tpadNativeSession = CreateObject("WScript.Shell").ExpandEnvironmentStrings("%PAD_NATIVE_SESSION%")\n'
            '\tpadNativeRom = Eval("cGameName")\n'
            '\tPadShadowNativeDOF = False\n'
            '\tIf Not CBool(B2SOn) And Len(padNativeRom) > 0 And padNativeSession <> "%PAD_NATIVE_SESSION%" Then\n'
            '\t\tPadShadowNativeDOF = CBool(Controller.PadNativeDOFInit(padNativeRom, padNativeSession))\n'
            '\tEnd If\n'
            '\tErr.Clear\n'
            '\tController.Run GetPlayerHWnd\n',
        ),
        (
            "\tController.PadB2SFinish\n",
            "\tIf PadShadowNativeDOF Then Controller.PadDOFFinish\n"
            "\tController.PadB2SFinish\n",
        ),
    )
    for old, new in changes:
        if bridge.count(old) != 1:
            padlaunch.log("Native DOF: unrecognized shadow bridge. Prepare it again from the original table.")
            return script
        bridge = bridge.replace(old, new, 1)
    return (original + marker + bridge).replace("\n", newline)


def _stage_native_dof_scripts(table, *, use_native=True):
    """Update compatibility and DOF routing in the disposable Windows launch files."""
    sidecar = table.with_suffix(".vbs")
    for candidate in (sidecar, table.parent / "user" / sidecar.name,
                      table.parent / "scripts" / sidecar.name,
                      table.parent / (table.parent.name + ".vbs")):
        if candidate.is_file():
            raw = candidate.read_bytes()
            try:
                script = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                script = raw.decode("cp1252")
            break
    else:
        script = embedded_script(table)
    updated = padmigrate.metallica_lamp_script(padmigrate.shadow_dof_script(script))
    updated = padmigrate.beatles_player_script(updated)
    if use_native:
        updated = _shadow_native_dof(updated)
    if updated != script:
        sidecar.write_bytes(updated.encode("utf-8-sig"))
        padlaunch.log("Updated the table script for this session")

    companion = table.with_name(padmigrate.HELPER)
    if not use_native or not companion.is_file() or padmigrate.HELPER.casefold() not in script.casefold():
        return
    helper = companion.read_bytes()
    gate = b'\tIf PadB2SDisabled Then PadLog "DOF: off (ForceDisableB2S or B2SOff)" : Exit Sub'
    if helper.count(gate) != 1:
        return
    newline = b"\r\n" if b"\r\n" in helper else b"\n"
    helper = helper.replace(gate, newline.join((
        b'\tIf PadB2SDisabled Then',
        b'\t\tnativeRun = sh.ExpandEnvironmentStrings("%PAD_NATIVE_SESSION%")',
        b'\t\tIf Len(nativeRun) > 0 And nativeRun <> "%PAD_NATIVE_SESSION%" Then',
        b'\t\t\tPadDOFOn = CBool(Controller.PadNativeDOFInit(PadB2SGameName, nativeRun))',
        b'\t\tEnd If',
        b'\t\tPadLog "DOF: " & PadDOFOn & " for " & PadB2SGameName & " (B2S off)"',
        b'\t\tExit Sub',
        b'\tEnd If',
    )), 1)
    companion.write_bytes(helper)


def prepare_launch_table(cleanup, table, script, title, vr, native_lcd, *, cache_dir=None, stage_table=False):
    """Prepare a disposable copy with table-local assets for native play."""
    if not (native_lcd or stage_table):
        return table, prepare_in_place(table, script, title, vr, cache_dir=cache_dir)

    import vrfit

    stage = Path(cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-table-")))
    staged_table = stage / table.name
    mapping = padlaunch.table_map(title)
    cached = None
    cache_path = None
    if cache_dir is not None:
        try:
            cache_path = _prepared_table_path(cache_dir, table, script, mapping, title, vr, native_lcd)
            copyfile(cache_path, staged_table)
            cached = cache_path
        except OSError:
            pass
    if cached is None:
        copyfile(table, staged_table)
    stem = table.stem.casefold()
    folder_name = table.parent.name.casefold()
    sibling_types = {".ini", ".directb2s", ".res", ".pov", ".vbs", ".nix", ".info"}
    media_folders = {"altsound", "altcolor", "medias", "music", "pupvideos", "serum", "vni"}
    private_folders = {"assets", "pinmame", "scripts", "user", stem + ".ultradmd", stem + ".flexdmd"}
    table_settings = {staged_table.with_suffix(".ini"): table.with_suffix(".ini")}
    for item in table.parent.iterdir():
        name = item.name.casefold()
        if item.is_dir():
            if name in media_folders:
                _stage_media(item, stage / item.name)
            elif name in private_folders:
                copytree(item, stage / item.name)
        elif item.is_file() and item.suffix.casefold() in sibling_types:
            suffix = item.suffix.casefold()
            item_stem = item.stem.casefold()
            if suffix == ".vbs" or name == "autopov.pov" or item_stem == stem or (
                    suffix == ".ini" and item_stem.startswith(stem)):
                target = stage / item.name
                copyfile(item, target)
                if suffix == ".ini":
                    table_settings[target] = item
            if item_stem == folder_name or (suffix == ".ini" and item_stem.startswith(folder_name)):
                # VPX checks folder-named INIs with or without a display profile suffix.
                target = stage / (stage.name + item.name[len(table.parent.name):])
                copyfile(item, target)
                if suffix == ".ini":
                    table_settings[target] = item
                if suffix == ".directb2s" and not table.with_suffix(".directb2s").is_file():
                    copyfile(item, staged_table.with_suffix(".directb2s"))
        elif item.is_file() and name == "b2stablesettings.xml":
            copyfile(item, stage / item.name)
    # Before the staging folder goes (callbacks run last first).
    for staged_ini, original_ini in table_settings.items():
        cleanup.callback(keep_table_settings(staged_ini, original_ini))
    if cached is not None:
        _prune_scope_dir(cache_path.parent, keep_name=cache_path.name)
        if _read_scope_meta(cache_path.parent) is None:
            try:
                resolved = table.resolve()
                _write_scope_meta(cache_path.parent, resolved, resolved.stat(), title, cache_path.name)
            except OSError:
                pass
        return staged_table, padmigrate.companion_in_place(staged_table, script)
    if cache_path is not None and cache_path.parent.is_dir():
        _prune_scope_dir(cache_path.parent, keep_name=None)
    lines = prepare_in_place(staged_table, script, title, False)
    if native_lcd or vr:
        lines += vrfit.backbox_in_place(str(staged_table), mapping, native=native_lcd, vr=vr)
    if cache_path is not None and not any(line.startswith(padmigrate.BATCH_RETRY) for line in lines):
        try:
            if _prepared_table_path(cache_dir, table, script, mapping, title, vr, native_lcd) == cache_path:
                resolved = table.resolve()
                _cache_prepared_table(staged_table, cache_path, source=resolved, info=resolved.stat(), title=title)
        except OSError:
            pass
    return staged_table, lines


def resolve_vpx(exe, vr=False):
    """Resolve the selected Windows player."""
    from vpxsetup import find_vpx, legacy_vr_exe, native_players, vpx_exe_for, vpx_exe_names, vpx_is_bgfx

    if not exe:
        folder = find_vpx()
        found = next(iter(native_players(folder)), None)
        found = found or vpx_exe_for(folder)
        exe = Path(found) if found else None
    if not exe or not exe.is_file():
        raise ValueError("Pass the path to %s with -VpxExe." % vpx_exe_names())
    if vr and not vpx_is_bgfx(exe):
        exe = legacy_vr_exe(exe)
        if not exe:
            raise ValueError("VPX 10.8 VR requires VPinballX_GL64.exe (10.8 OpenGL x64) in the player folder.")
    return exe.resolve()


def check_controller():
    import winreg

    name = controller_id.PROGID
    try:
        clsid = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"{name}\CLSID")
        server = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32")
    except OSError as exc:
        raise RuntimeError(f"Register {name} in SPIKE 2 VPX Setup before launching.") from exc
    if not server:
        raise RuntimeError(f"{name} has no registered COM server.")
    # A checkout can be launched against an older registered controller.
    # Only overlap startup when the actual COM server supports waiting for us.
    if not padcontroller.pythoncom:
        raise RuntimeError("Install the Windows COM support bundled with SPIKE 2 VPX.")
    import win32com.client

    com = padcontroller.pythoncom
    com.CoInitialize()
    controller = None
    try:
        controller = win32com.client.Dispatch(name, clsctx=com.CLSCTX_LOCAL_SERVER)
        if controller.PadNativeStartup is not True:
            raise RuntimeError("Register the native SPIKE 2 VPX controller in Setup.")
        return getattr(controller, "PadNativeOverlap", False) is True
    except (AttributeError, com.com_error) as exc:
        raise RuntimeError("Register the native SPIKE 2 VPX controller in Setup.") from exc
    finally:
        del controller
        com.CoUninitialize()


def legacy_vpx_ini(exe):
    """Locate the 10.8 preferences, including the portable INI fallback."""
    from padvpx import vpx_ini_path

    preferences = Path(vpx_ini_path())
    portable = exe.parent / "VPinballX.ini"
    return portable if not preferences.is_file() and portable.is_file() else preferences


def legacy_launch_ini(exe, target, disable_b2s, override=None):
    """Prepare a 10.8 INI copy and return its write-back path."""
    from padvpx import vpx_ini_set

    users = override if override is not None else legacy_vpx_ini(exe)
    for source in (users, exe.parent / "assets" / "Default_VPinballX.ini"):
        try:
            copyfile(source, target)
        except FileNotFoundError:
            continue
        break
    # ScriptGlobalTable.Setting reads Controller from VPX's global INI.
    if disable_b2s:
        vpx_ini_set({"ForceDisableB2S": 1}, section="Controller", path=target)
    return users


def b2s_disabled_ini(exe, target):
    return legacy_launch_ini(exe, target, True)


def _cli_ini_path(vpx_arguments):
    if not vpx_arguments:
        return None
    tokens = split_vpx_arguments(vpx_arguments) if isinstance(vpx_arguments, str) else list(vpx_arguments)
    for idx, token in enumerate(tokens):
        if token.casefold() in ("-ini", "/ini") and idx + 1 < len(tokens) and tokens[idx + 1].strip():
            return Path(tokens[idx + 1].strip())
    return None


def _cli_pref_path(exe, vpx_arguments):
    tokens = split_vpx_arguments(vpx_arguments) if isinstance(vpx_arguments, str) else vpx_arguments
    for option, value in zip(tokens, tokens[1:]):
        if option.casefold() in ("-prefpath", "/prefpath") and value.strip():
            return (exe.parent / value).resolve()
    return None


def _strip_ini_args(args):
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
    from padvpx import vpx_ini_path

    preferences = Path(vpx_ini_path()).parent / "10.9" / "VPinballX.ini"
    portable = exe.parent / "VPinballX.ini"
    return portable if not preferences.is_file() and portable.is_file() else preferences


def _effective_bgfx_ini(exe, vpx_arguments=""):
    override = _cli_ini_path(vpx_arguments)
    if override is not None:
        return (exe.parent / override).resolve()
    preferences = _cli_pref_path(exe, vpx_arguments)
    return preferences / "VPinballX.ini" if preferences is not None else bgfx_ini(exe)


def _launch_dof_base(exe, vpx_args):
    """Resolve DOF against the preferences used by this VPX invocation."""
    from padvpx import vpx_ini_get

    source = _effective_bgfx_ini(exe, vpx_args)
    values = vpx_ini_get(("DOFPath",), section="Plugin.DOF", path=source)
    explicit_path = (values.get("DOFPath") or "").strip()
    if explicit_path:
        path = (exe.parent / os.path.expandvars(explicit_path)).resolve()
        return padcontroller._normalize_dof_base(path)
    preferences = _cli_pref_path(exe, vpx_args)
    if preferences is not None:
        return str(preferences)
    return padcontroller._native_dof_base_dir(os.fspath(source), "")


def bgfx_launch_ini(exe, cleanup, disable_b2s, *, native_lcd=False, vr=False,
                    vpx_arguments="", dof_backend="auto"):
    from padvpx import vpx_ini_get, vpx_ini_set

    source = _effective_bgfx_ini(exe, vpx_arguments)
    vr_mode = vpx_ini_get(("AskToTurnOn",), section="PlayerVR", path=source)["AskToTurnOn"]
    dof_plugin = vpx_ini_get(("Enable",), section="Plugin.DOF", path=source)["Enable"]
    b2s_legacy = vpx_ini_get(("Enable",), section="Plugin.B2SLegacy", path=source)["Enable"]
    need_dof_override = dof_plugin == "1" or dof_backend == "disabled"
    if not native_lcd and not disable_b2s and not vr and vr_mode in (None, "2") and not need_dof_override:
        return None
    folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-bgfx-"))
    target = Path(folder) / "VPinballX.ini"
    if source.is_file():
        copyfile(source, target)
    vpx_ini_set({"AskToTurnOn": 0 if vr else 2}, section="PlayerVR", path=target)
    if native_lcd:
        vpx_ini_set({"Enable": 1}, section="Plugin.Spike2LCD", path=target)
    if need_dof_override:
        # Keep Spike2Vpx.Controller as the sole DOF hardware owner during SPIKE 2 play
        # without disabling Plugin.DOF in the user's permanent VPinballX.ini.
        vpx_ini_set({"Enable": 0}, section="Plugin.DOF", path=target)
    if disable_b2s:
        vpx_ini_set({"ForceDisableB2S": 1}, section="Controller", path=target)
        vpx_ini_set({"Enable": 0}, section="Plugin.B2S", path=target)
        if b2s_legacy == "1":
            vpx_ini_set({"Enable": 0}, section="Plugin.B2SLegacy", path=target)
    return target


def keep_vpx_changes(copy, users):
    """What, after VPX has closed, writes the changes it saved to *copy* (a
    run's own INI) into *users*, the INI it stands in for: the player's VR
    position, table offsets and options. Keys this app set in the copy are
    the app's, so they stay out. Call it once the app has set its keys."""
    from padvpx import vpx_ini_set, vpx_ini_values

    launched = vpx_ini_values(copy)
    users_then = vpx_ini_values(users)
    ours = {key for key, (_, _, value) in launched.items()
            if (users_then.get(key) or (None, None, None))[2] != value}

    def write_back():
        closed = vpx_ini_values(copy)
        # 10.9 writes hundreds of blank placeholders. Only persist real edits, grouped by section.
        changes = {}
        for key in sorted((set(launched) | set(closed)) - ours):
            now = closed.get(key)
            if now == launched.get(key) or (now and not now[2] and key not in launched):
                continue
            section, name, value = now or launched[key][:2] + (None,)
            changes.setdefault(section, {})[name] = value
        for section, values in changes.items():
            vpx_ini_set(values, section=section, path=str(users))
    return write_back


def require_native_lcd(exe, vr=False):
    from vpxsetup import (NATIVE_LCD_MIN_BUILD, dotted, install_native_lcd, native_lcd_build_supported,
                          native_lcd_installed, openxr_runtime, vpx_is_bgfx)

    if not vpx_is_bgfx(exe):
        raise ValueError("Native Stern LCD output requires the VPX 10.9 BGFX beta.")
    if not native_lcd_build_supported(exe):
        minimum = dotted(NATIVE_LCD_MIN_BUILD)
        raise ValueError(f"The native LCD plugin requires VPX BGFX {minimum} or newer.")
    install_native_lcd(exe)
    if not native_lcd_installed(exe):
        raise ValueError("Install the SPIKE 2 LCD plugin before using native Stern LCD output.")
    if vr and not openxr_runtime():
        raise ValueError("Select the headset's active OpenXR runtime before launching VPX 10.9 in VR.")


def require_native_lcd_flasher(table, vr=False):
    import vpxfile

    uri = b"ctrl://spike2lcd/display"
    source = vpxfile.VpxTable(str(table))
    try:
        for item in source.items:
            if vpxfile.ITEM_TYPES.get(int.from_bytes(item[:4], "little")) != "Flasher":
                continue
            fields = {tag: data for tag, data, _ in vpxfile.item_records(item)}
            link = fields.get("LINK", b"")[4:].lower()
            bgls = int.from_bytes(fields.get("BGLS", b""), "little")
            if int.from_bytes(fields.get("RDMD", b""), "little") == 2 and link in (uri, uri + b"?id=0"):
                if not vr or bgls == 0:
                    return
    finally:
        source.ole.close()
    raise ValueError("Set the backbox flasher to Display with source ctrl://spike2lcd/display in the 10.9 table copy.")


def desktop_ini(exe, ini):
    """Stop the 10.8 OpenGL player from entering VR in a desktop session."""
    from padvpx import vpx_ini_set
    from vpxsetup import vpx_player

    player = vpx_player(exe)
    if player and player["vr"]:
        vpx_ini_set({"AskToTurnOn": 2}, section="PlayerVR", path=ini)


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


def native_lcd_for_player(exe, vr=False):
    """Validate a native player and report whether it uses the LCD plugin."""
    from vpxsetup import NATIVE_PLAYER_REQUIREMENT, legacy_native_player_supported, native_player_supported

    if native_player_supported(exe):
        return True
    if legacy_native_player_supported(exe):
        if vr:
            from vpxsetup import legacy_vr_runtime, vpx_player

            if not vpx_player(exe)["vr"]:
                raise ValueError("VPX 10.8 VR requires OpenGL x64.")
            _, why = legacy_vr_runtime(exe.parent)
            if why:
                raise ValueError(why)
        return False
    raise ValueError(f"Native SPIKE 2 play requires {NATIVE_PLAYER_REQUIREMENT}.")


def _prepare_native_expression(launch):
    """Prepare Expression Lighting for a native game using legacy DirectOutput."""
    try:
        app_root = str(Path(__file__).resolve().parents[3])
        if app_root not in sys.path:
            sys.path.insert(0, app_root)
        import padcabinet
        from spike2_vpx import dof_config

        kit = padlaunch.kit_load()
        if padcabinet.strip_mode(kit) != "auto":
            return
        dirs, write_root, sync_allowed = padcontroller._isolated_dof_dirs(launch.dof_backend)
        roms = dof_config.table_roms([launch.original_table], resolve_parent=padcontroller.dof_rom_for)
        if not roms and getattr(launch, "title", None):
            roms = [launch.title]
        plan = dof_config.auto_configure(
            dirs, kit, table_file=launch.original_table, roms=roms, sync=sync_allowed,
            allowed_write_root=write_root,
        )
        launch.dof_strips = dof_config.prepared_expression_plan(plan)
        padlaunch.log(f"DOF auto strips: {plan.status}")
    except Exception as exc:  # noqa: BLE001
        padlaunch.log(f"DOF auto strips skipped: {exc}")


def play_native(launch, exe, table, timeout, progress=None, *, disable_b2s=False, vr=False,
                vpx_arguments="", original_table=None):
    import win32event
    import win32process

    from native_session import process_alive, runtime_exit_message
    from vpxsetup import vpx_player

    plugin = native_lcd_for_player(exe, vr)
    if plugin:
        require_native_lcd(exe, vr)
        launch.display_rect = None if vr else vpx_lcd.placement_target(launch.data / "rig-board")
        in_table = not launch.display_rect
        if in_table:
            require_native_lcd_flasher(table, vr)
    elif vr:
        launch.display_rect = vpx_lcd.vr_target(launch.data / "rig-board")
    else:
        launch.display_rect = vpx_lcd.legacy_native_target(launch.data / "rig-board")
    overlap = check_controller()
    vpx_args = split_vpx_arguments(vpx_arguments)
    dof_backend = padcontroller._dof_backend_preference()
    launch.original_table = str(Path(original_table or table).resolve())
    base = _launch_dof_base(exe, vpx_args) if plugin and dof_backend in ("auto", "native") else None
    use_native_dof, launch.dof_base = padcontroller._native_dof_eligible(dof_backend, base=base)
    launch.dof_player_dir = str(exe.parent)
    if use_native_dof and dof_backend == "auto":
        use_native_dof = bool(padcontroller.libdof_dll_candidates([launch.dof_player_dir]))
    launch.dof_backend = ("native" if use_native_dof else "legacy") if dof_backend != "disabled" else "disabled"
    if use_native_dof and padlaunch.kit_load().get("native_dof_disable_b2s"):
        # Optional user toggle to keep B2S Server from opening a second DOF instance.
        disable_b2s = True
    staged_table = Path(table).resolve() != Path(launch.original_table)
    if staged_table:
        _stage_native_dof_scripts(Path(table), use_native=use_native_dof)
        if not disable_b2s and launch.dof_backend != "disabled":
            import padcabinet

            if padcabinet.set_b2s_plugins(Path(table).parent, False):
                padlaunch.log("B2S: plugins off for this SPIKE 2 session; backglass remains on")
            # what the staged settings say now, not what was asked: a file
            # that cannot be parsed is left as it was, plugins and all
            launch.b2s_plugins_off = padcabinet.b2s_plugins_on(Path(table).parent) is False
            if not launch.b2s_plugins_off:
                padlaunch.log("B2S: could not turn plugins off for this session; "
                              "a classic B2S DirectOutput keeps DOF")
    with ExitStack() as cleanup:
        ini = None
        if plugin:
            ini = bgfx_launch_ini(exe, cleanup, disable_b2s, native_lcd=True, vr=vr,
                                  vpx_arguments=vpx_arguments, dof_backend=dof_backend)
            if not in_table:
                from padvpx import vpx_ini_set

                vpx_ini_set({"Enable": 0}, section="Plugin.Spike2LCD", path=ini)
            users = _effective_bgfx_ini(exe, vpx_arguments)
        else:
            vpx_args = [*vpx_args, "-ExtMinimized", "-DisableTrueFullscreen"]
            if disable_b2s or vpx_player(exe)["vr"]:
                folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-10.8-"))
                ini = Path(folder) / "VPinballX.ini"
                override = _cli_ini_path(vpx_args)
                if override is not None:
                    override = (exe.parent / override).resolve()
                users = legacy_launch_ini(exe, ini, disable_b2s, override)
                if vr:
                    from padvpx import vpx_ini_set

                    vpx_ini_set({"AskToTurnOn": 0}, section="PlayerVR", path=ini)
                    vpx_ini_set({"CaptureExternalDMD": 1, "CapturePUP": 1}, section="Player", path=ini)
                    cleanup.enter_context(vpx_lcd.capture_target(launch.display_rect))
                else:
                    desktop_ini(exe, ini)
        if ini is not None:
            cleanup.callback(keep_vpx_changes(ini, users))  # after VPX has closed
        cleanup.callback(launch.stop)
        if progress:
            progress("Starting native Stern runtime", False)
        launch.start()
        if progress:
            progress(launch.profile.build_label, False)
        # An eligible startup can replace its engine process. Wait before
        # opening VPX so its controller binds to the final process only.
        if (vr and not plugin) or not overlap or launch.firmware_retry_available:
            launch.wait_ready(timeout)
            launch.place_display()
        if dof_backend != "disabled" and not use_native_dof and not disable_b2s:
            _prepare_native_expression(launch)
        deadline = time.monotonic() + timeout
        env = dict(os.environ, PAD_NATIVE_LCD=str(launch.native_lcd), PAD_NATIVE_SESSION=str(launch.session))
        args = [str(exe), *vpx_args]
        if ini is not None:
            args = [str(exe), *_strip_ini_args(vpx_args), "-Ini", str(ini)]
        args.extend(("-play", str(table)))
        if progress:
            progress("Opening VPX", False)
        with launch.player(args, env) as vpx:
            if launch.ready and progress:
                progress("Playing in Visual Pinball X", True)
            while process_alive(vpx):
                if not launch.alive():
                    if not launch.ready:
                        launch.raise_boot_error()
                    # Let the controller observe engine death and release its outputs.
                    win32event.WaitForSingleObject(vpx, 1000)
                    code = launch.exit_code() if hasattr(launch, "exit_code") else None
                    raise RuntimeError(runtime_exit_message(launch.logfile, code))
                if not launch.ready:
                    if time.monotonic() >= deadline:
                        launch.raise_boot_error()
                    if launch.poll_ready():
                        launch.place_display()
                        if progress:
                            progress("Playing in Visual Pinball X", True)
                win32event.WaitForSingleObject(vpx, 100)
                if launch.ready:
                    launch.keep_display_on_top()
            return win32process.GetExitCodeProcess(vpx)


def play_app_game(title, card, table, timeout, vpx_arguments=None, *, vr=None,
                  hardware_video=None, perf_log=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from spike2_vpx.player import Game, Player
    from spike2_vpx_setup import Setup

    setup = Setup()
    try:
        player = Player(setup)
        # Exported pairings follow the saved engine, including later switches.
        game = next((row for row in player.library()
                     if row.title == title and Path(row.image) == Path(card)
                     and Path(table) in (Path(row.table), Path(row.vpmu_table))), None)
        if game is None:
            if Path(card).suffix.lower() == ".zip":
                raise ValueError("Restore the VPMU game in the library and export it again.")
            game = Game(title, str(card), str(table))
        for warning in player.preflight(game):
            print(warning, file=sys.stderr, flush=True)
        return player.play(game, lambda message, _: print(message, flush=True), timeout,
                           vpx_arguments=vpx_arguments, vr=vr,
                           hardware_video=hardware_video, perf_log=perf_log)
    finally:
        for handler in setup.log.handlers:
            handler.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--card", type=Path, help="Prepared SPIKE 2 card image")
    parser.add_argument("--table", type=Path, required=True, help="PAD-patched .vpx file")
    parser.add_argument("--vpx-exe", type=Path,
                        help="Override the installed VPX player. Native desktop play accepts VPX 10.8 x64.")
    parser.add_argument("--vr", action="store_true",
                        help="Play in VR with VPX 10.8 OpenGL or 10.9 BGFX x64")
    parser.add_argument("--native-lcd", action="store_true",
                        help="Use the bundled Stern LCD plugin (automatic with VPX 10.9 BGFX in native play)")
    parser.add_argument("--native-runtime", type=Path, help="Path to the SPIKE 2 VPX native runtime")
    parser.add_argument("--app-game", help="Launch an exported app pairing using the app settings")
    parser.add_argument("--vpx-arguments-base64", help=argparse.SUPPRESS)
    parser.add_argument("--startup-timeout", type=int, default=180)
    parser.add_argument("--perf-log", action="store_true",
                        help="Write a 1 Hz JSON-lines engine performance log beside the native runtime log")
    parser.add_argument("--software-video", action="store_true",
                        help="Decode game video clips in software instead of using GPU DXVA")
    args = parser.parse_args()
    cleanup = ExitStack()
    try:
        if sys.platform != "win32":
            raise RuntimeError("This launcher requires Windows.")
        if args.startup_timeout < 1:
            raise ValueError("Startup timeout must be positive.")
        vpx_arguments = (b64decode(args.vpx_arguments_base64, validate=True).decode("utf-8")
                         if args.vpx_arguments_base64 is not None else None)
        from native_session import NativeLaunch, configured_runtime, registered_card

        if args.app_game:
            if args.native_runtime:
                raise ValueError("Exported games use the runtime configured in the app.")
            if not args.card:
                raise ValueError("An exported game requires a card image.")
            if args.native_lcd:
                raise ValueError("Use -NativeLcd with -Card and -Table without -AppGame.")
            return play_app_game(args.app_game, args.card, args.table, args.startup_timeout,
                                 vpx_arguments, vr=True if args.vr else None,
                                 hardware_video=False if args.software_video else None,
                                 perf_log=True if args.perf_log else None)
        native = args.native_runtime or configured_runtime()
        if not native:
            raise ValueError("The Windows-native SPIKE 2 runtime is not configured. Open Setup for details.")
        table = args.table.resolve(strict=True)
        if not table.is_file() or table.suffix.lower() != ".vpx":
            raise ValueError("Pass a PAD-patched .vpx table.")
        script = embedded_script(table)
        if padmigrate.HELPER.casefold() in script.casefold() and not (table.parent / padmigrate.HELPER).is_file():
            raise ValueError(f"Put {padmigrate.HELPER} beside the prepared VPX table before launching.")
        title = read_title(table, script)
        mapping = padlaunch.table_map(title)
        if not mapping or mapping.get("platform", "spike2") != "spike2":
            raise ValueError(f"No SPIKE 2 map was found for {title}.")
        from padvpx import require_script_release, require_table_player

        require_script_release(script, mapping)
        native_title = padlaunch.game_for(title)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", native_title):
            raise ValueError(f"Invalid native SPIKE 2 game name in the map for {title}.")
        exe = resolve_vpx(args.vpx_exe, args.vr)
        status = require_table_player(mapping, exe)
        if status == "untested":
            print(f"Table compatibility with {exe.name} is untested.", flush=True)
        native_lcd = native_lcd_for_player(exe, args.vr)
        if args.native_lcd and not native_lcd:
            require_native_lcd(exe, args.vr)
        card = args.card or registered_card(title)
        if not card:
            raise ValueError(f"Select or register a Windows-local SPIKE 2 card for {title}.")
        original_table = table
        cache_dir = native_table_cache()
        prune_table_cache(cache_dir, active_title=title, keep_scope=table_cache_scope(original_table))
        table, lines = prepare_launch_table(cleanup, table, script, title, args.vr, native_lcd,
                                            cache_dir=cache_dir, stage_table=True)
        for line in lines:
            print(line, flush=True)
        launch = NativeLaunch(title, card, runtime=native,
                              hardware_video=not args.software_video, perf_log=args.perf_log)
        return play_native(launch, exe, table, args.startup_timeout, vr=args.vr,
                           progress=lambda message, _: print(message, flush=True),
                           vpx_arguments=vpx_arguments or "", original_table=original_table)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as exc:
        print(f"SPIKE 2 VPX: {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup.close()


if __name__ == "__main__":
    sys.exit(main())
