"""support.atomic_write guards every settings, journal and player-file write."""

import errno
import os
from pathlib import Path

import pytest

from spike2_vpx import support


def test_replaces_content_and_leaves_no_temporary_file(tmp_path):
    target = tmp_path / "state.bin"
    target.write_bytes(b"old")
    payload = bytes(range(256)) * 17 + b"\r\n\x00\xff"
    support.atomic_write(target, payload)
    assert target.read_bytes() == payload
    assert [p.name for p in tmp_path.iterdir()] == ["state.bin"]


def test_failed_write_keeps_the_original_error_target_and_folder(tmp_path):
    target = tmp_path / "state.bin"
    target.write_bytes(b"old")
    with pytest.raises(TypeError):  # Not a PermissionError from deleting an open temporary file.
        support.atomic_write(target, "text is not bytes")
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.bin"]


def test_data_is_flushed_to_disk_before_the_rename(tmp_path, monkeypatch):
    target = tmp_path / "journal.json"
    events = []
    real_fsync, real_replace = os.fsync, Path.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (events.append("fsync"), real_fsync(fd))[1])

    def replace(self, destination):
        events.append("replace")
        return real_replace(self, destination)

    monkeypatch.setattr(Path, "replace", replace)
    support.atomic_write(target, b"{}")
    assert events == ["fsync", "replace"]


@pytest.mark.parametrize("failing", ["fsync", "replace"])
def test_disk_full_or_locked_target_preserves_the_original(tmp_path, monkeypatch, failing):
    target = tmp_path / "state.bin"
    target.write_bytes(b"old")
    error = OSError(errno.ENOSPC, "No space left on device")

    def fail(*_):
        raise error

    monkeypatch.setattr(*((os, "fsync") if failing == "fsync" else (Path, "replace")), fail)
    with pytest.raises(OSError) as caught:
        support.atomic_write(target, b"new")
    assert caught.value is error
    monkeypatch.undo()
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.bin"]
