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

from spike2_vpx import add_table, cabinet, standalone, vpmu, vpmu_display
from spike2_vpx.player import Game, Player, game_from_row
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
    monkeypatch.setattr(setup, "vpx_executable", lambda vr=False: tmp_path / "player.exe")
    yield Player(setup)
    for handler in setup.log.handlers:
        handler.close()


def test_import_reads_selected_109_profile_and_rechecks_destination(tmp_path, monkeypatch, rom):
    player = Player(Setup(tmp_path, log_to_file=False))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr=False: tmp_path / "player.exe")
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: (10, 9, 0, 7092))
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
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: (10, 8, 1, 0))
    with pytest.raises(ValueError, match="VPX 10.9"):
        player.prepare_image(source)
    roaming = tmp_path / "roaming/VPinballX/10.9/VPinballX.ini"
    roaming.parent.mkdir(parents=True)
    roaming.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {tmp_path / 'first'}\n")
    assert player.import_home() == tmp_path / "first"


def test_ready_pad_vpmu_table_uses_controller_set(player, tmp_path, monkeypatch):
    from spike2_vpx import collection, vpmu_patch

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
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    game = Game("iron_maiden_le", "iron_118h.zip", imported_set="iron_118h", preferred_engine="vpmu")
    assert player.prepare_table(game, table, Mock()).vpmu_table == str(table)
    assert collection.identify(table, vpmu.catalog(), []).rom == "iron_118h"
    with pytest.raises(ValueError, match="pair it directly"):
        vpmu_patch.check_source(table)
    with pytest.raises(ValueError, match="requests iron_118h"):
        vpmu.table_set(table, game.title, "iron_117h")
    with pytest.raises(ValueError, match="requests iron_118h"):
        vpmu.table_set(table, "deadpool_le")
    for line in ("Set Controller", "Set vp", ".GameName", "Const PadVpmuSet"):
        assert not vpmu.script_set(script.replace(line, "'" + line))
    assert not vpmu.script_set(script + 'Const PadVpmuSet = "other"')
    table.with_suffix(".vbs").write_text('Const PadVpmuSet = "iron_118h"')
    with pytest.raises(ValueError, match="override"):
        player.prepare_table(game, table, Mock())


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
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    game = Game(known.title, "card.raw", preferred_engine="vpmu")
    assert vpmu.script_set(script) == known.name
    assert player.prepare_table(game, table, Mock()).vpmu_table == str(table)
    assert not (tmp_path / "PADSPIKE2.vbs").exists()
    with pytest.raises(ValueError, match="requests aiq_112h"):
        vpmu.table_set(table, "deadpool_le")
    assert vpmu.script_set(script.replace('GameName = "aiq_112h"', 'GameName = "other_set"')) == "other_set"
    assert not vpmu.script_set(script.replace('CreateObject("VPMU.Controller")', 'CreateObject("other.Controller")'))


def test_direct_vpmu_controller_uses_same_line_constant(player, tmp_path, monkeypatch):
    from spike2_vpx import collection

    known = vpmu.RomSet("test_123h", "test_game", "1.23.0", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {known.name: known})
    table = tmp_path / "table.vpx"
    table.touch()
    script = '''
Const cGameName = "TEST_123H", B2ScGameName = "local"
Set Controller = CreateObject("VPMU.Controller") : Controller.GameName = cGameName ' comment
'''.replace("\n", "\r\n")
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    game = Game(known.title, "card.raw", imported_set=known.name, preferred_engine="vpmu")
    assert vpmu.script_set(script) == known.name
    assert player.prepare_table(game, table, Mock()).vpmu_table == str(table)
    assert collection.identify(table, vpmu.catalog(), []).rom == known.name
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


def test_legacy_library_switches_without_losing_tables(player, tmp_path, rom):
    card = tmp_path / "card.raw"
    card.touch()
    game = game_from_row(dict(title=rom.title, image=str(card), table="old.vpx", favorite=True))
    assert not game.uses_vpmu
    game = player.update_game(game, preferred_engine="vpmu")
    assert not game.active_table
    table = tmp_path / "new.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text('Const cGameName = "dpool_116h"\nLoadVPMALT "", "spike2.vbs", 3.61')
    paired = player.prepare_table(game, table, Mock())
    player.save(paired)
    saved, = player.library()
    assert saved.active_table == str(table)
    assert saved.favorite
    assert player.update_game(saved, preferred_engine="unspike").active_table == "old.vpx"
    assert player.library()[0].vpmu_table == str(table)
    table.with_suffix(".vbs").write_text('Const cGameName = "other"\nLoadVPM "", "spike2.vbs", 3.61')
    with pytest.raises(ValueError, match="other"):
        player.prepare_table(game, table, Mock())


