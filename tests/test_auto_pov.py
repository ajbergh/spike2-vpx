"""Auto POV is manual, saves the prior POV, and restores it on revert."""

import json
from pathlib import Path
import pytest

from spike2_vpx import auto_pov, cabinet


PROFILE = """[Player]
ScreenWidth = 70.0
ScreenHeight = 40.0
ScreenInclination = 6.0
ScreenPlayerX = 0.0
ScreenPlayerY = -35.0
ScreenPlayerZ = 30.0
PlayfieldWidth = 3840
PlayfieldHeight = 2160
"""

RESULT = {
    "ini": {
        "ViewCabMode": "1", "ViewCabScaleX": "1.2", "ViewCabScaleY": "1.2",
        "ViewCabScaleZ": "1.0", "ViewCabRotation": "0", "ViewCabHOfs": "0",
        "ViewCabVOfs": "0", "ViewCabWindowTop": "0", "ViewCabWindowBot": "1",
    },
    "warnings": [], "notices": ["checked"], "stretch_axis": "y", "stretch": 1.05,
    "unused_px": 0,
}


@pytest.fixture
def table(tmp_path):
    path = tmp_path / "game.vpx"
    path.write_bytes(b"table")
    return path


@pytest.fixture
def profile(tmp_path):
    path = tmp_path / "VPinballX.ini"
    path.write_text(PROFILE, encoding="utf-8")
    return path


@pytest.fixture
def data(tmp_path):
    return tmp_path / "data"


def test_cabinet_reads_profile(tmp_path):
    path = tmp_path / "VPinballX.ini"
    path.write_text(PROFILE)
    assert auto_pov.cabinet(path) == [70.0, 40.0, 6.0, 0.0, -35.0, 30.0, 3840, 2160]
    assert auto_pov.cabinet(path, playfield=(3440, 1440)) == [70.0, 40.0, 6.0, 0.0, -35.0, 30.0, 3440, 1440]
    assert auto_pov.cabinet(path, playfield=(2160, 3840)) == [70.0, 40.0, 6.0, 0.0, -35.0, 30.0, 3840, 2160]
    path.write_text(PROFILE.replace("PlayfieldWidth = 3840", "PlayfieldWidth = 2160")
                    .replace("PlayfieldHeight = 2160", "PlayfieldHeight = 3840"))
    assert auto_pov.cabinet(path)[-2:] == [3840, 2160]
    path.write_text(PROFILE.replace("PlayfieldHeight = 2160", "PlayfieldFullScreen = 1"))
    with pytest.raises(ValueError, match="active playfield"):
        auto_pov.cabinet(path)
    assert auto_pov.cabinet(path, playfield=(3440, 1440))[-2:] == [3440, 1440]
    path.write_text(PROFILE.replace("PlayfieldHeight = 2160", "PlayfieldFullScreen = 2"))
    with pytest.raises(ValueError, match="Exclusive fullscreen"):
        auto_pov.cabinet(path, playfield=(3440, 1440))


@pytest.mark.parametrize("text", [
    "[Player]\nScreenWidth = 70\n",
    "[Player]\nScreenWidth = nope\nScreenHeight = 40\nScreenInclination = 0\n"
    "ScreenPlayerX = 0\nScreenPlayerY = 0\nScreenPlayerZ = 0\n",
    "[Player]\nScreenWidth = 40\nScreenHeight = 70\nScreenInclination = 0\n"
    "ScreenPlayerX = 0\nScreenPlayerY = 0\nScreenPlayerZ = 0\n"
    "PlayfieldWidth = 1000\nPlayfieldHeight = 1000\n",
    "[Player]\nScreenWidth = 70\nScreenHeight = 40\nScreenInclination = 0\n"
    "ScreenPlayerX = 0\nScreenPlayerY = 0\nScreenPlayerZ = 0\n"
    "PlayfieldWidth = 1e400\nPlayfieldHeight = 2160\n",
])
def test_cabinet_rejects_missing_or_unsupported_profile(tmp_path, text):
    path = tmp_path / "profile.ini"
    path.write_text(text)
    with pytest.raises(ValueError):
        auto_pov.cabinet(path)


