"""Synthetic ZIPs only. No game software or installed VPX is needed."""

from pathlib import Path
import subprocess
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import vpmu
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
def player(tmp_path):
    setup = Setup(tmp_path)
    yield Player(setup)
    for handler in setup.log.handlers:
        handler.close()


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


@pytest.mark.parametrize("managed", [False, True])
def test_vpmu_launch_isolated_from_native_runtime(player, tmp_path, rom, monkeypatch, managed):
    from spike2_vpx import standalone
    if managed:
        (tmp_path / standalone.MARKER).touch()
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    exe = tmp_path / "VPX.exe"
    exe.touch()
    table = tmp_path / "table.vpx"
    table.touch()
    source = write_set(tmp_path / "import.zip")
    game = Game(rom.title, str(source), imported_set=rom.name, vpmu_table=str(table))
    player.save(game)
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr: exe)
    monkeypatch.setattr("vpxsetup.vpx_is_bgfx", lambda exe: True)
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda exe: (10, 9, 0, 1))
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

    def launch(args, cwd):
        assert args[0] == str(exe) and args[-2:] == ["-play", str(table)]
        session = Path(args[args.index("-Ini") + 1])
        assert "PinMAMEPath" in session.read_text()
        with session.open("a") as f:
            f.write("\n[Input]\nMapping.LaunchBall = 42\nMapping.Empty = \n")
        assert (player.setup.data / "vpmu/pinmame/roms/dpool_116h.zip").is_file()
        from contextlib import nullcontext
        return nullcontext(Mock(wait=lambda: 0))

    monkeypatch.setattr(subprocess, "Popen", launch)
    assert player.play(game, Mock(), vr=False, vpx_arguments="") == 0
    assert "PinMAMEPath" not in ini.read_text()
    assert ("Mapping.LaunchBall = 42" in ini.read_text()) == managed
    assert "Mapping.Empty" not in ini.read_text() and "Spike2LCD" not in ini.read_text()
    assert not (tmp_path / "pinmame").exists()
    assert player.library()[0].last_played


@pytest.mark.skipif(not vpmu.BUILDER.exists(), reason="Build the native VPMU helper first")
def test_upstream_catalog_and_bad_card(tmp_path):
    assert vpmu.catalog()["dpool_116h"].title == "deadpool_le"
    path = tmp_path / "renamed.raw"
    path.write_bytes(bytes(512))
    with pytest.raises(ValueError, match="could not build"):
        vpmu.build(path, tmp_path, Mock())
    assert path.read_bytes() == bytes(512)


def test_vpmu_only_card_can_be_imported_without_a_native_map(player, tmp_path, rom, monkeypatch):
    image = tmp_path / "card.raw"
    image.touch()
    monkeypatch.setattr(vpmu, "BUILDER", image)
    monkeypatch.setattr("native_session.configured_runtime", lambda: tmp_path)
    monkeypatch.setattr("native_card.identify_game", lambda *_: rom.title)
    monkeypatch.setattr("padvpx.maps", lambda: {})
    game, _ = player.prepare_image(image)
    assert game.uses_vpmu and not game.imported_set
    assert game.image == str(image)


def test_card_zip_keeps_native_path_without_vpmu(player, tmp_path, monkeypatch):
    path = tmp_path / "input.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("card.raw", b"test")
    game = Game("deadpool_le", "card.raw")
    monkeypatch.setattr(player, "import_archive", Mock(return_value=game))
    monkeypatch.setattr(vpmu, "catalog", Mock(side_effect=AssertionError))
    assert player.prepare_image(path)[0] == game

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
        if extra:
            assert extra[0] == "--map" and extra[1].name == "resolved.shadow.json"
            assert extra[2:] == ("--set", rom.name)
        output.write_bytes(b"patched")
        output.with_suffix(".nix").write_text("display")
        return "upstream report"

    mapping = tmp_path / "trusted.shadow.json"
    mapping.write_text('{"title":"deadpool_le", "switches":{}, "trough":{"switches":[1]}}')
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
    for flag in ("--map", "--set", "--rom", "--output"):
        assert flag in help_text
