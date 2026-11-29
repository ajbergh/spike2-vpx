"""A table's own flasher score display, hidden (scoredisplay)."""

from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
import scoredisplay  # noqa: E402
import vpxfile  # noqa: E402
import vpxtables  # noqa: E402

FLASHER, PRIMITIVE = 20, 19


def tile(opacity=100):
    return vpxtables.item(FLASHER, "digit001", ("FALP", struct.pack("<i", opacity)))


def opacity(data):
    return struct.unpack("<i", dict((t, p) for t, p, _ in vpxfile.item_records(data))["FALP"])[0]


class ScoreDisplayTest(unittest.TestCase):
    def test_the_scripts_own_tiles_and_grid(self):
        script = ("Sub DMDInit\r\n    Dim i\r\n    Digits = Array(digit001, digit002, _\r\n"
                  "        Digit003)\r\nEnd Sub\r\n")
        self.assertEqual(scoredisplay.tiles(script), {"digit001", "digit002", "digit003", "digitgrid"})

    def test_no_display_or_a_commented_out_one_is_none(self):
        script = "'Sub DMDInit\n'    Digits = Array(digit001, digit002, _\n'        digit003)\n"
        self.assertEqual(scoredisplay.tiles(script), set())
        self.assertEqual(scoredisplay.tiles("Dim hsEnteredDigits(3)\n"), set())
        self.assertEqual(scoredisplay.hide_in_place("no-such-table.vpx", "Option Explicit\n"), [])

    def test_a_tile_is_faded_once(self):
        faded = scoredisplay.faded(tile())
        self.assertEqual(opacity(faded), 0)
        self.assertIsNone(scoredisplay.faded(faded))

    def test_only_the_scripts_flashers_are_hidden_and_only_once(self):
        alpha = lambda v: ("FALP", struct.pack("<i", v))
        items = [vpxtables.item(FLASHER, "Digit001", alpha(100)),     # named in any case
                 vpxtables.item(PRIMITIVE, "digit002", alpha(100)),   # the name, but not a flasher
                 vpxtables.item(FLASHER, "DigitGrid", alpha(80)),     # the grid behind the tiles
                 vpxtables.item(FLASHER, "Flasher1", alpha(100)),     # not in the display
                 vpxtables.item(FLASHER, "digit003", alpha(0))]       # hidden already
        script = "Digits = Array(digit001, digit002, digit003)\n"
        written = []
        with patch.object(scoredisplay.vpxfile, "VpxTable", lambda _: vpxtables.table(items)), \
                patch.object(scoredisplay.vpxfile, "patch_in_place",
                             side_effect=lambda path, streams: written.append(streams) or True):
            report = scoredisplay.hide_in_place("Table.vpx", script)
            self.assertEqual(sorted(written[0]), ["GameItem0", "GameItem2"])
            self.assertEqual({opacity(data) for data in written[0].values()}, {0})
            self.assertEqual(len(report), 1)
            items[0], items[2] = written[0]["GameItem0"], written[0]["GameItem2"]
            self.assertEqual(scoredisplay.hide_in_place("Table.vpx", script), [])
        self.assertEqual(len(written), 1)                                # nothing left to write

    def test_a_table_that_does_not_verify_is_reported(self):
        with patch.object(scoredisplay.vpxfile, "VpxTable", lambda _: vpxtables.table([tile()])), \
                patch.object(scoredisplay.vpxfile, "patch_in_place", return_value=False), \
                self.assertRaises(OSError):
            scoredisplay.hide_in_place("Table.vpx", "Digits = Array(digit001)\n")


if __name__ == "__main__":
    unittest.main()