def test_apply_saves_original_pov_and_revert_restores_it(tmp_path, data, table, profile, monkeypatch):
    ini = table.with_suffix(".ini")
    ini.write_bytes((
        "\ufeff[Player]\r\nScreenWidth = 40\r\nCabinetAutofitMode = 2\r\nKeep = yes\r\n"
        "[TableOverride]\r\nViewCabMode = 0\r\nViewCabScaleX = 0.9\r\n"
        "[Other]\r\nValue = 1\r\n").encode("utf-8"))
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    summary = auto_pov.apply(data, table, profile, vpxtool)
    text = ini.read_text(encoding="utf-8-sig")
    assert "ScreenWidth = 70.0" in text
    assert "CabinetAutofitMode = 0" in text
    assert "Keep = yes" in text
    assert "ViewCabScaleX = 1.2" in text
    assert "Value = 1" in text
    assert ini.read_bytes().startswith(b"\xef\xbb\xbf") and b"\r\n" in ini.read_bytes()
    assert auto_pov.has_backup(data, table)
    backup = json.loads(Path(summary["backup"]).read_text(encoding="utf-8"))
    assert backup["before"]["Player"]["CabinetAutofitMode"] == "2"
    assert backup["before"]["TableOverride"]["ViewCabScaleX"] == "0.9"
    assert backup["before"]["TableOverride"]["ViewCabRotation"] is None

    # A second run keeps the oldest backup, not the already-fitted settings.
    second = dict(RESULT, ini=dict(RESULT["ini"], ViewCabScaleX="1.4"))
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: second)
    auto_pov.apply(data, table, profile, vpxtool)
    assert json.loads(Path(summary["backup"]).read_text(encoding="utf-8"))["before"] == backup["before"]

    auto_pov.revert(data, table)
    restored = ini.read_text(encoding="utf-8-sig")
    assert "ScreenWidth = 40" in restored
    assert "CabinetAutofitMode = 2" in restored
    assert "ViewCabMode = 0" in restored
    assert "ViewCabScaleX = 0.9" in restored
    assert "Keep = yes" in restored and "Value = 1" in restored
    assert "ViewCabRotation" not in restored
    assert not auto_pov.has_backup(data, table)


def test_revert_absent_ini_removes_file_and_preserves_new_settings(tmp_path, data, table, profile, monkeypatch):
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    auto_pov.apply(data, table, profile, vpxtool)
    ini = table.with_suffix(".ini")
    assert ini.is_file()
    assert "[TableOverride]" in ini.read_text(encoding="utf-8")
    auto_pov.revert(data, table)
    assert not ini.exists()

    auto_pov.apply(data, table, profile, vpxtool)
    auto_pov.revert(data, table)
    assert not ini.exists()


def test_revert_keeps_settings_added_after_apply(tmp_path, data, table, profile, monkeypatch):
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    auto_pov.apply(data, table, profile, vpxtool)
    ini = table.with_suffix(".ini")
    ini.write_text(ini.read_text(encoding="utf-8") + "\n[Custom]\nPlayerAdded = true\n", encoding="utf-8")
    auto_pov.revert(data, table)
    restored = ini.read_text(encoding="utf-8")
    assert "PlayerAdded = true" in restored
    assert "ViewCabMode" not in restored and "CabinetAutofitMode" not in restored


def test_warnings_keep_existing_pov_and_do_not_save_backup(tmp_path, data, table, profile, monkeypatch):
    ini = table.with_suffix(".ini")
    ini.write_text("[TableOverride]\nViewCabMode = 1\n")
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: dict(RESULT, warnings=["no geometry"]))
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    with pytest.raises(ValueError, match="no geometry"):
        auto_pov.apply(data, table, profile, vpxtool)
    assert ini.read_text() == "[TableOverride]\nViewCabMode = 1\n"
    assert not auto_pov.has_backup(data, table)


def test_apply_rejects_symlink_ini_and_revert_without_backup(tmp_path, data, table, profile, monkeypatch):
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    ini = table.with_suffix(".ini")
    ini.write_text("")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == ini)
    with pytest.raises(ValueError, match="non-regular"):
        auto_pov.apply(data, table, profile, tmp_path / "vpxtool.exe")
    monkeypatch.undo()
    with pytest.raises(ValueError, match="unreadable|does not match|backup"):
        auto_pov.revert(data, table)


def test_corrupt_existing_backup_blocks_apply(tmp_path, data, table, profile, monkeypatch):
    ini = table.with_suffix(".ini")
    ini.write_text("[TableOverride]\nViewCabMode = 1\n")
    backup = auto_pov._backup_path(data, table)
    backup.parent.mkdir(parents=True)
    backup.write_text("not json")
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    with pytest.raises(ValueError, match="unreadable"):
        auto_pov.apply(data, table, profile, vpxtool)
    assert ini.read_text() == "[TableOverride]\nViewCabMode = 1\n"


