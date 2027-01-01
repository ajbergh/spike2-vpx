"""Synthetic ZIPs only. No game software or installed VPX is needed."""

import errno
from pathlib import Path
import os
import subprocess
import sys
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import add_table, advice, cabinet, platforms, standalone, vpmu, vpmu_display, vpx
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup


def write_set(path, program=b"test"):
    with ZipFile(path, "w") as archive:
        archive.writestr("game", program)
        archive.writestr("image.bin", b"assets")
        archive.writestr("boot/zImage", b"kernel")
    return path


@pytest.fixture
def rom(monkeypatch):
    item = vpmu.RomSet("dpool_116h", "deadpool_le", "1.16.0", {"game": (4, zlib.crc32(b"test"))})
    monkeypatch.setattr(vpmu, "catalog", lambda: {item.name: item})
    return item


@pytest.fixture
def player(tmp_path, monkeypatch):
    setup = Setup(tmp_path)
    home = tmp_path / "vpmu/pinmame"
    home.mkdir(parents=True)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    ini = tmp_path / "VPinballX.ini"
    ini.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {home}\n")
    monkeypatch.setattr(setup, "vpx_executable", lambda: tmp_path / "player.exe")
    yield Player(setup)
    for handler in setup.log.handlers:
        handler.close()


def test_import_reads_selected_109_profile_and_rechecks_destination(tmp_path, monkeypatch, rom):
    player = Player(Setup(tmp_path, log_to_file=False))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "player.exe")
    monkeypatch.setattr("spike2_vpx.vpx.vpx_file_version", lambda _: (10, 9, 0, 7092))
    stale = tmp_path / "old PinMAME"
    stale.mkdir()
    standalone.save_profile(tmp_path, player.setup.vpx_executable(), tmp_path / "absent.ini",
                            {"Plugin.PinMAME": {"PinMAMEPath": str(stale)}})
    prefs = tmp_path / "custom prefs"
    prefs.mkdir()
    player.setup.settings["vpx_arguments"] = '-PrefPath "custom prefs"'
    player.setup.save()
    source = write_set(tmp_path / "renamed.zip")
    ini = prefs / "VPinballX.ini"
    for name in ("first", "second"):
        home = tmp_path / name
        home.mkdir()
        ini.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {home}\n")
        game, _ = player.prepare_image(source)
        assert Path(game.image) == home / "roms" / (rom.name + ".zip")
        assert Path(game.image).read_bytes() == source.read_bytes()
    monkeypatch.setattr("spike2_vpx.vpx.vpx_file_version", lambda _: (10, 8, 1, 0))
    with pytest.raises(ValueError, match="VPX 10.9"):
        player.prepare_image(source)
    roaming = tmp_path / "roaming/VPinballX/10.9/VPinballX.ini"
    roaming.parent.mkdir(parents=True)
    roaming.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {tmp_path / 'first'}\n")
    assert player.import_home() == tmp_path / "first"


def test_ready_pad_vpmu_table_uses_controller_set(player, tmp_path, monkeypatch):
    known = vpmu.RomSet("iron_118h", "iron_maiden_le", "1.18.0", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {known.name: known})

    table = tmp_path / "converted.vpx"
    table.touch()
    script = """
Const cGameName = "local_scores"
Const PadVpmuSet = "IRON_118H"
Set Controller = PadVpmuController()  ' converted
Set vp = CreateObject("VPMU.Controller")
With vp
    .GameName = PadVpmuSet
End With
""".replace("\n", "\r\n")
    monkeypatch.setattr("spike2_vpx.vpx.embedded_script", lambda _: script)
    game = Game("iron_maiden_le", "iron_118h.zip", imported_set="iron_118h")
    assert player.prepare_table(game, table).vpmu_table == str(table)
    with pytest.raises(ValueError, match="requests iron_118h"):
        vpmu.table_set(table, game.title, "iron_117h")
    with pytest.raises(ValueError, match="requests iron_118h"):
        vpmu.table_set(table, "deadpool_le")
    for line in ("Set Controller", "Set vp", ".GameName", "Const PadVpmuSet"):
        assert not vpmu.script_set(script.replace(line, "'" + line))
    assert not vpmu.script_set(script + 'Const PadVpmuSet = "other"')
    table.with_suffix(".vbs").write_text('Const PadVpmuSet = "iron_118h"')
    with pytest.raises(ValueError, match="override"):
        player.prepare_table(game, table)


def test_direct_vpmu_controller_table_uses_game_name(player, tmp_path, monkeypatch):
    known = vpmu.RomSet("aiq_112h", "avengers_infinity_le", "1.12.0", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {known.name: known})
    table = tmp_path / "avengers.vpx"
    table.touch()
    script = '''
Const cGameName = "AvengersLE_0.0.5"
Sub AvVpmuStart
    Set AvVpmuReal = CreateObject("VPMU.Controller")
    AvVpmuReal.GameName = "aiq_112h"
End Sub
'''
    monkeypatch.setattr("spike2_vpx.vpx.embedded_script", lambda _: script)
    game = Game(known.title, "card.raw")
    assert vpmu.script_set(script) == known.name
    assert player.prepare_table(game, table).vpmu_table == str(table)
    assert not (tmp_path / "PADSPIKE2.vbs").exists()
    with pytest.raises(ValueError, match="requests aiq_112h"):
        vpmu.table_set(table, "deadpool_le")
    assert vpmu.script_set(script.replace('GameName = "aiq_112h"', 'GameName = "other_set"')) == "other_set"
    assert not vpmu.script_set(script.replace('CreateObject("VPMU.Controller")', 'CreateObject("other.Controller")'))


def test_direct_vpmu_controller_uses_same_line_constant(player, tmp_path, monkeypatch):
    known = vpmu.RomSet("test_123h", "test_game", "1.23.0", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {known.name: known})
    table = tmp_path / "table.vpx"
    table.touch()
    script = '''
Const cGameName = "TEST_123H", B2ScGameName = "local"
Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName ' comment
'''.replace("\n", "\r\n")
    monkeypatch.setattr("spike2_vpx.vpx.embedded_script", lambda _: script)
    game = Game(known.title, "card.raw", imported_set=known.name)
    assert vpmu.script_set(script) == known.name
    assert player.prepare_table(game, table).vpmu_table == str(table)
    with pytest.raises(ValueError, match="requests test_123h"):
        vpmu.table_set(table, known.title, "test_124h")


