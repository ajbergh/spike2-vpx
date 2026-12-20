from base64 import b64decode, b64encode
import json
import os
from pathlib import Path
import stat
from subprocess import CompletedProcess, run
import sys
import time
from types import SimpleNamespace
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
    aerosmith = next(row for row in rows if row.game == "Aerosmith")
    assert aerosmith.table == "Aerosmith Pro Sterntribute 2017 v1.02zip with VR"
    assert aerosmith.url == "https://vpuniverse.com/files/file/13403-aerosmith-pro-sterntribute-2017-v102zip-with-vr/"
    godzilla = next(row for row in rows if row.game == "Godzilla LE")
    assert godzilla.table == "Godzilla Limited Edition v2.6"
    assert godzilla.url.startswith("https://")
    assert godzilla.player_compatibility("10.9-bgfx")[0] == "verified"
    assert godzilla.player_compatibility("10.8-dx9")[0] == "untested"
    anniversary = next(row for row in rows if "70th B&W" in row.table)
    assert anniversary.player_compatibility("10.8-dx9")[0] == "verified"
    assert anniversary.player_compatibility("10.8-opengl")[0] == "untested"
    assert {"Foo Fighters LE", "Foo Fighters Pro"} <= {row.game for row in rows}
    map_ids = {row.map_id for row in rows}
    assert {"turtles_le", "dungeons_and_dragons_le"}.isdisjoint(map_ids)
    assert "turtles_le_glider" in map_ids


def test_imported_variant_needs_its_own_player_evidence(tmp_path):
    import padlaunch
    import padvpx

    base = tmp_path / "base.shadow.json"
    base.write_text(json.dumps({"table": {"name": "Base release", "vpx_compatibility": {
        "10.8-dx9": {"status": "incompatible"}}}}), encoding="utf-8")
    variant = tmp_path / "variant.vpxmap.json"
    variant.write_text(json.dumps({"base_map": base.name}), encoding="utf-8")
    assert padvpx.table_player_compatibility(padlaunch.read_table_map(variant)) == {}

    variant.write_text(json.dumps({"_source_title": "godzilla_le", "title": "variant", "game": "godzilla_le",
                                   "table": {"name": "Imported release"}}), encoding="utf-8")
    imported = next(row for row in supported_tables(tmp_path) if row.table == "Imported release")
    assert imported.player_compatibility("10.9-bgfx")[0] == "untested"


def test_local_table_results_follow_the_map_revision_and_exact_player_build(player, tmp_path):
    from spike2_vpx.player import TableTestBuild

    user_maps = tmp_path / "maps"
    user_maps.mkdir()
    source = user_maps / "test_table.vpxmap.json"
    definition = {"title": "test_table", "table": {"name": "Local test release"}, "switch_rewrite": {"55": 120}}
    source.write_text(json.dumps(definition), encoding="utf-8")
    row = next(row for row in supported_tables(user_maps) if row.map_id == "test_table")
    build = TableTestBuild("10.8-dx9", "10.8.0.2051", "VPX 10.8.0.2051 DirectX 9")
    other_build = TableTestBuild("10.8-dx9", "10.8.1.2083", "VPX 10.8.1.2083 DirectX 9")
    opengl = TableTestBuild("10.8-opengl", build.version, "VPX 10.8.0.2051 OpenGL")
    player.save_table_test_result(row, build, "working")
    player.save_table_test_result(row, opengl, "not_working")
    reloaded = Player(Setup(tmp_path, log_to_file=False))
    assert reloaded.table_test_result(row, build) == "working"
    assert reloaded.table_test_result(row, opengl) == "not_working"
    assert reloaded.table_test_result(row, other_build) is None
    assert json.loads(source.read_text(encoding="utf-8")) == definition

    definition["switch_rewrite"]["55"] = 121
    source.write_text(json.dumps(definition), encoding="utf-8")
    revised = next(row for row in supported_tables(user_maps) if row.map_id == "test_table")
    assert reloaded.table_test_result(revised, build) is None
    reloaded.save_table_test_result(row, build, None)
    assert reloaded.table_test_result(row, build) is None
    assert reloaded.table_test_result(row, opengl) == "not_working"


@pytest.mark.parametrize("prepared", [False, True])
def test_incompatible_table_is_rejected_before_preparation(player, tmp_path, monkeypatch, prepared):
    import padlaunch
    import padvpx
    import play_spike2
    import vpxsetup

    table = tmp_path / "Original.vpx"
    table.touch()
    mapping = {"title": "godzilla_le", "game": "godzilla_le", "table": {"name": "Test v2",
               "vpx_compatibility": {"10.8-dx9": {"status": "incompatible"},
                                     "10.9-bgfx": {"status": "verified"}}}}
    script = ('Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")\n'
              'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "VPinballX64.exe")
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 8, 0, 2051))
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: script if prepared else "")
    monkeypatch.setattr(padlaunch, "table_map", lambda _: mapping)
    monkeypatch.setattr(padvpx, "fitting", lambda *_args, **_kwargs: [("godzilla_le", mapping)])
    patcher = Mock()
    monkeypatch.setattr(padvpx, "patch", patcher)
    with pytest.raises(padvpx.IncompatibleTablePlayer, match=r"Test v2 .*VPX 10\.8 DirectX 9.*VPX 10\.9 BGFX"):
        player.prepare_table(Game("godzilla_le", ""), table, Mock())
    patcher.assert_not_called()
    assert not (tmp_path / "PADSPIKE2.vbs").exists()


def test_vr_preparation_and_catalog_use_opengl_with_dx9_selected(player, tmp_path, monkeypatch):
    import padlaunch
    import padvpx
    import play_spike2
    import vpxsetup

    table = tmp_path / "Table.vpx"
    table.touch()
    mapping = {"title": "godzilla_le", "table": {"vpx_compatibility": {
        "10.8-opengl": {"status": "incompatible"}, "10.8-dx9": {"status": "verified"}}}}
    monkeypatch.setattr(player.setup, "vpx_executable",
                        lambda vr=False: tmp_path / ("VPinballX_GL64.exe" if vr else "VPinballX64.exe"))
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 8, 0, 2051))
    monkeypatch.setattr(padlaunch, "table_map", lambda _: mapping)
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    assert player.table_test_build().player_id == "10.8-dx9"
    player.setup.settings["vr"] = True
    assert player.table_test_build().player_id == "10.8-opengl"
    with pytest.raises(padvpx.IncompatibleTablePlayer, match="10.8 OpenGL"):
        player.prepare_table(Game("godzilla_le", ""), table, Mock())


@pytest.mark.parametrize("exported", [False, True])
def test_app_launch_rechecks_the_current_player_before_starting(player, tmp_path, monkeypatch, exported):
    import native_session
    import padlaunch
    import padvpx
    import play_spike2
    import spike2_vpx_setup
    import vpxsetup

    image, table = tmp_path / "card.raw", tmp_path / "Table.vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), str(table))
    mapping = {"title": game.title, "table": {"vpx_compatibility": {"10.8-opengl": {"status": "incompatible"}}}}
    monkeypatch.setattr(native_session, "configured_runtime", lambda: tmp_path / "native")
    monkeypatch.setattr(player.setup, "check_vpx", lambda: SimpleNamespace(state="Ready"))
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr=False: tmp_path / "VPinballX_GL64.exe")
    monkeypatch.setattr(Player, "inspect_image", lambda *_: game)
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 8, 1, 0))
    monkeypatch.setattr(padlaunch, "table_map", lambda _: mapping)
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    start = Mock()
    monkeypatch.setattr(play_spike2, "play_native", start)
    with pytest.raises(padvpx.IncompatibleTablePlayer, match="10.8 OpenGL"):
        if exported:
            monkeypatch.setattr(spike2_vpx_setup, "Setup", lambda: player.setup)
            play_spike2.play_app_game(game.title, image, table, 10)
        else:
            player.play(game, Mock())
    start.assert_not_called()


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


