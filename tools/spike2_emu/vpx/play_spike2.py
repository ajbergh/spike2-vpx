"""Run a prepared SPIKE 2 title alongside its PAD-patched VPX table."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from shutil import copyfile, copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4
from xml.etree.ElementTree import ParseError

# PAD's embedded Windows Python does not add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller_id  # noqa: E402
import padcontroller  # noqa: E402
import padlaunch  # noqa: E402
import padlighting  # noqa: E402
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


def prepare_in_place(table, script, title, vr):
    """Bring the table up to date where it is before a run: this app's
    controller (padmigrate), its own score display hidden because the Stern
    LCD replaces it (scoredisplay) and, for VR, its backbox DMD fitted to the
    LCD as the title's map says (vrfit). Each step changes the table once.
    Returns what was changed or found."""
    import scoredisplay
    import vrfit

    path = str(table)
    steps = [(f"move this table to the {controller_id.PROGID} controller",
              lambda: padmigrate.controller_in_place(path, script)),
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


def prepare_launch_table(cleanup, table, script, title, vr, native_lcd):
    """Prepare the native display on a disposable copy with table-local assets."""
    if not native_lcd:
        return table, prepare_in_place(table, script, title, vr)

    import vrfit

    stage = Path(cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-table-")))
    staged_table = stage / table.name
    copyfile(table, staged_table)
    stem = table.stem.casefold()
    folder_name = table.parent.name.casefold()
    sibling_types = {".ini", ".directb2s", ".res", ".pov", ".vbs", ".nix", ".info"}
    asset_folders = {"altsound", "altcolor", "assets", "medias", "music", "pinmame",
                     "pupvideos", "scripts", "serum", "user", "vni"}
    for item in table.parent.iterdir():
        name = item.name.casefold()
        if item.is_dir():
            if name in asset_folders or name in {stem + ".ultradmd", stem + ".flexdmd"}:
                copytree(item, stage / item.name)
        elif item.is_file() and item.suffix.casefold() in sibling_types:
            if item.suffix.casefold() == ".vbs" or item.stem.casefold() == stem or (
                    item.suffix.casefold() == ".ini" and name.startswith(stem)):
                copyfile(item, stage / item.name)
            if item.stem.casefold() == folder_name:
                # VPX also looks for files named after the original table folder.
                copyfile(item, stage / (stage.name + item.suffix))
                if item.suffix.casefold() == ".directb2s" and not table.with_suffix(".directb2s").is_file():
                    copyfile(item, staged_table.with_suffix(".directb2s"))
    lines = prepare_in_place(staged_table, script, title, False)
    lines += vrfit.backbox_in_place(str(staged_table), padlaunch.table_map(title), native=True, vr=vr)
    return staged_table, lines


def resolve_vpx(exe, vr=False):
    """The player to launch: *exe* as given, else the one found. For VR, a
    player that cannot do VR stands for its folder, whose VR player is taken
    (the app saves the desktop player as vpx_exe)."""
    from vpxsetup import find_vpx, vpx_exe_for, vpx_exe_names, vpx_player

    if not exe:
        found = vpx_exe_for(find_vpx(), vr)
        exe = Path(found) if found else None
    elif vr and not (vpx_player(exe) or {}).get("vr"):
        found = vpx_exe_for(str(Path(exe).parent), vr=True)
        if not found:
            raise ValueError(f"{Path(exe).parent} has no VPX player that can play in VR.")
        exe = Path(found)
    if not exe or not exe.is_file():
        raise ValueError("Pass the path to %s with -VpxExe." % vpx_exe_names())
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
        return False
    import win32com.client

    com = padcontroller.pythoncom
    com.CoInitialize()
    controller = None
    try:
        controller = win32com.client.Dispatch(name, clsctx=com.CLSCTX_LOCAL_SERVER)
        return controller.PadExternalStartup is True
    except (AttributeError, com.com_error):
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


def b2s_disabled_ini(exe, target):
    from padvpx import vpx_ini_path, vpx_ini_set

    choices = (Path(vpx_ini_path()), exe.parent / "VPinballX.ini",
               exe.parent / "assets" / "Default_VPinballX.ini")
    for source in choices:
        try:
            copyfile(source, target)
        except FileNotFoundError:
            continue
        break
    # ScriptGlobalTable.Setting reads Controller from VPX's global INI.
    vpx_ini_set({"ForceDisableB2S": 1}, section="Controller", path=target)


def bgfx_ini(exe):
    """Locate the 10.9 preferences, including VPX's portable INI fallback."""
    from padvpx import vpx_ini_path

    preferences = Path(vpx_ini_path()).parent / "10.9" / "VPinballX.ini"
    portable = exe.parent / "VPinballX.ini"
    return portable if not preferences.is_file() and portable.is_file() else preferences


