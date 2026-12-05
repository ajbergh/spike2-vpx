from base64 import b64decode, b64encode
import json
import os
from pathlib import Path
import stat
from subprocess import CompletedProcess, run
import sys
import time
from unittest.mock import Mock
import wave
from zipfile import ZipFile

import pytest

from spike2_vpx.player import Game, Player, supported_tables
from spike2_vpx_setup import Setup


@pytest.fixture
def player(tmp_path):
    setup = Setup(tmp_path)
    yield Player(setup)
    setup.log.handlers[0].close()


def test_catalog_lists_bundled_table_versions_for_supported_game_editions():
    rows = supported_tables()
    godzilla = next(row for row in rows if row.game == "Godzilla LE")
    assert godzilla.table == "Godzilla Limited Edition v2.6"
    assert godzilla.url.startswith("https://")
    assert {"Foo Fighters LE", "Foo Fighters Pro"} <= {row.game for row in rows}
    assert "Turtles LE" not in {row.game for row in rows}


def test_mandalorian_le_map_is_discoverable_and_generates_a_prepared_script():
    import padlaunch
    import padvpx
    import play_spike2
    import vpxshadow

    original = '\n'.join(('Option Explicit', "' The mandalorian Script",
                          'Const cGameName = "mandalorian"'))
    table = Path("The Mandalorian.vpx")
    matches = padvpx.fitting(table, original)
    assert [title for title, _ in matches] == ["mando_le"]
    title, info = padvpx.choose(matches, card="mando_le-1_45_0.Release.8G.sdcard.raw")
    assert title == padlaunch.game_for(title) == "mando_le"
    assert info["output"] == "The Mandalorian (PAD).vpx"
    row = next(row for row in supported_tables() if row.game == "Mando LE")
    assert row.table == "The Mandalorian (script v4.0)"
    assert row.url == "https://vpuniverse.com/files/file/16087-the-mandalorian/"

    script, _ = vpxshadow.patch(original, padlaunch.read_table_map(info["map"]))
    assert play_spike2.patched_script(script)
    assert play_spike2.read_title(table, script) == title
    assert 'SolCallback(sULFlipper) = "PadULFlip"' in script
    assert 'Sub PadLeftRampEnter_Hit : vpmTimer.PulseSw 1080 : End Sub' in script


def test_backglass_artwork_prefers_local_art_then_title_and_default(tmp_path):
    from spike2_vpx.player import artwork_paths

    override = str(tmp_path / "custom.png")
    custom, title, default = artwork_paths(Game("godzilla_le", "card.raw", artwork=override))
    assert custom == override
    for path, expected in ((title, "godzilla_le.png"), (default, "default.png")):
        assert path.name == expected
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert list(artwork_paths(Game("../outside", "card.raw"))) == [default]


def test_directb2s_preview_uses_only_the_matching_main_image(tmp_path):
    from spike2_vpx import backglass
    from spike2_vpx.player import BACKGLASS_ART

    table = tmp_path / "Godzilla (PAD).vpx"
    table.touch()
    unrelated = tmp_path / "Original.directb2s"
    unrelated.touch()
    assert backglass.preview_key(table) is None
    companion = table.with_suffix(".directb2s")
    png = (BACKGLASS_ART / "godzilla_le.png").read_bytes()
    encoded = b64encode(png).decode("ascii")
    companion.write_text(f'<DirectB2SData><Images><DMDImage Value="ignore"/>'
                         f'<BackglassImage Value="{encoded}"/></Images></DirectB2SData>')
    key = backglass.preview_key(table)
    assert backglass.thumbnail(key) == png
    companion.write_text('<DirectB2SData><Images><BackglassImage Value="bad!"/></Images></DirectB2SData>')
    changed = backglass.preview_key(table)
    assert changed != key
    assert backglass.thumbnail(changed) == b""


def test_directb2s_preview_rejects_xml_entities(tmp_path):
    from spike2_vpx import backglass

    table = tmp_path / "Table.vpx"
    table.with_suffix(".directb2s").write_text(
        '<!DOCTYPE DirectB2SData [<!ENTITY art "aGVsbG8=">]>'
        '<DirectB2SData><Images><BackglassImage Value="&art;"/></Images></DirectB2SData>')
    assert backglass.thumbnail(backglass.preview_key(table)) == b""