def test_install_table_map_adds_and_updates_a_prepared_variant(player, tmp_path, monkeypatch):
    import padcontroller
    import padlaunch
    import play_spike2

    table = tmp_path / "Deadpool.vpx"
    table.touch()
    script = (
        'Set Controller = CreateObject("Spike2Vpx.Controller")\n'
        'Controller.GameName = "deadpool_pro_v7"\n'
        'Const myVersion = "7.0.0"\n'
    )
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: script)
    monkeypatch.setattr(padlaunch, "USER_MAPS", str(tmp_path / "maps"))
    monkeypatch.setattr(padcontroller, "USER_MAPS", str(tmp_path / "maps"))
    source = tmp_path / "custom.json"
    mapping = {
        "base_map": "deadpool_pro.shadow.json",
        "title": "deadpool_pro_v7",
        "game": "deadpool_pro",
        "table": {"script_version": {"constant": "myVersion", "values": ["7.0.0"]}},
        "switch_rewrite": {"55": 120},
    }
    source.write_text(json.dumps(mapping), encoding="utf-8-sig")
    installed = player.install_table_map(table, source)
    assert installed == tmp_path / "maps" / "deadpool_pro_v7.vpxmap.json"
    runtime_map = padcontroller.VpxMap("deadpool_pro_v7")
    assert Path(runtime_map.path) == installed
    assert runtime_map.cabinet == padcontroller.VpxMap("deadpool_pro").cabinet
    assert runtime_map.switch_id(55) == 120
    assert padlaunch.game_for("deadpool_pro_v7") == "deadpool_pro"
    assert "base_map" not in padlaunch.table_map("deadpool_pro_v7")

    mapping["switch_rewrite"]["55"] = 121
    source.write_text(json.dumps(mapping), encoding="utf-8")
    assert player.install_table_map(table, source) == installed
    assert padcontroller.VpxMap("deadpool_pro_v7").switch_id(55) == 121

    for broken, error in (
        ({"title": "deadpool_pro"}, "map title"),
        ({"game": "godzilla_le"}, "Choose a map for Deadpool Pro"),
        ({"solenoids": {"1": {"coil": [1]}}}, "map is incompatible"),
        ({"table": {"name": "Other release",
                    "script_version": {"constant": "myVersion", "values": ["7.0.1"]}}}, "different release"),
    ):
        source.write_text(json.dumps({**mapping, **broken}), encoding="utf-8")
        with pytest.raises(ValueError, match=error):
            player.install_table_map(table, source)
        assert padcontroller.VpxMap("deadpool_pro_v7").switch_id(55) == 121


def test_imported_shadow_map_prepares_an_original_table(player, tmp_path, monkeypatch):
    import padlaunch
    import padvpx
    import play_spike2

    table = tmp_path / "Original.vpx"
    table.write_bytes(b"original fixture")
    source = tmp_path / "custom.shadow.json"
    title = "avengers_infinity_le"
    original = 'Const cGameName = "AvengersOriginal"\n\' Author marker'
    mapping = {
        "title": title, "detect": ["AvengersOriginal", "Author marker"],
        "output": "Avengers (PAD).vpx", "switches": {"StartButton": 1},
    }
    source.write_text(json.dumps(mapping), encoding="utf-8")
    monkeypatch.setattr(padlaunch, "USER_MAPS", str(tmp_path / "maps"))
    monkeypatch.setattr(play_spike2, "embedded_script", lambda path: original if Path(path) == table else
                        f'Controller.GameName = "{title}"\nCreateObject("Spike2Vpx.Controller")')

    installed = player.install_table_map(table, source)
    assert installed == tmp_path / "maps" / f"{title}.vpxmap.json"
    saved = installed.read_bytes()

    for broken, expected in (
        ({"detect": ["different release"]}, "detection markers"),
        ({"output": "..\\outside.vpx"}, "without a folder"),
        ({"patcher": "external.py"}, "Choose a shadow map"),
    ):
        source.write_text(json.dumps({**mapping, **broken}), encoding="utf-8")
        with pytest.raises(ValueError, match=expected):
            player.install_table_map(table, source)
        assert installed.read_bytes() == saved

    def shadow_patch(command, **_):
        assert Path(command[1]).name == "vpxshadow.py"
        assert Path(command[2]) == installed
        assert Path(command[3]) == table
        (Path(command[4]) / mapping["output"]).write_bytes(b"prepared fixture")
        return CompletedProcess(command, 0)

    monkeypatch.setattr(padvpx.subprocess, "run", shadow_patch)
    game = player.prepare_table(Game(title, "card.raw"), table, Mock())
    assert Path(game.table).read_bytes() == b"prepared fixture"
    assert table.read_bytes() == b"original fixture"


def test_imported_release_keeps_bundled_and_custom_maps_addressable(player, tmp_path, monkeypatch):
    import padcontroller
    import padlaunch
    import padvpx
    import play_spike2

    directory = tmp_path / "maps"
    directory.mkdir()
    monkeypatch.setattr(padlaunch, "USER_MAPS", str(directory))
    monkeypatch.setattr(padcontroller, "USER_MAPS", str(directory))
    original = tmp_path / "Custom.vpx"
    original.touch()
    older = tmp_path / "Bundled (PAD).vpx"
    older.touch()
    source = tmp_path / "custom.shadow.json"
    mapping = {"title": "mando_le", "switches": {}, "detect": ["custom mark"], "output": "Custom (PAD).vpx",
               "table": {"name": "Custom 5.0", "script_version": {"constant": "mapVersion", "values": ["5.0"]}},
               "switch_rewrite": {"55": 124}}
    source.write_text(json.dumps(mapping), encoding="utf-8")
    old_override = directory / "mando_le.vpxmap.json"
    old_override.write_bytes(source.read_bytes())
    script = '\' Custom mark\nConst mapVersion = "5.0"'
    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: script)

    installed = player.install_table_map(original, source)
    title = installed.name.removesuffix(".vpxmap.json")
    assert title.startswith("mando_le_import_")
    assert not old_override.exists()
    assert player.install_table_map(original, source) == installed
    assert padvpx.fitting(original, script, user_maps=directory)[0][0] == title
    assert not padvpx.fitting(original, script + "\n' Different copy", user_maps=directory)

    game = Game("mando_le", "card.raw")
    bundled_script = 'Controller.GameName = "mando_le"\nCreateObject("Spike2Vpx.Controller")'
    custom_script = script + f'\nController.GameName = "{title}"\nCreateObject("Spike2Vpx.Controller")'
    player.compatible(game, older, bundled_script)
    player.compatible(game, original, custom_script)
    assert padcontroller.VpxMap("mando_le").path != str(installed)
    assert padcontroller.VpxMap(title).switch_id(55) == 124
    assert padlaunch.game_for(title) == game.title

    monkeypatch.setattr(play_spike2, "embedded_script", lambda _: custom_script)
    mapping["switch_rewrite"]["55"] = 125
    source.write_text(json.dumps(mapping), encoding="utf-8")
    assert player.install_table_map(original, source) == installed
    assert padcontroller.VpxMap(title).switch_id(55) == 125
    assert padvpx.fitting(original, script, user_maps=directory)[0][0] == title