def test_import_renamed_set_does_not_retire_card(player, tmp_path, rom):
    player.save(Game(rom.title, "original.raw"))
    path = write_set(tmp_path / "renamed.zip")
    game, _ = player.prepare_image(path)
    assert game.uses_vpmu and game.imported_set == rom.name
    player.install_image(game)
    assert len(player.library()) == 2
    assert player.update_game(game, preferred_engine="unspike").uses_vpmu
    player.remove(game)
    assert path.is_file() and player.library()[0].image == "original.raw"


def test_add_table_review_checks_set_and_defers_save(player, tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "renamed.zip")
    table = tmp_path / "ready.vpx"
    table.touch()
    script = table.with_suffix(".vbs")
    script.write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr=False: tmp_path / "player.exe")
    runtime = Mock()
    monkeypatch.setattr(vpmu, "runtime", runtime)
    with pytest.raises(ValueError, match="Selected set"):
        add_table.review(player, source, table, add_table.READY, Mock(), "other")
    with pytest.raises(ValueError, match="catalog selection"):
        add_table.review(player, source, table, add_table.READY, Mock(), expected_game="Another game")
    with pytest.raises(ValueError, match="require VPMU"):
        add_table.review(player, source, table, add_table.UNSPIKE, Mock())
    plan = add_table.review(player, source, table, add_table.READY, Mock(), rom.name)
    assert plan.rom == rom.name and not player.library()
    assert runtime.call_args.args[2:] == (rom.name, table)
    assert (tmp_path / "vpmu/pinmame/roms" / (rom.name + ".zip")).is_file()
    saved = add_table.finish(player, plan, Mock())
    assert saved.active_table == str(table) and player.library() == [saved]
    second = add_table.review(player, source, table, add_table.READY, Mock())
    script.write_text("changed")
    with pytest.raises(ValueError, match="changed after review"):
        add_table.finish(player, second, Mock())
    assert player.library() == [saved]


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
        add_table.review(player, source, table, add_table.READY, Mock())
    assert conflict.read_bytes() == original
    assert not player.library()


def test_add_table_conversion_preserves_unspike(player, tmp_path, rom, monkeypatch):
    source, original, converted = [tmp_path / name for name in ("card.raw", "original.vpx", "copy.vpx")]
    for path in (source, original, converted):
        path.touch()
    old = Game(rom.title, str(source), table="prior.vpx", favorite=True)
    player.save(old)
    monkeypatch.setattr(player, "prepare_image", lambda *a, **kw: (Game(rom.title, str(source)), ""))
    monkeypatch.setattr(add_table, "check_player", lambda *_: tmp_path / "player.exe")
    monkeypatch.setattr(add_table.vpmu_patch, "check_source", Mock())
    convert = Mock(side_effect=[(rom.name, "check switches"), converted, converted])
    monkeypatch.setattr(add_table.vpmu_patch, "convert", convert)
    converted.with_suffix(".vbs").write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
    plan = add_table.review(player, source, original, add_table.CONVERT, Mock())
    assert "check switches" in plan.report and convert.call_args.kwargs["preview"]
    assert player.library() == [old]
    trial = add_table.finish(player, plan, Mock(), save=False)
    signatures = add_table.inputs(trial, converted)
    assert trial.uses_vpmu and player.library() == [old]
    converted.write_bytes(b"changed")
    with pytest.raises(ValueError, match="during test play"):
        add_table.save_trial(player, trial, old, signatures)
    assert player.library() == [old]
    saved = add_table.finish(player, plan, Mock())
    assert saved.table == old.table and saved.favorite and saved.vpmu_original == str(original)
    assert saved.active_table == str(converted)
    assert player.library() == [saved]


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
    import padvpx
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
        assert padvpx.vpx_ini_get([key], section=section, path=ini)[key] == expected
    assert original.read_bytes() == before and nvram.read_bytes() == b"test score"


