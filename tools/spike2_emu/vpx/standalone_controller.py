"""Check or register this copy of the SPIKE 2 VPX COM server."""

from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import stat
import sys

# The bundled Python uses an isolated search path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import controller_id  # noqa: E402
import padcontroller  # noqa: E402
import vpxsetup  # noqa: E402

CLASSES = "Software\\Classes\\"


class RegistrationChanged(RuntimeError):
    pass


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