@pytest.mark.parametrize("map_title", ["avengers_infinity_le", "avengers_infinity_le_custom"])
def test_imported_map_allows_sd_card_import_for_its_game(player, tmp_path, monkeypatch, map_title):
    import native_card
    import native_session

    # Exercise the UnSpike-only workflow even when a local VPMU helper is built.
    monkeypatch.setattr("spike2_vpx.vpmu.BUILDER", tmp_path / "absent.exe")
    game = "avengers_infinity_le"
    source = tmp_path / "map.json"
    source.write_text(json.dumps({"title": map_title, "game": game,
                                  "table": {"name": "Avengers LE ver 0.0.5"}}), encoding="utf-8")
    image = tmp_path / "avengers_1_0_0.raw"
    image.touch()
    monkeypatch.setattr(native_session, "configured_runtime", lambda: tmp_path / "native-engine")
    monkeypatch.setattr(native_card, "identify_game", lambda runtime, card, expected: game)
    with pytest.raises(ValueError, match="No SPIKE 2 VPX table map"):
        player.read_source(image)

    player.import_table_map(source)
    direct, _ = player.read_source(image)
    assert (direct.title, direct.image) == (game, str(image))

    archive = tmp_path / "avengers.zip"
    with ZipFile(archive, "w") as zip:
        zip.writestr(image.name, b"RAW fixture")
    cached, _ = player.read_source(archive)
    assert cached.title == game
    assert Path(cached.image).read_bytes() == b"RAW fixture"


def test_json_only_map_uses_declared_table_identity_and_preserves_bundled_release(player, tmp_path):
    import padvpx

    source = tmp_path / "unrelated-filename.json"
    mapping = {"title": "mando_le", "switches": {}, "detect": ["Custom Mark"], "output": "Custom (PAD).vpx",
               "table": {"name": "Custom Release 5.0", "by": "Map Author",
                         "url": "https://example.com/table",
                         "script_version": {"constant": "build", "values": ["5.0"]}}}
    source.write_text(json.dumps(mapping), encoding="utf-8")
    installed = player.import_table_map(source)
    assert installed.name.startswith("mando_le_import_")
    assert not (installed.parent / "mando_le.vpxmap.json").exists()
    assert not any(tmp_path.glob("*.vpx"))
    rows = supported_tables(installed.parent)
    row = next(row for row in rows if row.table == "Custom Release 5.0")
    assert (row.game, row.author, row.url) == ("Mando LE", "Map Author", "https://example.com/table")
    matches = padvpx.fitting("table.vpx", '\' Custom Mark\nConst build = "5.0"', user_maps=installed.parent)
    assert matches[0][1]["map"] == str(installed)
    assert not padvpx.fitting("table.vpx", '\' Custom Mark\nConst build = "5.1"', user_maps=installed.parent)

    mapping["table"]["name"] = "Updated Custom Release 5.0"
    source.write_text(json.dumps(mapping), encoding="utf-8")
    assert player.import_table_map(source) == installed
    assert not any(row.table == "Custom Release 5.0" for row in supported_tables(installed.parent))
    assert any(row.table == "Updated Custom Release 5.0" for row in supported_tables(installed.parent))

    mapping["output"] = "../outside.vpx"
    source.write_text(json.dumps(mapping), encoding="utf-8")
    with pytest.raises(ValueError, match="without a folder"):
        player.import_table_map(source)
    assert json.loads(installed.read_text(encoding="utf-8"))["output"] == "Custom (PAD).vpx"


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


def test_image_title_comes_from_the_native_probe(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    image = tmp_path / "custom name.RAW"
    image.write_bytes(b"original")
    runtime = tmp_path / "native-engine"
    monkeypatch.setattr(module.native_session, "configured_runtime", lambda: runtime)
    identify = Mock(return_value="godzilla_le")
    monkeypatch.setattr(module.native_card, "identify_game", identify)
    assert player.inspect_image(image) == Game("godzilla_le", str(image))
    identify.assert_called_once_with(runtime, image.resolve(), None)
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


@pytest.mark.parametrize("uses_helper", [True, False])
def test_pairing_prepared_table_adds_missing_helper(player, tmp_path, monkeypatch, uses_helper):
    from spike2_vpx.player import RIG

    table = tmp_path / "Godzilla (PAD).vpx"
    table.write_bytes(b"prepared table")
    script = 'Controller.GameName = "godzilla_le"\n' + (
        'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")' if uses_helper
        else 'CreateObject("Spike2Vpx.Controller")')
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    monkeypatch.setattr(player, "_table_player", lambda: None)
    progress = Mock()

    assert player.prepare_table(Game("godzilla_le", "card.raw"), table, progress).table == str(table)
    assert table.read_bytes() == b"prepared table"
    assert (tmp_path / "PADSPIKE2.vbs").read_bytes() == (RIG / "vpx" / "PADSPIKE2.vbs").read_bytes()
    progress.assert_not_called()


def test_pairing_prepared_table_keeps_existing_helper_and_rejects_wrong_game(player, tmp_path, monkeypatch):
    table = tmp_path / "Godzilla (PAD).vpx"
    table.touch()
    helper = tmp_path / "PADSPIKE2.vbs"
    helper.write_bytes(b"user helper")
    script = 'Controller.GameName = "godzilla_le"\nExecuteGlobal GetTextFile("PADSPIKE2.vbs")'
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    monkeypatch.setattr(player, "_table_player", lambda: None)

    assert player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock()).table == str(table)
    assert helper.read_bytes() == b"user helper"
    helper.unlink()
    with pytest.raises(ValueError, match="prepared for godzilla_le"):
        player.prepare_table(Game("jaws_le", "card.raw"), table, Mock())
    assert not helper.exists()


def test_pairing_prepared_table_preserves_concurrent_helper_and_reports_write_failure(player, tmp_path, monkeypatch):
    from spike2_vpx import vpmu

    table = tmp_path / "Godzilla (PAD).vpx"
    table.touch()
    helper = tmp_path / "PADSPIKE2.vbs"
    script = 'Controller.GameName = "godzilla_le"\nExecuteGlobal GetTextFile("PADSPIKE2.vbs")'
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: script)
    monkeypatch.setattr(player, "_table_player", lambda: None)

    def competing_publish(staged, destination):
        destination.write_bytes(b"concurrent helper")
        raise FileExistsError(destination)

    monkeypatch.setattr(vpmu, "publish", competing_publish)
    assert player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock()).table == str(table)
    assert helper.read_bytes() == b"concurrent helper"
    helper.unlink()
    monkeypatch.setattr(vpmu, "publish", Mock(side_effect=PermissionError("access denied")))
    with pytest.raises(ValueError, match="PADSPIKE2.vbs"):
        player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock())
    assert not helper.exists()
    assert not list(tmp_path.glob(".spike2-helper-*"))


