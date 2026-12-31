from base64 import b64decode, b64encode
from contextlib import nullcontext
import json
import os
from pathlib import Path
import runpy
import stat
from subprocess import run
import sys
from unittest.mock import Mock
import zlib
from zipfile import ZipFile

import pytest

from spike2_vpx import launch, support, vpmu, vpx
from spike2_vpx.player import Game, Player
import spike2_vpx_setup
from spike2_vpx_setup import Setup


ROM = vpmu.RomSet("godz_116", "godzilla_le", "1.16.0", {"game": (4, zlib.crc32(b"test"))})
SCRIPT = f'Const cGameName = "{ROM.name}"\nLoadVPMALT "", "spike2.vbs", 3.61'


@pytest.fixture
def player(tmp_path, monkeypatch):
    # Never find a Visual Pinball installation on the machine running the tests.
    monkeypatch.setattr(spike2_vpx_setup, "VPX_DEFAULT_DIR", tmp_path / "no-vpx")
    monkeypatch.setattr(spike2_vpx_setup, "VPX_LEGACY_DIR", tmp_path / "no-vpx")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    setup = Setup(tmp_path)
    yield Player(setup)
    for handler in setup.log.handlers:
        handler.close()


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(vpmu, "catalog", lambda: {ROM.name: ROM})


def ready_pairing(player, tmp_path, monkeypatch):
    """A saved VPMU pairing that play() can launch against a fake VPX."""
    exe = tmp_path / "VPinballX_BGFX64.exe"
    exe.touch()
    home = tmp_path / "vpmu" / "pinmame"
    (home / "roms").mkdir(parents=True)
    image = home / "roms" / (ROM.name + ".zip")
    with ZipFile(image, "w") as archive:
        for name in ("game", "image.bin", "boot/zImage"):
            archive.writestr(name, b"test")
    table = tmp_path / "Godzilla.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(SCRIPT)
    ini = tmp_path / "VPinballX.ini"
    ini.write_text("[Plugin.VPMU]\nEnable = 1\n")
    monkeypatch.setattr(player.setup, "vpx_executable", lambda: exe)
    monkeypatch.setattr(vpmu, "runtime", lambda *_, **__: ini)
    monkeypatch.setattr(vpx, "monitors", lambda: [])
    game = Game(ROM.title, str(image), imported_set=ROM.name, vpmu_table=str(table))
    player.save(game)
    return game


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

    table = tmp_path / "Godzilla (VPMU).vpx"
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


def test_rejects_table_for_another_edition(player, tmp_path, catalog):
    table = tmp_path / "Jaws.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(SCRIPT)
    with pytest.raises(ValueError, match="requests godz_116"):
        player.prepare_table(Game("jaws_le", "card.raw"), table)
    assert not player.library()


@pytest.mark.parametrize("vr", [False, True])
def test_play_uses_the_saved_vr_choice_and_arguments(player, tmp_path, monkeypatch, catalog, vr):
    game = ready_pairing(player, tmp_path, monkeypatch)
    player.setup.settings["vr"] = vr
    player.save_preferences('-c1 "Cabinet A"')
    launched = []

    def launch_vpx(command, cwd):
        ini = Path(command[command.index("-Ini") + 1])
        launched.append((command, vpx.vpx_ini_get(["AskToTurnOn"], section="PlayerVR", path=ini)))
        return nullcontext(Mock(wait=lambda: 0))

    monkeypatch.setattr(vpmu.subprocess, "Popen", launch_vpx)
    assert player.play(game, Mock()) == 0
    command, prompt = launched[0]
    assert command[1:3] == ["-c1", "Cabinet A"]
    assert prompt == {"AskToTurnOn": "0" if vr else "2"}
    assert player.library()[0].last_played


def test_play_refuses_a_saved_set_replaced_with_another_file(player, tmp_path, monkeypatch, catalog):
    game = ready_pairing(player, tmp_path, monkeypatch)
    Path(game.image).write_bytes(b"not a ROM set")
    started = Mock()
    monkeypatch.setattr(vpmu.subprocess, "Popen", started)
    with pytest.raises(ValueError, match="Unable to extract"):
        player.play(game, Mock())
    started.assert_not_called()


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


