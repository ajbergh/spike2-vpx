"""Remove the Windows installation's controller registration and app-owned files."""

import os
from pathlib import Path
import shutil
import sys

# Bundled Python's isolated search path does not include the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from spike2_vpx_setup import APP, Setup  # noqa: E402
from play_spike2 import native_table_cache  # noqa: E402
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
    for name in ("downloads", "images", "lighting-scans", "logs", "rig-board", "native"):
        remove_owned_tree(data / name)
    remove_owned_tree(native_table_cache(data))
    # Attempt only the named app files. Keep any backups or other files saved here by the user.
    if data.is_dir():
        if data.resolve() != data:
            raise RuntimeError(f"Uninstall cannot safely clean the redirected folder {data}.")
        for name in ("audio.json", "settings.lock", "setup.json", "setup.lock", "vpx.json", "vpx.json.tmp"):
            (data / name).unlink(missing_ok=True)
        if next(data.iterdir(), None) is None:
            data.rmdir()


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
    import standalone_controller
    from win32com.shell import shell, shellcon

    stop_bundled_processes()
    local = shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, 0, 0)
    setup = Setup(Path(local) / "Spike2Vpx", log_to_file=False)
    standalone_controller.change_user("unregister")
    images = native_image_dir(setup.data, setup.settings)
    if images != setup.data / "images" and plain_directory(images):
        for image in cached_raw_files(images):
            image.unlink()
        if next(images.iterdir(), None) is None:
            images.rmdir()
    remove_player_files(setup.data)
    remove_bytecode()


if __name__ == "__main__":
    try:
        uninstall()
    except Exception as exc:
        Path(sys.argv[1]).write_text(str(exc), encoding="utf-8-sig")
        sys.exit(1)
