import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import spike2_vpx_uninstall as uninstall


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


def test_uninstall_does_not_invoke_wsl(tmp_path):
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
    controller = Mock()
    win32com_shell = SimpleNamespace(
        shell=SimpleNamespace(SHGetFolderPath=lambda *_: str(tmp_path)),
        shellcon=SimpleNamespace(CSIDL_LOCAL_APPDATA=0),
    )
    win32com = SimpleNamespace(shell=win32com_shell)
    with patch.dict(sys.modules, {"standalone_controller": controller, "win32com": win32com,
                                  "win32com.shell": win32com_shell}), \
            patch.object(uninstall, "stop_bundled_processes"), \
            patch.object(uninstall, "remove_bytecode"):
        uninstall.uninstall()
    controller.change_user.assert_called_once_with("unregister")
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