def test_pairing_prepared_table_does_not_replace_helper_directory(player, tmp_path, monkeypatch):
    table = tmp_path / "Godzilla (PAD).vpx"
    table.touch()
    helper = tmp_path / "PADSPIKE2.vbs"
    helper.mkdir()
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nExecuteGlobal GetTextFile("PADSPIKE2.vbs")'))
    monkeypatch.setattr(player, "_table_player", lambda: None)
    with pytest.raises(ValueError, match="PADSPIKE2.vbs"):
        player.prepare_table(Game("godzilla_le", "card.raw"), table, Mock())
    assert helper.is_dir()
    assert not list(tmp_path.glob(".spike2-helper-*"))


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

    bgfx = tmp_path / "VPinballX_BGFX64.exe"
    player.setup.vpx_executable = Mock(return_value=bgfx)
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    monkeypatch.setattr(module.native_session, "configured_runtime", lambda: tmp_path / "native-engine")
    monkeypatch.setattr(module.play_spike2, "require_native_lcd", Mock())
    player.inspect_image = Mock(return_value=Game("jaws_le", "card.raw"))
    launched = Mock()
    monkeypatch.setattr(module.play_spike2, "play_native", launched)
    with pytest.raises(ValueError, match="different title"):
        player.play(Game("godzilla_le", "card.raw", "table.vpx"), Mock())
    launched.assert_not_called()


def test_play_in_vr_refuses_plainly_when_vr_is_unavailable(player, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    player.setup.settings["vr"] = True
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.setup.vpx_executable = Mock(return_value=None)
    why = "the reason Setup gave"
    player.setup.vr_status = Mock(return_value=("", why))
    monkeypatch.setattr(module.native_session, "configured_runtime", lambda: tmp_path / "native-engine")
    launched = Mock()
    monkeypatch.setattr(module.play_spike2, "play_native", launched)
    with pytest.raises(ValueError, match=why):                 # the player is told why
        player.play(Game("godzilla_le", "card.raw", "table.vpx"), Mock())
    launched.assert_not_called()


def play_through(player, tmp_path, monkeypatch, vr, vr_status):
    """Play a game with Enable VR set to *vr* until the launch: what
    play_spike2.play_native and prepare_launch_table were given."""
    from spike2_vpx import player as module

    image, table = tmp_path / "card.raw", tmp_path / "Godzilla (PAD).vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), str(table))
    bgfx = tmp_path / "VPinballX_BGFX64.exe"
    player.setup.settings["vr"] = vr
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.setup.vr_status = vr_status
    player.setup.vpx_executable = lambda vr=False: bgfx
    player.inspect_image = Mock(return_value=game)
    monkeypatch.setattr(module.native_session, "configured_runtime", lambda: tmp_path / "native-engine")
    monkeypatch.setattr(module.play_spike2, "require_native_lcd", Mock())
    monkeypatch.setattr(module.padisplay, "monitors", lambda: [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "primary"}])
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    prepare = Mock(return_value=(table, []))
    monkeypatch.setattr(module.play_spike2, "prepare_launch_table", prepare)
    launched = Mock(return_value=0)
    monkeypatch.setattr(module.play_spike2, "play_native", launched)
    assert player.play(game, Mock()) == 0
    return launched, prepare


def test_play_in_vr_launches_bgfx_in_vr(player, tmp_path, monkeypatch):
    launched, prepare = play_through(player, tmp_path, monkeypatch, True, Mock(return_value=("OpenXR", "")))
    assert launched.call_args.args[1] == (tmp_path / "VPinballX_BGFX64.exe").resolve()
    assert launched.call_args.kwargs["vr"] is True
    assert prepare.call_args.args[4] is True                    # the backbox is fitted for VR


def test_desktop_play_never_waits_on_vr(player, tmp_path, monkeypatch):
    # A broken VR setup must not block play with Enable VR off.
    broken = Mock(side_effect=AssertionError("VR was checked for a desktop game"))
    launched, prepare = play_through(player, tmp_path, monkeypatch, False, broken)
    assert launched.call_args.args[1] == (tmp_path / "VPinballX_BGFX64.exe").resolve()
    assert launched.call_args.kwargs["vr"] is False
    assert prepare.call_args.args[4] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows command-line parsing")
def test_desktop_play_reads_saved_vpx_arguments(player, tmp_path, monkeypatch):
    arguments = '-c1 "Cabinet A"'
    player.save_preferences(100, arguments)
    reloaded = Player(Setup(player.setup.data))
    try:
        launched, _ = play_through(reloaded, tmp_path, monkeypatch, False, Mock())
        assert launched.call_args.kwargs["vpx_arguments"] == arguments
    finally:
        reloaded.setup.log.handlers[0].close()


@pytest.mark.parametrize("custom_cache", [False, True])
def test_zip_import_extracts_one_verified_card_without_using_archive_paths(player, tmp_path, custom_cache):
    cache = tmp_path / "images"
    if custom_cache:
        parent = tmp_path / "Game Cache"
        player.setup.settings["native_cache_parent"] = str(parent)
        cache = parent / "SPIKE2-VPX-SD-Cache"
    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("../../godzilla_1_12_0.RAW", b"card")
        archive.writestr("readme.txt", b"instructions")
    original = source.read_bytes()

    def inspect(path, expected=None, *, progress=None):
        assert path.read_bytes() == b"card"
        return Game("godzilla_le", str(path))

    player.inspect_image = inspect
    events = Mock()
    game, _ = player.read_source(source, progress=events)
    assert game.title == "godzilla_le"
    assert Path(game.image).name.startswith("godzilla_le-1.12.0-")
    assert Path(game.image).parent == cache
    assert Path(game.image).read_bytes() == b"card"
    assert list(cache.iterdir()) == [Path(game.image)]
    assert source.read_bytes() == original
    assert [call.args[1:] for call in events.call_args_list] == [(0, 4), (4, 4), ()]


def test_copy_card_skips_zero_blocks_and_keeps_bytes_identical(player, tmp_path):
    from io import BytesIO
    chunk = 1024 * 1024
    payload = b"A" * chunk + bytes(chunk) + b"B" * 10
    out = tmp_path / "card.raw"
    with out.open("wb") as file:
        holes = Player.copy_card(BytesIO(payload), file, len(payload), "", None)
    assert holes == [(chunk, 2 * chunk)]
    assert out.read_bytes() == payload