def test_image_title_comes_from_the_content_probe(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    image = tmp_path / "custom name.RAW"
    image.write_bytes(b"original")
    monkeypatch.setattr(module.padlaunch.padpath, "to_wsl_many",
                        lambda paths, distro: ["/rig", "/mnt/c/custom name.RAW"])
    player.setup.wsl = Mock(return_value=CompletedProcess([], 0, b'{"title":"godzilla_le"}', b""))
    assert player.inspect_image(image) == Game("godzilla_le", str(image))
    player.setup.wsl.assert_called_once_with("python3", "-B", "/rig/inspect_vpx_card.py",
                                             "/mnt/c/custom name.RAW", timeout=150)
    assert image.read_bytes() == b"original"


def test_rejects_prepared_table_for_another_edition(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    table = tmp_path / "Jaws (PAD).vpx"
    table.touch()
    monkeypatch.setattr(module.play_spike2, "embedded_script",
                        lambda _: 'Controller.GameName = "jaws_le"\nCreateObject("Spike2Vpx.Controller")')
    with pytest.raises(ValueError, match="prepared for jaws_le"):
        player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock())
    assert not player.library()


@pytest.mark.parametrize(("release", "expected"), [
    ("6.1.0", "deadpool_pro"),
    ("7.0.0", "deadpool_pro_v7"),
    ("7.0.1", "deadpool_pro_v701"),
    ("9.9.9", None),
])
def test_deadpool_table_release_selects_the_matching_map(release, expected):
    import padcontroller
    import padlaunch
    import padvpx
    import vpxshadow

    script = f'\' JP\'s Deadpool; jpsdeadpool\r\nConst myVersion = "{release}"\r\n'
    matches = padvpx.fitting("table.vpx", script)
    title, info = padvpx.choose(matches, title="deadpool_pro")
    assert title == expected
    if info:
        assert padlaunch.game_for(title) == "deadpool_pro"
        assert padcontroller.VpxMap(title).cabinet == padcontroller.VpxMap("deadpool_pro").cabinet
        prepared, _ = vpxshadow.patch(script, padlaunch.read_table_map(info["map"]))
        assert "bsHellHouse.InitSaucer HellHouse, 1051, 166, 20" in prepared
        assert "bslock.InitKick lock, 180, 3" in prepared
    if release in ("7.0.0", "7.0.1"):
        assert info["output"] == f"JP's Deadpool v{release.replace('.', '')} (PAD).vpx"
        assert any(row.table == f"JP's Deadpool {release}" for row in supported_tables())


def test_deadpool_color_rush_uses_its_own_map_and_preserves_nfozzy_setup():
    import padlaunch
    import padvpx
    import vpxshadow

    original = """' JP's Deadpool; jpsdeadpool
Const myVersion = "6.10"
Sub PuPFlasher3_Hit(): End Sub
Sub WireRampOff(): End Sub
Sub SolLFlipper(e): End Sub
Sub SolRFlipper(e): End Sub"""
    matches = padvpx.fitting("table.vpx", original)
    assert [title for title, _ in matches] == ["deadpool_pro_mod"]
    assert not padvpx.fitting("table.vpx", original.replace('"6.10"', '"9.9.9"'))
    title, info = padvpx.choose(matches, title="deadpool_pro")
    assert title == "deadpool_pro_mod"
    assert padlaunch.game_for(title) == "deadpool_pro"
    assert info["output"] == "Deadpool v610 nfozzy Color Rush (PAD).vpx"
    assert any(row.url == "https://vpuniverse.com/files/file/28212-deadpool-v610-nfozzy-color-rush/"
               for row in supported_tables())

    mapping = padlaunch.read_table_map(info["map"])
    script, _ = vpxshadow.patch(original, mapping)
    assert "bsHellHouse.InitSaucer HellHouse, 1051, 164, 40" in script
    assert "WireRampOff : bslock.AddBall Me" in script
    assert "WireRampOff : bsHellHouse.AddBall Me" in script
    assert 'SolCallback(sLLFlipper) = "PadLFlip"' in script
    left_flipper = script.split("Sub PadLFlip(e)", 1)[1].split("End Sub", 1)[0]
    assert left_flipper.index("FlipperActivate LeftFlipper, LFPress") < left_flipper.index("SolLFlipper e")

    script, _ = vpxshadow.patch(original.replace("Sub WireRampOff(): End Sub\n", ""), mapping)
    assert "bslock.AddBall Me" in script
    assert "WireRampOff" not in script


@pytest.mark.parametrize(("release", "title"), [
    ("7.0.0", "deadpool_pro_v7"), ("7.0.1", "deadpool_pro_v701"),
])
def test_prepared_deadpool_v7_requires_its_own_patch(player, tmp_path, monkeypatch, release, title):
    from spike2_vpx import player as module

    table = tmp_path / "Deadpool (PAD).vpx"
    table.touch()
    script = (f'Const myVersion = "{release}"\n'
              'Controller.GameName = "deadpool_pro"\nCreateObject("PAD.Controller")')
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: script)
    game = Game("deadpool_pro", "card.raw")
    with pytest.raises(ValueError, match="different release"):
        player.prepare_table(game, table, Mock())
    script = script.replace('"deadpool_pro"', f'"{title}"')
    assert player.prepare_table(game, table, Mock()).table == str(table)


def test_batman_multiplayer_start_pulses_without_changing_other_key_handlers():
    import padlaunch
    import padvpx
    import vpxshadow

    mapping = padlaunch.table_map("batman")
    script = """' b66_orig Daphishbowl and Mr H.
Const myVersion = "1.1.0"
Sub SceneMPSelect(keycode)
    Table1_KeyDown(StartGameKey)
End Sub
Sub tmrVPXMP_Timer()
    Table1_KeyDown(StartGameKey)
    Table1_KeyDown(StartGameKey)
End Sub
Sub OtherTimer()
    Table1_KeyDown(StartGameKey)
End Sub"""
    assert [title for title, _ in padvpx.fitting("table.vpx", script)] == ["batman"]
    assert padvpx.fitting("table.vpx", script.replace("1.1.0", "9.9.9")) == []
    lines = script.splitlines()
    vpxshadow.pulse_scripted_start(lines, mapping, [])
    assert lines.count("    vpmTimer.PulseSw 1036") == 2
    assert lines.count("    Table1_KeyDown(StartGameKey)") == 1


@pytest.mark.parametrize("existing_conversion", [False, True])
def test_conversion_publishes_beside_source_and_saves_pairing(player, tmp_path, monkeypatch,
                                                            existing_conversion):
    from spike2_vpx import player as module

    tables = tmp_path / "VPX tables"
    tables.mkdir()
    table = tables / "Original.vpx"
    table.write_bytes(b"original table")
    table.with_suffix(".ini").write_bytes(b"[Player]\n")
    table.with_suffix(".res").write_bytes(b"custom placement")
    backglass = tables / "Downloaded backglass.directb2s"
    backglass.write_bytes(b"backglass")
    base = tables / "Godzilla limited edition (PAD).vpx"
    if existing_conversion:
        base.write_bytes(b"earlier conversion")
        base.with_suffix(".directb2s").write_bytes(b"earlier backglass")
    patched = 'Controller.GameName = "godzilla_le"\nLoadVPM "01000000", "PADSPIKE2.vbs", 3.10'
    monkeypatch.setattr(module.play_spike2, "embedded_script",
                        lambda path: "Godzilla SEGA.VBS" if Path(path) == table else patched)
    monkeypatch.setattr(module.padlaunch, "win_python", lambda: sys.executable)

    def patcher(cmd, **kwargs):
        assert Path(cmd[2]) == table
        prepared = Path(cmd[3]) / base.name
        prepared.write_bytes(b"prepared")
        prepared.with_suffix(".script.vbs").write_text(patched)
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(module.padvpx.subprocess, "run", patcher)
    cabinet_res = Mock()
    monkeypatch.setattr(module.padvpx, "cabinet_res", cabinet_res)
    game = player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock())
    player.save(game)
    prepared = Path(game.table)
    expected = "Godzilla limited edition 2 (PAD).vpx" if existing_conversion else base.name
    assert prepared == tables / expected
    assert table.read_bytes() == b"original table"
    assert backglass.read_bytes() == prepared.with_suffix(".directb2s").read_bytes() == b"backglass"
    assert prepared.with_suffix(".ini").read_bytes() == b"[Player]\n"
    assert prepared.with_suffix(".res").read_bytes() == b"custom placement"
    assert prepared.with_suffix(".script.vbs").read_text() == patched
    assert json.loads(prepared.with_suffix(".patch.json").read_text()) == {
        "source": str(table), "title": "godzilla_le"}
    assert prepared.read_bytes() == b"prepared"
    assert prepared.with_name("PADSPIKE2.vbs").is_file()
    assert not list(tables.glob(".spike2-vpx-*"))
    cabinet_res.assert_called_once_with(str(prepared))
    if existing_conversion:
        assert base.read_bytes() == b"earlier conversion"
        assert base.with_suffix(".directb2s").read_bytes() == b"earlier backglass"
    reopened = Setup(tmp_path)
    try:
        assert Player(reopened).library() == [game]
        player.remove(game)
        assert player.library() == []
        assert Path(game.table).is_file()
    finally:
        reopened.log.handlers[0].close()


