"""Start a SPIKE 2 session, launch its prepared VPX table, and clean up on exit."""

import argparse
from base64 import b64decode
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from shutil import copyfile, copytree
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


def native_table_cache(data=None):
    return Path(padlaunch.DATA_ROOT if data is None else data) / "native-tables"


def _prepared_table_path(cache_dir, source, script, mapping, vr, native_lcd):
    source = source.resolve()
    info = source.stat()
    key = sha256(json.dumps((str(source), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                             info.st_ctime_ns, script, mapping, vr, native_lcd), sort_keys=True).encode("utf-8"))
    for module in ("play_spike2", "padmigrate", "vrfit", "scoredisplay", "vpxfile"):
        key.update(Path(__file__).with_name(module + ".py").read_bytes())
    scope = sha256(str(source).encode("utf-8")).hexdigest()[:24]
    return cache_dir / scope / (("vr-" if vr else "desktop-") + key.hexdigest() + ".vpx")


def _cache_prepared_table(table, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        pending = Path(stream.name)
    try:
        copyfile(table, pending)
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)
    for stale in target.parent.glob(target.name.split("-", 1)[0] + "-*.vpx"):
        if stale != target:
            try:
                stale.unlink()
            except OSError:
                pass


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
            cache_path = _prepared_table_path(cache_dir, table, script, mapping, vr, native_lcd)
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
    # Before the staging folder goes (callbacks run last first).
    for staged_ini, original_ini in table_settings.items():
        cleanup.callback(keep_table_settings(staged_ini, original_ini))
    if cached is not None:
        return staged_table, padmigrate.companion_in_place(staged_table, script)
    lines = prepare_in_place(staged_table, script, title, False)
    if native_lcd:
        lines += vrfit.backbox_in_place(str(staged_table), mapping, native=True, vr=vr)
    if cache_path is not None and not any(line.startswith(padmigrate.BATCH_RETRY) for line in lines):
        try:
            if _prepared_table_path(cache_dir, table, script, mapping, vr, native_lcd) == cache_path:
                _cache_prepared_table(staged_table, cache_path)
        except OSError:
            pass
    return staged_table, lines


def resolve_vpx(exe, vr=False, *, native=False):
    """Resolve the selected build, using a matching OpenGL player for legacy VR."""
    from vpxsetup import find_vpx, legacy_vr_exe, native_players, vpx_exe_for, vpx_exe_names, vpx_is_bgfx

    if not exe:
        folder = find_vpx()
        found = next(iter(native_players(folder)), None) if native else None
        found = found or vpx_exe_for(folder)
        exe = Path(found) if found else None
    if not exe or not exe.is_file():
        raise ValueError("Pass the path to %s with -VpxExe." % vpx_exe_names())
    if vr and not vpx_is_bgfx(exe):
        matching = legacy_vr_exe(exe)
        if not matching:
            raise ValueError(f"{exe.name} needs a matching 10.8 OpenGL build for VR.")
        exe = Path(matching)
    return exe.resolve()


def check_controller(*, native=False):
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
        if native:
            raise RuntimeError("Install the Windows COM support bundled with SPIKE 2 VPX.")
        return False
    import win32com.client

    com = padcontroller.pythoncom
    com.CoInitialize()
    controller = None
    try:
        controller = win32com.client.Dispatch(name, clsctx=com.CLSCTX_LOCAL_SERVER)
        if native:
            if controller.PadNativeStartup is not True:
                raise RuntimeError("Register the native SPIKE 2 VPX controller in Setup.")
            return getattr(controller, "PadNativeOverlap", False) is True
        return controller.PadExternalStartup is True
    except (AttributeError, com.com_error) as exc:
        if native:
            raise RuntimeError("Register the native SPIKE 2 VPX controller in Setup.") from exc
        return False
    finally:
        del controller
        com.CoUninitialize()