@pytest.mark.parametrize("script", [
    'Const cGameName = "test_123h"\n'
    '\' Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName',
    'Const cGameName = "test_123h"\n'
    'Set Controller = CreateObject("VPMU.Controller") : Other.GameName = cGameName',
    'Const cGameName = "test_123h"\nConst cGameName = "other"\n'
    'Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName',
    'Const cGameName = "test_123h" & "_other"\n'
    'Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName',
    'Const cGameName = "test_123h"\n'
    'Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName\n'
    'Controller.GameName = "other"',
    'Const cGameName = "test_123h"\n'
    'Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName\n'
    'Set Other = CreateObject("VPMU.Controller")',
])
def test_same_line_constant_rejects_ambiguous_scripts(script):
    assert not vpmu.script_set(script)


def test_legacy_library_row_pairs_without_losing_its_fields(player, tmp_path, rom):
    card = tmp_path / "card.raw"
    card.touch()
    player.setup.settings["games"] = [dict(title=rom.title, image=str(card), table="old.vpx",
                                           preferred_engine="unspike", favorite=True)]
    game, = player.library()
    assert not game.vpmu_table and game.favorite
    table = tmp_path / "new.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text('Const cGameName = "dpool_116h"\nLoadVPMALT "", "spike2.vbs", 3.61')
    paired = player.prepare_table(game, table)
    player.save(paired)
    saved, = player.library()
    assert saved.vpmu_table == str(table) and saved.favorite
    row, = player.setup._read_settings()["games"]
    assert (row["table"], row["preferred_engine"]) == ("old.vpx", "unspike")
    table.with_suffix(".vbs").write_text('Const cGameName = "other"\nLoadVPM "", "spike2.vbs", 3.61')
    with pytest.raises(ValueError, match="other"):
        player.prepare_table(game, table)


def test_import_renamed_set_does_not_retire_card(player, tmp_path, rom):
    player.save(Game(rom.title, "original.raw"))
    path = write_set(tmp_path / "renamed.zip")
    game, _ = player.prepare_image(path)
    assert game.imported_set == rom.name
    player.install_image(game)
    assert len(player.library()) == 2
    player.remove(game)
    assert path.is_file() and player.library()[0].image == "original.raw"


def test_add_table_review_checks_set_and_defers_save(player, tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "renamed.zip")
    table = tmp_path / "ready.vpx"
    table.touch()
    script = table.with_suffix(".vbs")
    script.write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
    runtime = Mock()
    monkeypatch.setattr(vpmu, "runtime", runtime)
    with pytest.raises(ValueError, match="Selected set"):
        add_table.review(player, source, table, Mock(), "other")
    with pytest.raises(ValueError, match="catalog selection"):
        add_table.review(player, source, table, Mock(), expected_game="Another game")
    plan = add_table.review(player, source, table, Mock(), rom.name)
    assert plan.rom == rom.name and not player.library()
    assert runtime.call_args.args[2:] == (rom.name, table)
    assert (tmp_path / "vpmu/pinmame/roms" / (rom.name + ".zip")).is_file()
    saved = add_table.finish(player, plan)
    assert saved.vpmu_table == str(table) and player.library() == [saved]
    second = add_table.review(player, source, table, Mock())
    script.write_text("changed")
    with pytest.raises(ValueError, match="changed after review"):
        add_table.finish(player, second)
    assert player.library() == [saved]


def test_add_table_review_accepts_same_card_alias(player, tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "renamed.zip")
    table = tmp_path / "sle.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text('Const cGameName="dpool_116s"\nLoadVPMALT "", "spike2.vbs", 3.61')
    monkeypatch.setattr(vpmu, "catalog", lambda: {rom.name: rom, "dpool_116s": rom})
    monkeypatch.setattr(vpmu, "runtime", Mock())
    plan = add_table.review(player, source, table, Mock(), "dpool_116s")
    assert vpmu.table_requested(table) == "dpool_116s"
    assert plan.rom == rom.name and plan.game.imported_set == rom.name
    assert Path(plan.game.image).is_file()


def test_add_table_replacement_keeps_favorite(player, tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "source.zip")
    old = Game(rom.title, str(source), imported_set=rom.name, vpmu_table="prior.vpx", favorite=True)
    player.save(old)
    table = tmp_path / "ready.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
    monkeypatch.setattr(add_table, "check_player", lambda *_: tmp_path / "player.exe")
    monkeypatch.setattr(player, "prepare_image",
                        lambda *a, **kw: (Game(rom.title, str(source), imported_set=rom.name), ""))
    plan = add_table.review(player, source, table, Mock())
    assert plan.existing == old and player.library() == [old]
    saved = add_table.finish(player, plan)
    assert saved.favorite and saved.vpmu_table == str(table) and player.library() == [saved]


def test_table_local_rom_uses_same_storage(tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "import.zip")
    local = tmp_path / "pinmame/roms"
    local.mkdir(parents=True)
    vpmu.link_local_set(source, local, rom)
    assert source.samefile(local / (rom.name + ".zip"))
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(Path, "hardlink_to", Mock(side_effect=OSError))
    with pytest.raises(ValueError, match="same drive"):
        vpmu.link_local_set(source, other, rom)
    assert not list(other.iterdir())


def test_add_table_blocks_invalid_local_rom(player, tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "source.zip")
    local = tmp_path / "pinmame/roms"
    local.mkdir(parents=True)
    conflict = write_set(local / (rom.name + ".zip"), b"wrong")
    original = conflict.read_bytes()
    table = tmp_path / "ready.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
    monkeypatch.setattr(add_table, "check_player", lambda *_: tmp_path / "player.exe")
    with pytest.raises(ValueError, match="Unknown"):
        add_table.review(player, source, table, Mock())
    assert conflict.read_bytes() == original
    assert not player.library()


def test_mismatch_and_corruption_fail_before_publish(tmp_path, rom):
    path = write_set(tmp_path / "wrong.zip", b"nope")
    with pytest.raises(ValueError, match="Unknown"):
        vpmu.inspect_set(path)
    write_set(path)
    with pytest.raises(ValueError, match="requires"):
        vpmu.inspect_set(path, "other")
    path.write_bytes(path.read_bytes().replace(b"test", b"nope"))
    with pytest.raises(ValueError, match="CRC"):
        vpmu.inspect_set(path)


def test_raw_build_cache_and_failed_rebuild(tmp_path, rom, monkeypatch):
    image = tmp_path / "card.raw"
    image.write_bytes(b"source")
    home = tmp_path / "cache"
    cache = {}
    build = Mock(side_effect=lambda image, work, progress: write_set(work / "set.zip"))
    monkeypatch.setattr(vpmu, "build", build)
    for _ in range(2):
        vpmu.prepare(image, home, rom, "", Mock(), cache)
    assert build.call_count == 1
    target = home / "roms" / "dpool_116h.zip"
    previous = target.read_bytes()
    image.write_bytes(b"changed")
    build.side_effect = lambda image, work, progress: write_set(work / "set.zip", b"wrong")
    with pytest.raises(ValueError, match="Unknown"):
        vpmu.prepare(image, home, rom, "", Mock(), cache)
    assert target.read_bytes() == previous
    assert image.read_bytes() == b"changed"
    assert not list(home.glob(".vpmu-*"))


