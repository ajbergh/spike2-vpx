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
