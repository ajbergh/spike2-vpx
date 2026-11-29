"""Prepared VPX launch ordering and ownership, without starting WSL or VPX."""

from pathlib import Path, PureWindowsPath
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"))
import play_spike2 as play  # noqa: E402


class ResolveVpxTest(unittest.TestCase):
    def test_a_folder_with_only_the_opengl_player_is_found(self):
        import vpxsetup

        with TemporaryDirectory() as folder:
            gl = Path(folder) / "VPinballX_GL64.exe"
            gl.touch()
            with patch.object(vpxsetup, "find_vpx", return_value=folder):
                self.assertEqual(play.resolve_vpx(None), gl.resolve())
            with patch.object(vpxsetup, "find_vpx", return_value=""), \
                    self.assertRaises(ValueError):
                play.resolve_vpx(None)


class PrepareInPlaceTest(unittest.TestCase):
    def test_the_move_reports_what_it_changed(self):
        with patch.object(play.padmigrate, "controller_in_place", return_value=["moved"]) as move:
            self.assertEqual(play.prepare_in_place(Path("Table.vpx"), "script"), ["moved"])
        move.assert_called_once_with("Table.vpx", "script")

    def test_a_failed_move_stops_the_launch_and_carries_its_cause(self):
        for cause in (OSError("in use"), ValueError("bad table")):
            with self.subTest(cause=cause), \
                    patch.object(play.padmigrate, "controller_in_place", side_effect=cause), \
                    self.assertRaises(RuntimeError) as raised:
                play.prepare_in_place(Path("Table.vpx"), "script")
            self.assertIs(raised.exception.__cause__, cause)
            self.assertIn(str(cause), str(raised.exception))                 # the player sees why