@pytest.mark.parametrize("vr", [False, True])
def test_profile_isolation_across_vr_and_desktop(tmp_path, vr):
    exe = tmp_path / "VPinballX_BGFX64.exe"
    original = tmp_path / "cabinet.ini"
    original.write_text("[Player]\nPlayfieldDisplay = 2\nSoundDevice = 4\n"
                        "[Plugin.DOF]\nEnable = 1\n[Plugin.Spike2LCD]\nEnable = 1\n"
                        "[Plugin.VPMU]\nEnable = 1\n[ScoreView]\nScoreViewOutput = 2\n")
    before = original.read_bytes()
    home = tmp_path / "pinmame"
    nvram = home / "nvram/demo.nv"
    nvram.parent.mkdir(parents=True)
    nvram.write_bytes(b"test score")
    work = tmp_path / "session"
    work.mkdir()
    args = vpmu.launch_args(exe, ["-Ini", str(original)], original, work, home, vr)
    ini = Path(args[args.index("-Ini") + 1])
    assert ini.parent == work
    for section, key, expected in [("Player", "PlayfieldDisplay", "2"), ("Player", "SoundDevice", "4"),
                                   ("Plugin.DOF", "Enable", "1"), ("Plugin.Spike2LCD", "Enable", "0"),
                                   ("Plugin.VPMU", "Enable", "1"), ("Plugin.VPMU", "PinMAMEPath", str(home)),
                                   ("ScoreView", "ScoreViewOutput", "2"),
                                   ("PlayerVR", "AskToTurnOn", "0" if vr else "2")]:
        assert vpx.vpx_ini_get([key], section=section, path=ini)[key] == expected
    assert original.read_bytes() == before and nvram.read_bytes() == b"test score"


def test_vpmu_launch_uses_private_profile(player, tmp_path, rom, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    exe = tmp_path / "VPX.exe"
    exe.touch()
    table = tmp_path / "table.vpx"
    table.touch()
    source = write_set(tmp_path / "import.zip")
    game = Game(rom.title, str(source), imported_set=rom.name, vpmu_table=str(table))
    player.save(game)
    player.setup.settings["cabinet_layout"] = {"lcd": cabinet.WINDOWED_LCD}
    player.setup.save()
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: exe)
    monkeypatch.setattr(vpx, "vpx_is_bgfx", lambda exe: True)
    monkeypatch.setattr(vpx, "vpx_file_version", lambda exe: (10, 9, 0, 7092))
    monkeypatch.setattr(vpx, "_is_amd64_pe", lambda exe: True)
    monkeypatch.setattr(vpx, "monitors", lambda: [])
    monkeypatch.setattr(vpx, "embedded_script", lambda _: 'Const cGameName="dpool_116h"\n'
                        'LoadVPMALT "", "spike2.vbs", 3.61')
    ini = tmp_path / "VPX.ini"
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    monkeypatch.setattr(vpx, "effective_ini", lambda *_: ini)
    with pytest.raises(ValueError, match="Install VPMU"):
        player.play(game, Mock(), vr=False, vpx_arguments="")
    plugin = tmp_path / "plugins" / "vpmu"
    plugin.mkdir(parents=True)
    for name in ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll"):
        (plugin / name).touch()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "spike2.vbs").touch()
    with pytest.raises(ValueError, match="Invalid Windows x64 VPMU plugin configuration"):
        player.play(game, Mock(), vr=False, vpx_arguments="")
    (plugin / "plugin.cfg").write_text('[configuration]\nid="VPMU"\nversion="1.2.8"\n'
                                       '[libraries]\nwindows.x64="plugin-vpmu64.dll"')
    override = tmp_path / "spike2.vbs"
    override.write_bytes(b"custom")
    assert "differs" in player.preflight(game)[0]
    override.write_bytes(b"")
    assert not player.preflight(game)

    ini.write_text("[Plugin.VPMU]\nEnable = 0\n")

    def launch(args, cwd):
        assert vpx.vpx_ini_get(["Enable"], section="Plugin.VPMU", path=Path(args[2]))["Enable"] == "1"
        assert ini.read_text() == "[Plugin.VPMU]\nEnable = 0\n"
        assert args[0] == str(exe) and args[-2:] == ["-play", str(table)]
        assert "PinMAMEPath" in Path(args[2]).read_text()
        assert (player.setup.data / "vpmu/pinmame/roms/dpool_116h.zip").is_file()
        from contextlib import nullcontext
        return nullcontext(Mock(wait=lambda: 0))

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert player.play(game, Mock(), vr=False, vpx_arguments="") == 0
    assert "PinMAMEPath" not in ini.read_text()
    assert not (tmp_path / "pinmame").exists()
    assert player.library()[0].last_played
    assert "ScoreViewOutput = 2" in table.with_suffix(".ini").read_text()
    assert "Size: [1360, 768]" in table.with_suffix(".nix").read_text()


