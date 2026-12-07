"""Prepared VPX launch ordering and ownership, without starting WSL or VPX."""

from contextlib import ExitStack
from pathlib import Path, PureWindowsPath
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"))
import padvpx  # noqa: E402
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

    @unittest.skipUnless(sys.platform == "win32", "Windows launcher")
    def test_standalone_launcher_rejects_incompatible_player(self):
        import vpxsetup

        with TemporaryDirectory() as folder:
            table = Path(folder) / "Table.vpx"
            table.touch()
            dx9 = Path(folder) / "VPinballX64.exe"
            dx9.touch()
            mapping = {"table": {"vpx_compatibility": {"10.8-dx9": {"status": "incompatible",
                                                                  "note": "Requires 10.9 table features."}}}}
            argv = ["play_spike2", "--table", str(table), "--vpx-exe", str(dx9), "--native-runtime", folder]
            with patch.object(sys, "argv", argv), patch.object(sys, "stderr") as stderr, \
                    patch.object(play, "embedded_script", return_value=""), \
                    patch.object(play, "read_title", return_value="godzilla_le"), \
                    patch.object(play.padlaunch, "table_map", return_value=mapping), \
                    patch.object(vpxsetup, "vpx_file_version", return_value=(10, 8, 0, 2051)), \
                    patch.object(play, "prepare_launch_table") as prepare:
                self.assertEqual(play.main(), 1)
                prepare.assert_not_called()
                self.assertIn("Requires 10.9 table features.", "".join(call.args[0] for call in stderr.write.call_args_list))