def test_zip_import_checks_full_size_when_sparse_is_unavailable(player, tmp_path, monkeypatch):
    from types import SimpleNamespace

    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("card.raw", b"card")
    monkeypatch.setattr("spike2_vpx.storage.set_sparse", Mock(side_effect=OSError("unsupported filesystem")))
    monkeypatch.setattr("spike2_vpx.player.shutil.disk_usage", lambda _: SimpleNamespace(free=2))
    with pytest.raises(ValueError, match="Free up space"):
        player.read_source(source)
    assert not list((tmp_path / "images").iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows disk allocation")
def test_zip_import_with_progress_stays_sparse_before_verification(player, tmp_path, monkeypatch):
    import ctypes
    from ctypes import wintypes
    from types import SimpleNamespace
    from zipfile import ZIP_DEFLATED
    from spike2_vpx.storage import set_sparse

    with (tmp_path / "sparse-support.tmp").open("wb") as probe:
        try:
            set_sparse(probe)
        except OSError as exc:
            if exc.winerror not in (1, 50):
                raise
            pytest.skip("Test filesystem does not support sparse files")

    mib = 1024 * 1024
    payload = b"A" * mib + bytes(5 * mib) + b"B" * mib + bytes(mib)
    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("card.raw", payload)
    get_allocated_size = ctypes.WinDLL("kernel32", use_last_error=True).GetCompressedFileSizeW
    get_allocated_size.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
    get_allocated_size.restype = wintypes.DWORD
    monkeypatch.setattr("spike2_vpx.player.shutil.disk_usage", lambda _: SimpleNamespace(free=4 * mib))

    def inspect(path, expected=None, *, progress=None):
        assert path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_SPARSE_FILE
        assert 0 < get_allocated_size(str(path), None) < 4 * mib
        return Game("godzilla_le", str(path))

    player.inspect_image = inspect
    progress = Mock()
    game, _ = player.read_source(source, progress=progress)
    assert Path(game.image).read_bytes() == payload
    assert progress.call_args_list[0].args[1:] == (0, len(payload))
    assert progress.call_args_list[-2].args[1:] == (len(payload), len(payload))


def test_zip_import_cleans_up_after_disk_full_during_write(player, tmp_path, monkeypatch):
    import errno

    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("card.raw", b"card")
    monkeypatch.setattr(player, "copy_card", Mock(side_effect=OSError(errno.ENOSPC, "disk full")))
    with pytest.raises(ValueError, match="Free up space"):
        player.read_source(source)
    assert not list((tmp_path / "images").iterdir())


def test_zip_import_rejects_ambiguous_images_and_cleans_failed_verification(player, tmp_path):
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
    source = tmp_path / "Stern image.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("godzilla_1_12_0.raw", b"first version")
    identify = Mock(side_effect=lambda path, expected=None, **kwargs: Game("godzilla_le", str(path)))
    monkeypatch.setattr(player, "inspect_image", identify)
    first, _ = player.read_source(source)
    player.save(first)

    # A fresh player uses the saved import record without extracting or inspecting again.
    player.setup.settings = json.loads(player.setup.settings_path.read_text(encoding="utf-8"))
    second, _ = player.read_source(source)
    player.save(second)
    assert second == first
    assert player.library() == [first]
    assert list((tmp_path / "images").iterdir()) == [Path(first.image)]
    identify.assert_called_once()

    Path(first.image).unlink()
    recovered, _ = player.read_source(source)
    assert Path(recovered.image).read_bytes() == b"first version"
    with ZipFile(source, "w") as archive:
        archive.writestr("godzilla_1_13_0.raw", b"new version")
    updated, _ = player.read_source(source)
    assert updated.image_version == "1.13.0"
    assert Path(updated.image).read_bytes() == b"new version"
    assert identify.call_count == 3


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
    monkeypatch.setattr(cabinet, "backglass_available", lambda **_: True)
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
    player.setup.vpx_executable = Mock(return_value=tmp_path / "VPinballX_BGFX64.exe")
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.inspect_image = Mock(return_value=game)
    monkeypatch.setattr(module.native_session, "configured_runtime", lambda: tmp_path / "native-engine")
    monkeypatch.setattr(module.play_spike2, "require_native_lcd", Mock())
    monkeypatch.setattr(module.padisplay, "monitors", lambda: screens)
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: (
        'Controller.GameName = "godzilla_le"\nCreateObject("Spike2Vpx.Controller")'))
    monkeypatch.setattr(module.play_spike2, "prepare_launch_table", lambda cleanup, t, *_, **__: (t, []))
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

    monkeypatch.setattr(module.play_spike2, "play_native", start)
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


def test_newer_managed_card_replaces_the_pairing_and_retires_only_the_old_import(player, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir(parents=True)
    title = "godzilla_le"
    old = Game(title, str(images / "old.raw"), "table.vpx", "1.9.0", favorite=True)
    new = Game(title, str(images / "new.raw"), image_version="1.10.0")
    source = tmp_path / "original.zip"
    external_raw = tmp_path / "external.raw"
    for path in (Path(old.image), Path(new.image), source, external_raw):
        path.touch()
    player.save(old)
    player.save(Game("godzilla_pro", str(external_raw), image_version="1.8.0"))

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
    assert all(path.is_file() for path in (Path(new.image), source, external_raw))


def test_explicit_replacement_keeps_another_version(player, tmp_path):
    images = tmp_path / "images"
    images.mkdir(parents=True)
    game = []
    for name, version in (("old.raw", "1.9.0"), ("new.raw", "1.10.0"), ("other.raw", "1.8.0")):
        image = images / name
        image.touch()
        game.append(Game("godzilla_le", str(image), image_version=version))
    old, new, separate = game
    player.save(old)
    player.save(separate)
    saved, retired = player.install_image(new, previous=old)
    assert saved == new and retired == "1.9.0"
    assert player.library() == [new, separate]
    assert not Path(old.image).exists()
    assert all(Path(row.image).is_file() for row in (new, separate))


def test_desktop_settings_save_preserves_a_frontend_play_timestamp(player, tmp_path):
    game = Game("godzilla_le", str(tmp_path / "card.raw"), str(tmp_path / "table.vpx"))
    player.save(game)
    frontend = Player(Setup(tmp_path, log_to_file=False))
    player.update_game(game, favorite=True)

    frontend.record_played(game)
    played = frontend.library()[0].last_played
    assert played
    assert frontend.library()[0].favorite
    assert not player.library()[0].last_played

    player.save_preferences(55)
    saved = Setup(tmp_path, log_to_file=False)
    assert saved.settings["volume"] == 55
    assert Player(saved).library()[0].last_played == played
    assert player.library()[0].last_played == played


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing")
def test_settings_save_retries_while_windows_reader_has_file_open(player, monkeypatch):
    import spike2_vpx_setup

    player.setup.save()
    player.setup.settings["volume"] = 48
    with player.setup.settings_path.open("rb") as reader:
        wait = Mock(side_effect=lambda _: reader.close())
        monkeypatch.setattr(spike2_vpx_setup, "sleep", wait)
        player.setup.save()

    assert wait.call_count >= 1
    assert json.loads(player.setup.settings_path.read_text(encoding="utf-8"))["volume"] == 48


def test_frontend_play_does_not_restore_a_removed_pairing(player, tmp_path):
    game = Game("godzilla_le", str(tmp_path / "card.raw"), str(tmp_path / "table.vpx"))
    player.save(game)
    frontend = Player(Setup(tmp_path, log_to_file=False))
    player.remove(game)

    frontend.record_played(game)

    assert not frontend.library()
    assert not Player(Setup(tmp_path, log_to_file=False)).library()


def test_remove_pairing_deletes_unshared_managed_card(player, tmp_path):
    image = tmp_path / "images" / "godzilla_le-1.12.0-card.raw"
    image.parent.mkdir()
    image.write_bytes(b"card")
    table = tmp_path / "Godzilla.vpx"
    table.write_bytes(b"table")
    game = Game("godzilla_le", str(image), str(table))
    player.save(game)

    player.remove(game)

    assert not image.exists()
    assert table.is_file()
    assert not player.library()


def test_remove_pairing_is_committed_when_the_managed_card_is_locked(player, tmp_path, monkeypatch):
    image = tmp_path / "images" / "godzilla_le-1.12.0-card.raw"
    image.parent.mkdir()
    image.write_bytes(b"card")
    game = Game("godzilla_le", str(image), str(tmp_path / "Godzilla.vpx"))
    player.save(game)
    real_unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == image:
            raise PermissionError("in use by another process")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked)

    assert player.remove(game) == str(image)
    assert not player.library()
    assert image.is_file()


def test_remove_pairing_keeps_external_and_still_referenced_images(player, tmp_path):
    cached = tmp_path / "images" / "shared.raw"
    cached.parent.mkdir()
    cached.write_bytes(b"cached card")
    first = Game("godzilla_le", str(cached), "first.vpx")
    second = Game("godzilla_le", str(cached), "second.vpx")
    player.setup.settings["games"] = [
        {"title": first.title, "image": first.image, "table": first.table},
        {"title": second.title, "image": second.image, "table": second.table},
    ]

    player.remove(first)

    assert cached.is_file()
    assert player.library() == [second]

    external = tmp_path / "source.raw"
    external.write_bytes(b"source card")
    game = Game("godzilla_pro", str(external))
    player.save(game)
    player.remove(game)

    assert external.is_file()


