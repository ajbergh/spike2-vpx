from contextlib import nullcontext
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import spike2_vpx_uninstall as uninstall
from spike2_vpx import legacy_controller


def test_uninstall_removes_local_data_and_keeps_user_files(tmp_path):
    data = tmp_path / "Spike2Vpx"
    downloads = data / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "runtime.tar.gz").touch()
    (data / "setup.json").touch()
    (data / "vpx.json").write_text('{"cabinet": {}}', encoding="utf-8")
    (data / "vpx.json.tmp").touch()
    prepared_tables = data / "native-tables" / "example"
    prepared_tables.mkdir(parents=True)
    (prepared_tables / "desktop-example.vpx").touch()
    native_saves = data / "native" / "saves" / "godzilla_le"
    native_saves.mkdir(parents=True)
    (native_saves / "00000000").touch()
    backup = data / "my-library-backup.json"
    backup.touch()

    uninstall.remove_player_files(data)
    uninstall.remove_player_files(data)

    assert list(data.iterdir()) == [backup]


def test_uninstall_restores_auto_pov_backups_before_removing_data(tmp_path, monkeypatch):
    from spike2_vpx import auto_pov

    data = tmp_path / "Spike2Vpx"
    data.mkdir()
    table = tmp_path / "game.vpx"
    table.write_bytes(b"table")
    ini = table.with_suffix(".ini")
    ini.write_text("[TableOverride]\nViewCabMode = 1\n")
    profile = tmp_path / "VPinballX.ini"
    profile.write_text("[Player]\nScreenWidth = 70\nScreenHeight = 40\nScreenInclination = 0\n"
                       "ScreenPlayerX = 0\nScreenPlayerY = 0\nScreenPlayerZ = 30\n")
    tool = tmp_path / "vpxtool.exe"
    tool.write_bytes(b"")
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: {
        "ini": {key: "1" for key in auto_pov.POV_KEYS[auto_pov.POV_SECTION]},
        "warnings": [], "notices": [], "stretch_axis": None, "stretch": 0, "unused_px": [],
    })
    auto_pov.apply(data, table, profile, tool)
    assert ini.read_text() != "[TableOverride]\nViewCabMode = 1\n"
    uninstall.remove_player_files(data)
    assert ini.read_text() == "[TableOverride]\nViewCabMode = 1\n"
    assert not data.exists()


def test_uninstall_retires_the_old_controller_and_the_card_cache(tmp_path):
    parent = tmp_path / "Custom Cache"
    cache = parent / "SPIKE2-VPX-SD-Cache"
    cache.mkdir(parents=True)
    image = cache / "card.raw"
    image.touch()
    user_file = parent / "backup.raw"
    user_file.touch()
    data = tmp_path / "Spike2Vpx"
    data.mkdir()
    (data / "setup.json").write_text(json.dumps({"native_cache_parent": str(parent)}), encoding="utf-8")
    win32com_shell = SimpleNamespace(
        shell=SimpleNamespace(SHGetFolderPath=lambda *_: str(tmp_path)),
        shellcon=SimpleNamespace(CSIDL_LOCAL_APPDATA=0),
    )
    win32com = SimpleNamespace(shell=win32com_shell)
    with patch.dict(sys.modules, {"win32com": win32com, "win32com.shell": win32com_shell}), \
            patch.object(uninstall.legacy_controller, "unregister") as unregister, \
            patch.object(uninstall, "stop_bundled_processes"), \
            patch.object(uninstall, "remove_bytecode"), \
            patch.object(uninstall, "remove_old_lcd_plugin") as old_plugin:
        uninstall.uninstall()
    old_plugin.assert_called_once_with()
    unregister.assert_called_once_with(uninstall.APP)
    assert not cache.exists()
    assert user_file.exists()


