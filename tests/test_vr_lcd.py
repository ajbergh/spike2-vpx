"""The Stern LCD in the VR backbox."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu"))
import padisplay  # noqa: E402

#: a 2560x1440 screen left of a 3840x2160 main one
MAIN = {"n": 1, "x": 0, "y": 0, "w": 3840, "h": 2160, "primary": True}
LEFT = {"n": 2, "x": -2560, "y": 468, "w": 2560, "h": 1440, "primary": False}


class XCoordinatesTest(unittest.TestCase):
    def test_a_monitor_left_of_the_main_one_moves_the_x_origin(self):
        line = padisplay.resolve({"mode": "window", "monitor": 1, "rx": 1500, "ry": 100,
                                  "w": 1024, "h": 576}, [MAIN, LEFT])
        self.assertIn("rx=1500 ry=100 x=4060 y=100 w=1024 h=576 fs=0", line)
        line = padisplay.resolve({"mode": "fullscreen", "monitor": 2}, [MAIN, LEFT])
        self.assertIn("x=0 y=468 w=2560 h=1440 fs=1", line)

    def test_a_monitor_above_moves_it_down(self):
        above = {"n": 2, "x": 200, "y": -1080, "w": 1920, "h": 1080, "primary": False}
        line = padisplay.resolve({"mode": "fullscreen", "monitor": 1}, [MAIN, above])
        self.assertIn("x=0 y=1080 w=3840 h=2160", line)

    def test_place_stays_in_windows_coordinates(self):
        place = padisplay.place({"mode": "fullscreen", "monitor": 2}, [MAIN, LEFT])
        self.assertEqual((place["x"], place["y"], place["w"], place["h"]), (-2560, 468, 2560, 1440))
        self.assertIsNone(padisplay.place({"mode": "free"}, [MAIN]))

    def test_one_monitor_is_unchanged(self):
        line = padisplay.resolve({"mode": "fullscreen", "monitor": 1}, [MAIN])
        self.assertIn("x=0 y=0 w=3840 h=2160 fs=1", line)


class IniLineEndingsTest(unittest.TestCase):
    def test_setting_a_key_keeps_vpxs_crlf_and_bom(self):
        import padvpx

        for raw in (b"\xef\xbb\xbf[Player]\r\nCapturePUP = 0\r\n[PlayerVR]\r\nAskToTurnOn = 1\r\n",
                    b"[Player]\nCapturePUP = 0\n"):
            with self.subTest(raw=raw[:12]), TemporaryDirectory() as folder:
                path = Path(folder) / "VPinballX.ini"
                path.write_bytes(raw)
                padvpx.vpx_ini_set({"CapturePUP": 1}, path=str(path))
                self.assertEqual(path.read_bytes(), raw.replace(b"CapturePUP = 0", b"CapturePUP = 1"))


if __name__ == "__main__":
    unittest.main()
