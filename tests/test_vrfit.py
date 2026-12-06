"""The Stern LCD in the VR backbox: a flasher of our own (vrfit)."""

import json
import math
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MAPS = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(MAPS))
import vpxfile  # noqa: E402
import vpxtables  # noqa: E402
import vrfit  # noqa: E402

#: a wide DMD flasher, about 3.9:1, with a slightly uneven bottom edge
WIDE = [(170.5, -44.6), (170.5, 103.7), (755.5, 104.6), (755.5, -44.6)]
ROT, HEIGHT = -84.0, 561.0


def flasher(points, rot_x=ROT, height=HEIGHT, dmd=1, rot_y=0.0, mova=1.0, visible=1, name="DMD"):
    rec = vpxfile.biff_record
    out = struct.pack("<i", 20) + rec("MOVA", struct.pack("<f", mova)) + rec("FALP", struct.pack("<i", 100)) \
        + rec("FVIS", struct.pack("<i", visible))
    out += rec("FHEI", struct.pack("<f", height)) + rec("FLAX", struct.pack("<f", 488.0)) \
        + rec("FLAY", struct.pack("<f", 38.2)) + rec("FROX", struct.pack("<f", rot_x)) \
        + rec("FROY", struct.pack("<f", rot_y)) + rec("FROZ", struct.pack("<f", 0.0)) \
        + rec("IDMD", struct.pack("<i", dmd)) + rec("NAME", vpxfile.wide(name))
    for x, y in points:
        out += rec("DPNT", b"") + rec("VCEN", struct.pack("<ff", x, y)) + rec("ENDB", b"")
    return out + rec("ENDB", b"")


