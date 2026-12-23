import json
import os
from pathlib import Path
from unittest.mock import Mock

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


def test_same_bytes_compares_every_byte_and_the_length(tmp_path):
    from spike2_vpx.native_cache import CHUNK, same_bytes

    data = os.urandom(CHUNK + 5)
    files = {}
    for name, content in {"a": data, "same": data, "last": data[:-1] + bytes([data[-1] ^ 1]),
                          "short": data[:-1], "long": data + b"\0", "first": b"\0" + data[1:]}.items():
        files[name] = tmp_path / name
        files[name].write_bytes(content)
    assert same_bytes(files["a"], files["same"])
    assert not any(same_bytes(files["a"], files[other]) for other in ("last", "short", "long", "first"))
    assert not same_bytes(files["long"], files["a"])


def test_a_copy_that_differs_from_the_card_is_never_committed(tmp_path, monkeypatch):
    setup = Setup(tmp_path / "data", log_to_file=False)
    original = setup.data / "images" / "card.raw"
    original.parent.mkdir(parents=True)
    content = os.urandom(3 * 1024 * 1024) + b"\x01"  # the dropped byte must not read back as zero
    original.write_bytes(content)
    setup.settings = {"games": [{"image": str(original)}]}
    setup.save()
    saved = setup.settings_path.read_bytes()
    selection = tmp_path / "New Cache"

    def short_copy(data, out, size, message, progress):
        out.write(data.read(size - 1))  # Silently drops the final byte.
        out.truncate(size)
        return []

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError("different drive")))
        patch.setattr(Player, "copy_card", staticmethod(short_copy))
        with pytest.raises(OSError, match="differs from the original"):
            migrate(setup, str(selection))
    assert original.read_bytes() == content
    assert setup.settings_path.read_bytes() == saved
    assert list((selection / NATIVE_CACHE_NAME).iterdir()) == []


def test_setup_retires_both_controller_registrations_before_migrating(tmp_path, monkeypatch):
    import spike2_vpx_setup
    from spike2_vpx import legacy_controller, native_cache

    setup = Setup(tmp_path / "data", log_to_file=False)
    monkeypatch.setattr(spike2_vpx_setup, "Setup", lambda **_: setup)
    unregister = Mock(return_value=False)
    monkeypatch.setattr(legacy_controller, "unregister", unregister)
    selection, report = tmp_path / "selection.txt", tmp_path / "report.txt"
    previous = tmp_path / "Previous Install"
    selection.write_text(f"{tmp_path / 'Cache'}\n{previous}\n", encoding="utf-8-sig")
    assert native_cache.main(selection, report) == 0, report.read_text(encoding="utf-8-sig")
    assert [call.args[0] for call in unregister.call_args_list] == [spike2_vpx_setup.APP, str(previous)]
    assert not report.exists()