def test_game_metadata_and_backup_round_trip_without_machine_registration(player, tmp_path):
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
    support.atomic_write(path, module.json.dumps(support.backup(player.setup.settings)).encode())
    data = support.read_backup(path)
    assert "restart_boot" not in data["preferences"]
    player.setup.settings["games"] = []
    player.restore(data)
    assert player.library()[0].favorite
    assert player.setup.settings["volume"] == 55
    assert player.setup.settings["restart_boot"] == "machine-only"
    assert player.profiles()["Desktop"] == {"lcd": "windowed"}
    assert player.profiles()["Cabinet"] == region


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


def test_support_zip_exports_the_preview_without_raw_logs(player, tmp_path):
    from spike2_vpx import support
    from spike2_vpx_setup import Check

    player.log_path.write_text("Normal start\nERROR opening C:\\Users\\example\\table.vpx\n")
    player.setup.settings["vpx_arguments"] = r'-ini "C:\Users\OtherProfile\Private\VPX.ini" -DisableTrueFullscreen'
    preview = support.report(player.setup, {"vpx": Check("Ready", "VPX 10.8.0 · local")})
    assert "VPX 10.8.0" in preview
    assert "ERROR opening [path removed]" in preview
    assert "example" not in preview and "Normal start" not in preview
    assert "VPX launch arguments: -ini [path removed] -DisableTrueFullscreen" in preview
    assert "OtherProfile" not in preview
    path = tmp_path / "support.zip"
    support.write_report(path, preview)
    with ZipFile(path) as bundle:
        assert bundle.namelist() == ["support-report.txt"]
        assert bundle.read(bundle.namelist()[0]).decode() == preview


def test_support_report_records_native_launches_and_failures(player, tmp_path, monkeypatch):
    from spike2_vpx import support

    launched, _ = play_through(player, tmp_path, monkeypatch, False, Mock())
    game = player.inspect_image.return_value

    def completes(*_, progress, **_options):
        progress("Playing", True)
        return 0

    launched.side_effect = completes
    for _ in range(support.LAUNCHES):
        assert player.play(game, Mock()) == 0
    player.inspect_image.side_effect = ValueError("The card is missing")
    with pytest.raises(ValueError, match="The card is missing"):
        player.play(game, Mock())

    recent = support.launches(player.setup.log_path)
    assert len(recent) == support.LAUNCHES
    played, failed = map("\n".join, recent[-2:])
    assert "Godzilla (PAD).vpx" in played and "VPinballX_BGFX64.exe" in played
    assert "1 screen(s)" in played and "Checking files" in played
    assert "VPX exit code 0" in played and "before play began" not in played
    assert "before play began: The card is missing" in failed


def test_support_report_includes_native_diagnostics_and_redacts_logs(player, tmp_path, monkeypatch):
    import padlaunch
    import play_spike2
    from spike2_vpx import support

    player.setup.settings["games"] = [{"title": "godzilla_le", "image": "card.raw",
                                       "table": "Godzilla.vpx", "image_version": "1.2.0"}]
    player.setup.vpx_executable = lambda vr=False: tmp_path / "VPinballX_BGFX64.exe"
    ini = tmp_path / "VPinballX.ini"
    ini.write_text("[ScoreView]\nScoreViewOutput = 2\n[Plugin.B2S]\nEnable = 1\n")
    monkeypatch.setattr(play_spike2, "bgfx_ini", lambda _: ini)
    monkeypatch.setattr(padlaunch, "table_map", lambda _: {"trough": {"switches": [70], "balls": 1}})
    directory = player.setup.log_path.parent
    controller = directory / "play" / "controller.log"
    controller.parent.mkdir()
    controller.write_text(f"10:00:00 {padlaunch.CONTROLLER_RUN} previous\nold session only\n"
                          f"10:01:00 {padlaunch.CONTROLLER_RUN} godzilla_le\n"
                          "10:01:01 handed the game 1 switch(es) the table set while it booted: 70=1\n"
                          "10:01:02 sw 1070 -> id 70 = 0\n")
    engine = directory / "native" / "latest.log"
    engine.parent.mkdir()
    engine.write_text("Card D:\\My Cards\\secret.raw\nTested card build 1.2.0\n"
                      f"ERROR opening {Path.home() / 'game.cfg'}\nContact player@example.com\n")

    preview = support.report(player.setup, {})

    assert "Windows-native" in preview and "Native runtime: Tested card build 1.2.0" in preview
    assert "godzilla_le: SD card 1.2.0, table Godzilla.vpx" in preview
    assert "[ScoreView] ScoreViewOutput = 2" in preview and "[Plugin.B2S] Enable = 1" in preview
    assert "1 when the game came up, at most 1, 0 at the end" in preview
    assert "switch 1070: 1" in preview and "old session only" not in preview
    assert "Last native engine log" in preview and "[email removed]" in preview
    assert "secret.raw" not in preview and str(Path.home()) not in preview and "player@example.com" not in preview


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


def test_player_prunes_superseded_and_removed_native_table_caches(tmp_path):
    from contextlib import ExitStack
    from unittest.mock import patch
    import play_spike2

    cache_dir = play_spike2.native_table_cache(tmp_path)
    table_v1 = tmp_path / "Godzilla v1 (PAD).vpx"
    table_v2 = tmp_path / "Godzilla v2 (PAD).vpx"
    other_table = tmp_path / "Rush (PAD).vpx"
    for p in (table_v1, table_v2, other_table):
        p.write_bytes(p.name.encode("utf-8"))

    with patch.object(play_spike2, "prepare_in_place", return_value=[]), \
            patch("vrfit.backbox_in_place", return_value=[]):
        for p, title in ((table_v1, "godzilla_le"), (table_v2, "godzilla_le"),
                         (other_table, "rush_le")):
            with ExitStack() as cleanup:
                play_spike2.prepare_launch_table(cleanup, p, "script", title, False, True, cache_dir=cache_dir)

    scope_v1 = cache_dir / play_spike2.table_cache_scope(table_v1)
    scope_v2 = cache_dir / play_spike2.table_cache_scope(table_v2)
    scope_other = cache_dir / play_spike2.table_cache_scope(other_table)

    # Pre-populate a legacy pre-0.8.4 cache folder and a stale script-upgrade marker.
    legacy = cache_dir / ("0" * 24)
    legacy.mkdir(parents=True)
    (legacy / "desktop-old.vpx").write_bytes(b"legacy")
    upgrades = cache_dir / "script-upgrades"
    upgrades.mkdir()
    (upgrades / ("1" * 64)).write_text("bad", encoding="ascii")

    setup = Setup(tmp_path, log_to_file=False)
    g1 = Game("godzilla_le", str(tmp_path / "g.raw"), str(table_v1))
    g2 = Game("rush_le", str(tmp_path / "r.raw"), str(other_table))
    setup.settings["games"] = [
        {"title": g1.title, "image": g1.image, "table": g1.table},
        {"title": g2.title, "image": g2.image, "table": g2.table},
    ]
    setup.save()

    # Opening Player prunes legacy/unlisted scopes and stale script-upgrade markers, keeping active ones.
    p = Player(setup)
    assert not legacy.exists()
    assert not upgrades.exists()
    assert scope_v1.exists()
    assert scope_other.exists()
    assert not scope_v2.exists()
    cached_other = list(scope_other.glob("*.vpx"))
    assert len(cached_other) == 1
    assert cached_other[0].name.startswith("rush_le-rush-pad-desktop-")

    # Re-create v2 cache as if freshly prepared, then supersede g1's table with table_v2 via save().
    with patch.object(play_spike2, "prepare_in_place", return_value=[]), \
            patch("vrfit.backbox_in_place", return_value=[]):
        with ExitStack() as cleanup:
            play_spike2.prepare_launch_table(cleanup, table_v2, "script", "godzilla_le", False, True, cache_dir=cache_dir)
    assert scope_v2.exists()

    p.save(Game("godzilla_le", g1.image, str(table_v2)))
    assert not scope_v1.exists()
    assert scope_v2.exists()
    assert scope_other.exists()

    # Removing Rush removes Rush's cache folder too.
    p.remove(g2)
    assert not scope_other.exists()
    assert not cached_other[0].exists()
    assert scope_v2.exists()


