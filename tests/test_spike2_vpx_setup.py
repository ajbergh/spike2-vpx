from pathlib import Path
import runpy
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import spike2_vpx_setup as setup


def write_x64_exe(path):
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", 0x8664)
    path.write_bytes(headers)


def no_default_vpx(case, folder):
    """Never find a Visual Pinball installation on the machine running the tests."""
    for name in ("VPX_DEFAULT_DIR", "VPX_LEGACY_DIR"):
        patcher = patch.object(setup, name, Path(folder) / "no-vpx")
        patcher.start()
        case.addCleanup(patcher.stop)


class StandaloneSetupTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        no_default_vpx(self, folder.name)
        self.app = setup.Setup(folder.name)
        self.addCleanup(self.app.log.handlers[0].close)

    @unittest.skipUnless(sys.platform == "win32", "The window's lock is a Windows byte-range lock")
    def test_settings_save_while_the_window_holds_its_lock(self):
        import msvcrt

        # As Spike2Vpx.pyw's main() holds it for as long as the window is open.
        with self.app.window_lock_path.open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            self.app.settings["vr"] = True
            self.app.save()
            self.app.update_settings(lambda settings: settings.update(vpx_arguments="-c1 x") or True)
        saved = setup.Setup(self.app.data, log_to_file=False).settings
        self.assertTrue(saved["vr"])
        self.assertEqual(saved["vpx_arguments"], "-c1 x")

    def test_setup_is_complete_only_with_vpx_vpmu_and_a_rom_folder(self):
        self.assertEqual(list(setup.ROWS), ["vpx", "vpmu", "roms", "dof"])
        self.assertEqual(setup.REQUIRED_ROWS, ("vpx", "vpmu", "roms"))
        with patch.object(setup.sys, "platform", "win32"), \
                patch.object(setup.sys, "getwindowsversion", create=True) as windows, \
                patch.object(self.app, "check_dof", return_value=setup.Check("Not configured", "Optional")):
            windows.return_value.build = setup.MIN_WINDOWS_BUILD
            checks = self.app.checks()
        self.assertEqual(set(checks), set(setup.ROWS))
        self.assertEqual(checks["vpx"].state, "Missing")
        self.assertEqual((checks["vpmu"].state, checks["roms"].state), ("Waiting", "Waiting"))

    def test_vpmu_and_the_rom_folder_are_reported_for_the_chosen_player(self):
        exe = self.app.data / setup.vpx.VPX_BGFX
        plugin = setup.standalone.Plugin("VPMU", "1.4.1", self.app.data, True)
        with patch.object(self.app, "vpx_executable", return_value=exe), \
                patch.object(self.app, "dof_arguments", return_value=""), \
                patch.object(setup.vpx, "native_player_supported", return_value=True):
            with patch.object(setup.standalone, "plugins", return_value={}):
                self.assertEqual(self.app.check_vpmu().state, "Missing")
            with patch.object(setup.standalone, "plugins", return_value={"vpmu": plugin}):
                self.assertEqual(self.app.check_vpmu(), setup.Check("Ready", "VPMU 1.4.1"))
            with patch("spike2_vpx.player.Player.import_home", side_effect=ValueError("unset")):
                self.assertEqual(self.app.check_roms().state, "Missing")
            with patch("spike2_vpx.player.Player.import_home", return_value=self.app.data):
                self.assertEqual(self.app.check_roms(), setup.Check("Ready", str(self.app.data / "roms")))

    def test_installer_can_be_cancelled_before_it_removes_unspike(self):
        installer = (setup.APP / "installer" / "spike2_vpx.iss").read_text(encoding="utf-8")
        before_files_change = installer.split("function PrepareToInstall")[1].split("procedure CurStepChanged")[0]
        self.assertIn("else if ConfirmUnSpikeRemoval then", before_files_change)

    def test_windows_minimum_matches_installer(self):
        installer = (setup.APP / "installer" / "spike2_vpx.iss").read_text(encoding="utf-8")
        self.assertIn("MinVersion=10.0.17763", installer.splitlines())
        with patch.object(setup.sys, "platform", "win32"), \
                patch.object(setup.sys, "getwindowsversion", create=True) as windows, \
                patch.object(self.app, "probe", return_value=setup.Check("Ready", "OK")) as probe:
            windows.return_value.build = 17762
            blocked = self.app.checks()
            self.assertEqual(set(blocked), set(setup.ROWS))
            for check in blocked.values():
                self.assertEqual(check.state, "Unavailable")
                self.assertIn("17763", check.detail)
            probe.assert_not_called()

            windows.return_value.build = 17763
            self.assertEqual(self.app.checks()["vpx"].state, "Ready")
            self.assertEqual(probe.call_count, len(setup.ROWS))

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_desktop_title_uses_the_version_beside_the_app(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        release = (setup.APP / "VERSION").read_text(encoding="ascii").strip()
        self.assertEqual(desktop["window_title"](), f"SPIKE 2 VPX {release}")

        installed = self.app.data
        (installed / "VERSION").write_text("0.8.0-beta\n", encoding="ascii")
        with patch.object(desktop["support"], "__file__", str(installed / "spike2_vpx" / "support.py")), \
                patch.object(sys, "executable", str(installed / "python" / "python.exe")), \
                patch("winreg.OpenKey") as registry:
            self.assertEqual(desktop["window_title"](), "SPIKE 2 VPX 0.8.0-beta")
            registry.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_installed_desktop_without_version_file_uses_registry(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        installed = self.app.data
        with patch.object(desktop["support"], "__file__", str(installed / "spike2_vpx" / "support.py")), \
                patch.object(sys, "executable", str(installed / "python" / "python.exe")), patch("winreg.OpenKey"), \
                patch("winreg.QueryValueEx", return_value=("0.8.0-beta", 1)) as version:
            self.assertEqual(desktop["window_title"](), "SPIKE 2 VPX 0.8.0-beta")
        self.assertEqual(version.call_args.args[1], "DisplayVersion")

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_desktop_setup_prompts_for_vpx_only_when_none_is_found(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        player = desktop["PlayerWindow"]
        checks = {"vpx": setup.Check("Missing", "Choose VPX"), "dof": setup.Check("Not configured", "")}
        for found, prompted in (({}, True), ({"VPX 10.9": "exe"}, False)):
            window = Mock(labels={}, vpx_choices=found, vpx_prompted=False)
            window.setup.vpx_executable.return_value = None
            window.ready.return_value = False
            player.show_checks(window, checks)
            if prompted:
                window.root.after_idle.assert_called_once_with(window.prompt_for_vpx)
            else:
                window.root.after_idle.assert_not_called()

    def test_the_misspelled_default_folder_of_earlier_releases_is_still_found(self):
        legacy = self.app.data / "VisualPinbal" / setup.vpx.VPX_BGFX
        legacy.parent.mkdir()
        write_x64_exe(legacy)
        with patch.object(setup, "VPX_LEGACY_DIR", legacy.parent):
            self.assertEqual(self.app.vpx_executable(), legacy)

    def test_vpx_checks_the_default_bgfx_folder_and_prefers_a_saved_selection(self):
        default = self.app.data / "VisualPinball" / setup.vpx.VPX_BGFX
        path = self.app.data / setup.vpx.VPX_BGFX
        default.parent.mkdir()
        write_x64_exe(default)
        write_x64_exe(path)
        with patch.object(setup, "VPX_DEFAULT_DIR", default.parent), \
                patch.object(setup.vpx, "vpx_file_version", return_value=(10, 9, 0, 7122)), \
                patch.object(setup.vpx, "openxr_runtime", return_value="OpenXR"):
            self.assertEqual(self.app.vpx_executable(), default)
            self.assertEqual(self.app.check_vpx().state, "Ready")
            self.app.choose_vpx(path)
            self.assertEqual(self.app.vpx_executable(), path.resolve())
            path.unlink()
            self.assertEqual(self.app.check_vpx().state, "Missing")
            self.assertIsNone(self.app.vpx_executable())
            write_x64_exe(path)
        with patch.object(setup.vpx, "vpx_file_version", return_value=(10, 8, 0, 2051)), \
                patch.object(setup.vpx, "openxr_runtime", return_value="OpenXR"):
            self.assertEqual(self.app.check_vpx().state, "Needs attention")
        with patch.object(setup.vpx, "vpx_file_version", return_value=(10, 9, 0, 7122)), \
                patch.object(setup.vpx, "openxr_runtime", return_value=""):
            check = self.app.check_vpx()
            self.assertEqual(check.state, "Ready")
            self.assertIn("VR unavailable", check.detail)
        self.assertEqual(self.app.settings["vpx_dir"], str(path.parent.resolve()))

    def test_only_the_bgfx_player_is_used_even_with_an_older_saved_selection(self):
        folder = Path(self.app.data).resolve()
        dx9, gl, bgfx = [folder / name for name in
                         ("VPinballX64.exe", "VPinballX_GL64.exe", setup.vpx.VPX_BGFX)]
        for exe in (dx9, gl, bgfx):
            write_x64_exe(exe)
        # As 0.9 saved a VPX 10.8 player.
        self.app.settings.update(vpx_dir=str(folder), vpx_exe=str(dx9))
        with patch.object(setup.vpx, "vpx_file_version", return_value=(10, 9, 0, 7122)):
            self.assertEqual(self.app.vpx_executable(), bgfx)
            self.assertEqual(self.app.vpx_choices(), [bgfx])
            self.app.choose_vpx(dx9)
        self.assertEqual(self.app.settings["vpx_exe"], str(bgfx))

    def test_an_old_bgfx_build_is_refused_and_nothing_is_saved(self):
        bgfx = Path(self.app.data).resolve() / setup.vpx.VPX_BGFX
        write_x64_exe(bgfx)
        with patch.object(setup.vpx, "vpx_file_version", return_value=(10, 9, 0, 7091)) as version:
            with self.assertRaisesRegex(ValueError, "build 7092"):
                self.app.choose_vpx(bgfx)
            self.assertNotIn("vpx_exe", self.app.settings)
            self.assertFalse(self.app.settings_path.exists())
            version.return_value = (10, 9, 0, 7092)
            self.app.choose_vpx(bgfx)
        self.assertEqual(self.app.settings["vpx_exe"], str(bgfx))

    def test_any_other_file_picks_its_folders_bgfx_player(self):
        folder = Path(self.app.data).resolve()
        bgfx = folder / setup.vpx.VPX_BGFX
        write_x64_exe(bgfx)
        (folder / "B2SBackglassServerEXE.exe").touch()
        with patch.object(setup.vpx, "vpx_file_version", return_value=(10, 9, 0, 7122)):
            self.app.choose_vpx(folder / "B2SBackglassServerEXE.exe")
        self.assertEqual(self.app.settings["vpx_dir"], str(folder))
        self.assertEqual(self.app.settings["vpx_exe"], str(bgfx))

    def test_choose_vpx_refuses_a_folder_without_bgfx(self):
        (self.app.data / "VPinballX.exe").touch()
        with self.assertRaises(ValueError):
            self.app.choose_vpx(self.app.data)
        self.assertNotIn("vpx_dir", self.app.settings)


@unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
class UnsavedChangesTest(unittest.TestCase):
    """The Cabinet and Settings tabs say when what they show isn't what's saved."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        no_default_vpx(self, folder.name)
        self.desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        self.player = self.desktop["PlayerWindow"]
        self.rect = self.desktop["cabinet"].LCD_RECT

    def layout_unsaved(self, shown, saved):
        window = Mock(selected_layout=Mock(return_value=shown))
        window.player.layout.return_value = saved
        return self.player.layout_unsaved(window)

    def test_the_layout_is_unsaved_only_when_it_differs_from_the_saved_one(self):
        saved = {"lcd": "screen-1", self.rect: {"rx": 0, "ry": 0, "w": 1024, "h": 576}}
        typed = {"lcd": "screen-1", self.rect: {"rx": "0", "ry": "0", "w": "1024", "h": "576"}}
        self.assertFalse(self.layout_unsaved(typed, saved))           # the entries hold text
        self.assertTrue(self.layout_unsaved({**typed, self.rect: {**typed[self.rect], "w": "2000"}}, saved))
        self.assertTrue(self.layout_unsaved({**typed, "lcd": "screen-2"}, saved))
        self.assertTrue(self.layout_unsaved({"lcd": "screen-1"}, saved))   # region mode left
        self.assertTrue(self.layout_unsaved({**typed, self.rect: {**typed[self.rect], "w": ""}}, saved))

    def settings_window(self):
        window = Mock()
        window.player.vpx_arguments.return_value = "-c1 x"
        return window

    def settings_unsaved(self, arguments):
        window = self.settings_window()
        window.vpx_arguments.get.return_value = arguments
        self.player.check_settings(window)
        (unsaved,), _ = window.settings_unsaved.show.call_args
        return unsaved

    def test_settings_are_unsaved_only_when_one_differs_from_the_saved_value(self):
        self.assertFalse(self.settings_unsaved("-c1 x"))
        self.assertTrue(self.settings_unsaved(""))

    def test_revert_puts_the_saved_settings_back(self):
        window = self.settings_window()
        self.player.revert_settings(window)
        window.vpx_arguments.set.assert_called_once_with("-c1 x")

    def test_revert_shows_the_saved_layout_again(self):
        window = Mock()
        self.player.revert_layout(window)
        window.player.layout.assert_called_once_with(window.screens)
        window.set_screen_choices.assert_called_once_with(window.player.layout.return_value)

    def test_vpmu_preview_tracks_window_and_mouse_edits(self):
        from types import SimpleNamespace

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        screen = {"n": 1, "x": 0, "y": 0, "w": 3440, "h": 1440, "primary": True}
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"), \
                patch.object(self.desktop["vpx"], "monitors", return_value=[screen]):
            app = setup.Setup(folder, log_to_file=False)
            with patch.object(app, "vpx_executable", return_value=None):
                window = self.player(root, app)
                self.addCleanup(window.preview_executor.shutdown, wait=False)
                window.set_screen_choices({"lcd": "windowed"})
                self.assertEqual(window.vpmu_geometry[:2], (3440, 1440))
                self.assertIn("3440 × 1440", window.vpmu_preview_note.cget("text"))
                _, _, scale, x, y, right, bottom = window.vpmu_geometry
                window.vpmu_preview_press(SimpleNamespace(x=x + 5, y=y + 5))
                window.vpmu_preview_drag(SimpleNamespace(x=x + 5 + 400 * scale, y=y + 5 + 200 * scale))
                self.assertEqual(int(window.embedded_pixels["rx"].get()), 400)
                self.assertEqual(int(window.embedded_pixels["ry"].get()), 200)
                _, _, scale, _, _, right, bottom = window.vpmu_geometry
                window.vpmu_preview_press(SimpleNamespace(x=right, y=bottom))
                window.vpmu_preview_drag(SimpleNamespace(x=right + 200 * scale, y=bottom + 100 * scale))
                width = int(window.embedded_pixels["w"].get())
                height = int(window.embedded_pixels["h"].get())
                self.assertGreater(width, 640)
                self.assertAlmostEqual(height, width * 768 / 1360, delta=0.5)
                window.vpmu_aspect.set("800 × 480")
                window.resize_vpmu_aspect()
                self.assertAlmostEqual(int(window.embedded_pixels["h"].get()), width * 480 / 800, delta=0.5)
                self.assertTrue(window.layout_unsaved())

    def test_vpmu_preview_reads_configured_vpx_display_and_window(self):
        primary = {"n": 1, "x": 0, "y": 0, "w": 3440, "h": 1440, "primary": True}
        second = {"n": 2, "x": -1920, "y": 0, "w": 1920, "h": 1080, "primary": False}
        with TemporaryDirectory() as folder:
            ini = Path(folder) / "VPinballX.ini"
            ini.write_text("[Player]\nPlayfieldDisplay = Second [-1920, 0]\n"
                           "PlayfieldFullScreen = 0\nPlayfieldWidth = 1280\nPlayfieldHeight = 720\n")
            window = Mock(screens=[primary, second], vpmu_display_cache={})
            window.setup.vpx_executable.return_value = Path(folder) / "VPX.exe"
            with patch.object(self.desktop["standalone"], "source_ini", return_value=ini), \
                    patch.object(self.desktop["vpmu_display"], "vpx_display",
                                 side_effect=lambda exe, m: "Main [0, 0]" if m is primary
                                 else "Second [-1920, 0]"):
                self.assertEqual(self.player.vpmu_playfield_size(window),
                                 ((1280, 720), "VPX launch profile"))
                ini.write_text("[Player]\nPlayfieldDisplay = Second [-1920, 0]\nPlayfieldFullScreen = 1\n")
                self.assertEqual(self.player.vpmu_playfield_size(window),
                                 ((1920, 1080), "VPX launch profile"))

    def test_desktop_cabinet_and_credits_show_release_version(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        expected = "SPIKE 2 VPX " + (setup.APP / "VERSION").read_text(encoding="ascii").strip()

        def headings(parent):
            for child in parent.winfo_children():
                if child.winfo_class() == "TLabel" and child.cget("style") == "Heading.TLabel":
                    yield child.cget("text")
                yield from headings(child)

        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            self.assertEqual(root.title(), expected)
            self.assertIn(expected, headings(window.cockpit))
            window.show_credits()
            credits = next(w for w in root.winfo_children() if w.winfo_class() == "Toplevel")
            self.assertIn(expected, headings(credits))

    def test_guided_add_table_review_back_cancel_and_save(self):
        from spike2_vpx import add_table, add_table_ui
        from spike2_vpx.player import Game

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            table = Path(folder) / "sample.vpx"
            game = Game("deadpool_le", str(Path(folder) / "card.raw"), vpmu_table=str(table))
            plan = add_table.Review(game, table, "dpool_116h", "Checked", (), None)
            window.open_tab(window.games_page)
            with patch.object(add_table_ui, "Wizard") as launch:
                window.add_button.invoke()
                launch.assert_called_once_with(window)
            with patch.object(window, "start", side_effect=lambda work, done, *_: done(work())), \
                    patch.object(add_table, "review", return_value=plan), \
                    patch.object(add_table, "finish", return_value=game) as finish, \
                    patch.object(window, "reload_library") as reload, patch.object(window, "next_game_step") as play:
                wizard = add_table_ui.Wizard(window)
                wizard.check()
                self.assertIn("Choose both", wizard.error.cget("text"))
                wizard.image.set(game.image)
                wizard.table.set(str(table))
                with patch("spike2_vpx.add_table_ui.webbrowser.open") as browser:
                    wizard.discord.invoke()
                    browser.assert_called_once_with("https://discord.gg/7p3n6wugn")
                wizard.check()
                self.assertIn("dpool_116h", wizard.review.get("1.0", "end"))
                wizard.edit()
                self.assertEqual(wizard.table.get(), str(table))
                wizard.win.destroy()
                finish.assert_not_called()
                wizard = add_table_ui.Wizard(window)
                wizard.show_review(plan)
                wizard.save(plan, True)
                finish.assert_called_once()
                reload.assert_called_once_with(game)
                play.assert_called_once()

    def test_add_game_waits_for_setup_and_says_so(self):
        from spike2_vpx import add_table_ui

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.checks = {key: setup.Check("Ready", "") for key in setup.ROWS}
            window.checks["vpmu"] = setup.Check("Missing", "")
            wizard = add_table_ui.Wizard(window)
            self.assertIn("VPMU plugin", wizard.error.cget("text"))
            ready = {key: setup.Check("Ready", "") for key in setup.ROWS}
            with patch.object(add_table_ui.standalone_ui, "Manager"), patch.object(wizard.win, "wait_window"), \
                    patch.object(window, "start", side_effect=lambda work, done, *_: done(work())), \
                    patch.object(window.setup, "checks", return_value=ready), \
                    patch.object(window, "show_checks", side_effect=lambda checks: setattr(window, "checks", checks)):
                wizard.plugins()
            self.assertTrue(wizard.check_button.instate(["!disabled"]))
            wizard.win.destroy()
            window.checks = {**ready, "vpmu": setup.Check("Missing", "")}
            wizard = add_table_ui.Wizard(window)
            self.assertTrue(wizard.check_button.instate(["disabled"]))
            wizard.fix.invoke()
            self.assertFalse(wizard.win.winfo_exists())
            self.assertEqual(window.tabs.select(), str(window.setup_page))

    def test_one_player_list_browses_and_the_lcd_editor_follows_the_mode(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        screens = [{"n": n, "name": f"screen{n}", "x": 1920 * (n - 1), "y": 0, "w": 1920, "h": 1080,
                    "primary": n == 1} for n in (1, 2)]
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"), \
                patch.object(self.desktop["vpx"], "monitors", return_value=screens):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            browse = window.vpx_picker["values"][-1]
            self.assertTrue(browse.startswith("Browse for VPX"))
            with patch.object(window, "choose_vpx") as choose:
                window.vpx_choice.set(browse)
                window.choose_vpx_version(None)
            choose.assert_called_once_with()
            self.assertNotEqual(window.vpx_choice.get(), browse)
            window.lcd_mode.set(self.desktop["LCD_IN_TABLE_MODE"])
            window.check_layout()
            self.assertEqual(window.vpmu_editor.winfo_manager(), "grid")
            window.lcd_mode.set(self.desktop["LCD_FULLSCREEN_MODE"])
            window.check_layout()
            self.assertEqual(window.vpmu_editor.winfo_manager(), "")

    def test_an_empty_games_page_says_what_to_do_next(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.open_tab(window.games_page)
            window.checks = {key: setup.Check("Missing", "") for key in setup.ROWS}
            window.show_game(None)
            self.assertEqual(window.play_button.cget("text"), "Open Setup")
            self.assertEqual(window.setup_button.winfo_manager(), "")  # the page's own button offers it
            window.open_tab(window.tables_page)
            window.update_buttons()
            self.assertEqual(window.setup_button.winfo_manager(), "pack")
            window.open_tab(window.games_page)
            self.assertEqual((window.guide.winfo_manager(), window.image_frame.winfo_manager()), ("pack", ""))
            window.checks = {key: setup.Check("Ready", "") for key in setup.ROWS}
            window.show_game(None)
            self.assertEqual(window.play_button.cget("text"), "Add game…")
            self.assertEqual(window.setup_button.winfo_manager(), "")
            from spike2_vpx.player import Game
            window.show_game(Game("deadpool_le", "card.zip"))
            self.assertEqual((window.guide.winfo_manager(), window.image_frame.winfo_manager()), ("", "pack"))

    def test_vpmu_launch_confirms_replacing_display_files(self):
        from spike2_vpx.player import Game
        from spike2_vpx.vpmu_display import Change

        game = Game("deadpool_le", "card.zip", vpmu_table="table.vpx")
        window = Mock(game=game)
        window.player.preflight.return_value = []
        window.player.vpmu_display_plan.return_value = (Change(Path("table.nix"), b"custom", b"new"),)
        with patch.object(self.desktop["messagebox"], "askokcancel", return_value=False) as confirm:
            self.player.play(window)
        self.assertIn("table.nix", confirm.call_args.args[1])
        self.assertIn("Backups will be created", confirm.call_args.args[1])
        window.start.assert_not_called()

    def test_supported_tables_filters_platforms_and_offers_the_rom_builder(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.filter_supported_tables()
            tree = window.catalog
            self.assertEqual({tree.set(i, "maker") for i in tree.get_children()},
                             set(window.table_platform["values"][1:]))
            window.table_platform.set("Chicago Gaming")
            window.table_filter.set("pulpf_102")
            rom = next(i for i in tree.get_children() if tree.set(i, "identifier") == "pulpf_102")
            tree.selection_set(rom)
            window.show_supported_table()
            self.assertIn("Pulp Fiction", window.catalog_detail.cget("text"))
            with patch.object(self.desktop["add_table_ui"], "Wizard") as launch:
                window.catalog_add.invoke()
                launch.assert_called_once_with(window, expected="pulpf_102")
            window.table_platform.set("Stern")
            window.table_filter.set("gbust_117h")
            self.assertIn("ROM building only", tree.set(tree.get_children()[0], "table"))
            tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "identifier") == "gbust_117h"))
            window.show_supported_table()
            self.assertTrue(window.catalog_add.instate(["disabled"]))

    def test_library_reload_reuses_cards_and_the_worker_file_snapshot(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            app = setup.Setup(folder, log_to_file=False)
            image = Path(folder) / "godzilla_le-1_00_0.raw"
            image.write_bytes(b"card")
            app.settings["games"] = [{"title": "godzilla_le", "image": str(image)},
                                     {"title": "foo_fighters_le", "image": str(Path(folder) / "missing.raw")}]
            window = self.player(root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            cards = [card for _, card in window.card_buttons]
            self.assertEqual(len(cards), 2)
            self.assertIn("Needs table", cards[1].cget("text"))

            # A worker's snapshot answers the reload without reading the files again.
            window.file_snapshot = {str(image): False, str(Path(folder) / "missing.raw"): False}
            exists = Mock(side_effect=AssertionError("checked a file on the UI thread"))
            with patch.dict(window.reload_library.__func__.__globals__, file_exists=exists):
                window.reload_library()
            self.assertIsNone(window.file_snapshot)
            self.assertEqual([card for _, card in window.card_buttons], cards)
            self.assertTrue(all("Needs attention" in card.cget("text") for card in cards))

            window.library_filter.set("Favorites")
            window.reload_library()
            self.assertEqual(window.card_buttons, [])
            self.assertFalse(any(card.winfo_exists() for card in cards))


    def test_led_level_dialog_validates_and_saves_per_table(self):
        from spike2_vpx.player import Game

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            table = Path(folder) / "table.vpx"
            table.touch()
            game = Game("godzilla_le", str(Path(folder) / "card.raw"), vpmu_table=str(table))
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.player.save(game)
            window.game = window.player.library()[0]
            window.show_game(window.game)
            self.assertIn("Rails 100% · speakers 25%", window.light_levels_hint.cget("text"))

            window.edit_light_levels()
            dialog = next(w for w in root.winfo_children() if w.winfo_class() == "Toplevel")
            spinboxes = [w for w in descendants(dialog) if w.winfo_class() == "TSpinbox"]
            self.assertEqual(len(spinboxes), 2)
            spinboxes[0].delete(0, "end")
            spinboxes[0].insert(0, "55")
            spinboxes[1].delete(0, "end")
            spinboxes[1].insert(0, "40")
            next(w for w in descendants(dialog)
                 if w.winfo_class() == "TButton" and w.cget("text") == "Save").invoke()

            saved = window.player.library()[0]
            self.assertEqual((saved.rail_led_level, saved.speaker_led_level), (55, 40))
            self.assertIn("Rails 55% · speakers 40%", window.light_levels_hint.cget("text"))

            window.edit_light_levels()
            dialog = next(w for w in root.winfo_children() if w.winfo_class() == "Toplevel")
            spinboxes = [w for w in descendants(dialog) if w.winfo_class() == "TSpinbox"]
            spinboxes[0].delete(0, "end")
            spinboxes[0].insert(0, "101")
            next(w for w in descendants(dialog)
                 if w.winfo_class() == "TButton" and w.cget("text") == "Save").invoke()
            self.assertTrue(dialog.winfo_exists())
            error = next(w for w in descendants(dialog)
                         if w.winfo_class() == "TLabel" and w.cget("style") == "Unsaved.TLabel")
            self.assertIn("between 0 and 100", error.cget("text"))
            dialog.destroy()


    def test_game_card_status_follows_the_pairing_and_the_player(self):
        from spike2_vpx.player import Game

        game = Game("deadpool_le", "card.raw", vpmu_table="vpmu.vpx")
        window = Mock(busy=False, vpmu_player_ready=True, checks={})
        window.file_present.return_value = True
        window.availability.issues = {}
        window.availability.unpaired = []
        status = lambda: self.player.library_status(window, game)
        self.assertEqual(status(), "Ready")
        window.availability.issues[game] = "Missing script"
        self.assertEqual(status(), "Check VPMU setup")
        window.vpmu_player_ready = False
        self.assertEqual(status(), "Needs VPX")
        window.file_present.side_effect = lambda path: path != "vpmu.vpx"
        self.assertEqual(status(), "Needs table")
        window.file_present.side_effect = lambda path: path != "card.raw"
        self.assertEqual(status(), "Needs attention")
        window.busy = True
        self.assertEqual(status(), "Checking…")

    def test_window_shows_both_setup_rows_and_the_in_table_lcd(self):
        tk = self.desktop["tk"]
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            if "init.tcl" in str(exc) or "Tcl wasn't installed properly" in str(exc):
                self.skipTest(f"Tcl/Tk is unavailable on this runner: {exc}")
            raise
        root.withdraw()
        self.addCleanup(root.destroy)
        from spike2_vpx import dof_migration

        with TemporaryDirectory() as folder:
            app = setup.Setup(folder, log_to_file=False)
            with patch.object(self.desktop["PlayerWindow"], "check_again"):
                window = self.desktop["PlayerWindow"](root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            self.assertEqual(list(window.labels), ["vpx", "vpmu", "roms", "dof"])
            # Before the first check finishes, and after one that found no player.
            self.assertIn("Requires VPX", window.vpx_hint.cget("text"))
            window.checks = {"vpx": setup.Check("Ready", "VPX 10.9.0 · folder")}
            window.update_buttons()
            self.assertEqual(window.vpx_hint.cget("text"), "VPX 10.9.0")
            window.lcd_mode.set(self.desktop["LCD_IN_TABLE_MODE"])
            window.check_layout()
            self.assertEqual(window.cabinet_hint.cget("text"),
                             "VPX will render the Stern LCD inside the table.")
            # A report must not probe the DOF installation of this machine.
            with patch.object(dof_migration, "assess_dof_setup"), \
                    patch.object(dof_migration, "build_dof_diagnostics", return_value="== DOF Diagnostics"):
                report = self.desktop["support"].report(app, window.checks)
            self.assertIn("Runtime: Windows-native", report)
            self.assertNotIn("Runtime package version", report)