def card_in_folder(folder, native_title):
    images = [path for path in folder.iterdir() if path.suffix.lower() == ".raw" and path.is_file()]
    title = native_title.lower()
    matches = [path for path in images if path.stem.lower() == title
               or path.name.lower().startswith((title + "-", title + "."))]
    candidates = matches or images
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        names = ", ".join(sorted(path.name for path in candidates))
        raise ValueError(f"Multiple .raw images in {folder}: {names}. Choose one with -Card.")
    raise ValueError(f"No game executable or .raw image in {folder}. Pass a prepared SD image with -Card.")


def startup_error(launch):
    problem = "Stern runtime did not become ready" if launch.alive() else "Stern runtime exited during startup"
    return RuntimeError(f"{problem}. See {launch.logfile}")


def wait_for_rig(launch, deadline):
    while launch.alive() and time.monotonic() < deadline:
        launch.poll_cache_progress()
        record = padcontroller.Rig.board_slot(launch.slot)
        if record and record.get("label") == launch.label:
            if record.get("game") != launch.title:
                raise RuntimeError("The rig started a different title from the table's map.")
            return padcontroller.Rig(launch.title, record=record)
        time.sleep(0.2)
    raise startup_error(launch)


def wait_for_game(launch, rig, deadline, player=None):
    while launch.alive() and time.monotonic() < deadline:
        if player is not None and player.poll() is not None:
            return False
        launch.poll_cache_progress()
        if padcontroller.block_in_wsl(rig, timeout=min(5, max(0.1, deadline - time.monotonic()))):
            return True
        time.sleep(0.5)
    if player is not None and player.poll() is not None:
        return False
    raise startup_error(launch)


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
    return override if override is not None else bgfx_ini(exe)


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
        for key in (set(launched) | set(closed)) - ours:
            now = closed.get(key)
            if now == launched.get(key):
                continue
            section, name, value = now or launched[key][:2] + (None,)
            vpx_ini_set({name: value}, section=section, path=str(users))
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


def vr_ini(exe, vr, ini=None):
    """Set VR_INI's keys for this launch of *exe* in *ini* (a run's own copy),
    else in the user's VPX INI. Returns what puts the user's INI back, or None
    when there is nothing to put back: a DirectX player has no VR keys, and a
    copy is thrown away. The real INI is used so the VR table position a
    player sets in-game is kept: VPX saves it there."""
    from padvpx import vpx_ini_get, vpx_ini_path, vpx_ini_set
    from vpxsetup import VR_INI, vpx_player

    player = vpx_player(exe)
    if not player or not player["vr"]:
        return None
    path = str(ini) if ini else vpx_ini_path()
    keys = VR_INI[bool(vr)]
    before = {section: vpx_ini_get(values, section=section, path=path) for section, values in keys.items()}
    for section, values in keys.items():
        vpx_ini_set(values, section=section, path=path)
    if ini:
        return None

    def put_back():
        for section, values in before.items():
            vpx_ini_set(values, section=section, path=path)
    return put_back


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


