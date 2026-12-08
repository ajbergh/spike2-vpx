"""Patching a table where it is: verified before it replaces the table."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(KIT))
import vpxfile  # noqa: E402


class PatchInPlaceTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.table = Path(folder.name) / "Table.vpx"
        self.table.write_bytes(b"original")

    def run_patch(self, verifies=True, fail=None):
        def write_patched(src, dst, **changes):
            Path(dst).write_bytes(b"patched")
            if fail:
                raise fail

        class Checked:
            def __init__(self, path):
                self.ole = SimpleNamespace(close=lambda: None)

            def verify(self):
                return verifies

        with patch.object(vpxfile, "write_patched", write_patched), patch.object(vpxfile, "VpxTable", Checked):
            return vpxfile.patch_in_place(str(self.table), script="x")

    def files(self):
        return list(self.table.parent.iterdir())

    def test_a_verified_patch_replaces_the_table(self):
        self.assertTrue(self.run_patch())
        self.assertEqual(self.table.read_bytes(), b"patched")
        self.assertEqual(self.files(), [self.table])

    def test_a_patch_that_does_not_verify_leaves_the_table_as_it_was(self):
        self.assertFalse(self.run_patch(verifies=False))
        self.assertEqual(self.table.read_bytes(), b"original")
        self.assertEqual(self.files(), [self.table])

    def test_a_failed_write_leaves_nothing_behind(self):
        with self.assertRaisesRegex(OSError, "disk full"):
            self.run_patch(fail=OSError("disk full"))
        self.assertEqual(self.table.read_bytes(), b"original")
        self.assertEqual(self.files(), [self.table])

    def test_a_failed_structured_storage_write_releases_handles(self):
        released = []

        class Handle:
            def __init__(self, name):
                self.name = name

            def __del__(self):
                released.append(self.name)

        class Stream(Handle):
            def __init__(self):
                super().__init__("stream")

            def Write(self, _data):
                raise OSError("structured storage write failed")

            def Commit(self, _flags):
                pass

        class Storage(Handle):
            def __init__(self):
                super().__init__("storage")

            def CreateStream(self, *_args):
                return Stream()

            def Commit(self, _flags):
                pass

        class Root(Handle):
            def __init__(self):
                super().__init__("root")

            def OpenStorage(self, *_args):
                return Storage()

            def Commit(self, _flags):
                pass

        class Table:
            gamedata = b"game data"
            ole = SimpleNamespace(close=lambda: None)

            def item_count(self):
                return 0

            def digest(self, _gamedata):
                return b"mac"

        storagecon = SimpleNamespace(
            STGM_READWRITE=1, STGM_SHARE_EXCLUSIVE=2, STGM_TRANSACTED=4, STGM_CREATE=8)
        pythoncom = SimpleNamespace(StgOpenStorage=lambda *_args: Root())
        win32com = SimpleNamespace(storagecon=storagecon)
        with patch.object(vpxfile, "VpxTable", lambda _path: Table()), \
                patch.dict(sys.modules, {"pythoncom": pythoncom, "win32com": win32com}):
            with self.assertRaisesRegex(OSError, "structured storage write failed"):
                vpxfile.patch_in_place(str(self.table))

        self.assertEqual(set(released), {"stream", "storage", "root"})
        self.assertEqual(self.table.read_bytes(), b"original")
        self.assertEqual(self.files(), [self.table])


if __name__ == "__main__":
    unittest.main()
