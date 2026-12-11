"""Check or register this copy of the SPIKE 2 VPX COM server."""

from contextlib import redirect_stderr, redirect_stdout
import json
import ntpath
import os
from pathlib import Path
import stat
import subprocess
import sys

# The bundled Python uses an isolated search path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import controller_id  # noqa: E402
import padcontroller  # noqa: E402
import vpxsetup  # noqa: E402

CLASSES = "Software\\Classes\\"


class RegistrationChanged(RuntimeError):
    pass


def _server_script(server):
    """Extract the localserver.py path from a LocalServer32 command line."""
    exe = vpxsetup.server_exe(server)
    rest = (server or "").strip()
    if rest.startswith('"'):
        rest = rest[len(exe) + 2:].lstrip()
    else:
        rest = rest[len(exe):].lstrip()
    if rest.startswith('"'):
        end = rest.find('"', 1)
        return rest[1:end] if end != -1 else ""
    return rest.split(None, 1)[0] if rest else ""


def _short_part_matches(left, right):
    left_cf, right_cf = left.casefold(), right.casefold()
    if left_cf == right_cf:
        return True
    for short, long in ((left_cf, right_cf), (right_cf, left_cf)):
        stem, _, ext = short.partition(".")
        if "~" in stem and len(stem) <= 8:
            prefix, _, suffix = stem.partition("~")
            if prefix and suffix.isdigit():
                long_stem, _, long_ext = long.partition(".")
                cleaned = "".join(ch for ch in long_stem if ch not in ' ."+/\\[]:;=,')
                if cleaned.startswith(prefix) and (not ext or long_ext.startswith(ext)):
                    return True
    return False


def _same_app_path(left, right):
    left_resolved = Path(os.path.realpath(left))
    right_resolved = Path(os.path.realpath(right))
    if os.path.normcase(str(left_resolved)) == os.path.normcase(str(right_resolved)):
        return True
    return len(left_resolved.parts) == len(right_resolved.parts) and all(
        _short_part_matches(a, b) for a, b in zip(left_resolved.parts, right_resolved.parts)
    )


def _verified_controller_app(progid_clsid, description, pythoncom, com_path, server):
    """Return the SPIKE 2 VPX install root for a verified COM registration, else None."""
    if (progid_clsid and progid_clsid.casefold() != controller_id.CLSID.casefold()
            or description != "SPIKE 2 VPX controller for Visual Pinball"
            or pythoncom != "padcontroller.PadController"
            or not com_path or not server):
        return None

    kit = Path(com_path)
    if (not kit.is_absolute()
            or tuple(part.casefold() for part in kit.parts[-3:]) != ("tools", "spike2_emu", "vpx")):
        return None
    app = kit.parents[2]
    server_exe = Path(vpxsetup.server_exe(server))
    script_str = _server_script(server)
    script_path = Path(script_str) if script_str else None
    expected_tail = ("python", "lib", "site-packages", "win32com", "server", "localserver.py")
    if (server_exe.name.casefold() != "pythonw.exe"
            or server_exe.parent.name.casefold() != "python"
            or script_path is None
            or len(script_path.parts) < len(expected_tail) + 1
            or tuple(part.casefold() for part in script_path.parts[-len(expected_tail):]) != expected_tail
            or not _same_app_path(server_exe.parents[1], app)
            or not _same_app_path(script_path.parents[len(expected_tail) - 1], app)
            or controller_id.CLSID.casefold() not in ntpath.normcase(server)):
        return None
    return app


def stale_registration_candidate(progid_clsid, description, pythoncom, com_path, server):
    """Return a removed SPIKE 2 VPX install root for a fully identified stale COM class."""
    app = _verified_controller_app(progid_clsid, description, pythoncom, com_path, server)
    if app is None:
        return None
    kit = Path(com_path)
    script = app / "python" / "Lib" / "site-packages" / "win32com" / "server" / "localserver.py"
    server_exe = Path(vpxsetup.server_exe(server))
    for path in (kit / "padcontroller.py", app / "Spike2Vpx.pyw", script, server_exe):
        try:
            path.stat()
        except FileNotFoundError:
            continue
        return None
    return app