def play(launch, exe, table, timeout, progress=None, *, overlap=False, disable_b2s=False,
         vr=False, native_lcd=False, vpx_arguments=""):
    from vpxsetup import vpx_is_bgfx

    extra_arguments = split_vpx_arguments(vpx_arguments)
    bgfx = vpx_is_bgfx(exe)
    if native_lcd:
        require_native_lcd(exe, vr)
        if vr:
            require_native_lcd_flasher(table, vr)
    elif bgfx and vr:
        raise ValueError("SPIKE 2 VR requires VPX 10.8 OpenGL for Stern LCD capture.")
    # COM can discover the run from the board independently of VPX's environment.
    if padcontroller.Rig.board_run(launch.title):
        raise RuntimeError(f"Close the existing {launch.title} rig before starting this table.")
    vpx_lcd.restore_display()       # a VR run stopped before it could put the user's back
    with ExitStack() as cleanup:
        if native_lcd:
            shared = padlaunch.padpath.to_win("/dev/shm", launch.distro)
            if not shared:
                raise RuntimeError("Could not open the SPIKE 2 runtime's shared memory folder for the native LCD.")
            folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-lcd-", dir=shared))
            launch.native_lcd = Path(folder) / "lcd.rgb"
        if vr and not native_lcd:
            # Before the run starts, and closed after it stops (callbacks run last
            # first), so the LCD isn't moved back while the game is still up.
            cleanup.callback(vpx_lcd.VrLcd(launch).close)
        cleanup.callback(launch.stop)
        command = [str(exe), *extra_arguments]
        ini = None
        target = vpx_lcd.placement_target()
        # In VR, VrLcd puts the LCD in the backbox and keeps it in front.
        overlay = target is None and not vr and not native_lcd and vpx_lcd.windowed_overlay()
        if bgfx:
            # BGFX uses borderless fullscreen and ignores the old minimize flag.
            ini = bgfx_launch_ini(exe, cleanup, disable_b2s, native_lcd=native_lcd, vr=vr)
            users = bgfx_ini(exe)
        else:
            command.append("-ExtMinimized")
            if overlay:
                command.append("-DisableTrueFullscreen")
            if disable_b2s:
                folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-b2s-"))
                ini = Path(folder) / "VPinballX.ini"
                users = b2s_disabled_ini(exe, ini)
            put_back = vr_ini(exe, vr, ini)
            if put_back:
                cleanup.callback(put_back)      # after VPX has closed and saved its own
        if ini is not None:
            cleanup.callback(keep_vpx_changes(ini, users))      # after VPX has closed
            command.extend(["-Ini", str(ini)])
        command.extend(["-play", str(table)])
        launch.windows_lcd = target
        launch.start()
        if target is not None or overlay:
            cleanup.callback(vpx_lcd.Placement(launch, target).close)
        deadline = time.monotonic() + timeout
        rig = wait_for_rig(launch, deadline)
        overlap = overlap and rig.prepared_launch
        if progress:
            progress("Connecting controller", False)
        if not overlap:
            wait_for_game(launch, rig, deadline)
        env = dict(os.environ, PAD_WSL_DISTRO=rig.distro, PAD_ROOT_WSL=rig.root,
                   PAD_SLOT=str(launch.slot), PAD_VPX_LINK="1")
        if native_lcd:
            env["PAD_NATIVE_LCD"] = str(launch.native_lcd)
        else:
            env.pop("PAD_NATIVE_LCD", None)
        if progress:
            progress("Opening VPX", False)
        with subprocess.Popen(command, cwd=exe.parent,
                              env=env, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) as vpx:
            if overlap:
                try:
                    if not wait_for_game(launch, rig, deadline, vpx):
                        return vpx.returncode
                except BaseException:
                    if vpx.poll() is None:
                        vpx.terminate()
                    raise
            if progress:
                progress("Playing in Visual Pinball X", True)
            while True:
                try:
                    return vpx.wait()
                except KeyboardInterrupt:
                    print("Close VPX to stop the Stern runtime and release its slot.", file=sys.stderr)


def native_lcd_for_player(exe, vr=False):
    """Validate a native player and report whether it uses the LCD plugin."""
    from vpxsetup import NATIVE_PLAYER_REQUIREMENT, legacy_native_player_supported, native_player_supported

    if native_player_supported(exe):
        return True
    if legacy_native_player_supported(exe):
        if vr:
            raise ValueError("VR requires VPX 10.9 BGFX x64 and OpenXR. Turn off VR to play with VPX 10.8.")
        return False
    raise ValueError(f"Native SPIKE 2 play requires {NATIVE_PLAYER_REQUIREMENT}.")


