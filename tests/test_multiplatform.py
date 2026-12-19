"""Synthetic platforms exercise the import-to-VPX boundary without executing a table."""

from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import collection, community, matching, platforms, vpmu
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup


@pytest.fixture
def machine(tmp_path, monkeypatch):
    def make(key):
        system = platforms.machine(key)
        record = {**system, "files": {"root/program": [4, zlib.crc32(b"demo")]}}
        monkeypatch.setattr(platforms, "data", lambda: ({"cgc": "Chicago Gaming", "pedretti": "Pedretti Gaming"},
                                                        {}, {"sets": {key: record}}))
        source = tmp_path / "renamed.zip"
        with ZipFile(source, "w") as archive:
            archive.writestr("root/program", b"demo")
            if key == "gbust_117h":
                archive.writestr("game", b"game")
                archive.writestr("image.bin", b"data")
            for name in record.get("required", ()):
                archive.writestr(name, b"library")
        return source
    return make


@pytest.mark.parametrize("key", ["afmr_100", "mmr_300", "mbr_103", "ccr_115", "ccr_117", "pulpf_102", "fh2_11"])
def test_external_launch(machine, tmp_path, monkeypatch, key):
    source = machine(key)
    setup = Setup(tmp_path / "profile")
    player = Player(setup)
    home = tmp_path / "Visual PinMAME"
    home.mkdir()
    monkeypatch.setattr(player, "import_home", lambda: home)
    game, _ = player.prepare_image(source)
    assert Path(game.image) == home / "roms" / (key + ".zip")
    assert game.imported_set == key and game.uses_vpmu and game.name == platforms.machine(key)["title"]
    table = tmp_path / "table.vpx"
    table.touch()
    loader = "cgc.vbs" if key == "pulpf_102" else "WPC.vbs"
    script = f'Const cGameName = "{key}"\nLoadVPMALT "", "{loader}", 3.61'
    sidecar = table.with_suffix(".vbs")
    sidecar.write_text(script + '\n\' CreateObject("VPMU.Controller")')
    with pytest.raises(ValueError, match="VPMU.Controller"):
        player.prepare_table(game, table, Mock())
    controller = 'Set Controller = CreateObject("VPMU.Controller")\n'
    sidecar.write_text(controller + script.replace(loader, "WPC.vbs" if key == "pulpf_102" else "cgc.vbs"))
    with pytest.raises(ValueError, match="needs"):
        player.prepare_table(game, table, Mock())
    sidecar.write_text(controller + script)
    game = player.prepare_table(game, table, Mock())
    player.save(game)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    exe = tmp_path / "VPX.exe"
    exe.touch()
    monkeypatch.setattr(setup, "vpx_executable", lambda vr: exe)
    monkeypatch.setattr("vpxsetup.vpx_is_bgfx", lambda exe: True)
    monkeypatch.setattr("vpxsetup.vpx_file_version", lambda exe: (10, 9, 0, 7092))
    monkeypatch.setattr("vpxsetup._is_amd64_pe", lambda exe: True)
    plugin = tmp_path / "plugins" / "vpmu"
    plugin.mkdir(parents=True)
    for name in ("plugin.cfg", "plugin-vpmu64.dll", "vpmu64.dll", "libEGL.dll", "libGLESv2.dll"):
        (plugin / name).touch()
    (plugin / "plugin.cfg").write_text('[configuration]\nid="VPMU"\nversion="1.2.8"\n'
                                       '[libraries]\nwindows.x64="plugin-vpmu64.dll"')
    ini = tmp_path / "VPX.ini"
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    monkeypatch.setattr("play_spike2._effective_bgfx_ini", lambda *_: ini)
    with pytest.raises(ValueError, match=loader):
        player.play(game, Mock(), vr=False, vpx_arguments="")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / loader).touch()
    popen = Mock(return_value=nullcontext(Mock(wait=lambda: 0)))
    monkeypatch.setattr(vpmu.subprocess, "Popen", popen)
    assert player.play(game, Mock(), vr=False, vpx_arguments="") == 0
    assert popen.call_args.args[0][-2:] == ["-play", str(table)]
    assert (home / "roms" / (key + ".zip")).read_bytes() == source.read_bytes()
    assert "PinMAMEPath" not in ini.read_text()
    for handler in setup.log.handlers:
        handler.close()


def test_builder_only_and_publish(machine, tmp_path, monkeypatch):
    key = "gbust_117h"
    source = machine(key)
    with pytest.raises(ValueError, match="building only"):
        vpmu.inspect_set(source, allow_card=True)
    def build(inputs, output, progress):
        assert inputs[0] == "--machine"
        staged = output / "game.zip"
        staged.write_bytes(source.read_bytes())
        return staged
    monkeypatch.setattr(vpmu, "run_builder", build)
    target = tmp_path / "built.zip"
    vpmu.build_machine([source], target, key, Mock())
    assert target.read_bytes() == source.read_bytes()
    with pytest.raises(ValueError, match="Existing"):
        vpmu.build_machine([source], target, key, Mock())


def test_funhouse_requires_kit_files(machine):
    source = machine("fh2_11")
    with ZipFile(source, "w") as archive:
        archive.writestr("root/program", b"demo")
    with pytest.raises(ValueError, match="kit card"):
        vpmu.inspect_set(source)


def test_rank_patches_sets_and_local_filenames():
    game = Game("godzilla_le", "card.raw")
    key = "godzilla_116h"
    rows = [
        community.Listing("VPMU", "Godzilla Pro", "", "", rom="godzilla_116"),
        community.Listing("Patches & Maps", "Bonus", "Godzilla / Pro", ""),
        community.Listing("Tables", "Custom VPX", "Godzilla / LE", ""),
        community.Listing("VPMU", "Godzilla LE", "", "", rom=key),
        community.Listing("Tables", "Other game", "Unrelated / LE", ""),
    ]
    local = collection.Asset("VPX", "Custom VPX.vpx")
    ranked = matching.recommendations(game, key, rows, [local])
    assert [r[1] for r in ranked] == ["Set matches", "Local filename", "Other edition", "Set mismatch"]
    assert ranked[1][2] == local
    assert matching.recommendations(game, key, rows, [local, local])[1][2] is None
    assert matching.local_match(game, key, collection.Asset("DIF", "Godzilla Limited Edition.dif")) == "Name only"
    assert matching.local_match(game, key, collection.Asset("VPX", "wrong.vpx", rom="godzilla_116")) == "Set mismatch"
    assert not matching.local_match(game, key, collection.Asset("DIF", "NotGodzilla.dif"))


@pytest.mark.parametrize("title", ["_", "--"])
def test_recommendations_accept_titles_without_alphanumeric_characters(title):
    assert matching.recommendations(Game(title, "card.raw"), "", [], []) == []


def test_dif_base_proposes_only_unambiguous_filename():
    patch = collection.Asset("DIF", "folder/Custom (VPMU).dif")
    game = Game("test", "card.raw", original_table="source/Custom.vpx")
    assert matching.dif_base(game, patch) == Path(game.original_table)
    game = Game("test", "card.raw", original_table="source/Custom.vpx", vpmu_original="other/Custom.vpx")
    assert matching.dif_base(game, patch) is None
    assert matching.dif_base(game, collection.Asset("DIF", "wrong.dif")) is None