def test_screen_identity_and_backglass_attachment(player, tmp_path):
    from spike2_vpx import cabinet

    screens = [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "play"},
        {"n": 2, "x": -1280, "y": 0, "w": 1280, "h": 720, "primary": False, "device": "lcd"},
    ]
    assert cabinet.screen_name({"n": 2, "display_number": 3}) == "Screen 2 (Windows 3)"
    assert cabinet.screen_name({"n": 1, "display_number": 1}) == "Screen 1"
    image, table = tmp_path / "card.raw", tmp_path / "Godzilla.vpx"
    image.touch()
    table.touch()
    game = Game("godzilla_le", str(image), vpmu_table=str(table))
    assert not player.preflight(game)
    source = tmp_path / "original.directb2s"
    source.write_text("<DirectB2SData/>")
    companion = player.attach_backglass(game, source)
    assert companion.name == "Godzilla.directb2s"
    with pytest.raises(ValueError, match="already exists"):
        player.attach_backglass(game, source)
    player.save_layout({"lcd": "lcd"}, screens)
    screens[1]["n"] = 3
    assert cabinet.resolve(player.layout(screens), screens)["lcd"]["n"] == 3
    screens.pop()
    with pytest.raises(ValueError, match="disconnected"):
        cabinet.resolve(player.layout(screens), screens)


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


def test_saved_lcd_region_must_fit_the_screen(player):
    from spike2_vpx import cabinet

    primary = {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "primary"}
    spare = {"n": 2, "x": -1024, "y": -150, "w": 1024, "h": 768, "primary": False, "device": "spare"}
    screens = [primary, spare]
    rect = {"rx": 0, "ry": 96, "w": 1024, "h": 576}
    layout = {"lcd": "spare", cabinet.LCD_RECT: rect}
    with pytest.raises(ValueError, match="must fit"):
        player.save_layout({**layout, cabinet.LCD_RECT: {**rect, "ry": 200}}, screens)
    player.save_layout(layout, screens, "Cabinet")
    assert player.layout(screens) == player.profiles()["Cabinet"] == layout
    assert cabinet.resolve({}, screens)["lcd"] == spare
    assert "lcd" not in cabinet.resolve({}, [primary])
    assert "lcd" not in cabinet.resolve({"lcd": cabinet.WINDOWED_LCD}, screens)
    assert cabinet.resolve({"lcd": "primary"}, [primary])["lcd"] == primary


def test_automatic_lcd_skips_screens_an_earlier_release_assigned():
    from spike2_vpx import cabinet

    screens = [{"n": n, "x": (n - 1) * 1920, "y": 0, "w": 1920, "h": 1080, "primary": n == 1, "device": f"d{n}"}
               for n in (1, 2, 3)]
    layout = cabinet.saved_layout({"cabinet_layout": {"playfield": "d1", "backglass": "d2"}}, screens)
    assert cabinet.resolve(layout, screens)["lcd"] == screens[2]
    assert "lcd" not in cabinet.resolve(layout, screens[:2])


def test_moved_image_can_restore_the_saved_pairing(player, tmp_path):
    old = Game("godzilla_le", str(tmp_path / "missing.raw"), vpmu_table=str(tmp_path / "table.vpx"))
    player.save(old)
    with pytest.raises(ValueError, match="Import game software"):
        player.preflight(old)
    with pytest.raises(ValueError, match="Godzilla LE"):
        player.relink_image(old, Game("godzilla_pro", "wrong.raw"))
    game = player.relink_image(old, Game("godzilla_le", str(tmp_path / "new.raw")))
    assert player.library() == [game]
    assert game.vpmu_table == old.vpmu_table


LEGACY = {"table": "C:\\Tables\\Old (PAD).vpx", "original_table": "C:\\Tables\\Old.vpx",
          "table_release": "v2.6", "preferred_engine": "unspike", "native_pack": "pack"}