def bgfx_launch_ini(exe, cleanup, disable_b2s, *, native_lcd=False, vr=False):
    from padvpx import vpx_ini_get, vpx_ini_set

    source = bgfx_ini(exe)
    vr_mode = vpx_ini_get(("AskToTurnOn",), section="PlayerVR", path=source)["AskToTurnOn"]
    if not native_lcd and not disable_b2s and vr_mode in (None, "2"):
        return None
    folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-bgfx-"))
    target = Path(folder) / "VPinballX.ini"
    if source.is_file():
        copyfile(source, target)
    vpx_ini_set({"AskToTurnOn": 0 if vr else 2}, section="PlayerVR", path=target)
    if native_lcd:
        vpx_ini_set({"Enable": 1}, section="Plugin.Spike2LCD", path=target)
    if disable_b2s:
        vpx_ini_set({"ForceDisableB2S": 1}, section="Controller", path=target)
        vpx_ini_set({"Enable": 0}, section="Plugin.B2S", path=target)
    return target


def require_native_lcd(exe, vr=False):
    from vpxsetup import (NATIVE_LCD_BUILD, dotted, install_native_lcd, native_lcd_installed,
                          openxr_runtime, vpx_file_version, vpx_is_bgfx)

    if not vpx_is_bgfx(exe):
        raise ValueError("Native Stern LCD output requires the VPX 10.9 BGFX beta.")
    if vpx_file_version(exe) != NATIVE_LCD_BUILD:
        raise ValueError(f"The native LCD plugin requires VPX BGFX {dotted(NATIVE_LCD_BUILD)}.")
    install_native_lcd(exe)
    if not native_lcd_installed(exe):
        raise ValueError("Install the SPIKE 2 LCD plugin before using native Stern LCD output.")
    if vr and not openxr_runtime():
        raise ValueError("Select the headset's active OpenXR runtime before launching VPX 10.9 in VR.")


def require_native_lcd_flasher(table):
    import vpxfile

    uri = b"ctrl://spike2lcd/display"
    source = vpxfile.VpxTable(str(table))
    try:
        for item in source.items:
            if vpxfile.ITEM_TYPES.get(int.from_bytes(item[:4], "little")) != "Flasher":
                continue
            fields = {tag: data for tag, data, _ in vpxfile.item_records(item)}
            link = fields.get("LINK", b"")[4:].lower()
            if int.from_bytes(fields.get("RDMD", b""), "little") == 2 and link in (uri, uri + b"?id=0"):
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


def lighting_sources(launch, rig, deadline):
    """Return active and discoverable sources after this run publishes its tables."""
    until = min(deadline, time.monotonic() + 5)
    while launch.alive():
        try:
            if rig.share:
                marker = padcontroller.read_block(Path(rig.dump) / "lighting-tables", 64)
            else:
                result = rig._wsl(["cat", rig.wsl_dump("lighting-tables")], timeout=1)
                marker = result.stdout if result is not None and result.returncode == 0 else None
            fields = marker.split() if marker else []
            if len(fields) == 2 and fields[0] == launch.lighting_scan.encode("ascii"):
                nodes_current = fields[1] == b"1"
                if rig.share:
                    tables = rig.tables_dir(launch.title)
                    return read_lighting_sources(launch, tables, nodes_current,
                                                 Path(rig.dump) / "topper_off")
                # A fresh directory prevents a failed fetch from reusing another run's files.
                with TemporaryDirectory(prefix="spike2-lighting-") as folder:
                    if rig.fetch(rig.wsl_dump("tables"), [launch.title], folder):
                        return read_lighting_sources(launch, Path(folder) / launch.title, nodes_current)
        except (OSError, ValueError):
            pass
        if time.monotonic() >= until:
            break
        time.sleep(0.2)
    return {}, None