class PreparedLaunchTest(unittest.TestCase):
    def setUp(self):
        logs = TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        redirected = patch.object(play.padlaunch, "LOG", str(Path(logs.name) / "controller.log"))
        redirected.start()
        self.addCleanup(redirected.stop)
        self.select_target = play.vpx_lcd.placement_target
        display = patch.object(play.vpx_lcd, "placement_target", return_value=None)
        self.placement_target = display.start()
        self.addCleanup(display.stop)
        overlay = patch.object(play.vpx_lcd, "windowed_overlay", return_value=False)
        self.windowed_overlay = overlay.start()
        self.addCleanup(overlay.stop)

    def test_raw_image_detection_prefers_a_unique_title_match(self):
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            image = folder / "godzilla_le-1_16_0_spike2.Release.8G.sdcard.RAW"
            image.touch()
            (folder / "godzilla_pro.sdcard.raw").touch()
            self.assertEqual(play.card_in_folder(folder, "godzilla_le"), image)
            (folder / "godzilla_le-1_14_0.sdcard.raw").touch()
            with self.assertRaisesRegex(ValueError, "Multiple .raw images.*-Card"):
                play.card_in_folder(folder, "godzilla_le")

    def test_custom_cache_uses_the_selected_drive_instead_of_the_runtime_drive(self):
        launch = SimpleNamespace(distro=play.padlaunch.RUNTIME_DISTRO)
        with patch.object(play.padlaunch, "cache_on", return_value=True), \
                patch.object(play.padlaunch.sys, "platform", "win32"), \
                patch("spike2_vpx.storage.installed_folder", return_value=PureWindowsPath(r"D:\Game Cache")), \
                patch.object(play.padlaunch.padpath, "to_wsl",
                             side_effect=["/mnt/d/Game Cache/SPIKE2-VPX-cardcache", "/mnt/d/"]) as convert, \
                patch.object(play.padlaunch, "host_drive") as host_drive:
            env = play.padlaunch.Launch.cache_env(launch)
        self.assertEqual(env, ["PAD_CARD_CACHE_DIR=/mnt/d/Game Cache/SPIKE2-VPX-cardcache",
                               "PAD_CARD_CACHE_DRIVE=/mnt/d"])
        self.assertEqual([args.args for args in convert.call_args_list],
                         [(r"D:\Game Cache\SPIKE2-VPX-cardcache", launch.distro), ("D:\\", launch.distro)])
        host_drive.assert_not_called()

    def test_raw_image_detection_accepts_a_single_custom_filename(self):
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "video").mkdir()
            image = folder / "custom build.raw"
            image.touch()
            self.assertEqual(play.card_in_folder(folder, "godzilla_le"), image)

    def test_prepared_run_skips_the_card_and_standalone_helpers(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", return_value="/rig") as to_wsl, \
                patch.object(mod, "no_linux", return_value=""), \
                patch.object(mod.Launch, "base_rig", return_value=""), \
                patch.object(mod.Launch, "_start_watch") as watch:
            launch = mod.Launch("godzilla_le", None, dist="PAD-Runtime", minutes=0,
                                game_dir="/mnt/d/temp/stern firmware/godzilla")
            launch.slot = 2
            launch.board_env = Mock(return_value=[])
            launch.cache_check = Mock()
            launch.start()

        watch.assert_called_once_with()
        launch.cache_check.assert_not_called()
        to_wsl.assert_called_once_with(mod.RIG, "PAD-Runtime")
        env = dict(value.split("=", 1) for value in launch.env())
        self.assertEqual(env["PAD_GAME_DIR"], "/mnt/d/temp/stern firmware/godzilla")
        self.assertEqual(env["PAD_GAME_DIR_TITLE"], "godzilla_le")
        self.assertEqual(env["PAD_AUDIO"], "1")
        for name in ("PLAYFIELD", "HIDDEN", "BALL_FEED", "TOPPER", "RECORD"):
            self.assertEqual(env["PAD_" + name], "0")
        self.assertEqual(env["PAD_CARD"], "")
        self.assertEqual(env["PAD_VPX_PERSIST"], "1")

    def test_prepared_card_uses_card_mount_without_the_virtual_playfield(self):
        mod = play.padlaunch
        image = "/mnt/d/temp/stern firmware/godzilla/godzilla_le.sdcard.raw"
        with patch.object(mod.padpath, "to_wsl", side_effect=lambda path, _: path), \
                patch.object(mod, "no_linux", return_value=""), \
                patch.object(mod, "win_python", return_value=None), \
                patch.object(mod, "log"), \
                patch.object(mod.Launch, "base_rig", return_value=""), \
                patch.object(mod.Launch, "_start_watch") as watch:
            launch = mod.Launch("godzilla_le", image, dist="PAD-Runtime", minutes=0, prepared=True)
            launch.slot = 2
            launch.board_env = Mock(return_value=[])
            launch.cache_check = Mock(return_value=None)
            launch.cache_env = Mock(return_value=[])
            launch.windows_lcd = (1440, -20, 3360, 1060)
            launch.start()
            env = dict(value.split("=", 1) for value in launch.env())

        launch.cache_check.assert_called_once_with()
        watch.assert_called_once_with()
        self.assertEqual(env["PAD_CARD"], image)
        self.assertEqual((env["PAD_WINDOWS_LCD"], env["PAD_WINDOWS_LCD_W"], env["PAD_WINDOWS_LCD_H"]),
                         ("1", "1920", "1080"))
        self.assertEqual(env["PAD_PLAYFIELD"], "0")
        self.assertEqual(env["PAD_SELECT"], "0")
        self.assertEqual(env["PAD_VPX_PERSIST"], "1")

    def test_controller_launch_uses_persistent_saves_on_the_installed_runtime(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", side_effect=lambda path, _: path), \
                patch.object(mod, "win_python", return_value=None):
            for distro in (mod.RUNTIME_DISTRO, "Other-Linux"):
                with self.subTest(distro=distro):
                    launch = mod.Launch("godzilla_le", "/cards/godzilla.raw", dist=distro)
                    launch.slot = 1
                    launch.board_env = Mock(return_value=[])
                    launch.cache_env = Mock(return_value=[])
                    env = dict(value.split("=", 1) for value in launch.env())
                    self.assertEqual(env.get("PAD_VPX_PERSIST"), "1" if distro == mod.RUNTIME_DISTRO else None)
                    self.assertNotIn("PAD_SELECT", env)

    def test_card_prepares_the_guest_filesystem_before_starting_the_rig(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", return_value="/mnt/c/Game Card.raw"), \
                patch.object(mod, "no_linux", return_value=""), \
                patch.object(mod.Launch, "base_rig", return_value="/home/pad/spike2root"), \
                patch.object(mod.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as prepare:
            launch = mod.Launch("godzilla_le", "C:/Game Card.raw", dist="SPIKE2-VPX", prepared=True)
            launch.slot = 2
            launch.cache_check = Mock(return_value=None)
            launch._start_watch = Mock(side_effect=lambda: self.assertEqual(prepare.call_count, 2))
            launch.start()

        self.assertTrue(prepare.call_args_list[0].args[0][-2].endswith("/vpx_arm_exec.sh"))
        self.assertEqual(prepare.call_args_list[0].args[0][-1], "repair")
        self.assertEqual(prepare.call_args.args[0][-2:],
                         ["/home/pad/spike2root", "/mnt/c/Game Card.raw"])
        launch._start_watch.assert_called_once_with()

    def test_pending_cache_copy_reports_a_slow_start_before_starting_watch(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", return_value="/rig"), \
                patch.object(mod, "no_linux", return_value=""), \
                patch.object(mod.Launch, "base_rig", return_value=""), \
                patch.object(mod, "log"):
            for state in ("room", "evict", "copying", "cached", "off", "full", "unavailable", None):
                with self.subTest(state=state):
                    events = Mock()
                    launch = mod.Launch("godzilla_le", "/card.raw", dist="PAD-Runtime",
                                        cache_update=events.notice)
                    launch.slot = 2
                    launch.cache_check = Mock(return_value={"state": state} if state else None)
                    launch._start_watch = events.watch
                    launch.start()
                    self.assertEqual([call[0] for call in events.mock_calls],
                                     ["notice", "watch"] if state in ("room", "evict", "copying") else ["watch"])
                    if events.notice.called:
                        self.assertIn("longer than usual", events.notice.call_args.args[0])

    def test_cache_progress_reads_only_complete_lines_from_the_current_run(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", return_value="/rig"), \
                patch.object(mod, "distro", return_value="SPIKE2-VPX"):
            activity = Mock()
            launch = mod.Launch("godzilla_le", "/card.raw", activity=activity)
            log = Path(launch.logfile)
            old_run = b"[card] copying card.raw: 99 / 100 MB (99%)\n"
            log.write_bytes(old_run + b"[card] copying card.raw: 25 / 100 MB (25%)")
            launch.cache_log_offset = len(old_run)
            launch.poll_cache_progress()
            activity.assert_not_called()
            with log.open("ab") as stream:
                stream.write(b"\n")
            launch.poll_cache_progress()
            activity.assert_called_once_with("Copying the SD-card image into the cache…", 25 * 2**20, 100 * 2**20)
            with log.open("ab") as stream:
                stream.write(b"[card] local cache ready - booting from it\n")
            launch.poll_cache_progress()
            activity.assert_called_with("Starting Stern from the local cache…")

    def test_arm_repair_failure_stops_before_card_extraction(self):
        mod = play.padlaunch
        with patch.object(mod.padpath, "to_wsl", return_value="/rig"), \
                patch.object(mod.Launch, "base_rig") as base, \
                patch.object(mod, "no_linux", return_value=""), \
                patch.object(mod.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            launch = mod.Launch("godzilla_le", "C:/Game Card.raw", dist="SPIKE2-VPX", prepared=True)
            with self.assertRaisesRegex(RuntimeError, "ARM guest"):
                launch.start()
        base.assert_not_called()

    def test_vpx_loads_while_stern_starts_and_exit_releases_the_run(self):
        calls = []
        launch = SimpleNamespace(title="godzilla_le", slot=2, start=lambda: calls.append("game"),
                                 stop=lambda: calls.append("stop"))
        exe = Path("VPX Install/VPinballX64.exe")
        table = Path("Tables/Godzilla (PAD).vpx")
        rig = SimpleNamespace(distro="PAD-Runtime", root="/slots/2/root", prepared_launch=True)
        proc = MagicMock()
        proc.__enter__.return_value.wait.side_effect = lambda: calls.append("wait VPX") or 0

        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", side_effect=lambda *_: calls.append("rig") or rig), \
                patch.object(play, "wait_for_game", side_effect=lambda *_: calls.append("ready") or rig), \
                patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                patch.object(play.subprocess, "Popen", side_effect=lambda *_a, **_k:
                             calls.append("open VPX") or proc) as popen:
            self.assertEqual(play.play(launch, exe, table, 30, overlap=True), 0)
        self.assertEqual(calls, ["game", "rig", "open VPX", "ready", "wait VPX", "stop"])
        self.assertEqual(popen.call_args.args, ([str(exe), "-ExtMinimized", "-play", str(table)],))
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["PAD_ROOT_WSL"], rig.root)
        self.assertEqual(env["PAD_SLOT"], "2")
        self.assertEqual(env["PAD_VPX_LINK"], "1")
        self.assertEqual(env["PAD_WSL_DISTRO"], rig.distro)

    def test_configured_display_is_managed_for_the_lifetime_of_the_run(self):
        launch = Mock(title="godzilla_le", slot=1, label="PAD-VPX-100")
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/1/root")
        target = (-1920, -90, 0, 990)
        self.placement_target.return_value = target
        launch.start.side_effect = lambda: self.assertEqual(launch.windows_lcd, target)
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game"), \
                patch.object(play.vpx_lcd, "Placement") as placement, \
                patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                patch.object(play.subprocess, "Popen"):
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30)
        placement.assert_called_once_with(launch, target)
        placement.return_value.close.assert_called_once_with()
        launch.stop.assert_called_once_with()

    def test_windowed_lcd_uses_composited_vpx_and_lifetime_overlay(self):
        launch = Mock(title="godzilla_le", slot=1)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/1/root")
        self.windowed_overlay.return_value = True
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game"), \
                patch.object(play.vpx_lcd, "Placement") as placement, \
                patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                patch.object(play.subprocess, "Popen") as popen:
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30)
        self.assertEqual(popen.call_args.args[0],
                         ["VPinballX64.exe", "-ExtMinimized", "-DisableTrueFullscreen", "-play", "table.vpx"])
        self.assertIsNone(launch.windows_lcd)
        placement.assert_called_once_with(launch, None)
        placement.return_value.close.assert_called_once_with()

    def test_windowed_overlay_raises_without_moving_resizing_or_activating(self):
        lcd = play.vpx_lcd
        user32 = Mock()
        lcd.Placement.keep_on_top(user32, 123)
        hwnd, topmost, x, y, width, height, flags = user32.SetWindowPos.call_args.args
        self.assertEqual(hwnd.value, 123)
        self.assertEqual(topmost.value, lcd.ctypes.c_void_p(-1).value)
        self.assertEqual((x, y, width, height), (0, 0, 0, 0))
        self.assertEqual(flags, lcd.SWP_NOSIZE | lcd.SWP_NOMOVE | lcd.SWP_NOACTIVATE | lcd.SWP_ASYNCWINDOWPOS)

    def test_disabling_b2s_uses_and_removes_a_session_only_vpx_ini(self):
        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "VPinballX.ini"
            original = b"[Controller]\nForceDisableB2S = 0\n[Player]\nDisplay = 2\n"
            path.write_bytes(original)
            temp_files = []

            def start(command, **_):
                self.assertEqual(command[-2:], ["-play", "table.vpx"])
                ini = Path(command[command.index("-Ini") + 1])
                self.assertNotEqual(ini, path)
                self.assertIn("ForceDisableB2S = 1", ini.read_text())
                self.assertIn("Display = 2", ini.read_text())
                temp_files.append(ini)
                proc = MagicMock()
                proc.__enter__.return_value.wait.return_value = 0
                return proc

            with patch("padvpx.vpx_ini_path", return_value=str(path)), \
                    patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                    patch.object(play, "wait_for_rig", return_value=rig), \
                    patch.object(play, "wait_for_game"), \
                    patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                    patch.object(play.subprocess, "Popen", side_effect=start):
                self.assertEqual(play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30,
                                           disable_b2s=True), 0)
            self.assertFalse(temp_files[0].exists())
            self.assertEqual(path.read_bytes(), original)

    def test_fullscreen_target_uses_the_app_board_and_can_be_on_display_three(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "display.conf"
            path.write_text("game mode=fullscreen monitor=3 border=0\n")
            screens = [{"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080},
                       {"n": 2, "x": 1920, "y": 0, "w": 1920, "h": 1080},
                       {"n": 3, "x": -1024, "y": -150, "w": 1024, "h": 768}]
            with patch.object(play.vpx_lcd.sys, "platform", "win32"), \
                    patch.object(play.vpx_lcd.padisplay, "monitors", return_value=screens):
                self.assertEqual(self.select_target(folder), (-1024, -150, 0, 618))
                self.assertEqual(play.padcontroller.lcd_rect({"monitor": 3}, play.padcontroller.monitors()),
                                 (-1024, -150, 1024, 768))
                path.write_text("game mode=region monitor=3 border=0 rx=0 ry=96 w=1024 h=576\n")
                self.assertEqual(self.select_target(folder), (-1024, -54, 0, 522))

    def test_fullscreen_compensates_for_measured_wslg_frame_insets(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "lcd-frame.txt"
            target = (-1920, 0, 0, 1080)
            self.assertIsNone(play.vpx_lcd.frame_insets(path))
            path.write_text("32 32 32 32\n")
            insets = play.vpx_lcd.frame_insets(path)
            self.assertEqual(play.vpx_lcd.outer_bounds(target, insets), (-1952, -32, 32, 1112))
            path.write_text("0 0 0 0\n")
            self.assertEqual(play.vpx_lcd.outer_bounds(target, play.vpx_lcd.frame_insets(path)), target)
            path.write_text("32 32 -1 500\n")
            self.assertIsNone(play.vpx_lcd.frame_insets(path))

    def test_older_controller_waits_for_emulator_before_starting_player(self):
        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root", prepared_launch=True)
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game", side_effect=RuntimeError("boot failed")), \
                patch.object(play.subprocess, "Popen") as popen, \
                self.assertRaisesRegex(RuntimeError, "boot failed"):
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30)
        popen.assert_not_called()
        launch.stop.assert_called_once_with()

    def test_failed_emulator_during_overlap_closes_only_the_player_it_started(self):
        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root", prepared_launch=True)
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game", side_effect=RuntimeError("boot failed")), \
                patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                patch.object(play.subprocess, "Popen") as popen, \
                self.assertRaisesRegex(RuntimeError, "boot failed"):
            proc = popen.return_value.__enter__.return_value
            proc.poll.return_value = None
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30, overlap=True)
        proc.terminate.assert_called_once_with()
        launch.stop.assert_called_once_with()

    def test_closing_player_while_game_starts_skips_the_boot_wait(self):
        launch = Mock(title="godzilla_le")
        player = Mock()
        player.poll.return_value = 0
        with patch.object(play.padcontroller, "block_in_wsl") as probe:
            self.assertFalse(play.wait_for_game(launch, object(), play.time.monotonic() + 30, player))
        probe.assert_not_called()

    def test_rig_wait_ignores_other_launchers_and_rejects_the_wrong_game(self):
        launch = Mock(title="godzilla_le", slot=2, label="PAD-VPX-321")
        foreign = {"game": "godzilla_le", "label": "PAD-VPX-456"}
        wrong_title = {"game": "godzilla_pro", "label": "PAD-VPX-321"}
        with patch.object(play.padcontroller.Rig, "board_slot", side_effect=[foreign, wrong_title]) as board, \
                patch.object(play.time, "sleep"), self.assertRaisesRegex(RuntimeError, "different title"):
            play.wait_for_rig(launch, play.time.monotonic() + 30)
        self.assertEqual(board.call_count, 2)

    def test_controller_waits_for_prepared_launcher_without_starting_another_game(self):
        pc = play.padcontroller
        bridge = pc.Bridge()
        bridge.set_game("godzilla_le")
        record = {"label": "PAD-VPX-321", "root": "/slots/2/root", "slot": 2,
                  "game": bridge.native_title, "distro": "SPIKE2-VPX"}
        with patch.dict(pc.os.environ, {"PAD_ROOT_WSL": ""}), \
                patch.object(pc.Rig, "board_run", return_value=record), \
                patch.object(pc, "read_block", return_value=None), \
                patch.object(pc, "PlayerGrips"), \
                patch.object(pc.threading, "Thread"), \
                patch.object(pc.padlaunch, "Launch") as start, \
                patch.object(pc.padlaunch, "card_for") as card:
            bridge.run()
        start.assert_not_called()
        card.assert_not_called()
        self.assertIsNone(bridge.launch)
        self.assertEqual(bridge.external_start, record["label"])
        block = b"test block"
        with patch.object(pc, "SHARE_ON", True), patch.object(pc, "read_block", return_value=block), \
                patch.object(bridge, "_rig_up", return_value=True), patch.object(bridge, "_attach") as attach:
            bridge._poll_starting()
        attach.assert_called_once_with(block)

    def test_failed_game_start_never_opens_vpx_and_cleans_up(self):
        launch = Mock(title="godzilla_le")
        launch.start.side_effect = RuntimeError("game died")
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play.subprocess, "Popen") as popen, \
                self.assertRaisesRegex(RuntimeError, "game died"):
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30)
        popen.assert_not_called()
        launch.stop.assert_called_once_with()
