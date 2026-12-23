import struct
import sys
from unittest.mock import Mock

import pytest

from spike2_vpx import batch, batch_ui
from spike2_vpx.player import Game


def test_discovery_prepare_preserves_existing_pairings(tmp_path):
    raw = tmp_path / "one.raw"
    raw.touch()
    folder = tmp_path / "sub"
    folder.mkdir()
    download = folder / "game.sdcard.raw.zip"
    download.touch()
    (folder / "original.vpx").touch()
    assert batch.sources([tmp_path, raw, folder]) == (sorted([raw, download]), [])
    old = Game("demo", str(tmp_path / "demo_100.zip"), imported_set="demo_100", vpmu_table="keep.vpx",
               favorite=True)
    player = Mock()
    player.setup.data = tmp_path
    player.library.return_value = [old]
    player.prepare_image.return_value = Game("demo", old.image, imported_set=old.imported_set), ""
    entry = batch.Entry(raw)
    entry.perform(player, Mock())
    assert entry.complete and entry.status == "Prepared" and "kept" in entry.detail
    player.save.assert_not_called()
    imported = Game("demo", str(folder / "demo_100.zip"), imported_set="demo_100")
    player.prepare_download.return_value = imported
    batch.prepare(player, download, Mock())
    player.save.assert_called_once_with(imported)
    player.install_image.assert_not_called()


def test_independent_results_and_queue_boundaries(tmp_path, monkeypatch):
    rows = [batch.Entry(tmp_path / f"{i}.raw") for i in range(4)]
    prepare = Mock(side_effect=[ValueError("This table requests the wrong set"), ValueError("unsupported table"),
                                OSError("locked"), "Verified"])
    monkeypatch.setattr(batch, "prepare", prepare)
    queue = batch.Queue()
    queue.start(rows)
    with pytest.raises(ValueError, match="Resume or cancel"):
        queue.start(rows)
    queue.paused = True
    assert queue.next() is None and len(queue.pending) == 4
    queue.paused = False
    while entry := queue.next():
        try:
            entry.perform(None, Mock())
        except (OSError, ValueError) as exc:
            entry.failed(exc)
    assert [r.status for r in rows] == ["Mismatch", "Unsupported", "Needs attention", "Prepared"]
    assert [r.complete for r in rows] == [False, False, False, True]
    queue.start(rows)  # A retry leaves completed entries alone.
    assert len(queue.pending) == 3
    queue.cancel()
    assert not queue.next()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file drops")
def test_explorer_drop_and_queue_controls(tmp_path):
    import ctypes as c
    import tkinter as tk
    import win32con
    import win32gui

    root = tk.Tk()
    root.withdraw()
    try:
        app = Mock(root=root, busy=False)
        app.start.side_effect = lambda work, done, *_: done(work())
        dialog = batch_ui.Dialog(app)
        dialog.win.deiconify()
        root.update()
        path = tmp_path / "café.raw"
        path.touch()
        # Simulate the DROPFILES payload sent by Explorer. The receiver owns the handle.
        blob = struct.pack("<5I", 20, 0, 0, 0, 1) + (str(path) + "\0\0").encode("utf-16-le")
        kernel = c.WinDLL("kernel32")
        kernel.GlobalAlloc.restype = c.c_void_p
        kernel.GlobalLock.restype = c.c_void_p
        handle = c.c_void_p(kernel.GlobalAlloc(0x42, len(blob)))
        c.memmove(kernel.GlobalLock(handle), blob, len(blob))
        kernel.GlobalUnlock(handle)
        hwnd = int(str(dialog.win.tk.call("wm", "frame", dialog.win._w)), 0)
        win32gui.SendMessage(hwnd, win32con.WM_DROPFILES, handle.value, 0)
        root.update()
        assert [row.source for row in dialog.rows.values()] == [path]
        assert dialog.buttons["Prepare"].instate(["!disabled"])
        assert dialog.buttons["Pause"].instate(["disabled"])
        assert set(dialog.buttons) == {"Add folder…", "Add files…", "Select all", "Prepare", "Pause",
                                       "Resume", "Cancel queue", "Close"}
        app.setup.update_settings.assert_not_called()
        dialog.close()
    finally:
        root.destroy()