def _query_default(root, path, view, winreg):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
            try:
                return winreg.QueryValueEx(key, "")[0] or ""
            except FileNotFoundError:
                return ""
    except FileNotFoundError:
        return None


def stale_controller_registrations(hives=None):
    """Find exact SPIKE-owned controller registrations whose installation is gone."""
    import winreg

    if hives is None:
        hives = (("HKCU", winreg.HKEY_CURRENT_USER), ("HKLM", winreg.HKEY_LOCAL_MACHINE))
    stale = []
    unrecognized = False
    clsid_key = rf"CLSID\{controller_id.CLSID}"
    progid_key = rf"{controller_id.PROGID}\CLSID"
    for hive_name, root in hives:
        entries = {}
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            entries[view] = (
                _query_default(root, CLASSES + progid_key, view, winreg),
                _query_default(root, CLASSES + clsid_key, view, winreg),
                _query_default(root, CLASSES + clsid_key + r"\PythonCOM", view, winreg),
                _query_default(root, CLASSES + clsid_key + r"\PythonCOMPath", view, winreg),
                _query_default(root, CLASSES + clsid_key + r"\LocalServer32", view, winreg),
            )
        has_verified_clsid = any(_verified_controller_app(*values) is not None for values in entries.values())
        for view, values in entries.items():
            clsid, description, pythoncom, com_path, server = values
            if not any(values):
                continue
            if (not any((description, pythoncom, com_path, server))
                    and clsid and clsid.casefold() == controller_id.CLSID.casefold()
                    and has_verified_clsid):
                # ProgID keys are shared across 64-bit and 32-bit registry views.
                continue
            if stale_registration_candidate(*values):
                stale.append((hive_name, root, view))
            elif _verified_controller_app(*values) is None:
                unrecognized = True
    return stale, unrecognized


def _delete_registry_tree(root, path, view, winreg):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
            children = []
            index = 0
            while True:
                try:
                    children.append(winreg.EnumKey(key, index))
                    index += 1
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 259:
                        raise
                    break
    except FileNotFoundError:
        return
    for child in children:
        _delete_registry_tree(root, path + "\\" + child, view, winreg)
    winreg.DeleteKeyEx(root, path, view)


def _remove_stale_controller_registration(root, view, winreg):
    clsid_key = rf"CLSID\{controller_id.CLSID}"
    progid_key = controller_id.PROGID
    clsid = _query_default(root, CLASSES + progid_key + r"\CLSID", view, winreg)
    description = _query_default(root, CLASSES + clsid_key, view, winreg)
    pythoncom = _query_default(root, CLASSES + clsid_key + r"\PythonCOM", view, winreg)
    com_path = _query_default(root, CLASSES + clsid_key + r"\PythonCOMPath", view, winreg)
    server = _query_default(root, CLASSES + clsid_key + r"\LocalServer32", view, winreg)
    if not stale_registration_candidate(clsid, description, pythoncom, com_path, server):
        return False

    _delete_registry_tree(root, CLASSES + clsid_key, view, winreg)
    if clsid and clsid.casefold() == controller_id.CLSID.casefold():
        _delete_registry_tree(root, CLASSES + progid_key, view, winreg)
    return True