def test_vpmu_launch_isolated_from_native_runtime(player, tmp_path, rom, monkeypatch):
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
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr: exe)
    monkeypatch.setattr("vpxsetup.vpx_is_bgfx", lambda exe: True)
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda exe: (10, 9, 0, 7092))
    monkeypatch.setattr("vpxsetup._is_amd64_pe", lambda exe: True)
    monkeypatch.setattr("native_session.configured_runtime", Mock(side_effect=AssertionError))
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: 'Const cGameName="dpool_116h"\n'
                        'LoadVPMALT "", "spike2.vbs", 3.61')
    ini = tmp_path / "VPX.ini"
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    monkeypatch.setattr("play_spike2._effective_bgfx_ini", lambda *_: ini)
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
        import padvpx
        assert padvpx.vpx_ini_get(["Enable"], section="Plugin.VPMU", path=Path(args[2]))["Enable"] == "1"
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
    old = table.with_suffix(".ini")
    old.write_bytes(b"custom ini")
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    with pytest.raises(ValueError, match="Confirm replacement"):
        vpmu_display.apply(changes)
    assert old.read_bytes() == b"custom ini"
    old.write_bytes(b"changed after review")
    with pytest.raises(ValueError, match="changed since review|requires Windows"):
        vpmu_display.apply(changes, replace_existing=True)
    assert old.read_bytes() == b"changed after review"
    assert not table.with_suffix(".nix").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive file sharing")
def test_vpmu_display_backup_and_idempotence(tmp_path):
    table = tmp_path / "table.vpx"
    table.touch()
    old = table.with_suffix(".ini")
    old.write_bytes(b"custom ini")
    layout = {"lcd": cabinet.WINDOWED_LCD}
    changes = vpmu_display.plan(table, "dpool_116h", layout, [])
    backups = vpmu_display.apply(changes, replace_existing=True)
    assert len(backups) == 1 and backups[0].read_bytes() == b"custom ini"
    assert not vpmu_display.plan(table, "dpool_116h", layout, [])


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
    with pytest.raises(ValueError, match="Confirm replacement"):
        vpmu_display.apply(changes)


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
@pytest.mark.parametrize("failing_call", [2, 3])
def test_vpmu_display_failed_write_restores_replaced_files(tmp_path, monkeypatch, failing_call):
    table = tmp_path / "table.vpx"
    table.touch()
    ini = table.with_suffix(".ini")
    ini.write_bytes(b"\xef\xbb\xbf[Player]\r\nVolume = 7\r\n\x00\xff")  # Not valid text
    changes = vpmu_display.plan(table, "dpool_116h", {"lcd": cabinet.WINDOWED_LCD}, [])
    assert [c.before is None for c in changes] == [False, True]
    before = ini.read_bytes()
    # Call 1 saves the backup, 2 writes the .ini, 3 writes the new .nix.
    fail_fsync_on(monkeypatch, failing_call)
    with pytest.raises(OSError, match="No space"):
        vpmu_display.apply(changes, replace_existing=True)
    assert ini.read_bytes() == before
    assert not table.with_suffix(".nix").exists()
    assert list(tmp_path.glob("*.spike2-backup-*")) == []
    monkeypatch.undo()
    assert len(vpmu_display.apply(changes, replace_existing=True)) == 1
    assert ini.read_bytes() == changes[0].after


@pytest.mark.skipif(not vpmu.BUILDER.exists(), reason="Build the native VPMU helper first")
def test_upstream_catalog_and_bad_card(tmp_path):
    assert vpmu.catalog()["dpool_116h"].title == "deadpool_le"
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


