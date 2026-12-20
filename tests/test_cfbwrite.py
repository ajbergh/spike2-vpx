"""Compound files written without Windows (cfbwrite), read back with olefile."""

import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
import cfbwrite  # noqa: E402

try:
    import olefile
except ImportError:  # pragma: no cover - olefile comes with the patcher's needs
    olefile = None


def read_all(path):
    with olefile.OleFileIO(path) as ole:
        streams = {tuple(e): ole.openstream(e).read()
                   for e in ole.listdir(streams=True, storages=False)}
        storages = {tuple(e) for e in ole.listdir(streams=False, storages=True)}
    return streams, storages


@unittest.skipIf(olefile is None, "olefile is not installed")
class CfbWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_small_big_and_empty_streams_round_trip(self):
        streams = {
            ("GameStg", "Version"): b"\x0b\x04\x00\x00",               # mini stream
            ("GameStg", "GameData"): bytes(range(256)) * 40,             # 10 KiB: FAT
            ("GameStg", "CustomInfoTags"): b"",                          # empty
            ("TableInfo", "TableName"): "Godzilla".encode("utf-16-le"),
            ("GameStg", "Image0"): b"\x89PNG" + b"\x01" * 4092,          # the cutoff, exactly
            ("GameStg", "Image1"): b"\x02" * 4095,                       # just under it
        }
        cfbwrite.write(self.path("t.vpx"), streams, storages=[("Empty",)])
        got, storages = read_all(self.path("t.vpx"))
        self.assertEqual(got, streams)
        self.assertEqual(storages, {("GameStg",), ("TableInfo",), ("Empty",)})

    def test_storage_entry_has_zero_start_sector(self):
        path = self.path("storage.vpx")
        cfbwrite.write(path, {}, storages=[("Empty",)])
        data = Path(path).read_bytes()
        directory_sector = int.from_bytes(data[48:52], "little")
        directory_offset = (directory_sector + 1) * cfbwrite.SECTOR
        directory = data[directory_offset:directory_offset + cfbwrite.SECTOR]
        entries = [directory[offset:offset + 128] for offset in range(0, len(directory), 128)]
        storage = next(entry for entry in entries
                       if entry[66] == 1 and entry[:entry[64] - 2].decode("utf-16-le") == "Empty")
        self.assertEqual(int.from_bytes(storage[116:120], "little"), 0)

    def test_many_entries_keep_their_order_free_tree(self):
        streams = {("GameStg", "GameItem%d" % i): ("item %d" % i).encode() * (i % 7 + 1)
                   for i in range(300)}
        cfbwrite.write(self.path("many.vpx"), streams)
        got, _ = read_all(self.path("many.vpx"))
        self.assertEqual(got, streams)

    def test_iterative_reader_matches_olefile_for_nested_storages(self):
        from vpxole import VpxOleFile

        streams = {("GameStg", "A"): b"a", ("GameStg", "Sub", "B"): b"b",
                   ("TableInfo", "Name"): b"name"}
        path = self.path("nested.vpx")
        cfbwrite.write(path, streams, storages=[("Empty",)])
        expected, storages = read_all(path)
        with VpxOleFile(path) as ole, olefile.OleFileIO(path) as reference:
            actual = {tuple(e): ole.openstream(e).read() for e in ole.listdir()}
            actual_storages = {tuple(e) for e in ole.listdir(streams=False, storages=True)}
            for streams_flag, storages_flag in ((True, False), (False, True), (True, True), (False, False)):
                self.assertEqual(ole.listdir(streams_flag, storages_flag),
                                 reference.listdir(streams_flag, storages_flag))
        self.assertEqual(actual, expected)
        self.assertEqual(actual_storages, storages)

    def test_iterative_reader_lists_deeply_nested_storages(self):
        from vpxole import VpxOleFile

        deep = ("Storage",) * 1100
        path = self.path("deep.vpx")
        cfbwrite.write(path, {deep + ("Leaf",): b"data", ("Other",): b"other"})
        with VpxOleFile(path) as ole:
            self.assertEqual(ole.listdir(), [["Other"], list(deep + ("Leaf",))])
            self.assertEqual(len(ole.listdir(streams=False, storages=True)), len(deep))
            self.assertEqual(ole.openstream(deep + ("Leaf",)).read(), b"data")

    def test_iterative_reader_preserves_directory_defect_checks(self):
        from vpxole import VpxOleFile

        for defect in ("cycle", "out-of-range", "duplicate-name"):
            with self.subTest(defect=defect):
                path = self.path(defect + ".vpx")
                names = ("A", "a") if defect == "duplicate-name" else ("A", "B")
                cfbwrite.write(path, {("GameStg", name): b"" for name in names})
                if defect != "duplicate-name":
                    content = bytearray(Path(path).read_bytes())
                    directory = (struct.unpack_from("<I", content, 48)[0] + 1) * cfbwrite.SECTOR
                    sid = struct.unpack_from("<I", content, directory + 128 + 76)[0]
                    struct.pack_into("<I", content, directory + sid * 128 + 68,
                                     sid if defect == "cycle" else 9999)
                    Path(path).write_bytes(content)
                messages = []
                for reader in (olefile.OleFileIO, VpxOleFile):
                    with self.assertRaises(OSError) as error:
                        reader(path, raise_defects=olefile.DEFECT_INCORRECT)
                    messages.append((type(error.exception), str(error.exception)))
                self.assertEqual(messages[0], messages[1])

    def test_a_file_past_109_fat_sectors_needs_the_difat(self):
        # 109 FAT sectors map 109 * 128 * 512 bytes (~7 MB); 8 MB needs a DIFAT
        big = os.urandom(1024) * 8192
        streams = {("GameStg", "Sound0"): big, ("GameStg", "Version"): b"x"}
        sectors = cfbwrite.write(self.path("big.vpx"), streams)
        self.assertGreater(sectors, 109 * 128)
        got, _ = read_all(self.path("big.vpx"))
        self.assertEqual(got, streams)

    def test_copy_with_replaces_and_adds_and_keeps_the_rest(self):
        src = {("GameStg", "GameData"): b"old script" * 1000,
               ("GameStg", "GameItem0"): b"wall",
               ("GameStg", "MAC"): b"\0" * 16}
        cfbwrite.write(self.path("src.vpx"), src, storages=[("Collections",)])
        with olefile.OleFileIO(self.path("src.vpx")) as ole:
            cfbwrite.copy_with(ole, self.path("dst.vpx"), {
                ("GameStg", "GameData"): b"new script",
                ("GameStg", "GameItem1"): b"flasher",
            })
        got, storages = read_all(self.path("dst.vpx"))
        self.assertEqual(got, {("GameStg", "GameData"): b"new script",
                               ("GameStg", "GameItem0"): b"wall",
                               ("GameStg", "GameItem1"): b"flasher",
                               ("GameStg", "MAC"): b"\0" * 16})
        self.assertIn(("Collections",), storages)

    def test_a_name_both_stream_and_storage_is_refused(self):
        with self.assertRaises(ValueError):
            cfbwrite.write(self.path("bad.vpx"), {("A",): b"x", ("A", "B"): b"y"})


if __name__ == "__main__":
    unittest.main()