def _run_elevated_registry_delete(key, view):
    import ctypes
    from ctypes import wintypes

    import winreg

    allowed_keys = (rf"CLSID\{controller_id.CLSID}", controller_id.PROGID)
    if key not in allowed_keys:
        raise ValueError("Refusing to remove an unexpected COM registry key.")
    view_name = "64" if view == winreg.KEY_WOW64_64KEY else "32"
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    system_directory = ctypes.create_unicode_buffer(32768)
    kernel32.GetSystemDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    kernel32.GetSystemDirectoryW.restype = wintypes.UINT
    directory_length = kernel32.GetSystemDirectoryW(system_directory, len(system_directory))
    if not directory_length or directory_length >= len(system_directory):
        raise ctypes.WinError(ctypes.get_last_error())
    reg_exe = Path(system_directory.value) / "reg.exe"
    if not reg_exe.is_file():
        raise FileNotFoundError(f"Windows registry utility not found: {reg_exe}")

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE),
        )

    params = subprocess.list2cmdline(
        ["delete", rf"HKLM\{CLASSES}{key}", "/f", f"/reg:{view_name}"])
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00008000
    info.lpVerb = "runas"
    info.lpFile = str(reg_exe)
    info.lpParameters = params
    info.nShow = 0

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = (ctypes.POINTER(ShellExecuteInfo),)
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:
            raise RuntimeError("Administrator approval was cancelled; the stale machine-wide registration was not removed.")
        raise ctypes.WinError(error)

    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    wait_result = kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
    if wait_result != 0:
        kernel32.CloseHandle(info.hProcess)
        error = ctypes.get_last_error()
        if error:
            raise ctypes.WinError(error)
        raise RuntimeError("The elevated controller cleanup process did not finish normally.")
    exit_code = wintypes.DWORD()
    try:
        if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(exit_code)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(info.hProcess)
    if exit_code.value:
        raise RuntimeError("The elevated registry command could not remove the stale controller key.")


def _run_elevated_machine_cleanup(entries, winreg):
    expected = {(root, view) for root, view in entries}
    for root, view in expected:
        stale, unrecognized = stale_controller_registrations((("HKLM", winreg.HKEY_LOCAL_MACHINE),))
        if (unrecognized or not stale
                or not any(stale_root == root and stale_view == view for _, stale_root, stale_view in stale)):
            raise RegistrationChanged("The machine-wide controller registration changed; it was not removed.")
        clsid = _query_default(root, CLASSES + rf"{controller_id.PROGID}\CLSID", view, winreg)
        if clsid and clsid.casefold() == controller_id.CLSID.casefold():
            _run_elevated_registry_delete(controller_id.PROGID, view)
        _run_elevated_registry_delete(rf"CLSID\{controller_id.CLSID}", view)


def cleanup_stale_controller_registrations():
    import winreg

    stale, unrecognized = stale_controller_registrations()
    if unrecognized:
        raise RuntimeError("A controller registration could not be verified as a stale SPIKE 2 VPX entry; it was left unchanged.")
    if not stale:
        return

    machine_stale = [(root, view) for name, root, view in stale if name == "HKLM"]
    if machine_stale:
        if ctypes_admin():
            _cleanup_machine_registrations(winreg)
        else:
            _run_elevated_machine_cleanup(machine_stale, winreg)

    user_stale = [(root, view) for name, root, view in stale if name == "HKCU"]
    for root, view in user_stale:
        _remove_stale_controller_registration(root, view, winreg)
    if machine_stale:
        _remove_orphaned_user_progid(winreg)


def ctypes_admin():
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _cleanup_machine_registrations(winreg):
    stale, unrecognized = stale_controller_registrations((("HKLM", winreg.HKEY_LOCAL_MACHINE),))
    if unrecognized or not stale:
        raise RegistrationChanged("The machine-wide controller registration changed; it was not removed.")
    for _, root, view in stale:
        _remove_stale_controller_registration(root, view, winreg)


def _remove_orphaned_user_progid(winreg):
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        clsid_key = rf"CLSID\{controller_id.CLSID}"
        class_values = (
            _query_default(winreg.HKEY_CURRENT_USER, CLASSES + clsid_key, view, winreg),
            _query_default(winreg.HKEY_CURRENT_USER, CLASSES + clsid_key + r"\PythonCOM", view, winreg),
            _query_default(winreg.HKEY_CURRENT_USER, CLASSES + clsid_key + r"\PythonCOMPath", view, winreg),
            _query_default(winreg.HKEY_CURRENT_USER, CLASSES + clsid_key + r"\LocalServer32", view, winreg),
        )
        if any(class_values):
            continue
        clsid = _query_default(winreg.HKEY_CURRENT_USER,
                               CLASSES + rf"{controller_id.PROGID}\CLSID", view, winreg)
        if clsid and clsid.casefold() == controller_id.CLSID.casefold():
            _delete_registry_tree(winreg.HKEY_CURRENT_USER, CLASSES + controller_id.PROGID, view, winreg)