def test_patcher_staging_can_be_repeated(tmp_path, monkeypatch):
    import hashlib
    from tools.vpmu import stage_patcher

    revision = "test-revision"
    monkeypatch.setattr(stage_patcher, "REVISION", revision)
    entries = {
        f"vpmu-patcher-{revision}/LICENSE": b"license",
        f"vpmu-patcher-{revision}/vpmu_patcher/upstream/LICENSE": b"upstream license",
        f"vpmu-patcher-{revision}/vpmu_patcher/cli.py": b"cli",
        f"vpmu-patcher-{revision}/maps/godzilla_pro.shadow.json": b"{}",
    }
    archive_path = tmp_path / "patcher.zip"
    with ZipFile(archive_path, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    monkeypatch.setattr(stage_patcher, "DIGEST", hashlib.sha256(archive_path.read_bytes()).hexdigest())

    stage_patcher.stage(tmp_path, archive_path)
    stage_patcher.stage(tmp_path, archive_path)

    assert (tmp_path / "vpmu-patcher/vpmu_patcher/cli.py").read_bytes() == b"cli"


@pytest.mark.parametrize("member", ["maps/../../escape.txt", "vpmu_patcher/a\\..\\..\\escape.txt",
                                    "vpmu_patcher/C:evil.py", "maps//double.json"])
def test_patcher_staging_refuses_paths_outside_the_target(tmp_path, monkeypatch, member):
    import hashlib
    from tools.vpmu import stage_patcher

    monkeypatch.setattr(stage_patcher, "REVISION", "rev")
    archive_path = tmp_path / "patcher.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("vpmu-patcher-rev/LICENSE", b"license")
        archive.writestr(f"vpmu-patcher-rev/{member}", b"escaped")
    monkeypatch.setattr(stage_patcher, "DIGEST", hashlib.sha256(archive_path.read_bytes()).hexdigest())
    parent = tmp_path / "work" / "inner"
    parent.mkdir(parents=True)
    with pytest.raises(ValueError, match="Unsafe path"):
        stage_patcher.stage(parent, archive_path)
    assert not any(path.name in ("escape.txt", "double.json", "C:evil.py")
                   for path in tmp_path.rglob("*") if path != archive_path)


def test_direct_download_and_zip64_cache(tmp_path, player, rom, monkeypatch):
    monkeypatch.setattr("native_session.configured_runtime", lambda: None)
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


def test_bundled_map_requires_opt_in_and_rechecks_active_script(player, tmp_path, rom, monkeypatch):
    import padvpx
    from spike2_vpx import batch

    original = tmp_path / "original.vpx"
    original.touch()
    sidecar = original.with_suffix(".vbs")
    sidecar.write_text('Const myVersion = "1.0.2"')
    mapping = tmp_path / "demo.shadow.json"
    mapping.write_text("{}")
    info = dict(kind="shadow", game=rom.title, map=str(mapping), table={"name": "Demo 1.0.12"})
    fits = Mock(return_value=[("demo", info)])
    monkeypatch.setattr(padvpx, "fitting", fits)
    game = Game(rom.title, str(write_set(tmp_path / "game.zip")), imported_set=rom.name)
    monkeypatch.setattr(player, "prepare_image", lambda *a, **kw: (game, ""))
    monkeypatch.setattr(add_table, "check_player", lambda *_: tmp_path / "player.exe")
    convert = Mock(side_effect=ValueError("this table loads no PinMAME system script"))
    monkeypatch.setattr(add_table.vpmu_patch, "convert", convert)

    def review(options=add_table.Options()):
        return add_table.review(player, game.image, original, add_table.CONVERT, Mock(), options=options)

    with pytest.raises(add_table.MapAvailable, match="1.0.2.*1.0.12") as result:
        review()
    fits.assert_called_once_with(str(original), sidecar.read_text())
    entry = batch.Entry(original)
    entry.failed(result.value)
    assert entry.plan is None and "Games" in entry.detail
    with pytest.raises(ValueError, match="no PinMAME"):
        review(add_table.Options(mapping=mapping))
    fits.assert_called_once()
    options = add_table.Options(bundled=result.value.suggestion)
    for matches in ([], [("a", info), ("b", info)], [("a", dict(info, game="other"))],
                    [("a", dict(info, builds_on="other"))]):
        fits.return_value = matches
        with pytest.raises(ValueError, match="no longer matches"):
            review(options)
    fits.return_value = [("demo", info)]
    convert.side_effect = None
    convert.return_value = rom.name, "preview"
    plan = review(options)
    assert convert.call_args.kwargs["mapping"] == mapping
    assert plan.map_hash and "Experimental" in plan.report and not player.library()


def test_conversion_rejects_changed_map_and_preserves_old_pairing_on_interruption(player, tmp_path, rom, monkeypatch):
    source = tmp_path / "game.raw"
    original = tmp_path / "original.vpx"
    mapping = tmp_path / "custom.shadow.json"
    mapping.write_text("{}")
    source.touch()
    original.touch()
    old = Game(rom.title, str(source), table="old.vpx", original_table=str(original))
    player.save(old)
    monkeypatch.setattr(player, "prepare_image", lambda *a, **kw: (old, ""))
    monkeypatch.setattr(add_table, "check_player", lambda *_: tmp_path / "player.exe")
    convert = Mock(side_effect=[(rom.name, "preview"), OSError("interrupted")])
    monkeypatch.setattr(add_table.vpmu_patch, "convert", convert)
    plan = add_table.review(player, source, original, add_table.CONVERT, Mock(),
                            options=add_table.Options(mapping=mapping))
    mapping.write_text('{"changed":true}')
    with pytest.raises(ValueError, match="map changed"):
        add_table.finish(player, plan, Mock())
    convert.assert_called_once()
    mapping.write_text("{}")
    with pytest.raises(OSError, match="interrupted"):
        add_table.finish(player, plan, Mock())
    assert player.library() == [old]


def test_insufficient_space_preserves_source(tmp_path, rom, monkeypatch):
    source = write_set(tmp_path / "input.zip")
    before = source.read_bytes()
    monkeypatch.setattr(vpmu.shutil, "disk_usage", lambda _: Mock(free=0))
    with pytest.raises(ValueError, match="space"):
        vpmu.prepare(source, tmp_path / "cache", rom, rom.name, Mock(), {})
    assert source.read_bytes() == before and not list((tmp_path / "cache").iterdir())


def test_vpmu_only_card_can_be_imported_without_a_native_map(player, tmp_path, rom, monkeypatch):
    image = tmp_path / "card.raw"
    image.touch()
    monkeypatch.setattr(vpmu, "BUILDER", image)
    monkeypatch.setattr("native_session.configured_runtime", lambda: tmp_path)
    monkeypatch.setattr("native_card.identify_game", lambda *_: rom.title)
    monkeypatch.setattr("padvpx.maps", lambda: {})
    monkeypatch.setattr(vpmu, "build", lambda image, work, progress: write_set(work / "set.zip"))
    game, _ = player.prepare_image(image)
    assert game.vpmu_only and game.imported_set == rom.name
    assert Path(game.image) == tmp_path / "vpmu/pinmame/roms" / (rom.name + ".zip")


@pytest.mark.parametrize("version", [(10, 8, 1, 9999), (10, 9, 0, 7091), (10, 10, 0, 1), None])
def test_vpmu_rejects_incompatible_players(tmp_path, monkeypatch, version):
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: version)
    monkeypatch.setattr("vpxsetup._is_amd64_pe", lambda _: True)
    with pytest.raises(ValueError, match="10.9 BGFX"):
        vpmu.runtime(tmp_path / "VPinballX_BGFX64.exe", [])


