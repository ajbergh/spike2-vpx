"""Synthetic shared ROMs. No installed player, application state or firmware."""

from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import tarfile
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import batch, shared_rom, vpmu
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup
import native_card
import native_session


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    player = Player(Setup(tmp_path, log_to_file=False))
    directory = tmp_path / "images"
    directory.mkdir()
    card = directory / ("demo-1-" + "1" * 32 + ".raw")
    card.write_bytes(b"synthetic")
    source = tmp_path / "backup.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("test.raw", card.read_bytes())
    game = Game("demo", str(card), table="legacy.vpx", favorite=True, image_version="1")
    player.setup.settings["zip_imports"] = {str(source): {"game": asdict(game)}}
    player.setup.settings["pairing_history"] = [asdict(replace(game, table="earlier.vpx"))]
    player.save(game)
    profile = native_card.CardProfile("demo", 2, 1, 5, "/demo", sha256(b"program").hexdigest(),
                                      {}, "test", False)
    monkeypatch.setattr(native_session, "configured_runtime", lambda: tmp_path)
    monkeypatch.setattr(native_card, "derive_profile", lambda *a: profile)
    monkeypatch.setattr(native_card, "identify_game", lambda *a: "demo")
    monkeypatch.setattr(native_card, "CardReader", Mock())
    native_card.CardReader.return_value._inspect.return_value = b"local"
    monkeypatch.setattr(native_card, "boot_switches_for", lambda *a: "")
    monkeypatch.setattr(player, "inspect_image", lambda path, *a, **kw: replace(game, image=str(path)))
    item = vpmu.RomSet("demo_100", "demo", "1", {"game": (7, zlib.crc32(b"program"))})
    monkeypatch.setattr(vpmu, "catalog", lambda: {item.name: item})
    def build(image, work, progress):
        path = work / "demo.zip"
        with ZipFile(path, "w") as archive:
            for name in ("game", "image.bin", "boot/zImage", "root/lib/test", "media/sample"):
                archive.writestr(name, b"program")
        return path
    monkeypatch.setattr(vpmu, "build", build)
    return player, game


def test_shared_roundtrip_and_tar(legacy, tmp_path, monkeypatch):
    player, game = legacy
    entry = batch.Entry(Path(game.image), game)
    entry.perform(player, "Share ROMs", Mock())
    shared, = player.library()
    assert shared == entry.game and shared.favorite and shared.active_table == game.table
    assert shared.imported_set == "demo_100" and shared.source_card == game.image
    assert player.setup.settings["pairing_history"][0]["image"] == shared.image
    assert not player.retire_card(game)
    assert player.install_image(game)[0] == shared
    assert player.update_game(shared, preferred_engine="vpmu").uses_vpmu
    assert player.update_game(shared, preferred_engine="unspike") == shared
    guest = shared_rom.guest(tmp_path, shared)
    monkeypatch.setattr(native_session.padlaunch, "game_for", lambda _: game.title)
    assert native_session.registered_guest(tmp_path, "demo", Path(shared.image).resolve()) == guest
    path = guest.stage(tmp_path, lambda: False)
    with tarfile.open(path) as archive:
        for name in ("games/demo/game", "games/demo/media/sample", "lib/test", "mnt/boot/zImage"):
            assert archive.extractfile(name).read() == b"program"
        assert archive.extractfile("usr/lib/libasound.so.2").read() == b"local"
        assert "profile.json" not in archive.getnames()
    command = native_card.engine_command(tmp_path, shared.image, guest.profile, tmp_path, tmp_path, guest_tar=path)
    assert command[1:3] == ["--tar", str(path)] and "--card" not in command
    entry.perform(player, "Restore cards", Mock())
    assert player.library() == [game] and Path(shared.image).exists()
    with pytest.raises(ValueError, match="companion"):
        native_session.registered_guest(tmp_path, "demo", Path(shared.image).resolve())


def test_native_save_path_checked_before_launch(tmp_path):
    profile = Mock(game="demo", elf_sha256="a" * 64)
    with pytest.raises(ValueError, match="NVRAM"):
        shared_rom.check_save_path(tmp_path / ("x" * 200), profile)