def test_player_prepare_table_prefers_ready_builds_on_map_and_updates_in_place(player, tmp_path, monkeypatch):
    import padvpx

    remix = tmp_path / "TMNT Remix.vpx"
    remix.write_bytes(b"remix")
    glider = tmp_path / "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx"
    glider.write_bytes(b"authors glider")
    legacy_glider = tmp_path / "Teenage Mutant Ninja Turtles with Glider (PAD).vpx"
    legacy_glider.write_bytes(b"previous prepared table")
    glider.with_name(glider.stem + ".script.vbs").write_text("' old script\n", encoding="utf-8")
    glider.with_name(glider.stem + ".patch.json").write_text('{"title": "turtles_pro"}', encoding="utf-8")

    monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "VPinballX_BGFX64.exe")
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: (10, 9, 0, 7122))
    monkeypatch.setattr("play_spike2.embedded_script", lambda p: (
        'Controller.GameName = "turtles_le_glider"\nCreateObject("Spike2Vpx.Controller")'
        if Path(p) != remix else "tmnt_104 Bigus / Cheese3075"))

    seen = {}

    def fake_patch(src, outdir, *, title=None, **_kwargs):
        seen["src"] = Path(src)
        seen["title"] = title
        out_dir = Path(outdir)
        assert (out_dir / glider.name).read_bytes() == b"authors glider"
        assert (out_dir / (glider.stem + ".script.vbs")).is_file()
        assert (out_dir / (glider.stem + ".patch.json")).is_file()
        backup = out_dir / padvpx.BACKUPS / glider.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(b"authors glider")
        (out_dir / glider.name).write_bytes(b"merged glider")
        (out_dir / (glider.stem + ".script.vbs")).write_text("' merged script\n", encoding="utf-8")
        return 0

    monkeypatch.setattr(padvpx, "patch", fake_patch)
    monkeypatch.setattr(padvpx, "require_table_player", lambda *_args, **_kwargs: None)
    prepared = player.prepare_table(Game("turtles_le", str(tmp_path / "card.raw")), remix, Mock())

    assert seen == {"src": remix, "title": "turtles_le_glider"}
    assert Path(prepared.table) == glider
    assert glider.read_bytes() == b"merged glider"
    assert legacy_glider.read_bytes() == b"previous prepared table"
    assert (tmp_path / padvpx.BACKUPS / glider.name).read_bytes() == b"authors glider"
    assert not tmp_path.joinpath("Teenage Mutant Ninja Turtles LE with Glider 2 (PAD).vpx").exists()


def test_supported_tables_exposes_builds_on_and_prepare_table_calls_choose_map(player, tmp_path, monkeypatch):
    import padvpx

    glider_row = next(row for row in supported_tables() if row.map_id == "turtles_le_glider")
    assert "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx" in glider_row.builds_on

    remix = tmp_path / "TMNT Remix.vpx"
    remix.write_bytes(b"remix")
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "VPinballX_BGFX64.exe")
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: (10, 9, 0, 7122))
    monkeypatch.setattr("play_spike2.embedded_script", lambda _: "tmnt_104 Bigus / Cheese3075")
    monkeypatch.setattr(padvpx, "require_table_player", lambda *_args, **_kwargs: None)

    picked = []

    def fake_choose(matches):
        picked.extend(title for title, _ in matches)
        return next(item for item in matches if item[0] == "turtles_le")

    def fake_patch(src, outdir, *, title=None, **_kwargs):
        out = Path(outdir) / padvpx.maps()[title]["output"]
        out.write_bytes(b"patched")
        return 0

    monkeypatch.setattr(padvpx, "patch", fake_patch)
    monkeypatch.setattr(player, "compatible", Mock())
    prepared = player.prepare_table(Game("turtles_le", str(tmp_path / "card.raw")), remix, Mock(),
                                    choose_map=fake_choose)
    assert set(picked) >= {"turtles_le", "turtles_le_glider"}
    assert Path(prepared.table).name == padvpx.maps()["turtles_le"]["output"]


def test_player_cache_usage_clear_and_diagnostic_preferences(player, tmp_path):
    from contextlib import ExitStack
    from unittest.mock import patch
    import play_spike2

    cache_dir = play_spike2.native_table_cache(tmp_path)
    table = tmp_path / "Godzilla (PAD).vpx"
    table.write_bytes(b"table-bytes")
    with patch.object(play_spike2, "prepare_in_place", return_value=[]), \
            patch("vrfit.backbox_in_place", return_value=[]):
        with ExitStack() as cleanup:
            play_spike2.prepare_launch_table(cleanup, table, "script", "godzilla_le", False, True, cache_dir=cache_dir)
    count, size = player.table_cache_usage()
    assert count == 1 and size >= len(b"table-bytes")
    player.clear_table_cache()
    assert player.table_cache_usage() == (0, 0)

    assert player.setup.hardware_video_enabled() is True
    assert player.setup.perf_log_enabled() is False
    player.setup.set_hardware_video(False)
    player.setup.set_perf_log(True)
    assert player.setup.hardware_video_enabled() is False
    assert player.setup.perf_log_enabled() is True