class PrepareInPlaceTest(unittest.TestCase):
    def test_native_10_8_does_not_reuse_the_plugin_table(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / "Table.vpx"
            table.write_bytes(b"original")
            cache = root / "cache"

            def fit(path, *_args, **_kwargs):
                Path(path).write_bytes(b"with plugin flasher")
                return []

            with patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", side_effect=fit) as configure:
                for plugin, expected in ((True, b"with plugin flasher"), (False, b"original")):
                    with ExitStack() as cleanup:
                        staged, _ = play.prepare_launch_table(
                            cleanup, table, "script", "godzilla_le", False, plugin,
                            cache_dir=cache, stage_table=True)
                        self.assertNotEqual(staged, table)
                        self.assertEqual(staged.read_bytes(), expected)
                configure.assert_called_once()
            self.assertEqual(table.read_bytes(), b"original")

    def test_native_lcd_reuses_prepared_table_and_original_media(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / "Table.vpx"
            cache = root / "cache"
            table.write_bytes(b"first table")
            (root / "music").mkdir()
            media = root / "music" / "theme.ogg"
            media.write_bytes(b"first song")
            (root / "user").mkdir()
            (root / "user" / "settings.ini").write_bytes(b"original settings")

            def configure(path, *_args, **_kw):
                staged = Path(path)
                staged.write_bytes(staged.read_bytes() + b" with LCD")
                return []

            with patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", side_effect=configure) as fit:
                with ExitStack() as cleanup:
                    staged, _ = play.prepare_launch_table(
                        cleanup, table, "script", "godzilla_le", True, True, cache_dir=cache)
                    self.assertEqual(staged.read_bytes(), b"first table with LCD")
                    self.assertTrue((staged.parent / "music" / media.name).samefile(media))
                    (staged.parent / "user" / "settings.ini").write_bytes(b"session changes")
                    staged.write_bytes(b"session changes")
                self.assertTrue(media.is_file())  # deleting staging didn't follow the media link
                media.write_bytes(b"new song")
                with ExitStack() as cleanup:
                    staged, _ = play.prepare_launch_table(
                        cleanup, table, "script", "godzilla_le", True, True, cache_dir=cache)
                    self.assertEqual(staged.read_bytes(), b"first table with LCD")
                    self.assertEqual((staged.parent / "music" / media.name).read_bytes(), b"new song")
                    self.assertEqual((staged.parent / "user" / "settings.ini").read_bytes(),
                                     b"original settings")
                self.assertEqual(fit.call_count, 1)
                table.write_bytes(b"a revised table")
                with ExitStack() as cleanup:
                    staged, _ = play.prepare_launch_table(
                        cleanup, table, "script", "godzilla_le", True, True, cache_dir=cache)
                    self.assertEqual(staged.read_bytes(), b"a revised table with LCD")
                self.assertEqual(fit.call_count, 2)

    def test_native_lcd_stages_companions_and_edits_only_the_disposable_copy(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / "Table.vpx"
            table.write_bytes(b"original")
            (root / "PADSPIKE2.vbs").write_bytes(b"helper")
            (root / (root.name + ".directb2s")).write_bytes(b"backglass")
            (root / "Table.ini").write_bytes(b"preferences")
            (root / "music").mkdir()
            (root / "music" / "theme.ogg").write_bytes(b"music")
            with ExitStack() as cleanup, patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]) as configure:
                staged, _ = play.prepare_launch_table(cleanup, table, "script", "godzilla_le", True, True)
                self.assertNotEqual(staged, table)
                self.assertEqual(staged.with_name("PADSPIKE2.vbs").read_bytes(), b"helper")
                self.assertEqual(staged.with_suffix(".directb2s").read_bytes(), b"backglass")
                self.assertEqual(staged.with_suffix(".ini").read_bytes(), b"preferences")
                self.assertEqual((staged.parent / "music" / "theme.ogg").read_bytes(), b"music")
                self.assertEqual(configure.call_args.args[0], str(staged))
                self.assertEqual(configure.call_args.kwargs, {"native": True, "vr": True})
                staged.write_bytes(b"changed")
            self.assertFalse(staged.exists())
            self.assertEqual(table.read_bytes(), b"original")

    def stage_and_play(self, table, vpx_saves):
        with ExitStack() as cleanup, patch.object(play, "prepare_in_place", return_value=[]), \
                patch("vrfit.backbox_in_place", return_value=[]):
            staged, _ = play.prepare_launch_table(cleanup, table, "script", "godzilla_le", False, True)
            vpx_saves(staged.with_suffix(".ini"))
        return staged

    def test_staged_table_keeps_cabinet_pov_and_folder_profiles(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "Avengers"
            root.mkdir()
            table = root / "Avengers LE.vpx"
            table.write_bytes(b"table")
            table_pov = table.with_suffix(".pov")
            table_pov.write_bytes(b"table POV")
            (root / "autopov.pov").write_bytes(b"cabinet fallback POV")
            (root / "Avengers.ini").write_bytes(b"shared settings")
            profile = root / "AvengersPortrait.ini"
            profile.write_bytes(b"shared portrait settings")
            (root / "Avengers LEPortrait.ini").write_bytes(b"table portrait settings")
            with ExitStack() as cleanup, patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]):
                staged, _ = play.prepare_launch_table(cleanup, table, "script", "avengers_infinity_le", False, True)
                stage = staged.parent
                self.assertEqual(staged.with_suffix(".pov").read_bytes(), b"table POV")
                self.assertEqual((stage / "autopov.pov").read_bytes(), b"cabinet fallback POV")
                self.assertEqual((stage / (stage.name + ".ini")).read_bytes(), b"shared settings")
                self.assertEqual((stage / "Avengers LEPortrait.ini").read_bytes(), b"table portrait settings")
                staged_profile = stage / (stage.name + "Portrait.ini")
                self.assertEqual(staged_profile.read_bytes(), b"shared portrait settings")
                staged_profile.write_bytes(b"updated portrait settings")
            self.assertEqual(profile.read_bytes(), b"updated portrait settings")
            self.assertFalse(table.with_suffix(".ini").exists())

    def test_table_settings_vpx_saves_in_staging_reach_the_players_table(self):
        with TemporaryDirectory() as folder:
            table = Path(folder) / "Table.vpx"
            table.write_bytes(b"original")
            self.stage_and_play(table, lambda ini: ini.write_bytes(b"music off"))
            self.assertEqual(table.with_suffix(".ini").read_bytes(), b"music off")
            staged = self.stage_and_play(table, lambda ini: ini.write_bytes(b"music on"))
            self.assertEqual(table.with_suffix(".ini").read_bytes(), b"music on")
            self.assertFalse(staged.parent.exists())

    def test_a_run_that_saves_no_table_settings_leaves_the_players_alone(self):
        with TemporaryDirectory() as folder:
            table = Path(folder) / "Table.vpx"
            table.write_bytes(b"original")
            self.stage_and_play(table, lambda ini: None)
            self.assertFalse(table.with_suffix(".ini").exists())
            table.with_suffix(".ini").write_bytes(b"preferences")
            self.stage_and_play(table, lambda ini: table.with_suffix(".ini").write_bytes(b"edited meanwhile"))
            self.assertEqual(table.with_suffix(".ini").read_bytes(), b"edited meanwhile")

    def test_staged_save_keeps_a_concurrent_portrait_profile_edit(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "Avengers"
            root.mkdir()
            table = root / "Avengers LE.vpx"
            table.write_bytes(b"table")
            ini = root / "AvengersPortrait.ini"
            ini.write_bytes(b"rotation = 90")
            with ExitStack() as cleanup, patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]), patch.object(play.padlaunch, "log"):
                staged, _ = play.prepare_launch_table(cleanup, table, "script", "avengers_infinity_le", False, True)
                staged_ini = staged.parent / (staged.parent.name + "Portrait.ini")
                ini.write_bytes(b"rotation = 270")
                staged_ini.write_bytes(b"rotation = 0")
            self.assertEqual(ini.read_bytes(), b"rotation = 270")
            saved, = root.glob("AvengersPortrait.ini.*.conflict")
            self.assertEqual(saved.read_bytes(), b"rotation = 0")

    def run_prepare(self, vr, fail=None):
        import scoredisplay
        import vrfit

        steps = {"controller": (play.padmigrate, "controller_in_place"),
                 "score": (scoredisplay, "hide_in_place"), "vr": (vrfit, "backbox_in_place")}
        mocks = {}
        with ExitStack() as stack:
            for key, (module, name) in steps.items():
                mocks[key] = stack.enter_context(patch.object(module, name, return_value=[key]))
            if fail:
                mocks[fail[0]].side_effect = fail[1]
            stack.enter_context(patch.object(play.padlaunch, "table_map", return_value={"title": "map"}))
            lines = play.prepare_in_place(Path("Table.vpx"), "script", "godzilla_le", vr)
        return lines, mocks

    def test_the_vr_fit_runs_only_for_vr(self):
        lines, mocks = self.run_prepare(False)
        self.assertEqual(lines, ["controller", "score"])
        mocks["vr"].assert_not_called()
        lines, mocks = self.run_prepare(True)
        self.assertEqual(lines, ["controller", "score", "vr"])
        mocks["vr"].assert_called_once_with("Table.vpx", {"title": "map"})

    def test_a_failed_step_stops_the_launch_and_carries_its_cause(self):
        for step, cause in (("controller", OSError("in use")), ("vr", ValueError("bad map"))):
            with self.subTest(step=step), self.assertRaises(RuntimeError) as raised:
                self.run_prepare(True, (step, cause))
            self.assertIs(raised.exception.__cause__, cause)
            self.assertIn(str(cause), str(raised.exception))                 # the player sees why
        with patch.object(play.padmigrate, "controller_in_place", side_effect=OSError("in use")), \
                patch("scoredisplay.hide_in_place") as later, self.assertRaises(RuntimeError):
            play.prepare_in_place(Path("Table.vpx"), "script", "godzilla_le", False)
        later.assert_not_called()


