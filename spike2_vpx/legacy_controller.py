"""Remove the table controller that earlier releases registered for this user.

Releases with the UnSpike and PAD engines registered a COM server from their
tools/spike2_emu folder. Only a registration that points entirely into the
given installation is removed; anything else is left alone.
"""

import ntpath
import os
from pathlib import Path

CLSID = "{8A4F0C9B-1D04-4224-A053-8A15F625E1CD}"
PROGID = "Spike2Vpx.Controller"
CLASSES = "Software\\Classes\\"


def server_exe(command):
    """The program in a LocalServer32 command line."""
    command = (command or "").strip()
    if command.startswith('"'):
        return command[1:].split('"', 1)[0]
    end = command.casefold().find(".exe")
    return command[:end + 4] if end >= 0 else command


def _same(left, right):
    return ntpath.normcase(os.path.realpath(left)) == ntpath.normcase(os.path.realpath(right))


def owned_by(app, clsid, com_path, server):
    """Whether these registry values are this installation's controller."""
    app = Path(app)
    return bool(clsid and clsid.casefold() == CLSID.casefold() and com_path and server
                and _same(com_path, app / "tools" / "spike2_emu" / "vpx")
                and _same(server_exe(server), app / "python" / "pythonw.exe"))


def _delete_tree(winreg, root, path, view):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
            children = [winreg.EnumKey(key, index) for index in range(winreg.QueryInfoKey(key)[0])]
    except FileNotFoundError:
        return
    for child in children:
        _delete_tree(winreg, root, path + "\\" + child, view)
    winreg.DeleteKeyEx(root, path, view)


def unregister(app, winreg=None):
    """Remove *app*'s per-user registration. Returns whether one was removed."""
    if winreg is None:
        if os.name != "nt":
            return False
        import winreg
    root = winreg.HKEY_CURRENT_USER
    removed = False
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        def default(path):
            try:
                with winreg.OpenKey(root, CLASSES + path, 0, winreg.KEY_READ | view) as key:
                    return winreg.QueryValueEx(key, "")[0]
            except FileNotFoundError:
                return ""

        clsid = default(rf"{PROGID}\CLSID")
        base = rf"CLSID\{CLSID}"
        if owned_by(app, clsid, default(base + r"\PythonCOMPath"), default(base + r"\LocalServer32")):
            _delete_tree(winreg, root, CLASSES + base, view)
            _delete_tree(winreg, root, CLASSES + PROGID, view)
            removed = True
    return removed