def test_108_launch_passes_zip_and_companion_without_raw(legacy, tmp_path, monkeypatch):
    from spike2_vpx import player as module

    player, game = legacy
    table = tmp_path / "legacy.vpx"
    table.touch()
    monkeypatch.setattr(module.play_spike2, "embedded_script", lambda _: "demo")
    monkeypatch.setattr(module.play_spike2, "read_title", lambda *_: "demo")
    game = replace(game, table=str(table))
    player.save(game)
    shared = shared_rom.migrate(player, game, Mock())
    Path(game.image).rename(tmp_path / "offline.raw")
    monkeypatch.delattr(player, "inspect_image")
    player.setup.vpx_executable = lambda vr=False: tmp_path / "VPinballX64.exe"
    player.setup.check_vpx = Mock(return_value=Mock(state="Ready"))
    player.compatible = Mock(return_value="untested")
    monkeypatch.setattr(module.play_spike2, "native_lcd_for_player", lambda *_: False)
    monkeypatch.setattr(module.play_spike2, "prepare_launch_table", lambda *a, **kw: (table, []))
    monkeypatch.setattr(module.padisplay, "monitors", lambda: [
        {"n": 1, "x": 0, "y": 0, "w": 1280, "h": 720, "primary": True, "device": "primary"}])
    launch = Mock(return_value=0)
    monkeypatch.setattr(module.play_spike2, "play_native", launch)
    assert player.play(shared, Mock()) == 0
    session, exe = launch.call_args.args[:2]
    assert exe.name == "VPinballX64.exe"
    assert session.card == Path(shared.image) and session.shared_guest.key == shared.native_pack


def test_changed_rom_and_pack_refused(legacy, tmp_path):
    player, game = legacy
    shared = shared_rom.migrate(player, game, Mock())
    guest = shared_rom.guest(tmp_path, shared)
    guest.rom.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        guest.stage(tmp_path, lambda: False)
    guest.pack.write_bytes(b"changed")
    with pytest.raises(ValueError, match="companion"):
        shared_rom.guest(tmp_path, shared)
    assert shared_rom.restore(player, shared) == game


def test_missing_guest_dependency_keeps_old_game(legacy):
    player, game = legacy
    native_card.CardReader.return_value._inspect.return_value = None
    with pytest.raises(ValueError, match="libasound"):
        shared_rom.migrate(player, game, Mock())
    assert player.library() == [game] and Path(game.image).read_bytes() == b"synthetic"


def test_automatic_import_requires_opt_in_and_preserves_unsupported(legacy):
    player, game = legacy
    assert shared_rom.automatic(player, game, Mock()) == (game, "")
    player.setup.settings["share_new_cards"] = True
    player.setup.save()
    native_card.CardReader.return_value._inspect.return_value = None
    unchanged, note = shared_rom.automatic(player, game, Mock())
    assert unchanged == game and "Kept" in note and player.library() == [game]
    native_card.CardReader.return_value._inspect.return_value = b"library"
    migrated, note = shared_rom.automatic(player, game, Mock())
    assert migrated.native_pack and "demo_100" in note
    assert shared_rom.automatic(player, migrated, Mock()) == (migrated, "")


def test_existing_rom_record_and_changed_pairing_are_never_overwritten(legacy, tmp_path):
    player, game = legacy
    other = Game("demo", str(tmp_path / "vpmu/pinmame/roms/demo_100.zip"), imported_set="demo_100")
    player.save(other)
    with pytest.raises(ValueError, match="already paired"):
        shared_rom.migrate(player, game, Mock())
    assert player.library() == [other, game]
    with pytest.raises(ValueError, match="Library changed"):
        shared_rom.switch(player, replace(game, favorite=False), replace(game, image="other.zip"))
    assert player.library() == [other, game]


def test_cleanup_requires_tested_game_and_matching_download(legacy, tmp_path):
    player, game = legacy
    shared = shared_rom.migrate(player, game, Mock())
    with pytest.raises(ValueError, match="Play"):
        shared_rom.cleanup(player, shared, Mock())
    player.record_played(shared, shared_ok=True)
    shared, = player.library()
    download = tmp_path / "backup.zip"
    original = download.read_bytes()
    with ZipFile(download, "w") as archive:
        archive.writestr("test.raw", b"different")
    with pytest.raises(ValueError, match="differ"):
        shared_rom.cleanup(player, shared, Mock())
    assert Path(game.image).exists()
    download.write_bytes(original)
    shared_rom.cleanup(player, shared, Mock())
    assert not Path(game.image).exists() and download.read_bytes() == original
    restored = shared_rom.restore(player, shared)
    assert Path(restored.image).read_bytes() == b"synthetic" and not restored.imported_set


@pytest.mark.parametrize("name", ["../other", "root//etc", "boot/../file", "C:/data", "bad\\name"])
def test_invalid_guest_paths(name):
    with pytest.raises(ValueError, match="Unsafe"):
        shared_rom.guest_path(name, "demo")
