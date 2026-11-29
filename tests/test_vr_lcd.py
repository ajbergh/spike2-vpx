"""The Stern LCD in the VR backbox."""

import ctypes
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu" / "vpx"))
sys.path.insert(0, str(ROOT / "tools" / "spike2_emu"))
import padisplay  # noqa: E402
import play_spike2 as play  # noqa: E402
import vpx_lcd  # noqa: E402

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


class VrTargetTest(unittest.TestCase):
    def inside(self, rect, monitor):
        x, y, w, h = rect
        return (monitor["x"] <= x and x + w <= monitor["x"] + monitor["w"]
                and monitor["y"] <= y and y + h <= monitor["y"] + monitor["h"])

    def centred(self, rect, monitor):
        x, y, w, h = rect
        return (abs(2 * x + w - (2 * monitor["x"] + monitor["w"])) <= 2
                and abs(2 * y + h - (2 * monitor["y"] + monitor["h"])) <= 2)

    def test_the_cabinet_lcd_screen_holds_it_centred(self):
        rect = vpx_lcd.vr_target({"mode": "fullscreen", "monitor": 2}, [MAIN, LEFT])
        self.assertEqual(rect[2:], vpx_lcd.VR_SIZE)                  # room for its full size there
        self.assertTrue(self.inside(rect, LEFT))
        self.assertTrue(self.centred(rect, LEFT))

    def test_without_an_lcd_screen_it_is_the_main_one(self):
        for setting in ({"mode": "free", "monitor": 2}, {"mode": "fullscreen", "monitor": 7}):
            with self.subTest(setting=setting):
                self.assertTrue(self.inside(vpx_lcd.vr_target(setting, [LEFT, MAIN]), MAIN))

    def test_a_small_monitor_gets_a_smaller_16_9_rectangle(self):
        small = {"n": 1, "x": 0, "y": 0, "w": 1280, "h": 720, "primary": True}
        rect = vpx_lcd.vr_target({"mode": "free"}, [small])
        self.assertTrue(self.inside(rect, small))
        self.assertTrue(self.centred(rect, small))
        self.assertLess(rect[2], 1280)                               # not the whole screen
        self.assertAlmostEqual(rect[2] / rect[3], 16 / 9, places=1)


class VrLcdTest(unittest.TestCase):
    def open(self, folder, conf=None, target=None):
        if conf is not None:
            (Path(folder) / "display.conf").write_bytes(conf)
        with patch.object(vpx_lcd, "CaptureTarget", target or Mock()) as capture:
            return vpx_lcd.VrLcd(Mock(), board=folder, monitors=[MAIN, LEFT]), capture

    def test_the_run_gets_a_borderless_window_on_the_target_and_the_line_goes_back(self):
        original = b"# mine\ngame monitor=2 mode=fullscreen border=0 x=0 y=468 w=2560 h=1440 fs=1\n"
        with TemporaryDirectory() as folder:
            lcd, capture = self.open(folder, original)
            rect = vpx_lcd.vr_target({"mode": "fullscreen", "monitor": 2}, [MAIN, LEFT])   # the setting above
            capture.assert_called_once()
            self.assertEqual(capture.call_args.args[1], rect)            # the capture window lies under it
            line = (Path(folder) / "display.conf").read_text()
            self.assertIn("mode=window border=0", line)
            x, y, w, h = rect
            ox, oy = padisplay.x_origin([MAIN, LEFT])
            self.assertIn("x=%d y=%d w=%d h=%d fs=0" % (x - ox, y - oy, w, h), line)   # X root coordinates
            self.assertIsNone(vpx_lcd.placement_target(folder))        # no Windows-side placement
            lcd.close()
            capture.return_value.close.assert_called_once_with()
            self.assertEqual((Path(folder) / "display.conf").read_bytes(), original)

    def test_no_setting_before_means_none_after(self):
        with TemporaryDirectory() as folder:
            lcd, _ = self.open(folder)
            self.assertTrue((Path(folder) / "display.conf").exists())
            lcd.close()
            self.assertFalse((Path(folder) / "display.conf").exists())

    def test_a_capture_window_that_fails_puts_the_setting_back(self):
        with TemporaryDirectory() as folder:
            with self.assertRaisesRegex(RuntimeError, "no window"):
                self.open(folder, b"game monitor=1 mode=free\n", Mock(side_effect=RuntimeError("no window")))
            self.assertEqual((Path(folder) / "display.conf").read_bytes(), b"game monitor=1 mode=free\n")

    def test_a_run_stopped_before_close_is_put_back_by_the_next(self):
        original = b"game monitor=2 mode=fullscreen border=0 x=0 y=468 w=2560 h=1440 fs=1\n"
        for before in (original, None):
            with self.subTest(before=before), TemporaryDirectory() as folder:
                self.open(folder, before)                   # never closed: the app was stopped
                conf = Path(folder) / "display.conf"
                self.assertNotEqual(conf.read_bytes() if conf.exists() else None, before)
                vpx_lcd.restore_display(folder)
                self.assertEqual(conf.read_bytes() if conf.exists() else None, before)
                self.assertEqual([p.name for p in Path(folder).iterdir()], ["display.conf"] if before else [])
                vpx_lcd.restore_display(folder)             # nothing left to put back
                self.assertEqual(conf.read_bytes() if conf.exists() else None, before)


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