def registration(root, prefix="", progid=controller_id.PROGID, clsid_=controller_id.CLSID, *, app=None):
    import winreg

    def default(key):
        try:
            return winreg.QueryValue(root, prefix + key) or ""
        except FileNotFoundError:
            return ""

    clsid = default(rf"{progid}\CLSID")
    base = rf"CLSID\{clsid_}"
    paths = default(base + r"\PythonCOMPath")
    server = default(base + r"\LocalServer32")
    paths_match = vpxsetup.registered_here(paths) if app is None else (
        paths and Path(paths).resolve() == (app / "tools" / "spike2_emu" / "vpx").resolve())
    if (clsid and clsid.casefold() != clsid_.casefold()
            or paths and not paths_match
            or server and not paths):
        return "foreign"
    if clsid and vpxsetup.registration_ok(paths, server):
        expected = str(app / "python" / "pythonw.exe") if app is not None else (
            os.path.join(os.path.dirname(sys.executable), "pythonw.exe"))
        actual = vpxsetup.server_exe(server)
        if os.path.normcase(os.path.realpath(actual)) == os.path.normcase(os.path.realpath(expected)):
            return "ours"
    return "partial" if clsid or paths or server else "absent"


def replacement_candidate():
    """Return a verified previous per-user install and its repair mode."""
    import winreg

    progid, clsid = controller_id.PROGID, controller_id.CLSID
    base = rf"CLSID\{clsid}"
    try:
        # A machine registration can be masked by HKCU in the merged view.
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for key in (progid, base):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLASSES + key,
                                        0, winreg.KEY_READ | view):
                        return None
                except FileNotFoundError:
                    pass

        def user_value(key):
            return winreg.QueryValue(winreg.HKEY_CURRENT_USER, CLASSES + key)

        if (user_value(rf"{progid}\CLSID").casefold() != clsid.casefold()
                or user_value(base + r"\PythonCOM") != "padcontroller.PadController"):
            return None
        kit = Path(user_value(base + r"\PythonCOMPath"))
        exe = Path(vpxsetup.server_exe(user_value(base + r"\LocalServer32")))
        if (not kit.is_absolute() or not exe.is_absolute()
                or vpxsetup.registered_here(kit)):
            return None
        app = kit.parent.parent.parent
        if (kit != app / "tools" / "spike2_emu" / "vpx"
                or exe.resolve() != (app / "python" / "pythonw.exe").resolve()):
            return None

        def file_present(path):
            try:
                return stat.S_ISREG(path.stat().st_mode)
            except FileNotFoundError:
                return False

        # Check both paths so that an inaccessible target is never treated as stale.
        server_present = file_present(exe)
        controller_present = file_present(kit / "padcontroller.py")
        return ("switch" if server_present and controller_present else "repair", app)
    except (OSError, ValueError):
        return None


def check():
    import winreg

    if padcontroller.pythoncom is None:
        return "Unavailable", "Repair this app’s Python bundle to install pywin32."
    state = registration(winreg.HKEY_CLASSES_ROOT)
    if state == "foreign":
        stale, unrecognized = stale_controller_registrations()
        if stale and not unrecognized:
            return "Missing", "A stale SPIKE 2 VPX controller registration points to a removed installation. Set up can clean it up."
        if candidate := replacement_candidate():
            mode, app = candidate
            detail = ("The previous table controller files are missing."
                      if mode == "repair" else "Another copy of SPIKE 2 VPX owns the table controller.")
            return "Needs attention", detail, (mode, str(app))
        return "Needs attention", f"{controller_id.PROGID} belongs to another installation. " \
            "Unregister it from that installation, then check again."
    if state == "absent":
        return "Missing", "Set up registers the bundled controller with Windows."
    if state == "ours":
        import win32com.client

        try:
            controller = win32com.client.Dispatch(controller_id.PROGID,
                                                 clsctx=padcontroller.pythoncom.CLSCTX_LOCAL_SERVER)
            if str(controller.Version) == padcontroller.VERSION:
                return "Ready", "Windows activated the controller bundled with this app."
        except padcontroller.pythoncom.com_error as exc:
            return "Repair needed", f"Windows could not activate the bundled controller. {exc}"
    return "Repair needed", "Set up repairs the bundled controller’s COM registration."