def read_lighting_sources(launch, tables, nodes_current, topper_off=None):
    tables = Path(tables)
    if not nodes_current or not (tables / "node_ident.txt").is_file():
        # A verified device table with no LED rows is conclusive on its own.
        with (tables / "device_xy.txt").open(encoding="utf-8", errors="replace") as stream:
            has_leds = any(line.startswith("led ") for line in stream)
        return {}, None if has_leds else ()
    options = {"topper_enabled": launch.lighting_topper, "topper_off": topper_off}
    active = padlighting.stern_sources(tables, **options)
    available = active if launch.lighting_topper else padlighting.stern_sources(
        tables, include_optional_topper=True, **options)
    return active, tuple(available)


def play(launch, exe, table, timeout, progress=None, *, overlap=False, disable_b2s=False,
         lighting=None, lighting_report=None, vr=False, native_lcd=False):
    from vpxsetup import vpx_is_bgfx

    bgfx = vpx_is_bgfx(exe)
    if native_lcd:
        require_native_lcd(exe, vr)
        if vr:
            require_native_lcd_flasher(table)
    elif bgfx and vr:
        raise ValueError("SPIKE 2 VR requires VPX 10.8 OpenGL for Stern LCD capture.")
    # COM can discover the run from the board independently of VPX's environment.
    if padcontroller.Rig.board_run(launch.title):
        raise RuntimeError(f"Close the existing {launch.title} rig before starting this table.")
    vpx_lcd.restore_display()       # a VR run stopped before it could put the user's back
    lighting = padlighting.settings(lighting)
    config = None
    notice = ""

    def report_lighting(available, message=""):
        if message:
            launch.note(message)
        if lighting_report:
            lighting_report(available, message)
        elif message:
            if progress:
                progress(message, False)
            else:
                print(message, file=sys.stderr, flush=True)

    if lighting.get("enabled"):
        try:
            config = padlighting.prepare(lighting, padcontroller._dof_dirs(), table.parent)
        except (OSError, ValueError, TypeError, ParseError) as exc:
            notice = f"Stern lighting skipped. {exc}"
    if config or lighting_report:
        launch.lighting_scan = uuid4().hex
    if config:
        launch.lighting_topper = any(role == "topper" for _, role, _ in config[1])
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
        command = [str(exe)]
        ini = None
        target = vpx_lcd.placement_target()
        # In VR, VrLcd puts the LCD in the backbox and keeps it in front.
        overlay = target is None and not vr and not native_lcd and vpx_lcd.windowed_overlay()
        if bgfx:
            # BGFX uses borderless fullscreen and ignores the old minimize flag.
            ini = bgfx_launch_ini(exe, cleanup, disable_b2s, native_lcd=native_lcd, vr=vr)
        else:
            command.append("-ExtMinimized")
            if overlay:
                command.append("-DisableTrueFullscreen")
            if disable_b2s:
                folder = cleanup.enter_context(TemporaryDirectory(prefix="spike2-vpx-b2s-"))
                ini = Path(folder) / "VPinballX.ini"
                b2s_disabled_ini(exe, ini)
            put_back = vr_ini(exe, vr, ini)
            if put_back:
                cleanup.callback(put_back)      # after VPX has closed and saved its own
        if ini is not None:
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
        if not overlap or config:
            wait_for_game(launch, rig, deadline)
        lights = link = None
        if config:
            controllers, mappings, brightness = config
            sources, available = lighting_sources(launch, rig, deadline)
            wanted = {role for _, role, _ in mappings}
            unavailable = wanted - sources.keys()
            mirrored = set()
            if lighting.get("speaker_fallback") and sources.get("speaker"):
                mirrored = unavailable & {"left", "right"}
                mappings = [(fixture, "speaker" if role in mirrored else role, pixels)
                            for fixture, role, pixels in mappings]
                unavailable -= mirrored
            try:
                if available is None:
                    raise ValueError("The game's lighting tables were unavailable.")
                if unavailable == wanted:
                    raise ValueError("This image has no usable Stern lighting for your assigned fixtures.")
                lights = padlighting.Session(controllers, mappings, sources, brightness, launch.note)
                try:
                    if not padcontroller.SHARE_ON or not rig.share or not padcontroller.coilmap.has_magic(
                            padcontroller.read_block(rig.led_path(), padcontroller.READ_N)):
                        link = padcontroller.RigLink(rig)
                        cleanup.callback(link.close)
                except Exception as exc:
                    launch.note(f"Expression lighting link unavailable: {exc}")
                cleanup.callback(lights.close)
                launch.note("Expression lighting owns " +
                            ", ".join(device.port for device in lights.configs.values()))
                messages = []
                if mirrored:
                    messages.append("Speaker lighting on " + ", ".join(
                        padlighting.ROLES[role].lower() for role in sorted(mirrored)) + ".")
                if unavailable:
                    messages.append("Stern lighting unavailable for " + ", ".join(
                        padlighting.ROLES[role].lower() for role in sorted(unavailable)) + ".")
                notice = " ".join(messages)
            except (OSError, ValueError) as exc:
                fallback = "" if disable_b2s else " Your usual DOF setup can control the strips."
                notice = f"Stern lighting skipped. {exc}{fallback}"
            report_lighting(available, notice)
        elif notice:
            report_lighting(None, notice)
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
            if lights:
                def read_lights():
                    if link:
                        blocks = link.blocks()
                        if blocks:
                            return blocks[0]
                    if padcontroller.SHARE_ON and rig.share:
                        return padcontroller.read_block(rig.led_path(), padcontroller.READ_N)

                lights.start(read_lights, lambda: vpx.poll() is None and launch.alive())
            if overlap and not config:
                try:
                    if not wait_for_game(launch, rig, deadline, vpx):
                        return vpx.returncode
                except BaseException:
                    if vpx.poll() is None:
                        vpx.terminate()
                    raise
            if lighting_report and not config:
                _, available = lighting_sources(launch, rig, deadline)
                report_lighting(available)
            if progress:
                progress("Playing in Visual Pinball X", True)
            while True:
                try:
                    return vpx.wait()
                except KeyboardInterrupt:
                    print("Close VPX to stop the Stern runtime and release its slot.", file=sys.stderr)