class VrLaunchTest(unittest.TestCase):
    INI = "[Player]\nCaptureExternalDMD = 0\n[PlayerVR]\nAskToTurnOn = 1\nTableX = 5\n"

    def setUp(self):
        import padvpx

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.ini = self.folder / "VPinballX.ini"
        self.ini.write_text(self.INI, encoding="utf-8")
        where = patch.object(padvpx, "vpx_ini_path", return_value=str(self.ini))
        where.start()
        self.addCleanup(where.stop)

    def keys(self, section, *names, path=None):
        import padvpx
        return padvpx.vpx_ini_get(names, section=section, path=str(path or self.ini))

    def test_a_vr_launch_sets_its_keys_and_puts_the_users_back(self):
        put_back = play.vr_ini(Path("VPX/VPinballX_GL64.exe"), True)
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn"), {"AskToTurnOn": "0"})
        self.assertEqual(self.keys("Player", "CaptureExternalDMD", "CapturePUP"),
                         {"CaptureExternalDMD": "1", "CapturePUP": "1"})
        import padvpx
        padvpx.vpx_ini_set({"TableX": 9}, section="PlayerVR")     # VPX saves a VR tweak in-game
        put_back()
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn", "TableX"), {"AskToTurnOn": "1", "TableX": "9"})
        self.assertEqual(self.keys("Player", "CaptureExternalDMD", "CapturePUP"),
                         {"CaptureExternalDMD": "0", "CapturePUP": None})

    def test_a_desktop_launch_of_the_opengl_player_turns_vr_off(self):
        put_back = play.vr_ini(Path("VPX/VPinballX_GL64.exe"), False)
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn"), {"AskToTurnOn": "2"})
        put_back()
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn"), {"AskToTurnOn": "1"})

    def test_a_directx_launch_leaves_the_ini_alone(self):
        self.assertIsNone(play.vr_ini(Path("VPX/VPinballX64.exe"), False))
        self.assertEqual(self.ini.read_text(encoding="utf-8"), self.INI)

    def test_a_runs_own_ini_copy_takes_the_keys_and_the_users_is_untouched(self):
        copy = self.folder / "copy.ini"
        copy.write_text(self.INI, encoding="utf-8")
        self.assertIsNone(play.vr_ini(Path("VPX/VPinballX_GL64.exe"), True, copy))
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn", path=copy), {"AskToTurnOn": "0"})
        self.assertEqual(self.ini.read_text(encoding="utf-8"), self.INI)

    def test_vr_takes_the_folders_opengl_player_for_a_saved_directx_one(self):
        (self.folder / "VPinballX64.exe").touch()
        (self.folder / "VPinballX_GL64.exe").touch()
        dx9 = self.folder / "VPinballX64.exe"
        self.assertEqual(play.resolve_vpx(dx9), dx9.resolve())
        self.assertEqual(play.resolve_vpx(dx9, vr=True), (self.folder / "VPinballX_GL64.exe").resolve())
        (self.folder / "VPinballX_GL64.exe").unlink()
        with self.assertRaises(ValueError):
            play.resolve_vpx(dx9, vr=True)

    def test_console_vr_keeps_bgfx_and_rejects_an_opengl_sibling_from_another_version(self):
        import vpxsetup

        bgfx = self.folder / vpxsetup.VPX_BGFX
        dx9 = self.folder / "VPinballX64.exe"
        gl = self.folder / "VPinballX_GL64.exe"
        for exe in (bgfx, dx9, gl):
            exe.touch()
        self.assertEqual(play.resolve_vpx(bgfx, vr=True), bgfx.resolve())
        with patch.object(vpxsetup, "vpx_file_version", side_effect=lambda exe:
                          (10, 9, 0, 1) if Path(exe) == gl else (10, 8, 0, 2051)):
            with self.assertRaisesRegex(ValueError, "matching 10.8 OpenGL"):
                play.resolve_vpx(dx9, vr=True)