def change(action):
    import winreg

    # Check the machine registry directly as the elevated user may be a
    # different account from the player who ran the first check.
    state = registration(winreg.HKEY_LOCAL_MACHINE, CLASSES)
    if action == "unregister":
        if state == "ours":
            padcontroller.main(["--unregister"])
        return
    if state == "foreign" or registration(winreg.HKEY_CLASSES_ROOT) == "foreign":
        raise RuntimeError(f"{controller_id.PROGID} belongs to another installation.")
    padcontroller.main(["--register"])
    drop_legacy(winreg)


def change_user(action, *, previous_app=None, replacement=None):
    import ctypes
    import winreg

    prefix = CLASSES
    if action == "register" and replacement is None:
        cleanup_stale_controller_registrations()
    current = registration(winreg.HKEY_CURRENT_USER, prefix)
    machine = registration(winreg.HKEY_LOCAL_MACHINE, prefix)
    if action == "unregister" and current != "ours":
        return
    if previous_app is not None:
        previous = registration(winreg.HKEY_CURRENT_USER, prefix, app=previous_app)
        if current != "foreign" or previous != "ours":
            return
        current = previous
    if replacement is not None:
        if current != "foreign" or replacement_candidate() != replacement:
            raise RegistrationChanged("The table controller registration changed.")
        current = "ours"
    if action == "register" and (current == "foreign" or machine != "absent"):
        raise RuntimeError("Remove the previous Spike2Vpx.Controller registration before continuing.")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, prefix.rstrip("\\"), 0, winreg.KEY_ALL_ACCESS) as classes:
        # pywin32's registrar writes HKCR. Redirect those writes only in this helper process.
        hkey = ctypes.c_void_p(ctypes.c_long(winreg.HKEY_CLASSES_ROOT).value)
        override = ctypes.WinDLL("advapi32").RegOverridePredefKey
        override.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        result = override(hkey, int(classes))
        if result:
            raise ctypes.WinError(result)
        try:
            padcontroller.main(["--" + action])
        finally:
            result = override(hkey, None)
            if result:
                raise ctypes.WinError(result)


def drop_legacy(winreg):
    """Unregister the PAD.Controller an earlier version of this installation
    registered, so an upgrade leaves no registration behind pointing here. One
    that another app (Pinball Asset Decryptor) owns is left alone."""
    try:
        path = winreg.QueryValue(winreg.HKEY_LOCAL_MACHINE,
                                 rf"Software\Classes\CLSID\{controller_id.LEGACY_CLSID}\PythonCOMPath")
    except OSError:
        return
    if vpxsetup.registered_here(path):
        from win32com.server import register

        register.UnregisterServer(controller_id.LEGACY_CLSID, controller_id.LEGACY_PROGID)
        print(f"unregistered this installation's {controller_id.LEGACY_PROGID}")


def main():
    action = sys.argv[1]
    operation = change_user if "--per-user" in sys.argv[2:] else change
    if action == "check":
        print(json.dumps(check()))
    elif action == "unregister":
        operation(action)
    elif action in ("register", "replace"):
        import traceback

        with open(sys.argv[2], "w", encoding="utf-8") as log:
            with redirect_stdout(log), redirect_stderr(log):
                try:
                    if action == "replace":
                        mode, app = sys.argv[3:5]
                        change_user("register", replacement=(mode, Path(app)))
                    else:
                        operation(action)
                except RegistrationChanged as exc:
                    print(exc)
                    return 2
                except Exception:
                    traceback.print_exc()
                    return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