def test_stop_bundled_processes_matches_unresolved_short_or_relative_paths(tmp_path):
    app = tmp_path / "Relocated SPIKE2 VPX"
    py = app / "python" / "python.exe"
    py.parent.mkdir(parents=True)
    py.touch()
    # Simulate an un-normalized path (e.g. 8.3 short name or dot segment) returned by GetModuleFileNameEx.
    raw_path = str(app / "python" / "." / "python.exe")
    terminated = []
    handle = Mock()
    fake_pywintypes = SimpleNamespace(error=OSError)
    fake_win32con = SimpleNamespace(
        PROCESS_QUERY_INFORMATION=1, PROCESS_VM_READ=2, PROCESS_TERMINATE=4, SYNCHRONIZE=8,
    )
    fake_win32event = SimpleNamespace(
        WAIT_TIMEOUT=258,
        WaitForSingleObject=Mock(side_effect=[258, 0]),
    )
    fake_win32api = SimpleNamespace(
        OpenProcess=lambda *_: handle,
        TerminateProcess=lambda proc, code: terminated.append((proc, code)),
    )
    fake_win32process = SimpleNamespace(
        EnumProcesses=lambda: [999999],
        GetModuleFileNameEx=lambda *_: raw_path,
    )
    with patch.object(uninstall, "APP", app.resolve()), \
            patch.dict(sys.modules, {
                "pywintypes": fake_pywintypes, "win32api": fake_win32api,
                "win32con": fake_win32con, "win32event": fake_win32event,
                "win32process": fake_win32process,
            }):
        uninstall.stop_bundled_processes()
    assert terminated == [(handle, 0)]
    handle.Close.assert_called_once()