@pytest.mark.parametrize("setting,supported,uses_vpmu", [
    (None, True, True), ("auto", True, True), ("unspike", True, False),
    (None, False, False), ("vpmu", False, False), ("vpmu", True, True),
])
def test_new_card_selection(player, tmp_path, rom, monkeypatch, setting, supported, uses_vpmu):
    image = tmp_path / "card.raw"
    image.touch()
    if setting:
        player.setup.settings["default_engine"] = setting
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "VPX.exe")
    monkeypatch.setattr("vpxsetup.native_player_supported", lambda _: supported)
    monkeypatch.setattr(vpmu, "BUILDER", image)
    monkeypatch.setattr("native_session.configured_runtime", lambda: tmp_path)
    monkeypatch.setattr("native_card.identify_game", lambda *_: rom.title)
    monkeypatch.setattr("padvpx.maps", lambda: {"test": {"game": rom.title}})
    assert player.inspect_image(image).uses_vpmu is uses_vpmu
    monkeypatch.setattr(vpmu, "catalog", lambda: {})
    if setting in (None, "auto"):
        assert not player.inspect_image(image).uses_vpmu


def test_card_without_unspike_uses_verified_builder_output(player, tmp_path, rom, monkeypatch):
    image = tmp_path / "card.raw"
    image.write_bytes(b"original")
    monkeypatch.setattr("native_session.configured_runtime", lambda: None)
    monkeypatch.setattr(vpmu, "BUILDER", image)
    build = Mock(side_effect=lambda image, work, progress: write_set(work / "set.zip"))
    monkeypatch.setattr(vpmu, "build", build)
    game, _ = player.prepare_image(image)
    assert game.uses_vpmu and game.title == rom.title and game.image_version == rom.version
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
    monkeypatch.setattr("native_session.configured_runtime", lambda: None)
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


