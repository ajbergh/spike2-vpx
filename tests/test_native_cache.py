import json
import os
from pathlib import Path

import pytest

from spike2_vpx.native_cache import migrate
from spike2_vpx.player import Game, Player
from spike2_vpx.storage import NATIVE_CACHE_NAME, native_image_dir
from spike2_vpx_setup import Setup


def test_reinstall_migrates_raw_images_and_updates_library_and_zip_imports(tmp_path, monkeypatch):
    setup = Setup(tmp_path / "data", log_to_file=False)
    images = setup.data / "images"
    images.mkdir(parents=True)
    original = images / "card.raw"
    original.write_bytes(b"card" + b"\0" * (2 * 1024 * 1024))
    external = tmp_path / "my-card.raw"
    external.write_bytes(b"my backup")
    (images / "notes.txt").write_text("keep this")
    setup.settings = {
        "games": [
            {"title": "godzilla", "image": str(original), "table": "table.vpx",
             "last_played": "2026-12-05T00:00:00+00:00", "favorite": True},
            {"title": "godzilla", "image": str(external)},
        ],
        "zip_imports": {"archive.zip": {"signature": [123], "game": {"image": str(original)}}},
        "vpx_arguments": "-DisableTrueFullscreen",
    }
    setup.save()

    parent = tmp_path / "Game Cache"
    collision = parent / NATIVE_CACHE_NAME / original.name
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b"existing data")

    def different_drive(*_):
        raise OSError("different drive")

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", different_drive)
        assert migrate(setup, str(parent)) == []
    assert not original.exists()
    assert collision.read_bytes() == b"existing data"
    assert (images / "notes.txt").read_text() == "keep this"
    moved = Path(setup.settings["games"][0]["image"])
    assert moved.parent == collision.parent
    assert moved.read_bytes() == b"card" + b"\0" * (2 * 1024 * 1024)
    assert Player(setup).managed_card(Game("godzilla", str(moved))) == moved

    assert migrate(setup, str(tmp_path / "New Cache")) == []
    settings = json.loads(setup.settings_path.read_text(encoding="utf-8"))
    assert settings["zip_imports"]["archive.zip"] == {
        "signature": [123], "game": {"image": str(native_image_dir(setup.data, settings) / moved.name)}
    }
    assert settings["games"] == [
        {"title": "godzilla", "image": settings["zip_imports"]["archive.zip"]["game"]["image"],
         "table": "table.vpx", "last_played": "2026-12-05T00:00:00+00:00", "favorite": True},
        {"title": "godzilla", "image": str(external)},
    ]
    assert settings["vpx_arguments"] == "-DisableTrueFullscreen"
    assert not moved.exists()
    assert external.read_bytes() == b"my backup"


def test_failed_settings_commit_leaves_original_cache_and_can_retry(tmp_path, monkeypatch):
    setup = Setup(tmp_path / "data", log_to_file=False)
    original = setup.data / "images" / "card.raw"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"original")
    setup.settings = {"games": [{"image": str(original)}]}
    setup.save()
    saved = setup.settings_path.read_bytes()
    selection = tmp_path / "New Cache"

    def fail(_):
        raise OSError("settings locked")

    with monkeypatch.context() as patch:
        patch.setattr(setup, "_write_settings", fail)
        with pytest.raises(OSError, match="settings locked"):
            migrate(setup, str(selection))
    assert original.read_bytes() == b"original"
    assert setup.settings_path.read_bytes() == saved
    assert not list((selection / NATIVE_CACHE_NAME).iterdir())

    assert migrate(setup, str(selection)) == []
    assert not original.exists()
    assert (selection / NATIVE_CACHE_NAME / original.name).read_bytes() == b"original"


def test_padcontroller_register_sets_argv0_to_padcontroller_dir_from_other_module(monkeypatch):
    import sys
    import padcontroller

    seen = {}

    def fake_use_command_line(cls, **kwargs):
        seen["argv0"] = sys.argv[0]
        seen["argv"] = list(sys.argv)
        seen["addnPath"] = kwargs.get("addnPath")

    monkeypatch.setattr(sys, "argv", [r"C:\Relocated\spike2_vpx\native_cache.py", "sel.txt", "rep.txt"])
    monkeypatch.setattr(padcontroller, "_reg", type("R", (), {"UseCommandLine": staticmethod(fake_use_command_line)})())
    monkeypatch.setattr(padcontroller, "quote_local_server", lambda: None)

    assert padcontroller.main(["--register"]) == 0
    assert Path(seen["argv0"]).resolve() == Path(padcontroller.__file__).resolve()
    assert Path(seen["argv0"]).parent.resolve() == Path(padcontroller.HERE).resolve()
    assert seen["argv"][1:] == ["--register", "--unattended"]