def play_app_game(title, card, table, timeout):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from spike2_vpx.player import Game, Player
    from spike2_vpx_setup import Setup

    setup = Setup()
    try:
        player = Player(setup)
        game = Game(title, str(card), str(table))
        for warning in player.preflight(game):
            print(warning, file=sys.stderr, flush=True)
        return player.play(game, lambda message, _: print(message, flush=True), timeout)
    finally:
        for handler in setup.log.handlers:
            handler.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--game-dir", help="Executable title directory, or Windows folder containing a .raw image")
    source.add_argument("--card", type=Path, help="Prepared SPIKE 2 card image")
    parser.add_argument("--table", type=Path, required=True, help="PAD-patched .vpx file")
    parser.add_argument("--vpx-exe", type=Path, help="Override the installed VPX player")
    parser.add_argument("--vr", action="store_true",
                        help="Play in VR with VPX 10.8 OpenGL or 10.9 BGFX with --native-lcd")
    parser.add_argument("--native-lcd", action="store_true",
                        help="Use the optional Stern LCD plugin in the VPX 10.9 BGFX beta")
    parser.add_argument("--distro", help="Override the prepared WSL distribution")
    parser.add_argument("--app-game", help="Launch an exported app pairing using the app settings")
    parser.add_argument("--startup-timeout", type=int, default=180)
    args = parser.parse_args()
    cleanup = ExitStack()
    try:
        if sys.platform != "win32":
            raise RuntimeError("This launcher requires Windows and WSL.")
        if args.startup_timeout < 1:
            raise ValueError("Startup timeout must be positive.")
        if args.app_game:
            if not args.card:
                raise ValueError("An exported game requires a card image.")
            if args.native_lcd:
                raise ValueError("Use -NativeLcd with -Card and -Table without -AppGame.")
            return play_app_game(args.app_game, args.card, args.table, args.startup_timeout)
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
        from padvpx import require_script_release

        require_script_release(script, mapping)
        native_title = padlaunch.game_for(title)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", native_title):
            raise ValueError(f"Invalid native SPIKE 2 game name in the map for {title}.")
        exe = resolve_vpx(args.vpx_exe, args.vr and not args.native_lcd)
        if args.native_lcd:
            require_native_lcd(exe, args.vr)
        overlap = check_controller()
        table, lines = prepare_launch_table(cleanup, table, script, title, args.vr, args.native_lcd)
        for line in lines:
            print(line, flush=True)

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
        settings_path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Spike2Vpx" / "setup.json"
        try:
            settings = padlighting.settings(json.loads(settings_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            settings = {}
        return play(launch, exe, table, args.startup_timeout, overlap=overlap,
                    lighting=settings.get("lighting"), vr=args.vr, native_lcd=args.native_lcd)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as exc:
        print(f"SPIKE 2 VPX: {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup.close()


if __name__ == "__main__":
    sys.exit(main())