def play_native(launch, exe, table, timeout, progress=None, *, disable_b2s=False, vr=False,
                vpx_arguments="", original_table=None):
    import win32event
    import win32process

    from native_session import process_alive, runtime_exit_message
    from vpxsetup import vpx_player

    plugin = native_lcd_for_player(exe, vr)
    if plugin:
        require_native_lcd(exe, vr)
        launch.display_rect = None if vr else vpx_lcd.placement_target()
        in_table = not launch.display_rect
        if in_table:
            require_native_lcd_flasher(table, vr)
    else:
        launch.display_rect = vpx_lcd.legacy_native_target(launch.data / "rig-board")
    overlap = check_controller(native=True)
    vpx_args = split_vpx_arguments(vpx_arguments)
    dof_backend = padcontroller._dof_backend_preference()
    launch.original_table = str(Path(original_table or table).resolve())
    if not disable_b2s and dof_backend != "disabled":
        try:
            app_root = str(Path(__file__).resolve().parents[3])
            if app_root not in sys.path:
                sys.path.insert(0, app_root)
            import padcabinet
            from spike2_vpx import dof_config

            kit = padlaunch.kit_load()
            if padcabinet.strip_mode(kit) == "auto":
                dirs, write_root, sync_allowed = padcontroller._isolated_dof_dirs()
                roms = dof_config.table_roms([launch.original_table], resolve_parent=padcontroller.dof_rom_for)
                if not roms and getattr(launch, "title", None):
                    roms = [launch.title]
                extra_kwargs = {}
                if write_root is not None:
                    extra_kwargs["allowed_write_root"] = write_root
                if not sync_allowed:
                    extra_kwargs["sync"] = False
                plan = dof_config.auto_configure(
                    dirs, kit, table_file=launch.original_table, roms=roms, **extra_kwargs,
                )
                launch.dof_strips = (plan.base, plan.parts, plan.summary_base) if plan.active else (0, 1, 0)
                padlaunch.log(f"DOF auto strips: {plan.status}")
        except Exception as exc:  # noqa: BLE001
            padlaunch.log(f"DOF auto strips skipped: {exc}")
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
                vr_ini(exe, False, ini)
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
        if not overlap or launch.firmware_retry_available:
            launch.wait_ready(timeout)
            launch.place_display()
        deadline = time.monotonic() + timeout
        env = dict(os.environ, PAD_NATIVE_LCD=str(launch.native_lcd), PAD_NATIVE_SESSION=str(launch.session))
        for key in ("PAD_WSL_DISTRO", "PAD_ROOT_WSL", "PAD_SLOT"):
            env.pop(key, None)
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
            return win32process.GetExitCodeProcess(vpx)