def world(points, rot_x, height):
    """Where VPX draws each drag point: rotated about the box centre."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    cy = (min(ys) + max(ys)) / 2
    a = math.radians(rot_x)
    return [(x, cy + (y - cy) * math.cos(a), height + (y - cy) * math.sin(a)) for x, y in points]


def off_plane(point, points, rot_x, height):
    """How far *point* is from the plane a flasher with *points* stands in."""
    a = math.radians(rot_x)
    _, y0, z0 = world(points, rot_x, height)[0]
    return (point[1] - y0) * -math.sin(a) + (point[2] - z0) * math.cos(a)


def box_bottom(points, rot_x, height):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    corners = [(min(xs), max(ys)), (max(xs), max(ys))]
    return world(points + corners, rot_x, height)[-2:]


def placed(item):
    _, fields, points = vrfit.dmd_flasher(item)
    return points, struct.unpack("<f", fields["FHEI"])[0]


def field(item, tag):
    return next(payload for t, payload, _ in vpxfile.item_records(item) if t == tag)


class FitTest(unittest.TestCase):
    def test_by_default_it_keeps_its_width_and_bottom_edge_and_grows_upwards(self):
        new, height = vrfit.reshaped(WIDE, ROT, HEIGHT)
        xs, ys = [p[0] for p in new], [p[1] for p in new]
        self.assertAlmostEqual((max(xs) - min(xs)) / (max(ys) - min(ys)), 16 / 9, places=6)
        self.assertEqual(xs, [p[0] for p in WIDE])
        for b, a in zip(box_bottom(WIDE, ROT, HEIGHT), box_bottom(new, ROT, height)):
            for u, v in zip(b, a):
                self.assertAlmostEqual(u, v, places=3)
        top = lambda pts, h: max(v[2] for v in world(pts, ROT, h))
        self.assertGreater(top(new, height), top(WIDE, HEIGHT) + 150)
        for corner in world(new, ROT, height):
            self.assertAlmostEqual(off_plane(corner, WIDE, ROT, HEIGHT), 0, places=3)

    def test_the_lcd_is_placed_by_a_map_in_its_plane_and_again_changes_nothing(self):
        lcd = vrfit.added_flasher(0.0, 952.0, 0.0)
        rot = vrfit.ADDED["rot_x"]
        start, start_height = placed(lcd)
        for want in ({"width": 570.0, "x": 460.0, "bottom": 490.0},
                     {"width": 620.0, "x": 438.0, "bottom": 450.0}):
            with self.subTest(want=want):
                item, line = vrfit.fit(lcd, want)
                points, height = placed(item)
                now = vrfit.placement(points, rot, height)
                for k, v in want.items():
                    self.assertAlmostEqual(now[k], v, places=2)
                xs, ys = [p[0] for p in points], [p[1] for p in points]
                self.assertAlmostEqual((max(xs) - min(xs)) / (max(ys) - min(ys)), 16 / 9, places=4)
                for corner in world(points, rot, height):
                    self.assertAlmostEqual(off_plane(corner, start, rot, start_height), 0, places=3)
                # The flasher's own centre follows its points, or VPX draws the picture off them.
                fields = vrfit.dmd_flasher(item)[1]
                self.assertAlmostEqual(struct.unpack("<f", fields["FLAX"])[0], (min(xs) + max(xs)) / 2, places=3)
                self.assertAlmostEqual(struct.unpack("<f", fields["FLAY"])[0], (min(ys) + max(ys)) / 2, places=3)
                self.assertIn(vrfit.ADDED_NAME, line)
                self.assertIsNone(vrfit.fit(item, want))

    def test_a_map_depth_moves_the_lcds_plane_keeping_its_tilt(self):
        lcd = vrfit.added_flasher(0.0, 952.0, 0.0)
        rot = vrfit.ADDED["rot_x"]
        start = vrfit.placement(*placed(lcd)[:1], rot, placed(lcd)[1])
        want = {"depth": start["depth"] - 60.0, "bottom": start["bottom"] + 10.0, "width": 600.0}
        item, _ = vrfit.fit(lcd, want)
        self.assertEqual(struct.unpack("<f", field(item, "FROX"))[0], rot)
        points, height = placed(item)
        now = vrfit.placement(points, rot, height)
        for k, v in want.items():
            self.assertAlmostEqual(now[k], v, places=2)
        self.assertIsNone(vrfit.fit(item, want))                    # placed: left alone

    def test_leaves_alone_what_it_should(self):
        self.assertIsNone(vrfit.fit(vrfit.added_flasher(0.0, 952.0, 0.0)))   # 16:9 already
        self.assertIsNone(vrfit.fit(flasher(WIDE, dmd=0)))
        with self.assertRaises(ValueError):                         # turned about Y: can't be placed
            vrfit.fit(flasher(WIDE, rot_y=10.0))

    def test_a_taller_one_gets_shorter_from_the_top(self):
        tall = [(163.3, -141.7), (163.3, 222.7), (788.3, 222.7), (788.3, -141.7)]
        rot, height = -83.0, 655.0
        new, new_height = vrfit.reshaped(tall, rot, height)
        ys = [p[1] for p in new]
        self.assertAlmostEqual(625 / (max(ys) - min(ys)), 16 / 9, places=6)
        for b, a in zip(box_bottom(tall, rot, height), box_bottom(new, rot, new_height)):
            for u, v in zip(b, a):
                self.assertAlmostEqual(u, v, places=3)
        top = lambda pts, h: max(v[2] for v in world(pts, rot, h))
        shorter = (222.7 + 141.7) - 625 * 9 / 16
        self.assertAlmostEqual(top(tall, height) - top(new, new_height),
                               shorter * abs(math.sin(math.radians(rot))), places=3)


class AddedLcdTest(unittest.TestCase):
    def test_the_lcd_is_large_hidden_and_where_a_backbox_stands_by_default(self):
        item = vrfit.added_flasher(0.0, 952.0, 0.0)
        name, fields, points = vrfit.dmd_flasher(item)
        self.assertEqual(name, vrfit.ADDED_NAME)
        self.assertEqual(struct.unpack("<i", fields["FVIS"])[0], 0)          # the script shows it in VR
        self.assertEqual(struct.unpack("<f", fields["MOVA"])[0], 1.0)
        height = struct.unpack("<f", fields["FHEI"])[0]
        now = vrfit.placement(points, vrfit.ADDED["rot_x"], height)
        self.assertAlmostEqual(now["width"], 952 * vrfit.ADDED["share"], places=3)
        self.assertAlmostEqual(now["x"], 476.0, places=3)
        self.assertAlmostEqual(now["bottom"], vrfit.ADDED["bottom"], places=3)
        self.assertAlmostEqual(now["depth"], vrfit.ADDED["depth"], places=3)
        # The records frame the item whole: it ends with its own ENDB.
        records = list(vpxfile.item_records(item))
        self.assertEqual(records[-1][0], "ENDB")
        self.assertEqual(records[-1][2] + 8, len(item))

    def test_the_script_shows_it_in_vr_only(self):
        for script, nl in (("Option Explicit\r\nSub A\r\nEnd Sub\r\n", "\r\n"), ("Option Explicit\nEnd Sub", "\n")):
            with self.subTest(nl=nl):
                out = vrfit.with_show_in_vr(script)
                self.assertTrue(out.endswith(nl + vrfit.SHOW_IN_VR + nl))
                self.assertIn("RenderingMode = 2", out)
                self.assertEqual("\n" in out.replace("\r\n", ""), nl == "\n")


class InPlaceTest(unittest.TestCase):
    def run_fit(self, items, mapping=None, script="Option Explicit\r\n", verifies=True, native=False):
        """backbox_in_place on a table of *items*: (report, what it wrote or None)."""
        written = []
        table = vpxtables.table(items, script, LEFT=0.0, RGHT=952.0, TOPX=0.0)
        with patch.object(vrfit.vpxfile, "VpxTable", lambda _: table), \
                patch.object(vrfit.vpxfile, "patch_in_place",
                             side_effect=lambda path, **changes: written.append(changes) or verifies):
            report = vrfit.backbox_in_place("Table.vpx", mapping, native=native)
        return report, (written[0] if written else None)

    def test_a_table_without_a_dmd_gets_the_lcd_and_the_line_that_shows_it(self):
        report, written = self.run_fit([flasher(WIDE, dmd=0, name="Flasher1")],
                                       {"vr_backbox": {vrfit.ADDED_NAME: {"width": 700.0}}})
        self.assertEqual(written["streams"], {})
        (added,) = written["new_items"]
        name, fields, points = vrfit.dmd_flasher(added)
        self.assertEqual(name, vrfit.ADDED_NAME)
        now = vrfit.placement(points, vrfit.ADDED["rot_x"], struct.unpack("<f", fields["FHEI"])[0])
        self.assertAlmostEqual(now["width"], 700.0, places=2)               # placed by its map
        self.assertTrue(written["script"].endswith("\r\n" + vrfit.SHOW_IN_VR + "\r\n"))
        self.assertTrue(written["script"].startswith("Option Explicit\r\n"))
        self.assertEqual(len(report), 1)

    def test_the_tables_dmd_is_hidden_and_the_lcd_stands_on_its_spot(self):
        report, written = self.run_fit([flasher(WIDE, dmd=0, name="Flasher1"), flasher(WIDE, name="DMD")])
        self.assertEqual(sorted(written["streams"]), ["GameItem1"])
        self.assertEqual(field(written["streams"]["GameItem1"], "FALP"), struct.pack("<i", 0))
        (lcd,) = written["new_items"]
        self.assertEqual(vrfit.dmd_flasher(lcd)[0], vrfit.ADDED_NAME)
        self.assertEqual(struct.unpack("<f", field(lcd, "FROX"))[0], ROT)      # in the DMD's plane
        points, height = placed(lcd)
        now = vrfit.placement(points, ROT, height)
        dmd = vrfit.placement(WIDE, ROT, HEIGHT)
        for k in ("width", "x", "bottom"):                          # its width, on its bottom edge
            self.assertAlmostEqual(now[k], dmd[k], places=2)
        self.assertTrue(written["script"].endswith(vrfit.SHOW_IN_VR + "\r\n"))
        self.assertEqual(len(report), 2)                            # the DMD hidden, the LCD added

    def test_the_map_places_the_lcd_by_the_dmd_it_names(self):
        items = [flasher(WIDE, name="Other"), flasher(WIDE, rot_x=-80.0, name="DMD")]
        _, written = self.run_fit(items, {"vr_backbox": {"dmd": {"width": 600.0},
                                                         "NotInThisTable": {"width": 1.0}}})
        self.assertEqual(sorted(written["streams"]), ["GameItem0", "GameItem1"])    # both hidden
        (lcd,) = written["new_items"]
        self.assertEqual(struct.unpack("<f", field(lcd, "FROX"))[0], -80.0)
        points, height = placed(lcd)
        self.assertAlmostEqual(vrfit.placement(points, -80.0, height)["width"], 600.0, places=2)

    def test_without_a_dmd_to_stand_on_the_lcd_stands_where_a_backbox_would(self):
        default = vrfit.dmd_flasher(vrfit.added_flasher(0.0, 952.0, 0.0))[2]
        for items, script in (([flasher(WIDE, rot_y=10.0, name="Turned")], "Option Explicit\r\n"),
                              ([flasher(WIDE, name="digitgrid")], "Digits = Array(digit001)\r\n")):
            with self.subTest(dmd=vrfit.dmd_flasher(items[0])[0]):
                _, written = self.run_fit(items, script=script)
                self.assertEqual(sorted(written["streams"]), ["GameItem0"])      # still hidden
                (lcd,) = written["new_items"]
                self.assertEqual(vrfit.dmd_flasher(lcd)[2], default)

    def test_a_table_given_the_lcd_is_not_written_again(self):
        _, written = self.run_fit([flasher(WIDE, name="DMD")])
        again = [written["streams"]["GameItem0"]] + written["new_items"]
        self.assertEqual(self.run_fit(again, script=written["script"]), ([], None))

    def test_for_10_9_the_lcd_is_a_smoothed_display_shown_in_vr(self):
        _, written = self.run_fit([flasher(WIDE, name="DMD")], native=True)
        (lcd,) = written["new_items"]
        self.assertEqual(field(lcd, "LINK")[4:], vrfit.NATIVE_LCD_URI)
        self.assertEqual(field(lcd, "RSTL"), struct.pack("<i", vrfit.SMOOTHED))
        self.assertEqual(field(lcd, "FVIS"), struct.pack("<i", 1))
        self.assertEqual(field(lcd, "BGLS"), struct.pack("<i", 0))
        self.assertEqual(field(written["streams"]["GameItem0"], "FALP"), struct.pack("<i", 0))

    def test_upgrading_existing_hidden_vr_lcd_to_native_10_9_sets_visible(self):
        existing_vr_lcd = vrfit.added_flasher(0.0, 952.0, 0.0)
        self.assertEqual(field(existing_vr_lcd, "FVIS"), struct.pack("<i", 0))
        _, written = self.run_fit([existing_vr_lcd], native=True)
        upgraded = written["streams"]["GameItem0"]
        self.assertEqual(field(upgraded, "LINK")[4:], vrfit.NATIVE_LCD_URI)
        self.assertEqual(field(upgraded, "FVIS"), struct.pack("<i", 1))
        self.assertEqual(field(upgraded, "BGLS"), struct.pack("<i", 0))

    def test_desktop_native_lcd_does_not_skip_adding_vr_backbox_lcd(self):
        desktop_item = vrfit.desktop_lcd()
        _, written = self.run_fit([desktop_item, flasher(WIDE, name="DMD")], native=True)
        self.assertIsNotNone(written)
        (added,) = written["new_items"]
        self.assertEqual(field(added, "BGLS"), struct.pack("<i", 0))
        self.assertEqual(field(added, "FVIS"), struct.pack("<i", 1))
        self.assertEqual(sorted(written["streams"]), ["GameItem1"])
        self.assertEqual(field(written["streams"]["GameItem1"], "FALP"), struct.pack("<i", 0))

    def test_hidden_native_vr_lcd_is_made_visible_without_duplicating(self):
        hidden_native_vr = vrfit.native_flasher(vrfit.added_flasher(0.0, 952.0, 0.0), desktop=False)
        self.assertEqual(field(hidden_native_vr, "FVIS"), struct.pack("<i", 0))
        _, written = self.run_fit([hidden_native_vr], native=True)
        self.assertIsNotNone(written)
        self.assertEqual(written["new_items"], [])
        upgraded = written["streams"]["GameItem0"]
        self.assertEqual(field(upgraded, "FVIS"), struct.pack("<i", 1))
        self.assertEqual(field(upgraded, "BGLS"), struct.pack("<i", 0))

    def test_vpx_10_9_display_mode_backbox_dmd_is_placed_and_hidden(self):
        rec = vpxfile.biff_record
        dmd_10_9 = flasher(WIDE, rot_x=-80.0, dmd=0, name="BackboxDisplay")
        dmd_10_9 = dmd_10_9[:-8] + rec("RDMD", struct.pack("<i", 2)) + rec("LINK", struct.pack("<i", 6) + b"dmd://") \
            + rec("BGLS", struct.pack("<i", 0)) + rec("ENDB", b"")
        ext_bg = flasher(WIDE, rot_x=-90.0, dmd=0, name="VRBackglass")
        ext_bg = ext_bg[:-8] + rec("RDMD", struct.pack("<i", 4)) + rec("ENDB", b"")
        _, written = self.run_fit([dmd_10_9, ext_bg], native=True)
        self.assertIsNotNone(written)
        self.assertEqual(sorted(written["streams"]), ["GameItem0"])
        self.assertEqual(field(written["streams"]["GameItem0"], "FALP"), struct.pack("<i", 0))
        (added,) = written["new_items"]
        self.assertEqual(struct.unpack("<f", field(added, "FROX"))[0], -80.0)
        self.assertEqual(field(added, "FVIS"), struct.pack("<i", 1))
        self.assertEqual(field(added, "BGLS"), struct.pack("<i", 0))

    def test_a_table_that_does_not_verify_is_reported(self):
        with self.assertRaises(OSError):
            self.run_fit([flasher(WIDE)], verifies=False)


class MapTest(unittest.TestCase):
    def test_values_are_checked(self):
        self.assertEqual(vrfit.placements({"vr_backbox": {"_": ["why"], "DMD": {"width": 570}}}),
                         {"dmd": {"width": 570.0}})
        for bad in ({"wide": 570}, {"width": "570"}, {"width": 0}, {"height": 300}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                vrfit.placements({"vr_backbox": {"DMD": bad}})
        self.assertEqual(vrfit.placements({}), {})

    def test_every_shipped_map_reads(self):
        for path in sorted(MAPS.glob("*.json")):
            with self.subTest(map=path.name):
                m = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(m, dict):
                    vrfit.placements(m)


if __name__ == "__main__":
    unittest.main()
