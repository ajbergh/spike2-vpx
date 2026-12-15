"""Synthetic shared ROMs. No installed player, application state or firmware."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import struct
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import batch, shared_rom, standalone, vpmu
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup
import native_card
import native_session


def library(*needed):
    """Little-endian ARM ELF with PT_LOAD and PT_DYNAMIC, no section headers."""
    strings = b"\0"
    entries = []
    for name in needed:
        entries.append((1, len(strings)))
        strings += name.encode() + b"\0"
    offset = 116 + 8 * (len(entries) + 3)
    entries.extend([(5, 0x10000 + offset), (10, len(strings)), (0, 0)])
    size = offset + len(strings)
    return (struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01", 3, 40, 1, 0,
                        52, 0, 0x5000400, 52, 32, 2, 0, 0, 0)
            + struct.pack("<8I", 1, 0, 0x10000, 0, size, size, 5, 4096)
            + struct.pack("<8I", 2, 116, 0x10074, 0, offset - 116, offset - 116, 4, 4)
            + b"".join(struct.pack("<II", *entry) for entry in entries) + strings)


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    player = Player(Setup(tmp_path, log_to_file=False))
    home = tmp_path / "PinMAME"
    home.mkdir()
    ini = tmp_path / "legacy.ini"
    ini.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {home}\n")
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr=False: tmp_path / "VPX.exe")
    player.setup.settings["vpx_arguments"] = "-Ini legacy.ini"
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
    native_card.CardReader.return_value._inspect.return_value = library()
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


def test_upgrade_detection_and_decline_are_scoped_to_existing_cards(legacy, tmp_path):
    player, game = legacy
    external = tmp_path / "external.RAW"
    external.touch()
    folder = tmp_path / "old library"
    folder.mkdir()
    stored = folder / "demo-1.sdcard.raw"
    stored.touch()
    kit = {"cards": {"demo": game.image, "variant": str(external), "missing": str(tmp_path / "missing.raw")},
           "libraries": {"spike2": str(folder)}}
    (tmp_path / "vpx.json").write_text(json.dumps(kit))
    unpaired = tmp_path / "images/extra.raw"
    unpaired.touch()
    (tmp_path / "unrelated.raw").touch()
    entries = batch.legacy_cards(player)
    assert [row.source for row in entries] == [Path(game.image), external, unpaired, stored]
    assert entries[0].game == game
    batch.keep_raw(player.setup, entries)
    assert not batch.legacy_cards(player)
    assert player.library() == [game] and Path(game.image).is_file()
    new = tmp_path / "images/new.raw"
    new.touch()
    assert [row.source for row in batch.legacy_cards(player)] == [new]


@pytest.mark.skipif(os.name != "nt", reason="Windows upgrade wizard")
def test_upgrade_retries_after_saving_pinmame_in_vpx(legacy, tmp_path, monkeypatch):
    import tkinter as tk
    from spike2_vpx import batch_ui

    player, game = legacy
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    player.setup.settings.pop("vpx_arguments")
    player.setup.save()
    exe = player.setup.vpx_executable()
    ini = tmp_path / "roaming/VPinballX/10.9/VPinballX.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[Plugin.PinMAME]\nPinMAMEPath =\n")
    private = standalone.save_profile(tmp_path, exe, ini, {"Plugin.VPMU": {"Enable": 1}})
    before = private.read_bytes()
    root = tk.Tk()
    root.withdraw()
    try:
        app = Mock(root=root, player=player, setup=player.setup, game=game, busy=False)
        app.start.side_effect = lambda work, done, *_: done(work())
        error, confirm = Mock(), Mock(return_value=True)
        monkeypatch.setattr(batch_ui.messagebox, "showerror", error)
        monkeypatch.setattr(batch_ui.messagebox, "askokcancel", confirm)
        dialog = batch_ui.Dialog(app, upgrade=batch.legacy_cards(player))
        convert = dialog.buttons["Share ROMs"]
        convert.invoke()
        error.assert_called_once()
        confirm.assert_not_called()
        assert player.library() == [game]
        home = tmp_path / "PinMAME"
        ini.write_text(f"[Plugin.PinMAME]\nPinMAMEPath = {home}\n")
        convert.invoke()
        error.assert_called_once()
        assert str(ini) in error.call_args.args[1]
        assert str(home / "roms") in confirm.call_args.args[1]
        assert Path(player.library()[0].image) == home / "roms/demo_100.zip"
        assert private.read_bytes() == before
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows upgrade wizard")
def test_upgrade_wizard_confirms_selected_cards_and_refreshes_library(legacy, tmp_path, monkeypatch):
    import tkinter as tk
    from spike2_vpx import batch_ui

    player, game = legacy
    extra = tmp_path / "images/extra.raw"
    extra.touch()
    root = tk.Tk()
    root.withdraw()
    try:
        app = Mock(root=root, player=player, setup=player.setup, game=game, busy=False)
        app.start.side_effect = lambda work, done, *_: done(work())
        dialog = batch_ui.Dialog(app, upgrade=batch.legacy_cards(player))
        first, second = dialog.rows
        dialog.tree.selection_set(first)
        confirm = Mock(side_effect=[False, True, True])
        monkeypatch.setattr(batch_ui.messagebox, "askokcancel", confirm)
        dialog.buttons["Share ROMs"].invoke()
        assert player.library() == [game]
        assert str(tmp_path / "PinMAME/roms") in confirm.call_args.args[1]
        dialog.buttons["Share ROMs"].invoke()
        assert dialog.rows[first].status == "Shared" and dialog.rows[second].status == "Raw card"
        assert player.library()[0].native_pack and not Path(game.image).exists()
        app.reload_library.assert_called_once()
        dialog.buttons["Don’t ask again"].invoke()
        assert player.setup.settings["keep_raw_cards"] == [str(extra)]
        assert not batch.legacy_cards(player)
    finally:
        root.destroy()


def test_upgrade_direct_registration_without_a_saved_game(legacy, tmp_path, monkeypatch):
    import padlaunch

    player, game = legacy
    player.setup.settings["games"] = []
    player.setup.save()
    external = tmp_path / "registered.raw"
    Path(game.image).rename(external)
    kit = tmp_path / "vpx.json"
    kit.write_text(json.dumps({"cards": {"demo": str(external)}}))
    monkeypatch.setattr(padlaunch, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(padlaunch, "KIT", str(kit))
    monkeypatch.delenv("PAD_VPX_CARD", raising=False)
    monkeypatch.setattr(player, "native_map_title", lambda _: "demo")
    entry, = batch.legacy_cards(player)
    assert not entry.game
    entry.perform(player, "Share ROMs", Mock(), destination=tmp_path / "PinMAME")
    assert player.library() == [entry.game]
    assert padlaunch.card_for("demo") == entry.game.image
    assert external.read_bytes() == b"synthetic" and not batch.legacy_cards(player)


def test_startup_migration_removes_converted_raw_only_after_success(legacy):
    player, game = legacy
    source = Path(game.image)
    entry = batch.Entry(source, game)

    entry.perform(player, "Share ROMs", Mock(), remove_source=True)

    assert not source.exists()
    assert Path(entry.game.image).is_file()
    assert entry.game.source_card == str(source)


def test_startup_migration_failure_keeps_original_raw(legacy, monkeypatch):
    player, game = legacy
    source = Path(game.image)
    entry = batch.Entry(source, game)
    monkeypatch.setattr(shared_rom, "migrate", Mock(side_effect=ValueError("conversion failed")))

    with pytest.raises(ValueError, match="conversion failed"):
        entry.perform(player, "Share ROMs", Mock(), remove_source=True)

    assert source.is_file()
    assert player.library() == [game]


def test_startup_migration_keeps_raw_referenced_by_another_game(legacy):
    player, game = legacy
    source = Path(game.image)
    player.save(Game("other", str(source)))
    entry = batch.Entry(source, game)

    with pytest.raises(ValueError, match="Another game still references"):
        entry.perform(player, "Share ROMs", Mock(), remove_source=True)

    assert source.is_file()


def test_upgrade_redirects_map_variants_and_exports(legacy, tmp_path, monkeypatch):
    import padlaunch
    import play_spike2
    import spike2_vpx_setup

    player, game = legacy
    kit = tmp_path / "vpx.json"
    kit.write_text(json.dumps({"cards": {"variant": game.image}}))
    monkeypatch.setattr(padlaunch, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(padlaunch, "KIT", str(kit))
    monkeypatch.setattr(padlaunch, "game_for", lambda title: game.title)
    monkeypatch.delenv("PAD_VPX_CARD", raising=False)
    assert native_session.registered_card("variant") == game.image
    entry, = batch.legacy_cards(player)
    with pytest.raises(ValueError, match="changed"):
        entry.perform(player, "Share ROMs", Mock(), destination=tmp_path / "other")
    assert player.library() == [game]
    entry.perform(player, "Share ROMs", Mock(), destination=tmp_path / "PinMAME")
    shared = entry.game
    assert Path(shared.image) == tmp_path / "PinMAME/roms/demo_100.zip"
    assert shared.table == game.table and not batch.legacy_cards(player)
    assert padlaunch.card_for("variant") == shared.image
    assert native_session.registered_card("variant") == shared.image
    assert native_session.registered_guest(tmp_path, "variant", Path(shared.image)).key == shared.native_pack
    monkeypatch.setattr(spike2_vpx_setup, "Setup", lambda: player.setup)
    monkeypatch.setattr(Player, "preflight", lambda *_: [])
    play = Mock(return_value=0)
    monkeypatch.setattr(Player, "play", play)
    play_spike2.play_app_game(game.title, game.image, game.table, 10)
    assert play.call_args.args[0] == shared
    monkeypatch.setenv("PAD_VPX_CARD", game.image)
    assert native_session.registered_card("variant") == game.image
    monkeypatch.delenv("PAD_VPX_CARD")
    shared_rom.restore(player, shared)
    assert native_session.registered_card("variant") == game.image


def test_shared_roundtrip_and_direct_zip_ranges(legacy, tmp_path, monkeypatch):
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
    assert not (tmp_path / "guest.tar").exists()
    files = {}
    with path.open("rb") as index:
        assert index.read(8) == b"S2VZIP01"
        while header := index.read(19):
            which, offset, length, size = struct.unpack("<BQQH", header)
            name = index.read(size).decode()
            with (guest.rom, guest.pack)[which].open("rb") as source:
                source.seek(offset)
                files[name] = source.read(length)
    for name in ("/games/demo/game", "/games/demo/media/sample", "/lib/test", "/mnt/boot/zImage"):
        assert files[name] == b"program"
    assert files["/usr/lib/libasound.so.2"] == library()
    for plugin in ("libgstcoreelements.so", "libgstisomp4.so", "libmfw_vpu.so"):
        assert files["/usr/lib/gstreamer-0.10/" + plugin] == library()
    assert "/profile.json" not in files
    command = native_card.engine_command(tmp_path, shared.image, guest.profile, tmp_path, tmp_path,
                                         guest_index=path, companion=guest.pack)
    assert command[1:5] == ["--rom-index", str(path), shared.image, str(guest.pack)]
    assert "--card" not in command and "--tar" not in command
    assert "GST_REGISTRY_FORK=no" in command
    assert "GST_PLUGIN_SYSTEM_PATH=/usr/lib/gstreamer-0.10" in command
    entry.perform(player, "Restore cards", Mock())
    assert player.library() == [game] and Path(shared.image).exists()
    with pytest.raises(ValueError, match="companion"):
        native_session.registered_guest(tmp_path, "demo", Path(shared.image).resolve())


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing modes")
def test_native_session_protects_both_archives_until_shutdown(legacy, tmp_path, monkeypatch):
    player, game = legacy
    shared = shared_rom.migrate(player, game, Mock())
    guest = shared_rom.guest(tmp_path, shared)
    launch = native_session.NativeLaunch(game.title, shared.image, data=tmp_path, runtime=tmp_path,
                                         shared_guest=guest)
    launch.upper = tmp_path / "saves"
    start = Mock(return_value=(None, Mock(), 123))
    monkeypatch.setattr(native_session, "start_engine", start)
    monkeypatch.setattr(native_session, "process_stamp", lambda process: "123")
    monkeypatch.setattr(launch, "_close_engine", Mock())
    with launch._attempt:
        launch._start_attempt(guest.profile)
        index = launch.session / "guest.idx"
        assert start.call_args.args[0][1:5] == ["--rom-index", str(index), str(guest.rom), str(guest.pack)]
        assert index.is_file()
        for path in (guest.rom, guest.pack):
            with pytest.raises(PermissionError), path.open("r+b"):
                pass
    assert not index.exists()
    for path in (guest.rom, guest.pack):
        with path.open("r+b"):
            pass


def test_native_engine_reads_indexed_zip64_and_companion(tmp_path):
    runtime = os.environ.get("SPIKE2_NATIVE_TEST_RUNTIME")
    if not runtime:
        pytest.skip("Set SPIKE2_NATIVE_TEST_RUNTIME to a built UnSpike runtime")
    # A minimal ARM ELF that exits with status 42. Exercise both mappings
    # through the real guest loader without firmware, a display or a VPX table.
    header = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01", 2, 40, 1, 0x10054,
                         52, 0, 0x5000400, 52, 32, 1, 0, 0, 0)
    segment = struct.pack("<8I", 1, 0, 0x10000, 0, 96, 96, 5, 4096)
    program = header + segment + struct.pack("<3I", 0xe3a0002a, 0xe3a07001, 0xef000000)
    rom, pack = tmp_path / "démo.zip", tmp_path / "pack.zip"
    with ZipFile(rom, "w") as archive:
        archive.writestr("image.bin", bytes(1024 * 1024))
        with archive.open("game", "w", force_zip64=True) as member:
            member.write(program)
    with ZipFile(pack, "w") as archive:
        archive.writestr("profile.json", "{}")
        archive.writestr("usr/lib/libasound.so.2", program)
    guest = shared_rom.Guest(Mock(game="demo"), pack, rom, {"rom": shared_rom.digest(rom)}, shared_rom.digest(pack))
    index = guest.stage(tmp_path, lambda: False)
    assert index.stat().st_size < 1024
    upper = tmp_path / "saves"
    upper.mkdir()
    command = [Path(runtime) / "s2v-engine.exe", "--rom-index", index, rom, pack, "--upper", upper, "--"]
    for program_path in ("/games/demo/game", "/usr/lib/libasound.so.2"):
        result = subprocess.run([*command, program_path], capture_output=True, timeout=20)
        assert result.returncode == 42, result.stderr
    index.write_bytes(index.read_bytes()[:-1])
    result = subprocess.run([*command, "/games/demo/game"], capture_output=True, timeout=20)
    assert result.returncode != 42 and b"cannot open indexed ROM" in result.stderr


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


def test_video_plugin_dependency_chain_and_missing_module(legacy, tmp_path):
    player, game = legacy
    reader = native_card.CardReader.return_value
    reader.resolve.side_effect = lambda part, path, tree: path
    modules = {
        "/usr/lib/gstreamer-0.10/libmfw_vpu.so": library("libvpu.so.4"),
        "/usr/lib/libvpu.so.4": None,
        "/lib/libvpu.so.4": library("libcodec.so.1"),
        "/usr/lib/libcodec.so.1": None,
        "/lib/libcodec.so.1": None,
    }
    reader._inspect.side_effect = lambda part, action, path: modules.get(path, library())
    with pytest.raises(ValueError, match="libcodec"):
        shared_rom.migrate(player, game, Mock())
    assert player.library() == [game]
    modules["/lib/libcodec.so.1"] = library("libvpu.so.4")
    shared = shared_rom.migrate(player, game, Mock())
    guest = shared_rom.guest(tmp_path, shared)
    with ZipFile(guest.pack) as pack:
        assert pack.namelist().count("lib/libvpu.so.4") == 1
        assert pack.read("lib/libcodec.so.1") == modules["/lib/libcodec.so.1"]
    guest.stage(tmp_path, lambda: False)


def test_failed_rebuild_preserves_pairing_and_files(legacy, tmp_path):
    player, game = legacy
    shared = shared_rom.migrate(player, game, Mock())
    guest = shared_rom.guest(tmp_path, shared)
    reader = native_card.CardReader.return_value
    reader.resolve.side_effect = lambda part, path, tree: path
    reader._inspect.side_effect = lambda part, action, path: None if path.endswith("libmfw_vpu.so") else library()
    with pytest.raises(ValueError, match="libmfw_vpu"):
        shared_rom.migrate(player, shared, Mock())
    Path(game.image).write_bytes(b"changed source")
    with pytest.raises(ValueError, match="source missing or changed"):
        shared_rom.migrate(player, shared, Mock())
    assert player.library() == [shared]
    assert shared_rom.digest(guest.pack) == shared.native_pack
    assert shared_rom.digest(guest.rom) == guest.manifest["rom"]


def test_old_companion_can_be_rebuilt_without_replacing_rom(legacy, tmp_path):
    player, game = legacy
    shared = shared_rom.migrate(player, game, Mock())
    guest = shared_rom.guest(tmp_path, shared)
    original = guest.rom.read_bytes()
    old = guest.pack.parent / "old.zip"
    with ZipFile(old, "w") as pack:
        del guest.manifest["video_pipeline"]
        pack.writestr("profile.json", json.dumps(guest.manifest))
    key = shared_rom.digest(old)
    old.rename(old.with_name(key + ".zip"))
    stale = replace(shared, native_pack=key)
    player.save(stale)
    with pytest.raises(ValueError, match="Share ROMs"):
        shared_rom.guest(tmp_path, stale)
    entry = batch.Entry(guest.rom, stale)
    entry.perform(player, "Share ROMs", Mock())
    assert entry.game == shared and player.library() == [shared]
    assert guest.rom.read_bytes() == original


@pytest.mark.parametrize("content", [b"truncated", library("../libbad.so"), library("libok.so")[:-1]])
def test_reject_malformed_plugin_dependencies(content):
    with pytest.raises(ValueError, match="Invalid shared library"):
        shared_rom.needed_libraries(content)


def test_missing_guest_dependency_keeps_old_game(legacy):
    player, game = legacy
    native_card.CardReader.return_value._inspect.return_value = None
    with pytest.raises(ValueError, match="libasound"):
        shared_rom.migrate(player, game, Mock())
    assert player.library() == [game] and Path(game.image).read_bytes() == b"synthetic"


@pytest.mark.parametrize("archive", [False, True])
def test_new_import_prepares_both_engines_before_save(legacy, tmp_path, monkeypatch, archive):
    player, game = legacy
    exe = tmp_path / "VPX.exe"
    monkeypatch.setattr(player.setup, "vpx_executable", lambda vr=False: exe)
    monkeypatch.setattr(player, "native_map_title", lambda title: "demo")
    player.setup.settings["vpx_arguments"] = '-Ini "VPX profile.ini"'
    player.setup.save()
    ini = tmp_path / "VPX profile.ini"
    source = tmp_path / "backup.zip" if archive else Path(game.image)
    before = source.read_bytes()
    cards = list(tmp_path.rglob("*.raw"))
    for setting in ("", "PinMAMEPath = ", f"PinMAMEPath = {tmp_path / 'missing'}"):
        ini.write_text(f"[Plugin.PinMAME]\n{setting}\n[Plugin.VPMU]\nPinMAMEPath = {tmp_path}")
        with pytest.raises(ValueError, match="VPX 10.9.*PinMAME Folder"):
            player.prepare_image(source)
    home = tmp_path / "Visual PinMAME"
    home.mkdir()
    ini.write_text(f"[Plugin.PinMAME]\npinmamepath = {home}\n")
    original = ini.read_bytes()
    native_card.CardReader.return_value._inspect.return_value = None
    with pytest.raises(ValueError, match="libasound"):
        player.prepare_image(source)
    assert player.library() == [game]
    assert list(tmp_path.rglob("*.raw")) == cards
    native_card.CardReader.return_value._inspect.return_value = library()
    prepared, _ = player.prepare_image(source)
    assert Path(prepared.image) == home / "roms/demo_100.zip"
    assert not prepared.vpmu_only and prepared.imported_set == "demo_100"
    assert player.rom_home(prepared) == home
    assert prepared.source_card == str(source)
    assert list(tmp_path.rglob("*.raw")) == cards
    assert player.prepare_image(source)[0].native_pack == prepared.native_pack
    assert shared_rom.guest(tmp_path, prepared).rom == Path(prepared.image)
    assert player.library() == [game]
    assert source.read_bytes() == before and ini.read_bytes() == original
    assert not (tmp_path / "vpmu/pinmame").exists()

    # A previously imported bare set gains the companion without losing its table.
    bare = replace(prepared, native_pack="", source_card="", vpmu_table="keep.vpx", preferred_engine="vpmu")
    player.save(bare)
    if archive:
        download = tmp_path / "demo.sdcard.raw.zip"
        download.write_bytes(before)
        batch.prepare(player, download, Mock())
    else:
        player.install_image(prepared)
    saved = player.library()[0]
    assert saved.native_pack and saved.vpmu_table == "keep.vpx"
    assert saved.uses_vpmu and not replace(saved, preferred_engine="unspike").uses_vpmu
    assert list(tmp_path.rglob("*.raw")) == cards
    assert shared_rom.migrate(player, saved, Mock()) == saved
    assert list(tmp_path.rglob("*.raw")) == cards
    if archive:
        restored = shared_rom.restore(player, saved)
        assert Path(restored.image).read_bytes() == b"synthetic"
        assert source.read_bytes() == before


def test_existing_rom_record_and_changed_pairing_are_never_overwritten(legacy, tmp_path):
    player, game = legacy
    other = Game("demo", str(tmp_path / "PinMAME/roms/demo_100.zip"), imported_set="demo_100")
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
