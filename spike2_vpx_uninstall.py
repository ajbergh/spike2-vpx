"""Remove the Windows installation's app-owned files and any earlier controller registration."""

import os
from pathlib import Path
import shutil
import sys

# Bundled Python's isolated search path does not include the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from spike2_vpx_setup import APP, Setup  # noqa: E402
from spike2_vpx import auto_pov, legacy_controller, lights_plugin, vpx  # noqa: E402
from spike2_vpx.storage import cached_raw_files, native_image_dir, plain_directory  # noqa: E402


def stop_bundled_processes():
    import pywintypes
    import win32api
    import win32con
    import win32event
    import win32process

    executables = {
        (APP / rel).resolve()
        for rel in (Path("python") / "python.exe", Path("python") / "pythonw.exe",
                    Path("native-engine") / "s2v-engine.exe")
    }
    access = (win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ
              | win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE)
    for pid in win32process.EnumProcesses():
        if pid == os.getpid():
            continue
        try:
            process = win32api.OpenProcess(access, False, pid)
        except pywintypes.error:
            continue  # System processes and processes that have already exited.
        try:
            try:
                exe = Path(win32process.GetModuleFileNameEx(process, 0)).resolve()
            except (pywintypes.error, OSError):
                continue
            if exe in executables and win32event.WaitForSingleObject(process, 0) == win32event.WAIT_TIMEOUT:
                win32api.TerminateProcess(process, 0)
                if win32event.WaitForSingleObject(process, 10000) == win32event.WAIT_TIMEOUT:
                    raise RuntimeError(f"Could not close {exe.name} from this installation.")
        finally:
            process.Close()


def remove_owned_tree(path):
    if plain_directory(path):
        shutil.rmtree(path)


def remove_player_files(data):
    # Fitted POV values live in each table's .ini: restore saved values before removing their backups.
    preserve_backups = False
    if data.is_dir() and data.resolve() == data:
        auto_pov.revert_all(data)
        folder = data / "auto-pov"
        preserve_backups = folder.is_dir() and any(folder.iterdir())
    for name in ("auto-pov", "dof-devices", "downloads", "images", "lighting-scans", "logs", "rig-board", "native"):
        if name == "auto-pov" and preserve_backups:
            continue
        remove_owned_tree(data / name)
    remove_owned_tree(data / "native-tables")
    # Attempt only the named app files. Keep any backups or other files saved here by the user.
    if data.is_dir():
        if data.resolve() != data:
            raise RuntimeError(f"Uninstall cannot safely clean the redirected folder {data}.")
        for name in ("audio.json", "installed-roms.json", "settings.lock", "setup.json", "setup.lock",
                     "vpx.json", "vpx.json.tmp", "vpmu-library.json"):
            (data / name).unlink(missing_ok=True)
        if next(data.iterdir(), None) is None:
            data.rmdir()


def remove_old_lcd_plugin():
    """Earlier releases copied their LCD plugin into the user's VPX 10.9 plugin folder."""
    folder = Path(vpx.vpx_ini_path()).parent / "10.9/plugins/spike2lcd"
    if not plain_directory(folder):
        return
    for name in ("plugin.cfg", "plugin-spike2lcd64.dll"):
        (folder / name).unlink(missing_ok=True)
    if next(folder.iterdir(), None) is None:
        folder.rmdir()


def remove_lights_plugins(settings):
    """The strip plugin was copied into the VPX preference folders that SPIKE 2 VPX launched with."""
    known = settings.get("lights_plugins")
    for target in known if isinstance(known, list) else ():
        if isinstance(target, str) and Path(target).name == "spike2lights":
            lights_plugin.remove(Path(target))


def remove_bytecode():
    for directory, children, _ in APP.walk():
        # Directory junctions can point outside the installed application.
        children[:] = [name for name in children if not (directory / name).is_junction()]
        if "__pycache__" in children:
            children.remove("__pycache__")
            cache = directory / "__pycache__"
            for file in cache.glob("*.pyc"):
                file.unlink()
            if next(cache.iterdir(), None) is None:
                cache.rmdir()


def uninstall():
    from win32com.shell import shell, shellcon

    stop_bundled_processes()
    local = shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, 0, 0)
    setup = Setup(Path(local) / "Spike2Vpx", log_to_file=False)
    legacy_controller.unregister(APP)
    images = native_image_dir(setup.data, setup.settings)
    if images != setup.data / "images" and plain_directory(images):
        for image in cached_raw_files(images):
            image.unlink()
        if next(images.iterdir(), None) is None:
            images.rmdir()
    # Before the settings go: they hold the only record of where the plugin is, so a
    # failure here (VPX still open) must leave them for the next attempt.
    remove_lights_plugins(setup.settings)
    remove_player_files(setup.data)
    remove_old_lcd_plugin()
    remove_bytecode()


if __name__ == "__main__":
    try:
        uninstall()
    except Exception as exc:
        Path(sys.argv[1]).write_text(str(exc), encoding="utf-8-sig")
        sys.exit(1)