def test_vpmu_display_layouts_and_sets(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    monitor = {"n": 2, "x": -1920, "y": 0, "w": 1920, "h": 1080,
               "primary": False, "device": "DISPLAY2"}
    embedded = {"lcd": cabinet.WINDOWED_LCD,
                cabinet.EMBED_RECT: {"rx": 10, "ry": 20, "w": 860, "h": 1440}}
    ini, nix = vpmu_display.plan(table, "jpark_105e", embedded, [monitor])
    assert b"ScoreViewOutput = 2" in ini.after
    assert b"ScoreViewWidth = 860" in ini.after
    assert b"Size: [800, 480]" in nix.after
    region = {"lcd": "DISPLAY2", cabinet.LCD_RECT: {"rx": 40, "ry": 60, "w": 800, "h": 480}}
    ini, _ = vpmu_display.plan(table, "dpool_116h", region, [monitor], "Test [-1920, 0]")
    assert b"ScoreViewOutput = 1" in ini.after
    assert b"ScoreViewDisplay = Test [-1920, 0]" in ini.after
    assert b"ScoreViewWndX = 40" in ini.after
    fullscreen, _ = vpmu_display.plan(table, "dpool_116h", {"lcd": "DISPLAY2"}, [monitor],
                                      "Test [-1920, 0]")
    assert b"ScoreViewFullScreen = 1" in fullscreen.after
    assert b"ScoreViewWidth = 1920" in fullscreen.after
    with pytest.raises(ValueError, match="identify the selected LCD"):
        vpmu_display.plan(table, "dpool_116h", region, [monitor])
    with pytest.raises(ValueError, match="disconnected"):
        vpmu_display.plan(table, "dpool_116h", region, [])
    with pytest.raises(ValueError, match="not a supported SPIKE 2"):
        vpmu_display.plan(table, "gbust_117h", embedded, [monitor])


def test_vpmu_playfield_size_uses_vpx_window_and_fullscreen():
    screen = {"w": 3440, "h": 1440}
    assert vpmu_display.playfield_size({}, screen) == (3440, 1440)
    assert vpmu_display.playfield_size({"PlayfieldWidth": "1280", "PlayfieldHeight": "720"}, screen) == (1280, 720)
    assert vpmu_display.playfield_size({"PlayfieldFullScreen": "1", "PlayfieldWidth": "600"}, screen) == (3440, 1440)
    assert vpmu_display.playfield_size({"PlayfieldWidth": "4000", "PlayfieldHeight": "2000"}, screen) == (2880, 1440)
    with pytest.raises(ValueError, match="Exclusive fullscreen"):
        vpmu_display.playfield_size({"PlayfieldFullScreen": "2"}, screen)
    with pytest.raises(ValueError, match="invalid"):
        vpmu_display.playfield_size({"PlayfieldWidth": "bad"}, screen)


@pytest.mark.parametrize("lcd", [(1360, 768), (800, 480)])
def test_vpmu_resize_preserves_aspect_and_stays_inside_playfield(lcd):
    rect = {"rx": 1000, "ry": 300, "w": 640, "h": 360}
    resized = vpmu_display.resize_embedded(rect, 9000, (3440, 1440), lcd)
    assert resized["rx"] == 1000 and resized["ry"] == 300
    assert resized["rx"] + resized["w"] <= 3440
    assert resized["ry"] + resized["h"] <= 1440
    assert abs(resized["h"] - resized["w"] * lcd[1] / lcd[0]) <= 0.5
    with pytest.raises(ValueError, match="minimum size"):
        vpmu_display.resize_embedded({**rect, "rx": 3430}, 500, (3440, 1440), lcd)


def test_vpmu_display_matches_physical_screen_to_sdl_coordinates(tmp_path, monkeypatch):
    exe = tmp_path / "player.exe"
    (tmp_path / "SDL364.dll").touch()
    result = Mock(returncode=0, stderr="", stdout='[{"name":"LCD","x":-1280,"y":0,"w":1280,"h":720,'
                  '"physical":{"x":-1920,"y":0,"w":1920,"h":1080}}]')
    monkeypatch.setattr(vpmu_display.subprocess, "run", lambda *args, **kwargs: result)
    monitor = {"x": -1920, "y": 0, "w": 1920, "h": 1080}
    assert vpmu_display.vpx_display(exe, monitor) == "LCD [-1280, 0]"
    result.stdout = "[]"
    with pytest.raises(ValueError, match="no unique VPX display match"):
        vpmu_display.vpx_display(exe, monitor)


def test_vpmu_display_skips_vr_and_other_platforms(player, tmp_path):
    game = Game("test", "", vpmu_table=str(tmp_path / "missing.vpx"), imported_set="gbust_117h")
    assert player.vpmu_display_plan(game, vr=False) == ()
    assert player.vpmu_display_plan(game, vr=True) == ()


def test_vpmu_display_requires_confirmation_and_detects_changes(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    old = table.with_suffix(".nix")
    old.write_bytes(b"custom nix")
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    with pytest.raises(ValueError, match="Confirm replacement"):
        vpmu_display.apply(changes)
    assert old.read_bytes() == b"custom nix"
    old.write_bytes(b"changed after review")
    with pytest.raises(ValueError, match="changed since review|requires Windows"):
        vpmu_display.apply(changes, replace_existing=True)
    assert old.read_bytes() == b"changed after review"
    assert not table.with_suffix(".ini").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_vpmu_display_edits_the_table_ini_in_place(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    ini = table.with_suffix(".ini")
    ini.write_bytes(b"\xef\xbb\xbf[TableOverride]\r\nViewCabMode = 2\r\nViewCabFOV = 40.5\r\n\r\n"
                    b"[scoreview]\r\nscoreviewwidth = 12\r\nScoreViewFSWidth = 500\r\n\r\n"
                    b"[Player]\r\nName = \xe9\r\n")
    layout = {"lcd": cabinet.WINDOWED_LCD}
    changes = vpmu_display.plan(table, "dpool_116h", layout, [])
    assert not any(change.replaces for change in changes)
    assert vpmu_display.apply(changes) == []
    written = ini.read_bytes()
    assert written.startswith(b"\xef\xbb\xbf[TableOverride]\r\nViewCabMode = 2\r\nViewCabFOV = 40.5\r\n\r\n")
    assert b"ScoreViewFSWidth = 500\r\n" in written and b"[Player]\r\nName = \xe9\r\n" in written
    assert b"ScoreViewWidth = 640\r\n" in written and b"scoreviewwidth = 12" not in written
    assert b"[Plugin.Nixie]\r\nEnable = 1\r\n" in written
    assert written.count(b"\n") == written.count(b"\r\n") and written.lower().count(b"[scoreview]") == 1
    assert not list(tmp_path.glob("*.spike2-backup-*"))
    assert not vpmu_display.plan(table, "dpool_116h", layout, [])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_vpmu_display_backs_up_only_a_nix_of_the_players_own(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    custom = table.with_suffix(".nix")
    custom.write_bytes(b"my layout")
    layout = {"lcd": cabinet.WINDOWED_LCD}
    changes = vpmu_display.plan(table, "dpool_116h", layout, [])
    with pytest.raises(ValueError, match="Confirm replacement"):
        vpmu_display.apply(changes)
    backups = vpmu_display.apply(changes, replace_existing=True)
    assert [backup.read_bytes() for backup in backups] == [b"my layout"]
    # The app's own .nix is rewritten for another ROM without a backup.
    assert vpmu_display.apply(vpmu_display.plan(table, "jpark_105e", layout, [])) == []


def test_vpmu_display_ignores_vpx_ini_reformatting_but_detects_layout_changes(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    layout = {"lcd": cabinet.WINDOWED_LCD,
              cabinet.EMBED_RECT: {"rx": 2275, "ry": 0, "w": 1165, "h": 658}}
    vpmu_display.apply(vpmu_display.plan(table, "dpool_116h", layout, []))
    ini = table.with_suffix(".ini")
    rewritten = (ini.read_text().replace("ScoreViewDisplay = \n", "")
                 + "\n[Player]\nPlayfieldWidth = 3440\n")
    ini.write_bytes(b"\xef\xbb\xbf" + rewritten.replace("\n", "\r\n").encode())
    before = ini.read_bytes()
    assert vpmu_display.plan(table, "dpool_116h", layout, []) == ()
    assert ini.read_bytes() == before
    ini.write_bytes(before.replace(b"ScoreViewWidth = 1165", b"ScoreViewWidth = 900"))
    changes = vpmu_display.plan(table, "dpool_116h", layout, [])
    assert len(changes) == 1 and changes[0].path == ini
    assert not changes[0].replaces


def test_vpmu_display_still_reviews_ambiguous_ini_and_changed_screen(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    screen = {"n": 2, "x": 1920, "y": 0, "w": 1920, "h": 1080,
              "primary": False, "device": "DISPLAY2"}
    layout = {"lcd": "DISPLAY2"}
    changes = vpmu_display.plan(table, "dpool_116h", layout, [screen], "LCD [1920, 0]")
    vpmu_display.apply(changes)
    ini = table.with_suffix(".ini")
    ini.write_bytes(ini.read_bytes().replace(b"LCD [1920, 0]", b"Other [1920, 0]"))
    assert len(vpmu_display.plan(table, "dpool_116h", layout, [screen], "LCD [1920, 0]")) == 1
    ini.write_bytes(changes[0].after + b"ScoreViewWidth = 100\n")
    assert len(vpmu_display.plan(table, "dpool_116h", layout, [screen], "LCD [1920, 0]")) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_vpmu_display_rejects_hardlinked_companion(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    original = tmp_path / "other.ini"
    original.write_bytes(b"shared settings")
    os.link(original, table.with_suffix(".ini"))
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    with pytest.raises(ValueError, match="hard-linked"):
        vpmu_display.apply(changes, replace_existing=True)
    assert original.read_bytes() == b"shared settings"


def fail_fsync_on(monkeypatch, call):
    real, seen = os.fsync, []

    def fsync(fd):
        seen.append(fd)
        if len(seen) == call:
            raise OSError(errno.ENOSPC, "No space left on device")
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)


def test_vpmu_display_failed_write_removes_every_new_file(tmp_path, monkeypatch):
    table = tmp_path / "table.vpx"
    table.touch()
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    assert [c.before for c in changes] == [None, None]
    fail_fsync_on(monkeypatch, 2)  # The .ini is complete. The .nix then fails.
    with pytest.raises(OSError, match="No space"):
        vpmu_display.apply(changes)
    assert not table.with_suffix(".ini").exists() and not table.with_suffix(".nix").exists()
    monkeypatch.undo()
    vpmu_display.apply(changes)  # A retry after the failure succeeds.
    assert table.with_suffix(".nix").read_bytes() == changes[1].after


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
@pytest.mark.parametrize("failing_call", [1, 2])
def test_vpmu_display_failed_write_restores_replaced_files(tmp_path, monkeypatch, failing_call):
    table = tmp_path / "table.vpx"
    table.touch()
    ini = table.with_suffix(".ini")
    ini.write_bytes(b"\xef\xbb\xbf[Player]\r\nVolume = 7\r\n\x00\xff")  # Not valid text
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    assert [c.before is None for c in changes] == [False, True]
    before = ini.read_bytes()
    # Call 1 writes the .ini, call 2 the new .nix.
    fail_fsync_on(monkeypatch, failing_call)
    with pytest.raises(OSError, match="No space"):
        vpmu_display.apply(changes, replace_existing=True)
    assert ini.read_bytes() == before
    assert not table.with_suffix(".nix").exists()
    assert list(tmp_path.glob("*.spike2-backup-*")) == []
    monkeypatch.undo()
    assert vpmu_display.apply(changes) == []
    assert ini.read_bytes() == changes[0].after


@pytest.mark.skipif(not vpmu.BUILDER.exists(), reason="Build the native VPMU helper first")
def test_upstream_catalog_and_bad_card(tmp_path):
    catalog = vpmu.catalog()
    assert catalog["dpool_116h"].title == "deadpool_le"
    assert catalog["bm66_114s"] is catalog["bm66_114h"]
    path = tmp_path / "renamed.raw"
    path.write_bytes(bytes(512))
    with pytest.raises(ValueError, match="could not build"):
        vpmu.build(path, tmp_path, Mock())
    assert path.read_bytes() == bytes(512)


def test_catalog_rejects_empty_set_title(monkeypatch):
    result = Mock(returncode=0, stdout="set\tcustom\tfolder\t \nrom\tgame\t4\t1\n", stderr="")
    monkeypatch.setattr(vpmu.subprocess, "run", Mock(return_value=result))
    vpmu._catalog.cache_clear()
    try:
        with pytest.raises(ValueError, match="Unexpected VPMU catalog format"):
            vpmu._catalog("builder", 0)
    finally:
        vpmu._catalog.cache_clear()


def test_same_card_alias_uses_parent_roms_and_matches_once(monkeypatch, tmp_path):
    result = Mock(returncode=0, stdout=(
        f"set\tsame_100\tfolder\tSame 1.0.0\nrom\tgame\t4\t{zlib.crc32(b'data')}\n"
        "alias\tsame_100s\tsame_100\tSame SLE 1.0.0\n"), stderr="")
    monkeypatch.setattr(vpmu.subprocess, "run", Mock(return_value=result))
    vpmu._catalog.cache_clear()
    try:
        catalog = vpmu._catalog("builder", 0)
        alias = catalog["same_100s"]
        assert alias is catalog["same_100"] and alias.name == "same_100"
        monkeypatch.setattr(vpmu, "catalog", lambda: catalog)
        monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "builder")
        source = tmp_path / "card.zip"
        with ZipFile(source, "w") as archive:
            archive.writestr("game", b"data")
            archive.writestr("image.bin", b"img")
            archive.writestr("boot/zImage", b"kernel")
        assert vpmu.inspect_set(source) == catalog["same_100"]
        assert vpmu.check_script('Const cGameName = "same_100s"\nLoadVPMALT "", "spike2.vbs", 3.61',
                                 alias.title, alias.name) == alias
    finally:
        vpmu._catalog.cache_clear()


def test_direct_download_and_zip64_cache(tmp_path, player, rom, monkeypatch):
    source = tmp_path / "download.sdcard.raw.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("demo.sdcard.raw", b"synthetic card")
    before = source.read_bytes()
    def build(inputs, output, progress):
        assert inputs == [source]
        target = output / "built.zip"
        with ZipFile(target, "w") as archive:
            for name, content in (("game", b"test"), ("boot/zImage", b"k"), ("image.bin", b"img")):
                with archive.open(name, "w", force_zip64=True) as member:
                    member.write(content)
        return target
    build = Mock(side_effect=build)
    monkeypatch.setattr(vpmu, "run_builder", build)
    game = player.prepare_download(source, Mock())
    assert game.imported_set == rom.name and vpmu.inspect_set(Path(game.image)) == rom
    assert player.prepare_vpmu_rom(game, tmp_path / "vpmu/pinmame", Mock()) == rom
    assert player.prepare_download(source, Mock()) == game
    build.assert_called_once()
    assert source.read_bytes() == before


def test_insufficient_space_preserves_source(tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "input.zip")
    before = source.read_bytes()
    monkeypatch.setattr(vpmu.shutil, "disk_usage", lambda _: Mock(free=0))
    with pytest.raises(ValueError, match="space"):
        vpmu.prepare(source, tmp_path / "cache", rom, rom.name, Mock(), {})
    assert source.read_bytes() == before and not list((tmp_path / "cache").iterdir())


@pytest.mark.parametrize("version", [(10, 8, 1, 9999), (10, 9, 0, 7091), (10, 10, 0, 1), None])
def test_vpmu_rejects_incompatible_players(tmp_path, monkeypatch, version):
    monkeypatch.setattr("spike2_vpx.vpx.vpx_file_version", lambda _: version)
    monkeypatch.setattr("spike2_vpx.vpx._is_amd64_pe", lambda _: True)
    with pytest.raises(ValueError, match="10.9 BGFX"):
        vpmu.runtime(tmp_path / "VPinballX_BGFX64.exe", [])


def test_card_import_uses_verified_builder_output(player, tmp_path, rom, monkeypatch):
    image = tmp_path / "card.raw"
    image.write_bytes(b"original")
    monkeypatch.setattr(vpmu, "BUILDER", image)
    build = Mock(side_effect=lambda image, work, progress: write_set(work / "set.zip"))
    monkeypatch.setattr(vpmu, "build", build)
    game, _ = player.prepare_image(image)
    assert (game.imported_set, game.title, game.image_version) == (rom.name, rom.title, rom.version)
    assert Path(game.image) == tmp_path / "vpmu/pinmame/roms" / (rom.name + ".zip") and image.read_bytes() == b"original"
    assert player.prepare_vpmu_rom(game, tmp_path / "vpmu/pinmame", Mock(), rom) == rom
    build.assert_called_once()


def test_card_zip_fallback_reports_progress_and_reuses_rom_without_raw(player, tmp_path, rom, monkeypatch):
    from spike2_vpx import collection
    source = tmp_path / "download.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("card_9_9_9.raw", b"original")
    builder = tmp_path / "builder.exe"
    builder.touch()
    monkeypatch.setattr(vpmu, "BUILDER", builder)
    def build(image, work, progress):
        progress("Reading card 42%", False)
        return write_set(work / "set.zip")
    build = Mock(side_effect=build)
    monkeypatch.setattr(vpmu, "build", build)
    events = Mock()
    game, _ = player.prepare_image(source, progress=events)
    events.assert_any_call("Building VPMU ROMs")
    events.assert_any_call("Reading card 42%")
    assert not list(tmp_path.rglob("*.raw"))
    assert game.image_version == rom.version
    player.setup.settings = player.setup._read_settings()
    assert collection.cached(game, player.setup.settings) == rom.name
    assert player.prepare_image(source)[0] == game
    home = tmp_path / "vpmu/pinmame"
    assert player.prepare_vpmu_rom(game, home, Mock(), rom) == rom
    build.assert_called_once()
    Path(game.image).write_bytes(b"new image")
    with pytest.raises(ValueError):
        player.prepare_image(source)
    assert build.call_count == 2


def test_card_zip_with_raw_image_is_extracted_without_the_catalog(player, tmp_path, monkeypatch):
    path = tmp_path / "input.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("card.raw", b"test")
    game = Game("deadpool_le", "card.raw")
    monkeypatch.setattr(player, "import_archive", Mock(return_value=game))
    monkeypatch.setattr(vpmu, "catalog", Mock(side_effect=AssertionError))
    assert player.read_source(path)[0] == game


def test_table_that_wraps_its_own_vpmu_controller_names_the_set_from_a_constant():
    script = """Const cGameName = "aiq_112h"            ' the VPMU set
Const B2ScGameName = "local"
Class Translator
    Public R
    Public Property Let GameName(v) : R.GameName = v : End Property
End Class
Sub Start
    Set Real = CreateObject("VPMU.Controller")
    Real.GameName = cGameName
    Set b = CreateObject("B2S.Server")
End Sub
"""
    assert vpmu.script_set(script) == "aiq_112h"
    assert not vpmu.script_set(script.replace("Real.GameName = cGameName", "Real.GameName = PickSet()"))
    assert not vpmu.script_set(script.replace("Real.GameName = cGameName", "' Real.GameName = cGameName"))
    assert not vpmu.script_set(script + "Real.GameName = B2ScGameName\n")


@pytest.mark.parametrize("use", [
    'Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName\nFlexDMD.GameName = cTableName',
    'Set Controller = CreateObject("VPMU.Controller")\nController.GameName = cGameName\n'
    'With Controller\n    .GameName = cGameName\nEnd With',
    'Set Controller = CreateObject("VPMU.Controller")\nWith Controller\n    .GameName = "TEST_123H"\nEnd With\n'
    'With FlexDMD\n    .GameName = "Table: it\'s here"\nEnd With',
    'If VR Then\n  Set Controller = CreateObject("VPMU.Controller")\nElse\n'
    '  Set Controller = CreateObject("VPMU.Controller")\nEnd If\nController.GameName = cGameName \' set',
])
def test_only_the_vpmu_controllers_own_game_name_counts(use):
    assert vpmu.script_set('Const cGameName = "test_123h"\n' + use) == "test_123h"


def test_a_renamed_table_beside_the_missing_one_is_offered(player, tmp_path, monkeypatch):
    known = vpmu.RomSet("test_123h", "test_game", "1.23.0", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {known.name: known})
    newer = tmp_path / "table v1.32.vpx"
    script = 'Set c = CreateObject("VPMU.Controller")\nc.GameName = "%s"'
    monkeypatch.setattr("spike2_vpx.vpx.embedded_script",
                        lambda path: script % (known.name if "v1.3" in path.name else "other"))
    newer.touch()
    (tmp_path / "another game.vpx").touch()
    game = Game(known.title, "card.raw", vpmu_table=str(tmp_path / "table v1.22.vpx"), imported_set=known.name)
    assert player.replacement_table(game) == newer
    (tmp_path / "table v1.33.vpx").touch()
    assert player.replacement_table(game) is None


@pytest.mark.parametrize("key, script", [
    ("evildead_261030", 'Set Controller = CreateObject("VPMU.Controller")\nController.GameName = "evildead_261030"'),
    ("pulpf_104", 'Const cGameName = "pulpf_104"\nSet Controller = CreateObject("VPMU.Controller") : '
                  'Controller.GameName = cGameName'),
    ("whirltc_070", 'Const cGameName = "whirltc_070"\nFunction F() : Set F = CreateObject("VPMU.Controller") : '
                    'End Function\nLoadVPMALT "", "S11.VBS", 3.60'),
])
def test_tables_for_the_other_machines_vpmu_runs(tmp_path, key, script):
    table = tmp_path / "table.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(script)
    assert platforms.identify_script(script) == key
    assert vpmu.table_set(table, key, key).name == key
    if platforms.built_in_vpmu(key):
        assert not platforms.loader(key)
        with pytest.raises(ValueError, match="Add a game"):
            vpmu.build_machine([table], tmp_path / "out.zip", key, print)


def test_the_bundled_list_covers_every_platform():
    names, snapshot = platforms.data()
    found = {row["platform"] for row in snapshot["sets"].values()}
    assert found == set(names)
    assert {"godzilla_117", "evildead_261030", "totanr_0992"} <= set(snapshot["sets"])


SCREENS = [{"n": 1, "x": 0, "y": 0, "w": 3840, "h": 2160, "primary": True, "device": "DISPLAY1"},
           {"n": 2, "x": 3840, "y": 0, "w": 1920, "h": 1080, "primary": False, "device": "DISPLAY2",
            "display_number": 2},
           {"n": 3, "x": 5760, "y": 0, "w": 1366, "h": 768, "primary": False, "device": "DISPLAY3"}]


def test_backglass_screen_resolves_and_automatic_lcd_avoids_it():
    roles = cabinet.resolve({"backglass": "DISPLAY2"}, SCREENS)
    assert roles["backglass"]["n"] == 2 and roles["lcd"]["n"] == 3
    with pytest.raises(ValueError, match="disconnected"):
        cabinet.resolve({"backglass": "GONE"}, SCREENS)
    with pytest.raises(ValueError, match="cover the backglass"):
        cabinet.resolve({"backglass": "DISPLAY2", "lcd": "DISPLAY2"}, SCREENS)
    cabinet.resolve({"backglass": "DISPLAY2", "lcd": "DISPLAY2",
                     cabinet.LCD_RECT: {"rx": 0, "ry": 0, "w": 800, "h": 480}}, SCREENS)
    assert cabinet.saved_layout({"cabinet_layout": {"backglass": "disabled"}}, SCREENS) == {}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_backglass_res_is_written_and_taken_back(tmp_path, monkeypatch):
    monkeypatch.setattr(cabinet, "b2s_dirs", lambda: [])
    table = tmp_path / "table.vpx"
    table.touch()
    res, ini = table.with_suffix(".res"), table.with_suffix(".ini")
    layout = {"backglass": "DISPLAY2"}
    display = "B2S [3840, 0]"
    assert vpmu_display.backglass_plan(table, layout, SCREENS, display) == ()  # No .directb2s yet.
    table.with_suffix(".directb2s").touch()
    (tmp_path / "ScreenRes.txt").write_text("# V2\n3840\n2160\n800\n600\n1\n10\n10\n400\n100\n5\n6\n0\n")
    changes = vpmu_display.backglass_plan(table, layout, SCREENS, display)
    assert {change.path for change in changes} == {res, ini}
    vpmu_display.apply(changes)
    text = res.read_bytes().decode()
    assert text.startswith(cabinet.RES_MARK + "\r\n# V2\r\n")
    assert cabinet.parse_screenres(text) == ["3840", "2160", "1920", "1080", "@3840", "0", "0",
                                            "400", "100", "5", "6", "0"]
    override = ini.read_text(encoding="utf-8")
    assert override == ("[Backglass]\nBackglassOutput = 1\nBackglassFullScreen = 1\n"
                        "BackglassDisplay = B2S [3840, 0]\nBackglassWndX = 0\nBackglassWndY = 0\n"
                        "BackglassWidth = 1920\nBackglassHeight = 1080\n")
    assert vpmu_display.backglass_plan(table, layout, SCREENS, display) == ()
    removal = vpmu_display.backglass_plan(table, {}, SCREENS)
    assert {change.path for change in removal} == {res, ini}
    assert all(change.after is None and not change.replaces for change in removal)
    assert vpmu_display.apply(removal) == [] and not res.exists() and not ini.exists()
    # A .res an earlier release wrote is still this app's; anyone else's is left alone.
    res.write_text(cabinet.OLD_RES_MARKS[0] + "\n1\n")
    assert {change.path for change in vpmu_display.backglass_plan(table, layout, SCREENS, display)} == {res, ini}
    vpmu_display.apply(vpmu_display.backglass_plan(table, layout, SCREENS, display))
    res.write_text("3840\n")
    assert vpmu_display.backglass_plan(table, layout, SCREENS, display) == ()
    assert cabinet.parse_screenres(res.read_text()) == ["3840"]
    changes = vpmu_display.backglass_plan(table, {}, SCREENS)
    assert {change.path for change in changes} == {ini} and changes[0].after is None
    vpmu_display.apply(changes)
    assert res.read_text() == "3840\n" and not ini.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_spike2_backglass_override_merges_with_scoreview_and_is_taken_back(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    table.with_suffix(".directb2s").touch()
    ini = table.with_suffix(".ini")
    layout = {"lcd": cabinet.WINDOWED_LCD, "backglass": "DISPLAY2"}
    changes = vpmu_display.plan(
        table, "dpool_116h", layout, SCREENS,
        backglass_screen=SCREENS[1], backglass_display="B2S [3840, 0]")
    ini_change = next(change for change in changes if change.path == ini)
    assert b"ScoreViewOutput = 2" in ini_change.after
    assert b"BackglassOutput = 1" in ini_change.after
    assert b"BackglassDisplay = B2S [3840, 0]" in ini_change.after
    assert b"BackglassWidth = 1920" in ini_change.after
    vpmu_display.apply(changes)
    assert vpmu_display.plan(
        table, "dpool_116h", layout, SCREENS,
        backglass_screen=SCREENS[1], backglass_display="B2S [3840, 0]") == ()
    removal = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, SCREENS)
    assert len(removal) == 1 and removal[0].path == ini
    vpmu_display.apply(removal)
    text = ini.read_text(encoding="utf-8")
    assert "[Backglass]" not in text and "BackglassOutput" not in text
    assert "ScoreViewOutput = 2" in text and "[Plugin.Nixie]" in text
    assert vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, SCREENS) == ()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_table_backglass_override_preserves_other_table_settings(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    table.with_suffix(".directb2s").touch()
    ini = table.with_suffix(".ini")
    ini.write_bytes(b"\xef\xbb\xbf[TableOverride]\r\nViewCabMode = 2\r\n"
                    b"[Backglass]\r\nBackglassRotation = 90\r\nBackglassDisplay = User [-1, 0]\r\n")
    layout = {"backglass": "DISPLAY2"}
    changes = vpmu_display.backglass_plan(table, layout, SCREENS, "B2S [3840, 0]")
    table_change = next(change for change in changes if change.path == ini)
    assert table_change.before.startswith(b"\xef\xbb\xbf")
    assert b"BackglassRotation = 90\r\n" in table_change.after
    assert b"BackglassDisplay = B2S [3840, 0]\r\n" in table_change.after
    assert b"ViewCabMode = 2\r\n" in table_change.after
    assert table_change.after.count(b"[Backglass]") == 1
    vpmu_display.apply(changes)
    vpmu_display.apply(vpmu_display.backglass_plan(table, {}, SCREENS))
    text = ini.read_text(encoding="utf-8-sig")
    assert "ViewCabMode = 2" in text and "BackglassRotation = 90" in text
    assert "BackglassDisplay" not in text and "BackglassOutput" not in text


def test_player_backglass_plan_passes_vpx_display_override(player, tmp_path, monkeypatch, rom):
    table = tmp_path / "table.vpx"
    table.touch()
    table.with_suffix(".directb2s").touch()
    game = Game(rom.title, str(tmp_path / "rom.zip"), imported_set=rom.name, vpmu_table=str(table))
    monkeypatch.setattr(vpmu, "table_set", lambda *_: rom)
    monkeypatch.setattr(vpmu_display, "vpx_display",
                        lambda exe, screen: f"VPX Screen {screen['n']} [{screen['x']}, {screen['y']}]")
    layout = {"lcd": cabinet.WINDOWED_LCD, "backglass": cabinet.screen_key(SCREENS[2])}
    changes = player.vpmu_display_plan(game, vr=False, layout=layout, monitors=SCREENS)
    ini_change = next(change for change in changes if change.path == table.with_suffix(".ini"))
    text = ini_change.after.decode("utf-8")
    assert "BackglassDisplay = VPX Screen 3 [5760, 0]" in text
    assert "BackglassWidth = 1366" in text and "BackglassHeight = 768" in text
    assert any(change.path == table.with_suffix(".res") for change in changes)


def test_failed_update_restores_a_removed_res(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows exclusive file sharing")
    table = tmp_path / "table.vpx"
    table.touch()
    res = table.with_suffix(".res")
    res.write_text(cabinet.RES_MARK + "\n")
    before = res.read_bytes()
    changes = vpmu_display.backglass_plan(table, {}, SCREENS)
    real = Path.unlink

    def unlink(path, *args, **kwargs):
        real(path, *args, **kwargs)
        raise OSError("failed after removing")

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(OSError, match="failed after"):
        vpmu_display.apply(changes)
    assert res.read_bytes() == before


def test_a_missing_backglass_screen_only_stops_a_table_with_a_backglass(tmp_path, monkeypatch):
    monkeypatch.setattr(cabinet, "b2s_dirs", lambda: [])
    table = tmp_path / "table.vpx"
    table.touch()
    layout = {"backglass": "GONE"}
    assert vpmu_display.backglass_plan(table, layout, SCREENS) == ()
    assert vpmu_display.plan(table, "dpool_116h", {**layout, "lcd": cabinet.WINDOWED_LCD}, SCREENS)
    table.with_suffix(".directb2s").touch()
    with pytest.raises(ValueError, match="disconnected"):
        vpmu_display.backglass_plan(table, layout, SCREENS)


def test_profiles_from_an_earlier_release_drop_the_disabled_backglass(player):
    player.setup.settings["display_profiles"] = {"Cabinet": {"lcd": "DISPLAY2", "backglass": "disabled"}}
    assert player.profiles() == {"Cabinet": {"lcd": "DISPLAY2"}}
    cabinet.resolve(player.profiles()["Cabinet"], SCREENS)


def test_chosen_software_says_which_table_it_needs(tmp_path, rom):
    path = write_set(tmp_path / "renamed.zip")
    assert f"You need a VPMU table for {rom.name}." in advice.describe(path)
    card = tmp_path / f"{rom.title}-{rom.version.replace('.', '_')}.Release.8G.sdcard.raw"
    card.touch()
    assert advice.describe(card).startswith("From its name")
    assert not advice.describe(tmp_path / "missing.zip")
    assert not advice.describe(write_set(tmp_path / "wrong.zip", b"nope"))


def test_errors_say_where_the_fix_is():
    for message, action in (("VPMU CRC check failed for game.", "software"),
                            ("Choose a VPMU table for a set.", "table"),
                            ("Choose a .vpx file.", "logs"),
                            ("A VPMU file change was interrupted.", "setup")):
        text, found = advice.explain(ValueError(message))
        assert found == action and message in text


def test_add_table_checks_the_player_before_the_import(player, tmp_path, monkeypatch):
    table = tmp_path / "ready.vpx"
    table.touch()
    prepare = Mock()
    monkeypatch.setattr(player, "prepare_image", prepare)
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: None)
    with pytest.raises(ValueError, match="VPX & plugins"):
        add_table.review(player, tmp_path / "card.raw", table, Mock())
    prepare.assert_not_called()


def test_vpx_settings_changed_during_play_merge_back_without_launcher_overrides(tmp_path):
    source = tmp_path / "VPinballX.ini"
    source.write_text(
        "[Player]\nLFlipKey = 42\n\n[Plugin.VPMU]\nPinMAMEPath = old-home\n\n"
        "[Plugin.DOF]\nDOFPath = old-dof\n\n[PlayerVR]\nAskToTurnOn = 1\n",
        encoding="utf-8")
    staged = tmp_path / "staged.ini"
    staged.write_text(
        "[Player]\nLFlipKey = 42\n\n[Plugin.VPMU]\nPinMAMEPath = temporary-home\n\n"
        "[Plugin.DOF]\nDOFPath = temporary-dof\n\n[PlayerVR]\nAskToTurnOn = 2\n",
        encoding="utf-8")
    before = vpx.vpx_ini_values(staged)
    staged.write_text(
        "[Player]\nLFlipKey = 99\n\n[Plugin.VPMU]\nPinMAMEPath = temporary-home\n\n"
        "[Plugin.DOF]\nDOFPath = temporary-dof\n\n[PlayerVR]\nAskToTurnOn = 2\n\n"
        "[Controller]\nMapping.LeftFlipper = Joy1\n", encoding="utf-8")
    vpmu.save_launch_settings(source, staged, before)
    result = source.read_text(encoding="utf-8")
    assert "LFlipKey = 99" in result and "Mapping.LeftFlipper = Joy1" in result
    assert "PinMAMEPath = old-home" in result and "DOFPath = old-dof" in result
    assert "AskToTurnOn = 1" in result