def test_card_zip_keeps_native_path_without_vpmu(player, tmp_path, monkeypatch):
    path = tmp_path / "input.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("card.raw", b"test")
    game = Game("deadpool_le", "card.raw")
    monkeypatch.setattr(player, "import_archive", Mock(return_value=game))
    monkeypatch.setattr(vpmu, "catalog", Mock(side_effect=AssertionError))
    assert player.read_source(path)[0] == game

def test_canonical_patcher_uses_cache_and_keeps_companions(player, tmp_path, rom, monkeypatch):
    from spike2_vpx import vpmu_patch

    source = tmp_path / "clean.vpx"
    source.write_bytes(b"original")
    card = tmp_path / "card.raw"
    card.touch()
    builder = tmp_path / "builder.exe"
    builder.touch()
    monkeypatch.setattr(vpmu, "BUILDER", builder)
    build = Mock(side_effect=lambda image, work, progress: write_set(work / "built.zip"))
    monkeypatch.setattr(vpmu, "build", build)
    game = Game(rom.title, str(card), preferred_engine="vpmu", table="keep.vpx")
    monkeypatch.setattr("play_spike2.embedded_script", lambda path: "" if path == source else
                        'Const cGameName="dpool_116h"\nLoadVPMALT "", "spike2.vbs", 3.61')
    monkeypatch.setattr(vpmu_patch, "verify", lambda path: None)

    def invoke(path, option, output, flag, archive, *extra):
        assert (path, option, flag) == (source, "-o", "--rom")
        assert archive.is_file() and archive.name == rom.name + ".zip"
        assert not extra or extra == ("--map", mapping, "--set", rom.name)
        output.write_bytes(b"patched")
        output.with_suffix(".nix").write_text("display")
        return "upstream report"

    mapping = tmp_path / "trusted.shadow.json"
    mapping.write_text("{}")
    def preview(*args):
        args[-1].write_text(f'Const cGameName="{rom.name}"\nLoadVPMALT "", "spike2.vbs", 3.61')
        return "  ! untested"
    dry_run = Mock(side_effect=preview)
    monkeypatch.setattr(vpmu_patch, "invoke", dry_run)
    assert vpmu_patch.convert(player, game, source, Mock(), preview=True) == (rom.name, "  ! untested")
    dry_run.assert_called_once()
    assert dry_run.call_args.args[:-1] == (source, "--dry-run", "--rom",
                                           tmp_path / "vpmu/pinmame/roms" / (rom.name + ".zip"), "--script-out")
    assert not dry_run.call_args.args[-1].exists()
    assert not (tmp_path / "vpmu/tables").exists()
    monkeypatch.setattr(vpmu_patch, "invoke", invoke)
    first = vpmu_patch.convert(player, game, source, Mock())
    second = vpmu_patch.convert(player, game, source, Mock(), mapping)
    assert first != second and first.read_bytes() == second.read_bytes() == b"patched"
    assert first.with_suffix(".nix").read_text() == "display"
    assert (second.parent / "patcher.log").read_text().startswith("upstream report")
    assert source.read_bytes() == b"original" and game.table == "keep.vpx"
    build.assert_called_once()
    monkeypatch.setattr(vpmu_patch, "verify", Mock(side_effect=ValueError("bad integrity")))
    with pytest.raises(ValueError, match="bad integrity"):
        vpmu_patch.convert(player, game, source, Mock())
    assert len(list(first.parent.parent.iterdir())) == 2


def test_patcher_contract():
    from spike2_vpx import vpmu_patch
    import os

    if not vpmu_patch.PATCHER.exists() and not os.environ.get("SPIKE2_VPMU_PATCHER"):
        pytest.skip("Stage vpmu-patcher to exercise its API")
    help_text = vpmu_patch.invoke("--help")
    for flag in ("--map", "--set", "--rom", "--output", "--dry-run"):
        assert flag in help_text