def test_saving_keeps_fields_written_by_earlier_releases(player, tmp_path):
    first = {"title": "godzilla_le", "image": str(tmp_path / "card.raw"), "vpmu_table": "a.vpx", **LEGACY}
    second = {"title": "jaws_le", "image": str(tmp_path / "jaws.raw"), "table": "jaws.vpx"}
    player.setup.settings["games"] = [first, second]
    player.setup.save()

    def saved():
        rows = json.loads(player.setup.settings_path.read_text(encoding="utf-8"))["games"]
        return {row["title"]: row for row in rows}

    def assert_kept():
        assert {key: saved()["godzilla_le"][key] for key in LEGACY} == LEGACY

    game = player.library()[0]
    game = player.update_game(game, favorite=True)
    assert_kept()
    assert saved()["jaws_le"]["table"] == "jaws.vpx"
    player.record_played(game)
    assert_kept()
    player.remove(player.library()[1])
    assert_kept()
    game = player.update_game(player.library()[0], vpmu_table="b.vpx")
    assert_kept()
    moved = player.relink_image(game, Game("godzilla_le", str(tmp_path / "moved.raw")))
    assert moved.vpmu_table == "b.vpx"
    assert_kept()


def test_newer_managed_card_replaces_the_pairing_and_retires_only_the_old_import(player, tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir(parents=True)
    title = "godzilla_le"
    old = Game(title, str(images / "old.raw"), "1.9.0", vpmu_table="table.vpx", favorite=True)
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
    assert (saved.image, saved.vpmu_table, saved.favorite, retired) == (new.image, old.vpmu_table, True, "1.9.0")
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
    game = Game("godzilla_le", str(tmp_path / "card.raw"), vpmu_table=str(tmp_path / "table.vpx"))
    player.save(game)
    frontend = Player(Setup(tmp_path, log_to_file=False))
    player.update_game(game, favorite=True)

    frontend.record_played(game)
    played = frontend.library()[0].last_played
    assert played
    assert frontend.library()[0].favorite
    assert not player.library()[0].last_played

    player.save_preferences("-c1 x")
    saved = Setup(tmp_path, log_to_file=False)
    assert saved.settings["vpx_arguments"] == "-c1 x"
    assert Player(saved).library()[0].last_played == played
    assert player.library()[0].last_played == played


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing")
def test_settings_save_retries_while_windows_reader_has_file_open(player, monkeypatch):
    player.setup.save()
    player.setup.settings["volume"] = 48
    with player.setup.settings_path.open("rb") as reader:
        wait = Mock(side_effect=lambda _: reader.close())
        monkeypatch.setattr(spike2_vpx_setup, "sleep", wait)
        player.setup.save()

    assert wait.call_count >= 1
    assert json.loads(player.setup.settings_path.read_text(encoding="utf-8"))["volume"] == 48


def test_frontend_play_does_not_restore_a_removed_pairing(player, tmp_path):
    game = Game("godzilla_le", str(tmp_path / "card.raw"), vpmu_table=str(tmp_path / "table.vpx"))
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
    game = Game("godzilla_le", str(image), vpmu_table=str(table))
    player.save(game)

    player.remove(game)

    assert not image.exists()
    assert table.is_file()
    assert not player.library()


def test_remove_pairing_is_committed_when_the_managed_card_is_locked(player, tmp_path, monkeypatch):
    image = tmp_path / "images" / "godzilla_le-1.12.0-card.raw"
    image.parent.mkdir()
    image.write_bytes(b"card")
    game = Game("godzilla_le", str(image), vpmu_table=str(tmp_path / "Godzilla.vpx"))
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
    first = Game("godzilla_le", str(cached), vpmu_table="first.vpx")
    second = Game("godzilla_le", str(cached), vpmu_table="second.vpx")
    player.setup.settings["games"] = [
        {"title": first.title, "image": first.image, "vpmu_table": first.vpmu_table},
        {"title": second.title, "image": second.image, "vpmu_table": second.vpmu_table},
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


def test_game_metadata_and_backup_round_trip_without_machine_settings(player, tmp_path):
    from spike2_vpx import player as module

    original = Game("godzilla_le", str(tmp_path / "godzilla_le-1_16_0.raw"),
                    vpmu_table=str(tmp_path / "Godzilla limited edition.vpx"))
    player.save(original)
    updated = player.update_game(original, favorite=True, artwork=str(tmp_path / "cover.png"))
    player.record_played(updated)
    assert player.library()[0].last_played
    assert module.image_version(original.image) == "1.16.0"
    region = {"lcd": "dmd", "lcd_rect": {"rx": 0, "ry": 96, "w": 1024, "h": 576}}
    player.setup.settings.update(display_profiles={"Desktop": {"lcd": "windowed"}, "Cabinet": region},
                                 display_profile="Desktop", vpx_arguments="-c1 x", restart_boot="machine-only")
    path = tmp_path / "backup.json"
    support.atomic_write(path, json.dumps(support.backup(player.setup.settings)).encode())
    data = support.read_backup(path)
    assert "restart_boot" not in data["preferences"]
    player.setup.settings["games"] = []
    player.setup.settings["vpx_arguments"] = ""
    player.restore(data)
    assert player.library()[0].favorite
    assert player.vpx_arguments() == "-c1 x"
    assert player.setup.settings["restart_boot"] == "machine-only"
    assert player.profiles()["Desktop"] == {"lcd": "windowed"}
    assert player.profiles()["Cabinet"] == region


def test_per_table_led_levels_round_trip_with_backup(player, tmp_path):
    game = Game("godzilla_le", str(tmp_path / "card.raw"), vpmu_table=str(tmp_path / "table.vpx"),
                speaker_led_level=0, rail_led_level=55)
    player.save(game)
    assert player.library() == [game]
    path = tmp_path / "backup.json"
    support.atomic_write(path, json.dumps(support.backup(player.setup.settings)).encode())
    data = support.read_backup(path)
    player.setup.settings["games"] = []
    player.restore(data)
    restored, = player.library()
    assert (restored.speaker_led_level, restored.rail_led_level) == (0, 55)

    bad = support.backup({"games": [{"title": "godzilla_le", "image": str(tmp_path / "card.raw"),
                                      "rail_led_level": 101}]})
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="LED light level"):
        support.read_backup(path)


def test_prepare_dof_passes_the_tables_led_levels(player, tmp_path, monkeypatch):
    from spike2_vpx import dof_migration, dof_overlay, standalone

    temporary = tmp_path / "launch"
    temporary.mkdir()
    (temporary / "VPinballX.ini").write_text("[Plugin.DOF]\nEnable = 1\n", encoding="utf-8")
    base = tmp_path / "dof-base"
    base.mkdir()
    monkeypatch.setattr(dof_migration, "resolve_vpx_10_9_context",
                        lambda **_: type("Context", (), {"effective_base_dir": base,
                                                                  "libdof_reads_fallbacks": True})())
    folder = tmp_path / "vpmu"
    folder.mkdir()
    monkeypatch.setattr(standalone, "vpmu_paths", lambda *_: (folder,))
    monkeypatch.setattr(standalone, "read_plugin", lambda _: None)
    monkeypatch.setattr(standalone, "preferences", lambda *_: tmp_path / "preferences")
    monkeypatch.setattr(player, "install_lights", lambda *_: False)
    calls = []
    monkeypatch.setattr(dof_overlay, "build", lambda *args, **kwargs: calls.append(kwargs) or "")
    game = Game("godzilla_le", str(tmp_path / "card.raw"), vpmu_table=str(tmp_path / "table.vpx"),
                speaker_led_level=0, rail_led_level=55)

    player.prepare_dof(temporary, tmp_path / "VPinballX_BGFX64.exe", "",
                       vpmu.RomSet("godz_116", "godzilla_le", "1.16.0", {}),
                       tmp_path / "godz_116.zip", game=game)
    assert calls and calls[0]["rail_percent"] == 55 and calls[0]["speaker_percent"] == 0
    assert calls[0]["row_rom"] == "godz_116" and calls[0]["fallbacks"] is True
    player.prepare_dof(temporary, tmp_path / "VPinballX_BGFX64.exe", "",
                       vpmu.RomSet("godz_116", "godzilla_le", "1.16.0", {}),
                       tmp_path / "godz_116.zip", game=game, runtime_set="godz_116s")
    assert calls[-1]["row_rom"] == "godz_116s"


def test_backup_from_an_earlier_release_still_restores(player, tmp_path):
    row = {"title": "godzilla_le", "image": str(tmp_path / "godz_116.zip"), "imported_set": "godz_116",
           "vpmu_table": str(tmp_path / "vpmu.vpx"), "table": str(tmp_path / "pad.vpx"),
           "original_table": str(tmp_path / "original.vpx"), "source_card": str(tmp_path / "card.raw"),
           "native_pack": "godzilla_le-1.16.0", "preferred_engine": "unspike", "favorite": True}
    layout = {"lcd": "dmd", "playfield": "play", "backglass": "glass"}
    path = tmp_path / "old-backup.json"
    path.write_text(json.dumps({"format": support.BACKUP_FORMAT, "version": 1, "card_cache": True,
                                "preferences": {"games": [row], "volume": 55, "cabinet_layout": layout,
                                                "display_profiles": {"Cabinet": layout},
                                                "vpx_arguments": "-c1 x"}}))
    player.restore(support.read_backup(path))

    game, = player.library()
    assert (game.imported_set, game.vpmu_table, game.favorite) == ("godz_116", row["vpmu_table"], True)
    assert (game.speaker_led_level, game.rail_led_level) == (25, 100)
    # The old screens stay recorded so the automatic LCD does not cover them.
    assert player.layout([]) == layout
    assert player.vpx_arguments() == "-c1 x"
    stored, = json.loads(player.setup.settings_path.read_text(encoding="utf-8"))["games"]
    assert stored["native_pack"] == row["native_pack"] and stored["table"] == row["table"]


def test_support_zip_exports_the_preview_without_raw_logs(player, tmp_path, monkeypatch):
    from spike2_vpx_setup import Check

    stub_dof_diagnostics(monkeypatch)

    player.setup.log_path.write_text("Normal start\nERROR opening C:\\Users\\example\\table.vpx\n")
    player.setup.settings["vpx_arguments"] = r'-ini "C:\Users\OtherProfile\Private\VPX.ini" -DisableTrueFullscreen'
    preview = support.report(player.setup, {"vpx": Check("Ready", "VPX 10.9.0 · local")})
    assert "VPX 10.9.0" in preview
    assert "ERROR opening [path removed]" in preview
    assert "example" not in preview and "Normal start" not in preview
    assert "VPX launch arguments: -ini [path removed] -DisableTrueFullscreen" in preview
    assert "OtherProfile" not in preview
    path = tmp_path / "support.zip"
    support.write_report(path, preview)
    with ZipFile(path) as bundle:
        assert bundle.namelist() == ["support-report.txt"]
        assert bundle.read(bundle.namelist()[0]).decode() == preview


def stub_dof_diagnostics(monkeypatch):
    """A report must not probe the DOF installation of the machine running the tests."""
    from spike2_vpx import dof_migration

    monkeypatch.setattr(dof_migration, "assess_dof_setup", Mock())
    monkeypatch.setattr(dof_migration, "build_dof_diagnostics", lambda *_, **__: "== DOF Diagnostics")


def test_support_report_records_launches_and_failures(player, tmp_path, monkeypatch, catalog):
    game = ready_pairing(player, tmp_path, monkeypatch)
    monkeypatch.setattr(vpmu.subprocess, "Popen", lambda *_, **__: nullcontext(Mock(wait=lambda: 0)))
    for _ in range(support.LAUNCHES):
        assert player.play(game, Mock()) == 0
    Path(game.vpmu_table).unlink()
    with pytest.raises(ValueError, match="existing .vpx"):
        player.play(game, Mock())

    recent = support.launches(player.setup.log_path)
    assert len(recent) == support.LAUNCHES
    played, failed = map("\n".join, recent[-2:])
    assert "Godzilla.vpx" in played and "Opening VPX with VPMU" in played
    assert "VPX exit code 0" in played and "before play began" not in played
    assert "before play began: Choose an existing .vpx file." in failed


def test_support_report_lists_the_library_and_vpx_display_settings(player, tmp_path, monkeypatch):
    stub_dof_diagnostics(monkeypatch)
    player.setup.settings["games"] = [{"title": "godzilla_le", "image": "card.raw",
                                       "vpmu_table": "Godzilla.vpx", "image_version": "1.2.0"}]
    player.setup.vpx_executable = lambda: tmp_path / "VPinballX_BGFX64.exe"
    ini = tmp_path / "VPinballX.ini"
    ini.write_text("[ScoreView]\nScoreViewOutput = 2\n[Plugin.B2S]\nEnable = 1\n")
    monkeypatch.setattr(vpx, "bgfx_ini", lambda _: ini)

    preview = support.report(player.setup, {})

    assert "Windows-native" in preview
    assert "godzilla_le: code version 1.2.0, table Godzilla.vpx" in preview
    assert "[ScoreView] ScoreViewOutput = 2" in preview and "[Plugin.B2S] Enable = 1" in preview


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
    for name in ("demo.zip", "backup.raw", "VPMU.vpx"):
        (target / name).touch()
    return Game("demo", str(alias / "demo.zip"), imported_set="demo", source_card=str(alias / "backup.raw"),
                vpmu_table=str(alias / "VPMU.vpx"))


def test_linked_pairing_recheck(player, linked_game, tmp_path, monkeypatch):
    player.save(linked_game)
    target = tmp_path / "Shared files"
    read = Mock(return_value=(linked_game, "verified"))
    monkeypatch.setattr(player, "read_source", read)
    assert player.prepare_image(target / "demo.zip", linked_game) == (linked_game, "verified")
    read.assert_called_once_with(target / "demo.zip", linked_game, progress=None)


def test_export_linked_rom(player, linked_game, tmp_path, monkeypatch):
    table_set = Mock()
    monkeypatch.setattr(vpmu, "table_set", table_set)
    monkeypatch.setattr(player, "preflight", lambda game: [])
    script = tmp_path / "Launch.bat"
    player.export(linked_game, script)
    table_set.assert_called_once_with((tmp_path / "Shared files" / "VPMU.vpx").resolve(), "demo", "demo")
    assert script.is_file()
    with pytest.raises(ValueError, match=".cmd or .bat"):
        player.export(linked_game, tmp_path / "Launch.txt")


@pytest.fixture
def exported(player, monkeypatch):
    """launch.play() against the test's library, with VPX itself replaced."""
    monkeypatch.setattr(spike2_vpx_setup, "Setup", lambda: player.setup)
    monkeypatch.setattr(Player, "preflight", lambda *_: [])
    play = Mock(return_value=0)
    monkeypatch.setattr(Player, "play", play)
    return play


def test_exported_launch_matches_linked_pairing(player, linked_game, tmp_path, exported):
    player.save(linked_game)
    target = tmp_path / "Shared files"
    for card in ("demo.zip", "backup.raw"):
        assert launch.play(target / card, target / "VPMU.vpx", "demo", vr=True, vpx_arguments="-x") == 0
        assert exported.call_args.args[0] == linked_game
        assert exported.call_args.kwargs == {"vr": True, "vpx_arguments": "-x"}
    assert launch.play(target / "demo.zip", target / "VPMU.vpx") == 0
    assert exported.call_args.args[0] == linked_game
    for card, table, title in ((tmp_path / "demo.zip", target / "VPMU.vpx", "demo"),
                               (target / "demo.zip", tmp_path / "VPMU.vpx", "demo"),
                               (target / "demo.zip", target / "VPMU.vpx", "other"),
                               (tmp_path / "card.raw", target / "VPMU.vpx", None)):
        with pytest.raises(ValueError, match="Restore"):
            launch.play(card, table, title)
    assert exported.call_count == 3


def test_exported_card_launch_works_without_a_library_row(player, tmp_path, exported):
    card, table = tmp_path / "card.raw", tmp_path / "table.vpx"
    assert launch.play(card, table, "godzilla_le") == 0
    assert exported.call_args.args[0] == Game("godzilla_le", str(card), vpmu_table=str(table))


def test_launcher_reports_errors_without_a_traceback(monkeypatch, capsys):
    monkeypatch.setattr(launch, "play", Mock(side_effect=ValueError("Restore the game")))
    monkeypatch.setattr(launch.sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", ["launch.py", "--card", "a.zip", "--table", "b.vpx",
                                      "--vpx-arguments-base64=" + b64encode(b"-c1 x").decode()])
    assert launch.main() == 1
    assert "SPIKE 2 VPX: Restore the game" in capsys.readouterr().err
    assert launch.play.call_args.kwargs == {"vpx_arguments": "-c1 x", "vr": None}