def test_prepare_table_preserves_matching_readonly_helper_and_updates_stale_readonly(player, tmp_path, monkeypatch):
    import stat
    import padvpx
    from spike2_vpx.player import RIG, _install_helper

    foo = tmp_path / "Foo Fighters (Original).vpx"
    foo.write_bytes(b"foo")
    helper_bytes = (RIG / "vpx" / "PADSPIKE2.vbs").read_bytes()
    dest_helper = tmp_path / "PADSPIKE2.vbs"
    dest_helper.write_bytes(helper_bytes)
    dest_helper.chmod(stat.S_IREAD)

    try:
        monkeypatch.setattr(player.setup, "vpx_executable", lambda: tmp_path / "VPinballX_BGFX64.exe")
        monkeypatch.setattr("vpxsetup.vpx_file_version", lambda _: (10, 9, 0, 7122))
        monkeypatch.setattr("play_spike2.embedded_script", lambda _: "foo_fighters_pro")
        monkeypatch.setattr(padvpx, "require_table_player", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(padvpx, "fitting", lambda *_args, **_kwargs: [
            ("foo_fighters_pro", {"game": "foo_fighters_pro", "output": "Foo Fighters Pro (PAD).vpx", "table": {}})
        ])

        def fake_patch(src, outdir, *, title=None, **_kwargs):
            (Path(outdir) / "Foo Fighters Pro (PAD).vpx").write_bytes(b"prepared")
            return 0

        monkeypatch.setattr(padvpx, "patch", fake_patch)
        monkeypatch.setattr(player, "compatible", Mock())

        prepared = player.prepare_table(Game("foo_fighters_pro", str(tmp_path / "card.raw")), foo, Mock())
        assert Path(prepared.table).name == "Foo Fighters Pro (PAD).vpx"
        assert dest_helper.read_bytes() == helper_bytes

        stale_dest = tmp_path / "stale" / "PADSPIKE2.vbs"
        stale_dest.parent.mkdir()
        stale_dest.write_bytes(b"stale-helper")
        stale_dest.chmod(stat.S_IREAD)
        staged = tmp_path / "staged-PADSPIKE2.vbs"
        staged.write_bytes(helper_bytes)
        _install_helper(staged, stale_dest)
        assert stale_dest.read_bytes() == helper_bytes

        locked_src = tmp_path / "locked-PADSPIKE2.vbs"
        locked_src.write_bytes(b"new-helper")
        locked_dest = tmp_path / "locked" / "PADSPIKE2.vbs"
        locked_dest.parent.mkdir()
        locked_dest.write_bytes(b"old-helper")
        monkeypatch.setattr(Path, "replace", Mock(side_effect=PermissionError(13, "Access is denied")))
        _install_helper(locked_src, locked_dest)
        assert locked_dest.read_bytes() == b"new-helper"

        monkeypatch.setattr("shutil.copyfile", Mock(side_effect=PermissionError(13, "Access is denied")))
        locked_dest.write_bytes(b"still-different")
        with pytest.raises(PermissionError, match="Could not update .*PADSPIKE2\\.vbs"):
            _install_helper(locked_src, locked_dest)
    finally:
        for path in (dest_helper, tmp_path / "stale" / "PADSPIKE2.vbs"):
            if path.exists():
                path.chmod(stat.S_IWRITE)




@pytest.fixture
def linked_game(tmp_path):
    target = tmp_path / "Shared files"
    target.mkdir()
    alias = tmp_path / "VPX B"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(alias))
    else:
        alias.symlink_to(target, target_is_directory=True)
    for name in ("demo.zip", "backup.raw", "Native.vpx", "VPMU.vpx"):
        (target / name).touch()
    return Game("demo", str(alias / "demo.zip"), str(alias / "Native.vpx"),
                imported_set="demo", native_pack="pack", source_card=str(alias / "backup.raw"),
                vpmu_table=str(alias / "VPMU.vpx"))


def test_linked_pairing_recheck_and_legacy_redirect(player, linked_game, tmp_path, monkeypatch):
    import padlaunch

    player.save(linked_game)
    monkeypatch.setattr(padlaunch, "DATA_ROOT", str(tmp_path))
    target = tmp_path / "Shared files"
    assert padlaunch.shared_card("demo", target / "backup.raw") == linked_game.image
    read = Mock(return_value=(linked_game, "verified"))
    monkeypatch.setattr(player, "read_source", read)
    assert player.prepare_image(target / "demo.zip", linked_game) == (linked_game, "verified")
    read.assert_called_once_with(target / "demo.zip", linked_game, progress=None)


def test_export_linked_shared_rom(player, linked_game, tmp_path, monkeypatch):
    import play_spike2
    from spike2_vpx import shared_rom

    guest = Mock()
    monkeypatch.setattr(shared_rom, "guest", guest)
    monkeypatch.setattr(player, "preflight", lambda game: [])
    monkeypatch.setattr(player, "compatible", Mock())
    monkeypatch.setattr(play_spike2, "embedded_script", Mock())
    script = tmp_path / "Launch.bat"
    player.export(linked_game, script)
    guest.assert_called_once_with(player.setup.data, linked_game)
    assert script.is_file()
    other = tmp_path / "demo.zip"
    other.touch()
    with pytest.raises(ValueError, match="existing .raw"):
        player.inspect_image(other, linked_game)


def test_exported_launch_matches_linked_pairing(player, linked_game, tmp_path, monkeypatch):
    import play_spike2
    import spike2_vpx_setup

    player.save(linked_game)
    monkeypatch.setattr(spike2_vpx_setup, "Setup", lambda: player.setup)
    monkeypatch.setattr(Player, "preflight", lambda *_: [])
    play = Mock(return_value=0)
    monkeypatch.setattr(Player, "play", play)
    target = tmp_path / "Shared files"
    for card, table in (("demo.zip", "Native.vpx"), ("backup.raw", "VPMU.vpx")):
        play_spike2.play_app_game("demo", target / card, target / table, 10)
        assert play.call_args.args[0] == linked_game
    for card, table in ((tmp_path / "demo.zip", target / "Native.vpx"),
                        (target / "demo.zip", tmp_path / "Native.vpx")):
        with pytest.raises(ValueError, match="Restore"):
            play_spike2.play_app_game("demo", card, table, 10)
    assert play.call_count == 2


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


def test_deferred_player_does_not_prune_on_construction(tmp_path, monkeypatch):
    prune = Mock()
    monkeypatch.setattr(Player, "prune_table_cache", prune)
    setup = Setup(tmp_path)
    try:
        Player(setup, prune=False)
        prune.assert_not_called()
        Player(setup)
        prune.assert_called_once_with()
    finally:
        setup.log.handlers[0].close()


def test_library_saves_prune_the_table_cache_only_when_tables_change(player, tmp_path, monkeypatch):
    prune = Mock()
    monkeypatch.setattr(player, "prune_table_cache", prune)
    game = Game("godzilla_le", str(tmp_path / "godzilla.raw"), table=str(tmp_path / "Godzilla.vpx"))
    player.save(game)                                    # a new table
    assert prune.call_count == 1
    game = player.update_game(game, favorite=True)       # same tables
    game = player.update_game(game, artwork=str(tmp_path / "art.png"))
    assert prune.call_count == 1
    game = player.update_game(game, table=str(tmp_path / "Godzilla v2.vpx"))
    assert prune.call_count == 2
    player.remove(game)
    assert prune.call_count == 3
    assert player.library() == []


def test_bundled_maps_are_cached_until_a_map_file_changes(tmp_path, monkeypatch):
    import padlaunch
    import padvpx

    kit = Path(padvpx.HERE)
    for name in ("godzilla_le.vpxmap.json", "turtles_le.vpxmap.json", "turtles_le_glider.vpxmap.json"):
        (tmp_path / name).write_bytes((kit / name).read_bytes())
    monkeypatch.setattr(padvpx, "HERE", str(tmp_path))
    reads = Mock(side_effect=padlaunch.read_table_map)
    monkeypatch.setattr(padlaunch, "read_table_map", reads)

    first = padvpx.maps()
    assert set(first) == {"godzilla_le", "turtles_le", "turtles_le_glider"}
    assert reads.call_count == 3
    first["godzilla_le"]["detect"].append("changed by a caller")
    second = padvpx.maps()
    assert reads.call_count == 3                          # served from the cache
    assert "changed by a caller" not in second["godzilla_le"]["detect"]
    assert "map_revision" in padvpx.maps(include_revision=True)["godzilla_le"]
    assert reads.call_count == 6                          # cached separately with revisions

    edited = tmp_path / "godzilla_le.vpxmap.json"
    mapping = json.loads(edited.read_text(encoding="utf-8-sig"))
    mapping["output"] = "Edited (PAD).vpx"
    edited.write_text(json.dumps(mapping), encoding="utf-8")
    os.utime(edited, ns=(time.time_ns(), time.time_ns() + 10**9))
    assert padvpx.maps()["godzilla_le"]["output"] == "Edited (PAD).vpx"
    (tmp_path / "turtles_le_glider.vpxmap.json").unlink()
    assert "turtles_le_glider" not in padvpx.maps()