def play_app_game(title, card, table, timeout, vpx_arguments=None, *, vr=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from spike2_vpx.player import Game, Player
    from spike2_vpx_setup import Setup

    setup = Setup()
    try:
        player = Player(setup)
        game = Game(title, str(card), str(table))
        for warning in player.preflight(game):
            print(warning, file=sys.stderr, flush=True)
        return player.play(game, lambda message, _: print(message, flush=True), timeout,
                           vpx_arguments=vpx_arguments, vr=vr)
    finally:
        for handler in setup.log.handlers:
            handler.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=False)
    source.add_argument("--game-dir", help="Executable title directory, or Windows folder containing a .raw image")
    source.add_argument("--card", type=Path, help="Prepared SPIKE 2 card image")
    parser.add_argument("--table", type=Path, required=True, help="PAD-patched .vpx file")
    parser.add_argument("--vpx-exe", type=Path,
                        help="Override the installed VPX player. Native desktop play accepts VPX 10.8 x64.")
    parser.add_argument("--vr", action="store_true",
                        help="Play in VR with VPX 10.9 BGFX x64 and OpenXR")
    parser.add_argument("--native-lcd", action="store_true",
                        help="Use the bundled Stern LCD plugin (automatic with VPX 10.9 BGFX in native play)")
    parser.add_argument("--native-runtime", type=Path, help="Path to the SPIKE 2 VPX native runtime")
    parser.add_argument("--distro", help="Override the prepared WSL distribution")
    parser.add_argument("--app-game", help="Launch an exported app pairing using the app settings")
    parser.add_argument("--vpx-arguments-base64", help=argparse.SUPPRESS)
    parser.add_argument("--startup-timeout", type=int, default=180)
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

        native = args.native_runtime or configured_runtime()
        if native and (args.distro or args.game_dir):
            raise ValueError("Native play uses a local --card or a registered card. Re-export older launch commands.")
        if args.app_game:
            if args.native_runtime:
                raise ValueError("Exported games use the runtime configured in the app.")
            if not args.card:
                raise ValueError("An exported game requires a card image.")
            if args.native_lcd:
                raise ValueError("Use -NativeLcd with -Card and -Table without -AppGame.")
            return play_app_game(args.app_game, args.card, args.table, args.startup_timeout,
                                 vpx_arguments, vr=True if args.vr else None)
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
        from vpxsetup import vpx_is_bgfx

        require_script_release(script, mapping)
        native_title = padlaunch.game_for(title)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", native_title):
            raise ValueError(f"Invalid native SPIKE 2 game name in the map for {title}.")
        exe = resolve_vpx(args.vpx_exe, args.vr and not args.native_lcd and not native, native=bool(native))
        status = require_table_player(mapping, exe)
        if status == "untested":
            print(f"Table compatibility with {exe.name} is untested.", flush=True)
        if native:
            native_lcd = native_lcd_for_player(exe, args.vr)
            if args.native_lcd and not native_lcd:
                require_native_lcd(exe, args.vr)
        else:
            native_lcd = args.native_lcd or (args.vr and vpx_is_bgfx(exe))
            if native_lcd:
                require_native_lcd(exe, args.vr)
        overlap = check_controller() if not native else False
        original_table = table
        table, lines = prepare_launch_table(cleanup, table, script, title, args.vr, native_lcd,
                                            cache_dir=native_table_cache(), stage_table=bool(native))
        for line in lines:
            print(line, flush=True)

        if native:
            card = args.card or registered_card(title)
            if not card:
                raise ValueError(f"Select or register a Windows-local SPIKE 2 card for {title}.")
            launch = NativeLaunch(title, card, runtime=native)
            return play_native(launch, exe, table, args.startup_timeout, vr=args.vr,
                               progress=lambda message, _: print(message, flush=True),
                               vpx_arguments=vpx_arguments or "", original_table=original_table)
        if not args.card and not args.game_dir:
            raise ValueError("Pass --card or --game-dir.")
        distro = args.distro or padlaunch.distro()
        card = args.card
        game_dir = args.game_dir
        if game_dir and not game_dir.startswith("/"):
            folder = Path(game_dir).resolve(strict=True)
            if not folder.is_dir():
                raise ValueError("-GameDir requires a directory. Pass an image file with -Card.")
            if (folder / "game").is_file():
                game_dir = padlaunch.padpath.to_wsl(str(folder), distro)
            else:
                card = card_in_folder(folder, native_title)
                game_dir = None
        if card:
            card = card.resolve(strict=True)
            if not card.is_file():
                raise ValueError("-Card requires a prepared SPIKE 2 image file.")
        else:
            game_dir = game_dir.rstrip("/")
            probe = subprocess.run(padlaunch.wsl_head(distro) + ["-e", "test", "-x", game_dir + "/game"],
                                   capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            if probe.returncode:
                detail = padlaunch._text(probe.stderr).strip()
                raise RuntimeError(f"WSL could not access an executable at {game_dir}/game. {detail}".strip())
        launch = padlaunch.Launch(title, str(card) if card else None, dist=distro, minutes=0,
                                  game_dir=game_dir, prepared=True)
        return play(launch, exe, table, args.startup_timeout, overlap=overlap,
                    vr=args.vr, native_lcd=native_lcd, vpx_arguments=vpx_arguments or "")
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as exc:
        print(f"SPIKE 2 VPX: {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup.close()


if __name__ == "__main__":
    sys.exit(main())