def test_launcher_script_keeps_the_bundled_search_path(monkeypatch, tmp_path):
    # The bundled Python does not list the script's folder; its first entry is the standard library.
    script = Path(launch.__file__).resolve()
    library = str(tmp_path / "python313.zip")
    for before in ([library], [str(script.parent), library]):
        monkeypatch.setattr(sys, "path", list(before))
        runpy.run_path(str(script))
        assert sys.path == [str(script.parents[1]), library]


@pytest.mark.skipif(os.name != "nt", reason="Windows batch launcher")
@pytest.mark.parametrize("arguments", ["", r'-c1 "C:\Cartes é & !%PATH%\VPX" -c2 "say \"hello\""'])
def test_export_preserves_paths_arguments_and_exit_code(player, tmp_path, monkeypatch, catalog, arguments):
    from spike2_vpx import player as module

    app = tmp_path / "app & files"
    app.mkdir()
    (app / "Play-Spike2Vpx.ps1").write_bytes((module.APP / "Play-Spike2Vpx.ps1").read_bytes())
    monkeypatch.setattr(module, "APP", app)
    launcher = app / "spike2_vpx" / "launch.py"
    launcher.parent.mkdir(parents=True)
    launcher.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(os.environ['SPIKE2_EXPORT_TEST_ARGS']).write_text(json.dumps(sys.argv[1:]))\n"
        "sys.exit(37)\n", encoding="ascii")
    image, table = tmp_path / "L’été 100%!.raw", tmp_path / "Godzilla's & Sons (VPMU).vpx"
    image.touch()
    table.touch()
    monkeypatch.setattr(vpx, "embedded_script", lambda _: SCRIPT)
    script = tmp_path / "Launch Godzilla.bat"
    player.setup.settings["vpx_arguments"] = arguments
    player.export(Game("godzilla_le", str(image), vpmu_table=str(table)), script)
    player.setup.settings["vpx_arguments"] = "-c1 changed"
    result_file = tmp_path / "arguments.json"
    env = dict(os.environ, SPIKE2_EXPORT_TEST_ARGS=str(result_file),
               PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    result = run(["cmd.exe", "/d", "/c", str(script)], cwd=app, capture_output=True, timeout=20,
                 env=env)
    assert result.returncode == 37, result.stderr.decode(errors="replace")
    argv = json.loads(result_file.read_text(encoding="ascii"))
    assert argv[argv.index("--card") + 1] == str(image)
    assert argv[argv.index("--table") + 1] == str(table)
    assert argv[argv.index("--app-game") + 1] == "godzilla_le"
    encoded = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--vpx-arguments-base64="))
    assert b64decode(encoded).decode("utf-8") == arguments