class KeepVpxChangesTest(unittest.TestCase):
    def test_vpxs_own_changes_reach_the_users_ini_and_the_apps_keys_do_not(self):
        with TemporaryDirectory() as folder:
            users, copy = Path(folder) / "VPinballX.ini", Path(folder) / "copy.ini"
            users.write_text("[Player]\nBallTrail = 1\nSound = 1\n[PlayerVR]\nAskToTurnOn = 1\n"
                             "RoomOffsetZ = -8\n", encoding="utf-8")
            copy.write_bytes(users.read_bytes())
            padvpx.vpx_ini_set({"AskToTurnOn": 0}, section="PlayerVR", path=str(copy))   # the app's
            padvpx.vpx_ini_set({"Enable": 0}, section="Plugin.B2S", path=str(copy))     # the app's
            write_back = play.keep_vpx_changes(copy, users)
            # VPX, as it closes: moves the room, adds an offset, resets a key, and saves its view of the app's.
            padvpx.vpx_ini_set({"RoomOffsetZ": -50, "AskToTurnOn": 3}, section="PlayerVR", path=str(copy))
            padvpx.vpx_ini_set({"TableOffsetZ": 12}, section="TableOverride", path=str(copy))
            padvpx.vpx_ini_set({"BallTrail": None}, section="Player", path=str(copy))
            padvpx.vpx_ini_set({"Sound": 0}, section="Player", path=str(users))   # set elsewhere meanwhile
            write_back()
            got = {key: value for key, (_, _, value) in padvpx.vpx_ini_values(users).items()}
        self.assertEqual(got, {("player", "sound"): "0", ("playervr", "asktoturnon"): "1",
                               ("playervr", "roomoffsetz"): "-50", ("tableoverride", "tableoffsetz"): "12"})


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
        restore = patch.object(play.vpx_lcd, "restore_display")
        restore.start()
        self.addCleanup(restore.stop)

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
                padvpx.vpx_ini_set({"Display": 3}, section="Player", path=str(ini))    # VPX saves a change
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
            self.assertEqual(path.read_bytes(), original.replace(b"Display = 2", b"Display = 3"))

    def test_bgfx_uses_its_own_preferences_and_no_legacy_switches(self):
        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root")
        self.windowed_overlay.return_value = True
        with TemporaryDirectory() as folder:
            legacy = Path(folder) / "VPinballX.ini"
            legacy.write_text("[Player]\nDisplay = 1\n", encoding="utf-8")
            prefs = legacy.parent / "10.9" / legacy.name
            prefs.parent.mkdir()
            original = "[Player]\nPlayfieldDisplay = 2\n[PlayerVR]\nAskToTurnOn = 2\n"
            prefs.write_text(original, encoding="utf-8")
            exe = Path(folder) / "install" / "VPinballX_BGFX64.exe"
            table = Path("table.vpx")
            session_files = []

            def start(command, **_):
                if "-Ini" in command:
                    source = Path(command[2])
                    self.assertEqual(command, [str(exe), "-Ini", str(source), "-play", str(table)])
                    settings = source.read_text(encoding="utf-8")
                    self.assertIn("PlayfieldDisplay = 2", settings)
                    self.assertIn("AskToTurnOn = 2", settings)
                    self.assertIn("ForceDisableB2S = 1", settings)
                    self.assertIn("[Plugin.B2S]\nEnable = 0", settings)
                    session_files.append(source)
                    padvpx.vpx_ini_set({"RoomOffsetZ": -50}, section="PlayerVR", path=str(source))
                else:
                    self.assertEqual(command, [str(exe), "-play", str(table)])
                proc = MagicMock()
                proc.__enter__.return_value.wait.return_value = 0
                return proc

            with patch("padvpx.vpx_ini_path", return_value=str(legacy)), \
                    patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                    patch.object(play, "wait_for_rig", return_value=rig), \
                    patch.object(play, "wait_for_game"), \
                    patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                    patch.object(play.subprocess, "Popen", side_effect=start):
                self.assertEqual(play.play(launch, exe, table, 30), 0)
                self.assertEqual(play.play(launch, exe, table, 30, disable_b2s=True), 0)
            self.assertFalse(session_files[0].exists())
            self.assertEqual({key: value for key, (_, _, value) in padvpx.vpx_ini_values(prefs).items()},
                             {("player", "playfielddisplay"): "2", ("playervr", "asktoturnon"): "2",
                              ("playervr", "roomoffsetz"): "-50"})
            self.assertEqual(legacy.read_text(encoding="utf-8"), "[Player]\nDisplay = 1\n")

    def test_native_lcd_passes_a_session_file_and_enables_openxr_in_the_copy(self):
        import vpxsetup

        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root")
        with TemporaryDirectory() as folder:
            prefs = Path(folder) / "VPinballX.ini"
            exe = Path(folder) / "install" / vpxsetup.VPX_BGFX
            proc = MagicMock()
            proc.__enter__.return_value.wait.return_value = 0

            def start(command, **options):
                settings = Path(command[command.index("-Ini") + 1]).read_text(encoding="utf-8")
                self.assertIn("[Plugin.Spike2LCD]\nEnable = 1", settings)
                self.assertIn("[PlayerVR]\nAskToTurnOn = 0", settings)
                self.assertEqual(Path(options["env"]["PAD_NATIVE_LCD"]), launch.native_lcd)
                self.assertTrue(launch.native_lcd.parent.is_dir())
                return proc

            with patch("padvpx.vpx_ini_path", return_value=str(prefs)), \
                    patch.object(play.padlaunch.padpath, "to_win", return_value=folder), \
                    patch.object(vpxsetup, "vpx_file_version", return_value=(10, 9, 1, 0)), \
                    patch.object(vpxsetup, "native_lcd_installed", return_value=True), \
                    patch.object(vpxsetup, "openxr_runtime", return_value="OpenXR"), \
                    patch.object(play, "require_native_lcd_flasher"), \
                    patch.object(play.vpx_lcd, "VrLcd") as capture, \
                    patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                    patch.object(play, "wait_for_rig", return_value=rig), \
                    patch.object(play, "wait_for_game"), \
                    patch.object(play.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True), \
                    patch.object(play.subprocess, "Popen", side_effect=start):
                self.assertEqual(play.play(launch, exe, Path("table.vpx"), 30, vr=True, native_lcd=True), 0)
            capture.assert_not_called()
            self.assertFalse(launch.native_lcd.parent.exists())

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

    @unittest.skipUnless(sys.platform == "win32", "Windows command-line parsing")
    def test_custom_arguments_reach_vpx_as_separate_arguments(self):
        launch = Mock(title="godzilla_le", slot=2)
        rig = SimpleNamespace(distro="SPIKE2-VPX", root="/slots/2/root")
        table = Path("table with spaces.vpx")
        exe = Path("VPinballX64.exe")
        arguments = r'-c1 "C:\Cartes é & !%PATH%\VPX" -c2 "say \"hello\"" -c3 ""'
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play, "wait_for_rig", return_value=rig), \
                patch.object(play, "wait_for_game"), \
                patch.object(play, "vr_ini"), \
                patch.object(play.subprocess, "Popen") as popen:
            popen.return_value.__enter__.return_value.wait.return_value = 0
            self.assertEqual(play.play(launch, exe, table, 30, vpx_arguments=arguments), 0)
        self.assertEqual(popen.call_args.args[0], [
            str(exe), "-c1", r"C:\Cartes é & !%PATH%\VPX", "-c2", 'say "hello"', "-c3", "",
            "-ExtMinimized", "-play", str(table),
        ])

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
                patch("native_rig.NativeRig.discover", return_value=None), \
                patch("native_session.configured_runtime", return_value=None), \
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

    def test_the_player_window_is_found_on_the_desktop_and_in_10_9_vr(self):
        pc = play.padcontroller
        # VPX's own titles: its desktop player, 10.9's VR mirror, and its editor (not the player).
        self.assertTrue(pc.is_player_title("Visual Pinball Player"))
        self.assertTrue(pc.is_player_title("Visual Pinball Desktop Display"))
        self.assertFalse(pc.is_player_title("Visual Pinball X - [Bond 60th (PAD)]"))
        self.assertFalse(pc.is_player_title("[rig 1: PAD-VPX-1] james_bond_le - Stern Spike 2 emulator"))
        self.assertTrue(pc.is_vr_player_title("Visual Pinball Desktop Display"))
        self.assertFalse(pc.is_vr_player_title("Visual Pinball Player"))
        # Native LCD window is recognized for focus hand-back and pause gating.
        self.assertTrue(pc.is_lcd_window("SPIKE 2 VPX - LCD"))
        bridge = pc.Bridge()
        bridge.external_start = "native engine"
        bridge._loading = SimpleNamespace(pid=4242)
        self.assertTrue(bridge._hand_back_from(99, "SPIKE 2 VPX - LCD"))
        self.assertTrue(bridge._hand_back_from(100, "", pid=4242))

    def test_vr_mirror_skips_player_grips_and_clears_stale_aspect(self):
        import types

        pc = play.padcontroller
        bridge = pc.Bridge()
        bridge.running = True
        bridge.player_hwnd = 777
        grips = pc.PlayerGrips.__new__(pc.PlayerGrips)
        grips.bridge = bridge
        grips.hwnd = 0
        grips.player = 0
        grips.placed = None
        grips.drag = None
        grips.aside = False
        grips.hinst = 1

        def fake_get_text(_hwnd, buf, _n):
            buf.value = "Visual Pinball Desktop Display"
            return len(buf.value)

        grips.u = SimpleNamespace(
            IsWindow=lambda _: True,
            IsWindowVisible=lambda _: True,
            IsIconic=lambda _: False,
            GetWindowTextW=fake_get_text,
        )
        fake_win32gui = types.SimpleNamespace(
            CreateWindowEx=Mock(side_effect=AssertionError("grips must not attach to VR mirror")),
            DestroyWindow=Mock(),
        )
        with patch.dict(sys.modules, {"win32gui": fake_win32gui}):
            grips._tick()
        self.assertEqual(grips.player, 0)
        self.assertEqual(grips.hwnd, 0)

        # Bridge.run resets stale desktop player_aspect so _watch_player cannot touch a later VR mirror.
        bridge.player_aspect = 1.77
        bridge.set_game("godzilla_le")
        record = {"slot": 1, "game": bridge.native_title, "label": "PAD-VPX-321", "distro": "SPIKE2-VPX",
                  "root": "/slots/1/root"}
        with patch.dict(pc.os.environ, {"PAD_ROOT_WSL": ""}), \
                patch("native_rig.NativeRig.discover", return_value=None), \
                patch("native_session.configured_runtime", return_value=None), \
                patch.object(pc.Rig, "board_run", return_value=record), \
                patch.object(pc, "read_block", return_value=None), \
                patch.object(pc, "PlayerGrips"), \
                patch.object(pc.threading, "Thread"):
            bridge.run()
        self.assertIsNone(bridge.player_aspect)

    def test_bgfx_launch_ini_writes_vr_ask_to_turn_on_even_without_native_lcd(self):
        from contextlib import ExitStack
        import padvpx

        with TemporaryDirectory() as folder:
            root = Path(folder)
            appdata = root / "AppData"
            ini = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
            ini.parent.mkdir(parents=True)
            ini.write_text("[PlayerVR]\nAskToTurnOn = 2\n", encoding="utf-8")
            exe = root / "VPinballX_BGFX64.exe"
            exe.touch()
            with patch.object(padvpx, "vpx_ini_path", return_value=str(appdata / "VPinballX" / "VPinballX.ini")), \
                    ExitStack() as cleanup:
                launch_ini = play.bgfx_launch_ini(exe, cleanup, disable_b2s=False, native_lcd=False, vr=True)
                self.assertIsNotNone(launch_ini)
                self.assertEqual(
                    padvpx.vpx_ini_get(("AskToTurnOn",), section="PlayerVR", path=str(launch_ini))["AskToTurnOn"],
                    "0",
                )

    def test_openxr_runtime_honors_xr_runtime_json_env(self):
        import vpxsetup

        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "openxr.json"
            manifest.write_text('{"runtime": {"name": "VirtualDesktopXR"}}', encoding="utf-8")
            with patch.dict(play.os.environ, {"XR_RUNTIME_JSON": str(manifest)}, clear=False):
                self.assertEqual(vpxsetup.openxr_runtime(), "VirtualDesktopXR")

    def test_failed_game_start_never_opens_vpx_and_cleans_up(self):
        launch = Mock(title="godzilla_le")
        launch.start.side_effect = RuntimeError("game died")
        with patch.object(play.padcontroller.Rig, "board_run", return_value=None), \
                patch.object(play.subprocess, "Popen") as popen, \
                self.assertRaisesRegex(RuntimeError, "game died"):
            play.play(launch, Path("VPinballX64.exe"), Path("table.vpx"), 30)
        popen.assert_not_called()
        launch.stop.assert_called_once_with()

    def test_bgfx_launch_ini_suppresses_plugin_dof_during_session_and_restores_user_ini(self):
        from contextlib import ExitStack
        import padvpx

        with TemporaryDirectory() as folder:
            root = Path(folder)
            appdata = root / "AppData"
            ini = appdata / "VPinballX" / "10.9" / "VPinballX.ini"
            ini.parent.mkdir(parents=True)
            ini.write_text("[PlayerVR]\nAskToTurnOn = 2\n[Plugin.DOF]\nEnable = 1\n", encoding="utf-8")
            exe = root / "VPinballX_BGFX64.exe"
            exe.touch()
            with patch.object(padvpx, "vpx_ini_path", return_value=str(appdata / "VPinballX" / "VPinballX.ini")), \
                    ExitStack() as cleanup:
                launch_ini = play.bgfx_launch_ini(exe, cleanup, disable_b2s=False, native_lcd=False, vr=False)
                self.assertIsNotNone(launch_ini)
                self.assertEqual(padvpx.vpx_ini_get(("Enable",), section="Plugin.DOF", path=str(launch_ini))["Enable"], "0")
                write_back = play.keep_vpx_changes(launch_ini, ini)
                write_back()
            self.assertEqual(padvpx.vpx_ini_get(("Enable",), section="Plugin.DOF", path=str(ini))["Enable"], "1")