def test_solve_rejects_missing_inputs_and_reads_worker_reply(tmp_path, monkeypatch):
    table = tmp_path / "game.vpx"
    table.write_bytes(b"table")
    tool = tmp_path / "vpxtool.exe"
    tool.write_bytes(b"")
    with pytest.raises(ValueError, match="existing .vpx"):
        auto_pov.solve(tmp_path / "absent.vpx", tool, [1] * 8)
    with pytest.raises(ValueError, match="vpxtool.exe"):
        auto_pov.solve(table, tmp_path / "absent.exe", [1] * 8)

    def fake_run(args, timeout):
        reply = Path(args[-1])
        reply.write_text(json.dumps(RESULT), encoding="utf-8")
        return 0, "", ""
    monkeypatch.setattr(auto_pov, "_run_worker", fake_run)
    assert auto_pov.solve(table, tool, [70, 40, 6, 0, -35, 30, 3840, 2160])["ini"] == RESULT["ini"]


def test_find_vpxtool_prefers_configured_then_localappdata(tmp_path, monkeypatch):
    configured = tmp_path / "chosen" / "vpxtool.exe"
    configured.parent.mkdir()
    configured.write_bytes(b"")
    assert auto_pov.find_vpxtool({auto_pov.VPXTOOL_SETTING: str(configured)}) == configured
    assert auto_pov.find_vpxtool({}) is None or auto_pov.find_vpxtool({}).name.casefold() != "chosen"
    local = tmp_path / "local"
    candidate = local / "VPXTableTools" / "vpxtool-v1" / "vpxtool.exe"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(auto_pov.shutil, "which", lambda _: None)
    monkeypatch.setattr(auto_pov, "COMMON_VPXTOOL", tmp_path / "absent" / "vpxtool.exe")
    assert auto_pov.find_vpxtool({}) == candidate


def test_revert_all_restores_every_saved_table(tmp_path, data, profile, monkeypatch):
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    tables = []
    for name in ("one", "two"):
        table = tmp_path / f"{name}.vpx"
        table.write_bytes(b"table")
        table.with_suffix(".ini").write_text("[TableOverride]\nViewCabMode = 1\n")
        auto_pov.apply(data, table, profile, vpxtool)
        tables.append(table)
    restored = auto_pov.revert_all(data)
    assert sorted(restored) == sorted(str(table) for table in tables)
    for table in tables:
        assert table.with_suffix(".ini").read_text() == "[TableOverride]\nViewCabMode = 1\n"
        assert not auto_pov.has_backup(data, table)


def test_revert_preserves_user_comments_and_empty_sections_in_created_ini(
        tmp_path, data, table, profile, monkeypatch):
    monkeypatch.setattr(auto_pov, "solve", lambda *args, **kwargs: RESULT)
    vpxtool = tmp_path / "vpxtool.exe"
    vpxtool.write_bytes(b"")
    auto_pov.apply(data, table, profile, vpxtool)
    ini = table.with_suffix(".ini")
    ini.write_text(ini.read_text(encoding="utf-8") + "\n[Custom]\n; keep this note\n", encoding="utf-8")
    auto_pov.revert(data, table)
    assert ini.is_file()
    restored = ini.read_text(encoding="utf-8")
    assert "[Custom]" in restored and "; keep this note" in restored
    assert "ViewCabMode" not in restored and "CabinetAutofitMode" not in restored


def test_malformed_backup_is_rejected_and_revert_all_continues(tmp_path, data, table):
    backup = auto_pov._backup_path(data, table)
    backup.parent.mkdir(parents=True)
    backup.write_text(json.dumps({
        "table": str(table.resolve()), "ini": str(table.with_suffix(".ini")), "existed": True,
        "sections": {"Player": True, "TableOverride": False},
        "before": {"Player": "not-a-mapping", "TableOverride": {}},
    }), encoding="utf-8")
    with pytest.raises(ValueError):
        auto_pov.revert(data, table)
    assert auto_pov.revert_all(data) == []
    assert backup.is_file()


def test_save_preferences_failure_restores_saved_arguments(tmp_path, monkeypatch):
    from spike2_vpx.player import Player
    from spike2_vpx_setup import Setup
    setup = Setup(tmp_path / "data", log_to_file=False)
    setup.settings = {"vpx_arguments": "-old", "games": []}
    player = Player(setup)
    monkeypatch.setattr(setup, "save", lambda **_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        player.save_preferences("-new")
    assert setup.settings["vpx_arguments"] == "-old"


def test_malformed_saved_embedded_rect_is_dropped():
    assert "vpmu_embedded_rect" not in cabinet.saved_layout(
        {"cabinet_layout": {"lcd": "windowed", "vpmu_embedded_rect": {"rx": 0}}}, [])