def test_failed_conversion_leaves_source_folder_intact(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    tables = tmp_path / "Tables"
    tables.mkdir()
    table = tables / "Original.vpx"
    table.write_bytes(b"original table")
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda path: "Godzilla SEGA.VBS")

    def fail_patch(path, *, outdir, **kwargs):
        (Path(outdir) / "PADSPIKE2.vbs").write_bytes(b"partial conversion")
        return 1

    monkeypatch.setattr(module.padvpx, "patch", fail_patch)
    with pytest.raises(RuntimeError, match="Table conversion failed"):
        player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock())
    assert list(tables.iterdir()) == [table]
    assert table.read_bytes() == b"original table"


def test_play_refuses_a_saved_image_replaced_with_another_title(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    player.setup.vpx_executable = Mock(return_value=tmp_path / "VPinballX64.exe")
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    monkeypatch.setattr(module.play_spike2, "check_controller", Mock())
    player.inspect_image = Mock(return_value=Game("jaws_le", "card.raw"))
    launch = Mock()
    monkeypatch.setattr(module.padlaunch, "Launch", launch)
    with pytest.raises(ValueError, match="different title"):
        player.play(Game("godzilla_le", "card.raw", "table.vpx"), Mock())
    launch.assert_not_called()


def test_play_in_vr_refuses_plainly_when_vr_is_unavailable(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    player.setup.settings["vr"] = True
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    why = "the reason Setup gave"
    player.setup.vr_status = Mock(return_value=("", why))
    launch = Mock()
    monkeypatch.setattr(module.padlaunch, "Launch", launch)
    with pytest.raises(ValueError, match=why):                 # the player is told why
        player.play(Game("godzilla_le", "card.raw", "table.vpx"), Mock())
    launch.assert_not_called()


def play_through(player, tmp_path, monkeypatch, vr, vr_status):
    """Play a game with Enable VR set to *vr* until the launch: what
    play_spike2.play and prepare_in_place were given."""
    from spike2_vpx import player as module

    image, table = tmp_path / "card.raw", tmp_path / "Godzilla (PAD).vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), str(table))
    player.setup.settings["vr"] = vr
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.setup.vr_status = vr_status
    player.setup.vpx_executable = lambda vr=False: tmp_path / ("VPinballX_GL64.exe" if vr else "VPinballX64.exe")
    player.inspect_image = Mock(return_value=game)
    monkeypatch.setattr(module.padisplay, "monitors", lambda: [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "primary"}])
    monkeypatch.setattr(module.play_spike2, "check_controller", Mock())
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    prepare = Mock(return_value=[])
    monkeypatch.setattr(module.play_spike2, "prepare_in_place", prepare)
    monkeypatch.setattr(module.padlaunch, "Launch", Mock())
    def play(*args, progress, **kwargs):
        progress("Playing in Visual Pinball X", True)
        return 0

    launched = Mock(side_effect=play)
    monkeypatch.setattr(module.play_spike2, "play", launched)
    assert player.play(game, Mock()) == 0
    return launched, prepare


def test_play_in_vr_launches_the_vr_player_in_vr(player, tmp_path, monkeypatch):
    launched, prepare = play_through(player, tmp_path, monkeypatch, True, Mock(return_value=("SteamVR", "")))
    assert launched.call_args.args[1] == (tmp_path / "VPinballX_GL64.exe").resolve()
    assert launched.call_args.kwargs["vr"] is True
    assert prepare.call_args.args[3] is True                    # the backbox is fitted for VR


def test_desktop_play_never_waits_on_vr(player, tmp_path, monkeypatch):
    # A broken VR setup must not block play with Enable VR off.
    broken = Mock(side_effect=AssertionError("VR was checked for a desktop game"))
    launched, prepare = play_through(player, tmp_path, monkeypatch, False, broken)
    assert launched.call_args.args[1] == (tmp_path / "VPinballX64.exe").resolve()
    assert launched.call_args.kwargs["vr"] is False
    assert prepare.call_args.args[3] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows command-line parsing")
def test_desktop_play_reads_saved_vpx_arguments(player, tmp_path, monkeypatch):
    import padlaunch

    arguments = '-c1 "Cabinet A"'
    monkeypatch.setattr(padlaunch, "set_cache_on", Mock())
    player.save_preferences(100, True, arguments)
    reloaded = Player(Setup(player.setup.data))
    try:
        launched, _ = play_through(reloaded, tmp_path, monkeypatch, False, Mock())
        assert launched.call_args.kwargs["vpx_arguments"] == arguments
    finally:
        reloaded.setup.log.handlers[0].close()


def test_zip_import_extracts_one_verified_card_without_using_archive_paths(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("../../card.RAW", b"card")
        archive.writestr("readme.txt", b"instructions")
    original = source.read_bytes()

    def inspect(path):
        assert path.read_bytes() == b"card"
        return Game("godzilla_le", str(path))

    player.inspect_image = inspect
    monkeypatch.setattr(module.padlaunch, "cache_on", lambda: False)
    events = Mock()
    game, _ = player.prepare_image(source, progress=events)
    assert game.title == "godzilla_le"
    assert Path(game.image).parent == tmp_path / "images"
    assert Path(game.image).read_bytes() == b"card"
    assert list((tmp_path / "images").iterdir()) == [Path(game.image)]
    assert source.read_bytes() == original
    assert [call.args[1:] for call in events.call_args_list] == [(0, 4), (4, 4), ()]


def test_zip_import_rejects_ambiguous_images_and_cleans_failed_verification(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    monkeypatch.setattr(module.padlaunch, "cache_on", lambda: False)
    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("card1.raw", b"card")
        archive.writestr("card2.raw", b"card")
    with pytest.raises(ValueError, match="one non-empty"):
        player.import_archive(source)
    with ZipFile(source, "w") as archive:
        archive.writestr("card1.raw", b"card")
    player.inspect_image = Mock(side_effect=ValueError("Not a SPIKE 2 image"))
    with pytest.raises(ValueError, match="Not a SPIKE 2 image"):
        player.import_archive(source)
    assert not list((tmp_path / "images").iterdir())


def test_reimport_reuses_verified_image_and_reimports_if_missing_or_changed(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("godzilla_1_12_0.raw", b"first version")
    monkeypatch.setattr(module.padlaunch, "cache_on", lambda: False)
    identify = Mock(side_effect=lambda path: Game("godzilla_le", str(path)))
    monkeypatch.setattr(player, "inspect_image", identify)
    first, _ = player.prepare_image(source)
    player.save(first)

    # A fresh player uses the saved import record without extracting or inspecting again.
    player.setup.settings = json.loads(player.setup.settings_path.read_text(encoding="utf-8"))
    second, _ = player.prepare_image(source)
    player.save(second)
    assert second == first
    assert player.library() == [first]
    assert list((tmp_path / "images").iterdir()) == [Path(first.image)]
    identify.assert_called_once()

    Path(first.image).unlink()
    recovered, _ = player.prepare_image(source)
    assert Path(recovered.image).read_bytes() == b"first version"
    with ZipFile(source, "w") as archive:
        archive.writestr("godzilla_1_13_0.raw", b"new version")
    updated, _ = player.prepare_image(source)
    assert updated.image_version == "1.13.0"
    assert Path(updated.image).read_bytes() == b"new version"
    assert identify.call_count == 3


def test_zip_import_passes_only_the_member_to_the_local_runtime(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    source = tmp_path / "share" / "Stern image.zip"
    source.parent.mkdir()
    with ZipFile(source, "w") as archive:
        archive.writestr("folder/godzilla_1_12_0.RAW", b"card")
    local = Game("godzilla_le", r"\\wsl.localhost\SPIKE2-VPX\home\pad\card.raw")
    expected = Game("godzilla_le", "old.raw")

    def import_local(data, size, selected, *, progress):
        assert data.read() == b"card"
        assert size == 4
        assert selected == expected
        assert progress is events
        return local

    monkeypatch.setattr(module.padlaunch, "cache_on", lambda: True)
    monkeypatch.setattr(player, "import_local_card", import_local)
    events = Mock()
    game, _ = player.prepare_image(source, expected, progress=events)
    assert game.image == local.image
    assert game.image_version == "1.12.0"
    assert not (tmp_path / "images").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sparse cache files")
def test_zip_import_uses_the_installer_cache_and_preserves_sparse_image(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    cache = tmp_path / "Selected cache"
    (tmp_path / "storage.ini").write_text(f"[Storage]\ncache = {cache}\n", encoding="utf-8")
    monkeypatch.setattr(module, "APP", tmp_path)
    monkeypatch.setattr(module.padlaunch, "cache_on", lambda: True)
    source = tmp_path / "Stern image.zip"
    block = 128 * 1024
    with ZipFile(source, "w") as archive:
        archive.writestr("card.raw", b"x" * block + b"y" * block + bytes(block))

    def inspect(image):
        assert image.read_bytes()[block] == ord("y")
        return Game("godzilla_le", str(image))

    monkeypatch.setattr(player, "inspect_image", inspect)
    monkeypatch.setattr(module.cardcopy, "unused_ranges", lambda _: [(block, 2 * block)])
    game, _ = player.prepare_image(source)
    image = Path(game.image)
    assert image.parent == cache / "SPIKE2-VPX-cardcache" / "imports"
    assert image.name.startswith("godzilla_le-")
    assert list(image.parent.iterdir()) == [image]
    assert image.stat().st_file_attributes & stat.FILE_ATTRIBUTE_SPARSE_FILE
    assert image.read_bytes() == b"x" * block + bytes(2 * block)


def test_cabinet_uses_device_identity_and_preflights_backglass(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module
    from spike2_vpx import cabinet

    screens = [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "play"},
        {"n": 2, "x": -1280, "y": 0, "w": 1280, "h": 720, "primary": False, "device": "lcd"},
        {"n": 3, "x": 0, "y": -720, "w": 1280, "h": 720, "primary": False, "device": "glass",
         "display_number": 4},
    ]
    assert cabinet.screen_name({"n": 2, "display_number": 3}) == "Screen 2 (Windows 3)"
    assert cabinet.screen_name({"n": 1, "display_number": 1}) == "Screen 1"
    image, table = tmp_path / "card.raw", tmp_path / "Godzilla (PAD).vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), str(table))
    kit_save = Mock()
    monkeypatch.setattr(module.padlaunch, "kit_save", kit_save)
    monkeypatch.setattr(module.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(module.padisplay, "monitors", lambda: screens)
    monkeypatch.setattr(cabinet, "backglass_available", lambda: True)
    layout = {"playfield": "play", "backglass": "glass", "lcd": "lcd"}
    player.save_layout(layout, screens)
    assert kit_save.call_args.args[0]["player"] == {"monitor": 1}
    assert "x=0 y=720 w=1280 h=720" in (tmp_path / "rig-board" / "display.conf").read_text()
    assert "Attach a .directb2s" in player.preflight(game)[0]
    source = tmp_path / "original.directb2s"
    source.write_text("<DirectB2SData/>")
    companion = player.attach_backglass(game, source)
    assert companion.name == "Godzilla (PAD).directb2s"
    with pytest.raises(ValueError, match="already exists"):
        player.attach_backglass(game, source)
    assert not player.preflight(game)
    cabinet.apply(tmp_path / "rig-board", cabinet.resolve(layout, screens), screens, table)
    assert cabinet.padcabinet.parse_screenres(table.with_suffix(".res").read_text())[4] == "4"
    table.with_suffix(".res").write_text("custom")
    assert "custom .res" in player.preflight(game)[0]
    cabinet.apply(tmp_path / "rig-board", cabinet.resolve(layout, screens), screens, table)
    assert table.with_suffix(".res").read_text() == "custom"
    screens[1]["n"], screens[2]["n"] = 3, 2
    assert cabinet.resolve(layout, screens)["lcd"]["n"] == 3
    disabled = {**layout, "backglass": cabinet.DISABLED_B2S}
    assert "backglass" not in cabinet.resolve(disabled, screens)
    assert cabinet.saved_layout({"cabinet_layout": disabled}, screens)["backglass"] == cabinet.DISABLED_B2S
    with pytest.raises(ValueError, match="different screen"):
        cabinet.resolve({"lcd": "play", "playfield": "play"}, screens)
    screens.pop()
    with pytest.raises(ValueError, match="backglass screen is disconnected"):
        player.preflight(game)


@pytest.mark.parametrize("selector", ["4", "=3", "@1920", r"\\.\DISPLAY4"])
def test_import_screenres_uses_backglass_origin_and_offsets(tmp_path, selector):
    from spike2_vpx import cabinet

    screens = [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "display_number": 1},
        {"n": 2, "x": -1024, "y": -150, "w": 1024, "h": 768, "device": "dmd"},
        {"n": 3, "x": 1920, "y": -100, "w": 1920, "h": 1080, "display_number": 4},
    ]
    path = tmp_path / "ScreenRes.txt"
    text = (f"# V2\n1920\n1080\n1920\n1080\n{selector}\n1.25%\n10\n"
            "# DMD width, height, X, Y, flip\n1024\n53.3333%\n-2968\n36\n0\n0\n0\n")
    path.write_text(text, encoding="utf-8-sig")
    assert cabinet.import_screenres(path, screens) == {
        "lcd": "dmd", "lcd_rect": {"rx": 0, "ry": 96, "w": 1024, "h": 576},
    }
    path.write_text(text.replace("-2968", "-2969"), encoding="utf-8")
    with pytest.raises(ValueError, match="does not fit"):
        cabinet.import_screenres(path, screens)
    path.write_text(text.replace("53.3333%", "0"), encoding="utf-8")
    with pytest.raises(ValueError, match="no explicit DMD size"):
        cabinet.import_screenres(path, screens)


@pytest.mark.parametrize("custom", [False, True])
def test_play_places_the_lcd_on_a_spare_display(player, tmp_path, monkeypatch, custom):
    from spike2_vpx import cabinet
    from spike2_vpx import player as module

    primary = {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "primary"}
    spare = {"n": 2, "x": -1024, "y": -150, "w": 1024, "h": 768, "primary": False, "device": "spare"}
    screens = [primary, spare]
    image, table = tmp_path / "card.raw", tmp_path / "Godzilla (PAD).vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), str(table))
    player.setup.vpx_executable = Mock(return_value=tmp_path / "VPinballX64.exe")
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.inspect_image = Mock(return_value=game)
    monkeypatch.setattr(module.padisplay, "monitors", lambda: screens)
    monkeypatch.setattr(module.play_spike2, "check_controller", Mock())
    monkeypatch.setattr(module.play_spike2.padcontroller.Rig, "board_run", Mock(return_value=None))
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    monkeypatch.setattr(module.padlaunch, "Launch", Mock())
    path = tmp_path / "rig-board" / "display.conf"
    if custom:
        rect = {"rx": 0, "ry": 96, "w": 1024, "h": 576}
        layout = {"lcd": "spare", cabinet.LCD_RECT: rect}
        monkeypatch.setattr(module.padlaunch, "kit_load", lambda: {})
        monkeypatch.setattr(module.padlaunch, "kit_save", Mock())
        with pytest.raises(ValueError, match="must fit"):
            player.save_layout({**layout, cabinet.LCD_RECT: {**rect, "ry": 200}}, screens)
        player.save_layout(layout, screens, "Cabinet")
        assert player.layout(screens) == player.profiles()["Cabinet"] == layout
        assert "x=0 y=96 w=1024 h=576 fs=0" in path.read_text()
        path.unlink()  # The next launch must regenerate the rectangle from the saved profile.

    def start(*_, **__):
        conf = path.read_text()
        if custom:
            assert "monitor=2 mode=region border=0 rx=0 ry=96" in conf
            assert "x=0 y=96 w=1024 h=576 fs=0" in conf
        else:
            assert "monitor=2 mode=fullscreen border=0" in conf
            assert "x=0 y=0 w=1024 h=768 fs=1" in conf
        return 0

    monkeypatch.setattr(module.play_spike2, "play", start)
    assert player.play(game, Mock()) == 0
    assert "lcd" not in cabinet.resolve({}, [primary])
    assert "lcd" not in cabinet.resolve({"backglass": "spare"}, screens)
    assert "lcd" not in cabinet.resolve({"lcd": cabinet.WINDOWED_LCD}, screens)
    assert cabinet.resolve({"lcd": "primary"}, [primary])["lcd"] == primary


def test_moved_image_can_restore_the_saved_pairing(player, tmp_path):
    old = Game("godzilla_le", str(tmp_path / "missing.raw"), str(tmp_path / "table.vpx"))
    player.save(old)
    with pytest.raises(ValueError, match="Import image"):
        player.preflight(old)
    with pytest.raises(ValueError, match="Godzilla LE"):
        player.relink_image(old, Game("godzilla_pro", "wrong.raw"))
    game = player.relink_image(old, Game("godzilla_le", str(tmp_path / "new.raw")))
    assert player.library() == [game]
    assert game.table == old.table


def test_newer_compact_card_replaces_the_pairing_and_retires_only_the_old_import(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    cache = tmp_path / "cache"
    imports = cache / "imports"
    imports.mkdir(parents=True)
    monkeypatch.setattr(module.storage, "cache_folders", lambda _: (cache,))
    title = "godzilla_le"
    old = Game(title, str(imports / module.imported_image_name(title)), "table.vpx", "1.9.0", favorite=True)
    new = Game(title, str(imports / module.imported_image_name(title)), image_version="1.10.0")
    source = tmp_path / "original.zip"
    original_raw = tmp_path / module.imported_image_name(title)
    for path in (Path(old.image), Path(new.image), source, original_raw):
        path.touch()
    player.save(old)
    player.save(Game("godzilla_pro", str(original_raw), image_version="1.8.0"))

    with monkeypatch.context() as failed:
        failed.setattr(player.setup, "save", Mock(side_effect=OSError("save failed")))
        with pytest.raises(OSError, match="save failed"):
            player.install_image(new)
        assert Path(old.image).is_file()
    player.setup.settings = json.loads(player.setup.settings_path.read_text(encoding="utf-8"))

    saved, retired = player.install_image(new)
    assert (saved.image, saved.table, saved.favorite, retired) == (new.image, old.table, True, "1.9.0")
    assert saved in player.library()
    assert not Path(old.image).exists()
    assert all(path.is_file() for path in (Path(new.image), source, original_raw))


def test_explicit_replacement_keeps_an_active_import_and_another_version(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    cache = tmp_path / "cache"
    imports = cache / "imports"
    imports.mkdir(parents=True)
    monkeypatch.setattr(module.storage, "cache_folders", lambda _: (cache,))
    game = []
    for version in ("1.9.0", "1.10.0", "1.8.0"):
        image = imports / module.imported_image_name("godzilla_le")
        image.touch()
        game.append(Game("godzilla_le", str(image), image_version=version))
    old, new, separate = game
    player.save(old)
    player.save(separate)
    monkeypatch.setattr(module.sessions, "records", lambda *_: iter([object()]))
    saved, retired = player.install_image(new, previous=old)
    assert saved == new and not retired
    assert player.library() == [new, separate]
    assert all(Path(row.image).is_file() for row in game)


def test_recovery_requires_an_expired_owned_record_and_no_live_processes(player, monkeypatch):
    from spike2_vpx import sessions

    board = player.setup.data / "rig-board"
    board.mkdir()
    record = board / "slot-2.run"
    record.write_text('{"emu":"spike2","distro":"SPIKE2-VPX","game":"godzilla_le",'
                      '"label":"PAD-VPX-320","slot":2,"pid":92}')
    stale = time.time() - 300
    probe = Mock(return_value=CompletedProcess([], 0, b"0\n", b""))
    monkeypatch.setattr(sessions, "run", probe)
    monkeypatch.setattr(sessions.padpath, "to_wsl", lambda *_: "/rig")
    with pytest.raises(RuntimeError, match="active or its status"):
        sessions.check_available(player.setup, "godzilla_le")
    probe.assert_not_called()
    os.utime(record, (stale, stale))
    probe.side_effect = [CompletedProcess([], 0, b"", b""), CompletedProcess([], 0, b"1", b"")]
    with pytest.raises(RuntimeError, match="active or its status"):
        sessions.check_available(player.setup, "godzilla_le")
    assert record.is_file()
    probe.side_effect = None
    with pytest.raises(sessions.StaleSession, match="Recover"):
        sessions.check_available(player.setup, "godzilla_le")
    sessions.recover(player.setup, "godzilla_le")
    assert not record.exists()
    assert ("PAD_SLOT=2" in probe.call_args.args[0])
    sessions.check_available(player.setup, "godzilla_le")


def test_recovery_refuses_records_owned_by_another_distribution(player, monkeypatch):
    from spike2_vpx import sessions

    board = player.setup.data / "rig-board"
    board.mkdir()
    record = board / "slot-2.run"
    record.write_text('{"emu":"spike2","distro":"Debian","game":"godzilla_le",'
                      '"label":"PAD-VPX-320","slot":2,"pid":92}')
    with pytest.raises(RuntimeError, match="recovery scope"):
        sessions.recover(player.setup, "godzilla_le")
    assert record.is_file()


def test_desktop_settings_save_preserves_a_frontend_play_timestamp(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    game = Game("godzilla_le", str(tmp_path / "card.raw"), str(tmp_path / "table.vpx"))
    player.save(game)
    frontend = Player(Setup(tmp_path, log_to_file=False))
    player.update_game(game, favorite=True)

    frontend.record_played(game)
    played = frontend.library()[0].last_played
    assert played
    assert frontend.library()[0].favorite
    assert not player.library()[0].last_played

    monkeypatch.setattr(module.padlaunch, "set_cache_on", Mock())
    player.save_preferences(55, True)
    saved = Setup(tmp_path, log_to_file=False)
    assert saved.settings["volume"] == 55
    assert Player(saved).library()[0].last_played == played
    assert player.library()[0].last_played == played


def test_frontend_play_does_not_restore_a_removed_pairing(player, tmp_path):
    game = Game("godzilla_le", str(tmp_path / "card.raw"), str(tmp_path / "table.vpx"))
    player.save(game)
    frontend = Player(Setup(tmp_path, log_to_file=False))
    player.remove(game)

    frontend.record_played(game)

    assert not frontend.library()
    assert not Player(Setup(tmp_path, log_to_file=False)).library()


def test_game_metadata_and_backup_round_trip_without_machine_registration(player, tmp_path, monkeypatch):
    from spike2_vpx import support
    from spike2_vpx import player as module

    original = Game("godzilla_le", str(tmp_path / "godzilla_le-1_16_0.raw"),
                    str(tmp_path / "Godzilla limited edition (PAD).vpx"))
    player.save(original)
    updated = player.update_game(original, favorite=True, artwork=str(tmp_path / "cover.png"))
    player.record_played(updated)
    assert player.library()[0].last_played
    assert player.table_release(updated) == "Godzilla Limited Edition v2.6"
    assert module.image_version(original.image) == "1.16.0"
    region = {"lcd": "dmd", "lcd_rect": {"rx": 0, "ry": 96, "w": 1024, "h": 576}}
    player.setup.settings.update(display_profiles={"Desktop": {"lcd": "windowed"}, "Cabinet": region},
                                 display_profile="Desktop", volume=55, restart_boot="machine-only")
    path = tmp_path / "backup.json"
    support.atomic_write(path, module.json.dumps(support.backup(player.setup.settings, False)).encode())
    data = support.read_backup(path)
    assert "restart_boot" not in data["preferences"]
    player.setup.settings["games"] = []
    cache_set = Mock()
    monkeypatch.setattr(module.padlaunch, "set_cache_on", cache_set)
    player.restore(data)
    assert player.library()[0].favorite
    assert player.setup.settings["volume"] == 55
    assert player.setup.settings["restart_boot"] == "machine-only"
    assert player.profiles()["Desktop"] == {"lcd": "windowed"}
    assert player.profiles()["Cabinet"] == region
    cache_set.assert_called_once_with(False)


def test_godzilla_70th_map_selects_and_patches_v31_without_affecting_v26():
    import padcontroller
    import padlaunch
    import padvpx
    import patch_godzilla

    v26_script = '\' Godzilla\nConst cGameName="godzilla"\nLoadVPM "01000000","SEGA.VBS",3.10\n'
    v31_script = ('\' Godzilla\ncPuPPack = "godzillabwpup"\n'
                  'Set PuPlayer = CreateObject("PinUpPlayer.PinDisplay")\n'
                  'ExecuteGlobal GetTextFile("controller.vbs")\n'
                  'Const cGameName="godzillabwpup",UseSolenoids=1,UseLamps=0,UseGI=0, SCoin="coin"\n'
                  'LoadVPM "01000000","SEGA.VBS",3.10\n'
                  'Sub Table1_Init\n'
                  '\tbsTrough.InitSw 0,14,13,12,11,0,0,0\n'
                  '\tbsTrough.Balls = 4\n'
                  '\t\'bsTrough.InitExitSnd SoundFX("ballrelease",DOFContactors), SoundFX("Solenoid",DOFContactors)\n'
                  'End Sub\n'
                  'sub K5_hit()\n'
                  'k5.destroyball\n'
                  'k6.createball\n'
                  'k6.kick 250,7\n'
                  'SoundSaucerLock\n'
                  'end Sub\n'
                  'Sub SoundSaucerLock()\nEnd Sub\n'
                  'Sub UpdateLamps\nEnd Sub\n')

    assert [t for t, _ in padvpx.fitting("table.vpx", v26_script)] == ["godzilla_le"]
    fits_31 = padvpx.fitting("table.vpx", v31_script)
    assert [t for t, _ in fits_31] == ["godzilla_le_70th"]
    title, info = padvpx.choose(fits_31, title="godzilla_le")
    assert title == "godzilla_le_70th"
    assert info["patcher_takes_map"] is True
    assert padlaunch.game_for(title) == "godzilla_le"
    assert padcontroller.VpxMap(title).cabinet == padcontroller.VpxMap("godzilla_le").cabinet

    mapping = padlaunch.table_map("godzilla_le_70th")
    patched, _ = patch_godzilla.patch_script(v31_script, mapping)
    assert 'Const cGameName="godzilla_le_70th"' in patched
    assert 'PadB2SName = "godzillabwpup"' in patched
    assert 'bsScoop.InitSaucer K9, 1053, 165, 7' in patched
    assert 'mMechaMagnet.InitMagnet MechaMagnet, 60' in patched
    assert 'Sub PadTflash_Hit : vpmTimer.PulseSw 1074 : End Sub' in patched
    assert 'Set PuPlayer = Nothing : On Error Resume Next' in patched
    assert "\tSoundSaucerLock\nk5.destroyball" in patched
    assert patched.count("SoundSaucerLock") == 2  # once before k5.destroyball, once in Sub definition


def test_support_report_holds_settings_recent_launches_and_last_sessions_without_personal_details(
        player, tmp_path):
    import padlaunch
    from spike2_vpx import support
    from spike2_vpx.player import BEGINS, LAUNCH
    from spike2_vpx_setup import Check

    home = Path.home()
    player.setup.settings.update(vr=False, games=[{"title": "batman", "image": "card.raw",
                                                   "table": "D:\\Tables\\Batman (PAD).vpx", "image_version": "1.0.3"}])
    setup_log = player.setup.log_path
    setup_log.write_text("".join(f"2026-12-05 10:0{n}:00 {LAUNCH} {BEGINS}: batman, launch {n}\n"
                                 f"2026-12-05 10:0{n}:30 {LAUNCH} ended at 30.0 s: VPX exit code {n}\n"
                                 for n in range(support.LAUNCHES + 1))
                         + f"ERROR opening {home / 'Tables' / 'table.vpx'} for player@example.com\n"
                         + "Traceback (most recent call last):\n"
                         + "    return self._play(cleanup, game, progress, timeout)\n"
                         + "ValueError: vr_backbox PadVrLcd takes numbers\n")
    play = setup_log.parent / "play"
    play.mkdir()
    (play / "controller.log").write_text(f"10:00:00 launch: {padlaunch.SESSION}: batman\nan earlier run\n"
                                         f"10:05:00 launch: {padlaunch.SESSION}: batman\nthe last run\n")
    (play / "padvpx-batman.log").write_text(f"[launch] {padlaunch.SESSION}: batman\nfirst boot\n"
                                            f"[launch] {padlaunch.SESSION}: batman\nlooking for balls\n")

    text = support.report(player.setup, {"vpx": Check("Ready", f"VPX 10.9.0 · {home / 'VPX'}")})
    assert "batman: SD card 1.0.3, table Batman (PAD).vpx" in text
    assert [f"launch {n}" in text for n in range(support.LAUNCHES + 1)] == [False] + [True] * support.LAUNCHES
    assert f"exit code {support.LAUNCHES}" in text
    assert "the last run" in text and "an earlier run" not in text
    assert "looking for balls" in text and "first boot" not in text
    errors = text.split("== Recent errors")[1].split("==")[0]
    assert "ValueError: vr_backbox PadVrLcd takes numbers" in errors and "self._play" not in errors
    assert str(home) not in text and "player@example.com" not in text
    assert "%USERPROFILE%" in text

    path = support.write_report(setup_log.parent, text)
    assert path.parent == setup_log.parent and path.name.startswith(support.REPORT_NAME)
    assert path.read_text(encoding="utf-8") == text


def test_support_report_keeps_the_start_and_end_of_a_long_session(tmp_path):
    from spike2_vpx import support

    log = tmp_path / "run.log"
    log.write_bytes(b"older run\nnew session\nthe start\n" + b"x" * (support.SESSION_BYTES * 3) + b"\nthe end\n")
    session = support.excerpt(support.last_session(log, "new session"))
    assert session.startswith("new session\nthe start") and session.endswith("the end\n")
    assert len(session) < support.SESSION_BYTES + 100


def test_support_report_counts_the_balls_in_the_trough_against_the_tables_map():
    from spike2_vpx import support

    mapping = {"trough": {"switches": [72, 71, 70], "balls": 2}}
    boot = "10:00:00 handed the game 4 switch(es) the table set while it booted: 36=0 70=1 71=1 72=0"
    session = [boot, "10:00:05 sw 1070 -> id 70 = 0", "10:01:00 sw 1072 -> id 72 = 1",
               "10:01:30 sw 1070 -> id 70 = 1"]
    line = support.trough_line("\n".join(session), mapping)
    assert "2 when the game came up, at most 3, 3 at the end" in line
    assert "more balls than the table has" in line and "missing" not in line
    short = support.trough_line(boot.replace("71=1", "71=0"), mapping)
    assert "1 missing" in short and "more balls" not in short
    assert "never came up" in support.trough_line("10:00:05 sw 1070 -> id 70 = 0", mapping)
    assert support.trough_line(boot, {}) == ""


def test_support_report_shows_what_vpx_puts_on_each_screen_and_which_plugins_it_loads(tmp_path, monkeypatch):
    import play_spike2
    from spike2_vpx import support

    ini = tmp_path / "VPinballX.ini"
    ini.write_text("[Player]\nPlayfieldDisplay = Screen A\nBallTrail = 1\n"
                   "[ScoreView]\nScoreViewOutput = 2\n[DMD]\nProfile.1.DotSize = 0.75\n"
                   "[Plugin.B2S]\nEnable = 0\nScanMode = 1\n")
    monkeypatch.setattr(play_spike2, "player_ini", lambda exe: ini)
    lines = support.vpx_display_lines(tmp_path / "VPinballX_BGFX64.exe")
    assert lines[1:] == ["[Player] PlayfieldDisplay = Screen A", "[ScoreView] ScoreViewOutput = 2",
                         "[Plugin.B2S] Enable = 0"]


def test_support_report_tallies_switches_and_coils_and_thins_repeated_lines():
    from spike2_vpx import support

    session = ["[watch] cfg PAD_GAME=batman", "[watch] cfg PAD_SHIM_SRCS=hwshim.c gstvid.c",
               "10:00:01 sw 1074 -> id 74 = 1", "10:00:02 sol 46 -> 1", "10:00:09 sw 1074 -> id 74 = 0",
               "[event] [sw] 33805 ms -74v", "[event] [sw] 175806 ms -70v -71v +77m",
               *(f"[vid] ch0 handed the game {60 + n} frames" for n in range(support.REPEATS + 5)),
               "[vid] ch0 RING EMPTY for a whole frame period",
               *(f"[vid] ch{n} owns source 0xa8e2{n:04x}b8" for n in range(support.REPEATS + 2))]
    text = support.condense("\n".join(session))
    assert "PAD_GAME=batman" in text and "SRCS" not in text
    assert "switch 1074: 2, 10:00:01 to 10:00:09, 0" in text
    assert "coil 46: 1, 10:00:02 to 10:00:02, 1" in text
    # A run's log releases every switch as the game stops, so it shows no last state.
    assert "switch 74: 1, 33805 ms to 33805 ms\n" in text
    for number in (70, 71, 77):                                     # one moment's switches share a line
        assert f"switch {number}: 1, 175806 ms to 175806 ms\n" in text
    assert " -> " not in text and "[event] [sw]" not in text
    handed = [line for line in text.splitlines() if line.startswith("[vid] ch0 handed")]
    assert handed == [f"[vid] ch0 handed the game {60 + n} frames" for n in (*range(support.REPEATS),
                                                                               support.REPEATS + 4)]
    assert "4 x [vid] ch# handed the game # frames" in text
    assert "RING EMPTY" in text
    assert "1 x [vid] ch# owns source #" in text                    # hex addresses count as numbers


def test_each_launch_logs_what_ran_its_steps_and_how_it_ended(player, tmp_path, monkeypatch):
    from spike2_vpx import support

    for _ in range(support.LAUNCHES + 1):
        play_through(player, tmp_path, monkeypatch, False, Mock())
    player.inspect_image.side_effect = ValueError("the card is gone")
    with pytest.raises(ValueError):
        player.play(Game("godzilla_le", str(tmp_path / "card.raw"), str(tmp_path / "Godzilla (PAD).vpx")), Mock())

    recent = support.launches(player.setup.log_path)
    assert len(recent) == support.LAUNCHES
    played, failed = "\n".join(recent[-2]), "\n".join(recent[-1])
    assert "godzilla_le, table Godzilla (PAD).vpx" in played
    assert "VPinballX64.exe" in played and "1 screen(s)" in played
    assert "Checking files" in played and "VPX exit code 0" in played
    assert "before play began" not in played
    assert "the card is gone" in failed and "before play began" in failed


def test_audio_test_sends_a_bounded_tone_to_the_windows_default_output(monkeypatch):
    from spike2_vpx import support

    used = []

    def play(path, flags):
        assert flags == 3
        used.append(Path(path))
        with wave.open(path, "rb") as audio:
            assert (audio.getnchannels(), audio.getframerate(), audio.getnframes()) == (1, 16000, 8000)
            assert any(audio.readframes(8000))

    monkeypatch.setitem(sys.modules, "winsound", Mock(PlaySound=play, SND_FILENAME=1, SND_NODEFAULT=2))
    support.test_tone(50)
    assert len(used) == 1 and not used[0].exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows batch launcher")
@pytest.mark.parametrize("arguments", ["", r'-c1 "C:\Cartes é & !%PATH%\VPX" -c2 "say \"hello\""'])
def test_export_preserves_paths_arguments_and_exit_code(player, tmp_path, monkeypatch, arguments):
    from spike2_vpx import player as module

    app = tmp_path / "app & files"
    app.mkdir()
    (app / "Play-Spike2Vpx.ps1").write_bytes((module.APP / "Play-Spike2Vpx.ps1").read_bytes())
    monkeypatch.setattr(module, "APP", app)
    launcher = app / "tools" / "spike2_emu" / "vpx" / "play_spike2.py"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(os.environ['SPIKE2_EXPORT_TEST_ARGS']).write_text(json.dumps(sys.argv[1:]))\n"
        "sys.exit(37)\n", encoding="ascii")
    image, table = tmp_path / "L’été 100%!.raw", tmp_path / "Godzilla's & Sons (PAD).vpx"
    image.touch()
    table.touch()
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    player.inspect_image = Mock(return_value=Game("godzilla_le", str(image)))
    script = tmp_path / "Launch Godzilla.bat"
    player.setup.settings["vpx_arguments"] = arguments
    player.export(Game("godzilla_le", str(image), str(table)), script)
    player.setup.settings["vpx_arguments"] = "-c1 changed"
    result_file = tmp_path / "arguments.json"
    env = dict(os.environ, SPIKE2_EXPORT_TEST_ARGS=str(result_file),
               PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    result = run(["cmd.exe", "/d", "/c", str(script)], cwd=app, capture_output=True, timeout=20,
                 env=env)
    assert result.returncode == 37, result.stderr.decode(errors="replace")
    argv = module.json.loads(result_file.read_text(encoding="ascii"))
    assert argv[argv.index("--card") + 1] == str(image)
    assert argv[argv.index("--table") + 1] == str(table)
    assert argv[argv.index("--app-game") + 1] == "godzilla_le"
    encoded = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--vpx-arguments-base64="))
    assert b64decode(encoded).decode("utf-8") == arguments