class FakeRegistry:
    """The part of winreg that legacy_controller uses. Nothing reaches the real registry."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 0x20019
    KEY_WOW64_64KEY = 0x100
    KEY_WOW64_32KEY = 0x200

    def __init__(self):
        self.nodes = {}  # (root, view, path) -> default value or None

    def add(self, view, path, value=None, root="HKCU"):
        parts = path.split("\\")
        for index in range(1, len(parts)):
            self.nodes.setdefault((root, view, "\\".join(parts[:index])), None)
        self.nodes[root, view, path] = value

    def OpenKey(self, root, path, _reserved, access):
        key = root, access & (self.KEY_WOW64_64KEY | self.KEY_WOW64_32KEY), path
        if key not in self.nodes:
            raise FileNotFoundError(path)
        return nullcontext(key)

    def QueryValueEx(self, key, _name):
        if self.nodes[key] is None:
            raise FileNotFoundError(key[2])
        return self.nodes[key], 1

    def _children(self, key):
        root, view, parent = key
        return sorted(path[len(parent) + 1:] for r, v, path in self.nodes
                      if (r, v) == (root, view) and path.startswith(parent + "\\")
                      and "\\" not in path[len(parent) + 1:])

    def QueryInfoKey(self, key):
        return len(self._children(key)), 0, 0

    def EnumKey(self, key, index):
        return self._children(key)[index]

    def DeleteKeyEx(self, root, path, view):
        assert not self._children((root, view, path)), "Windows refuses to delete a key with subkeys"
        del self.nodes[root, view, path]


def register_controller(registry, view, app, *, com_path=None, server=None, root="HKCU"):
    classes, clsid = legacy_controller.CLASSES, legacy_controller.CLSID
    base = classes + rf"CLSID\{clsid}"
    exe = app / "python" / "pythonw.exe"
    registry.add(view, classes + rf"{legacy_controller.PROGID}\CLSID", clsid, root)
    registry.add(view, base, "SPIKE 2 VPX controller", root)
    registry.add(view, base + r"\PythonCOMPath", str(com_path or app / "tools" / "spike2_emu" / "vpx"), root)
    registry.add(view, base + r"\LocalServer32", server or f'"{exe}" "localserver.py" {clsid}', root)
    registry.add(view, base + r"\Debugging", None, root)
    registry.add(view, classes + r"PAD.Controller\CLSID", "{unrelated}", root)


@pytest.mark.parametrize("quoted", [True, False])
def test_unregister_removes_only_this_installations_registration(tmp_path, quoted):
    app = tmp_path / "SPIKE2 VPX"
    registry = FakeRegistry()
    server = None if quoted else f"{app / 'python' / 'pythonw.exe'} localserver.py"
    views = registry.KEY_WOW64_64KEY, registry.KEY_WOW64_32KEY
    for view in views:
        register_controller(registry, view, app, server=server)
    register_controller(registry, views[0], app, root="HKLM")
    machine = {key: value for key, value in registry.nodes.items() if key[0] == "HKLM"}

    assert legacy_controller.unregister(app, registry)

    classes = legacy_controller.CLASSES
    for view in views:
        assert ("HKCU", view, classes + rf"CLSID\{legacy_controller.CLSID}") not in registry.nodes
        assert ("HKCU", view, classes + legacy_controller.PROGID) not in registry.nodes
        assert ("HKCU", view, classes + r"PAD.Controller\CLSID") in registry.nodes
    assert {key: value for key, value in registry.nodes.items() if key[0] == "HKLM"} == machine
    assert not legacy_controller.unregister(app, registry)


@pytest.mark.parametrize("foreign", ["install", "com_path", "server"])
def test_unregister_leaves_a_registration_it_does_not_own(tmp_path, foreign):
    app, other = tmp_path / "SPIKE2 VPX", tmp_path / "Other Install"
    registry = FakeRegistry()
    changes = {"com_path": dict(com_path=other / "vpx"),
               "server": dict(server=f'"{other / "python" / "pythonw.exe"}"')}.get(foreign, {})
    register_controller(registry, registry.KEY_WOW64_64KEY, other if foreign == "install" else app, **changes)
    before = dict(registry.nodes)
    assert not legacy_controller.unregister(app, registry)
    assert registry.nodes == before


def test_uninstall_removes_only_the_old_lcd_plugin_files(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    folder = tmp_path / "VPinballX/10.9/plugins/spike2lcd"
    folder.mkdir(parents=True)
    for name in ("plugin.cfg", "plugin-spike2lcd64.dll", "notes.txt"):
        (folder / name).touch()

    uninstall.remove_old_lcd_plugin()

    assert [path.name for path in folder.iterdir()] == ["notes.txt"]
    (folder / "notes.txt").unlink()
    uninstall.remove_old_lcd_plugin()
    assert not folder.exists()


def test_uninstall_removes_the_strip_plugin_from_the_folders_it_was_copied_to(tmp_path):
    target = tmp_path / "prefs/plugins/spike2lights"
    target.mkdir(parents=True)
    for name in ("plugin.cfg", "plugin-spike2lights64.dll"):
        (target / name).touch()
    other = tmp_path / "keep/plugin.cfg"
    other.parent.mkdir()
    other.touch()

    uninstall.remove_lights_plugins({"lights_plugins": [str(target), str(other.parent), 5]})

    assert not target.exists() and other.is_file()


def test_uninstall_keeps_the_settings_when_the_strip_plugin_is_in_use(tmp_path, monkeypatch):
    steps = Mock()
    steps.lights.side_effect = PermissionError("in use")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(uninstall, "remove_lights_plugins", steps.lights)
    monkeypatch.setattr(uninstall, "remove_player_files", steps.player_files)
    monkeypatch.setattr(uninstall.legacy_controller, "unregister", steps.unregister)
    with pytest.raises(PermissionError):
        uninstall.uninstall()
    steps.player_files.assert_not_called()


def test_uninstall_removes_the_vpmu_library_cache(tmp_path):
    data = tmp_path / "Spike2Vpx"
    data.mkdir()
    (data / "vpmu-library.json").write_text("{}", encoding="utf-8")
    uninstall.remove_player_files(data)
    assert not data.exists()


def test_uninstall_preserves_a_failed_auto_pov_backup(tmp_path):
    data = tmp_path / "Spike2Vpx"
    backup = data / "auto-pov" / "corrupt.json"
    backup.parent.mkdir(parents=True)
    backup.write_text("{not json", encoding="utf-8")
    (data / "setup.json").write_text("{}", encoding="utf-8")
    uninstall.remove_player_files(data)
    assert backup.is_file()
    assert not (data / "setup.json").exists()