class VrLaunchOrderTest(unittest.TestCase):
    def run_play(self, vr):
        events, self.commands = [], []
        launch = Mock(title="godzilla_le", slot=2)
        launch.start.side_effect = lambda: events.append("start")
        launch.stop.side_effect = lambda: events.append("stop")
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root", prepared_launch=False)
        lcd = Mock()
        lcd.return_value.close.side_effect = lambda: events.append("lcd closed")

        def opened(*_):
            events.append("lcd opened")
            return lcd.return_value

        def start(command, **_):
            events.append("vpx")
            self.commands.append(command)
            proc = MagicMock()
            proc.__enter__.return_value.wait.return_value = 0
            return proc

        with patch.object(play.vpx_lcd, "VrLcd", side_effect=opened), \
                patch.object(play.vpx_lcd, "restore_display", side_effect=lambda: events.append("restored")), \
                patch.object(play, "vr_ini", return_value=None), \
                patch.object(play.vpx_lcd, "placement_target", return_value=None), \
                patch.object(play.vpx_lcd, "windowed_overlay", return_value=True), \
                patch.object(play.vpx_lcd, "Placement") as self.placement, \
                patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game"), \
                patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                patch.object(play.subprocess, "Popen", side_effect=start):
            self.assertEqual(play.play(launch, Path("VPinballX_GL64.exe"), Path("table.vpx"), 30, vr=vr), 0)
        return events

    def test_the_lcd_is_set_up_before_the_run_and_put_back_after_it_stops(self):
        self.assertEqual(self.run_play(True), ["restored", "lcd opened", "start", "vpx", "stop", "lcd closed"])

    def test_a_desktop_run_only_restores_what_a_stopped_vr_run_left(self):
        self.assertEqual(self.run_play(False), ["restored", "start", "vpx", "stop"])

    def test_only_a_desktop_run_keeps_a_windowed_lcd_over_the_playfield(self):
        # VrLcd leaves display.conf windowed, but in VR it keeps the LCD in front itself.
        for vr in (True, False):
            with self.subTest(vr=vr):
                self.run_play(vr)
                self.assertEqual("-DisableTrueFullscreen" in self.commands[0], not vr)
                self.assertEqual(self.placement.called, not vr)


@unittest.skipUnless(sys.platform == "win32", "Win32 windows")
class CaptureWindowTest(unittest.TestCase):
    def test_vpx_finds_the_window_by_title_at_the_target(self):
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        launch = Mock(slot=None)
        target = vpx_lcd.CaptureTarget(launch, (40, 40, 320, 180), raise_s=0.05)
        try:
            hwnd = user32.FindWindowW("Spike2VpxCaptureTarget", vpx_lcd.CAPTURE_TITLE)
            self.assertTrue(hwnd)
            rect = (ctypes.c_long * 4)()
            context = user32.SetThreadDpiAwarenessContext
            context.restype = ctypes.c_void_p
            old = context(ctypes.c_void_p(-4))
            user32.GetWindowRect(ctypes.c_void_p(hwnd), rect)
            context(ctypes.c_void_p(old))
            self.assertEqual(tuple(rect), (40, 40, 360, 220))
        finally:
            target.close()
        self.assertFalse(user32.FindWindowW("Spike2VpxCaptureTarget", vpx_lcd.CAPTURE_TITLE))


class KeepInFrontTest(unittest.TestCase):
    LCD, OTHER = 0x10, 0x20

    def covered(self, style, front):
        """CaptureTarget.covered for an LCD with *style* and *front* the window
        Windows reports at the target's centre (its root is itself)."""
        user32 = SimpleNamespace(GetWindowLongW=lambda hwnd, index: style,
                                 WindowFromPoint=lambda point: front, GetAncestor=lambda hwnd, flag: hwnd)
        return vpx_lcd.CaptureTarget.covered(user32, self.LCD, None)

    def test_the_lcd_is_raised_unless_it_is_topmost_and_in_front(self):
        self.assertFalse(self.covered(vpx_lcd.WS_EX_TOPMOST, self.LCD))
        self.assertTrue(self.covered(0, self.LCD))                          # in front for now, but not topmost
        self.assertTrue(self.covered(vpx_lcd.WS_EX_TOPMOST, self.OTHER))    # another topmost window over it
        self.assertTrue(self.covered(vpx_lcd.WS_EX_TOPMOST, None))          # nothing found there


if __name__ == "__main__":
    unittest.main()
