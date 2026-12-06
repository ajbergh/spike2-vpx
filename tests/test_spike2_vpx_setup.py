from pathlib import Path
import runpy
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import spike2_vpx_setup as setup


def result(code=0, output=b""):
    return CompletedProcess([], code, output, b"")


def mount_error(disk, code="MountDisk/ERROR_PATH_NOT_FOUND"):
    return result(1, (f"Failed to attach disk '{disk}' to WSL2.\n"
                      f"Error code: Wsl/Service/CreateInstance/{code}").encode("utf-16-le"))


class StandaloneSetupTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = setup.Setup(folder.name)
        self.addCleanup(self.app.log.handlers[0].close)

    def test_reboot_survives_relaunch_and_clears_after_a_new_boot(self):
        with patch.object(setup, "boot_session", return_value="100"), \
                patch.object(setup, "elevated", return_value=result(3010)):
            self.app.install_platform("Install")
            reopened = setup.Setup(self.app.data)
            self.addCleanup(reopened.log.handlers[0].close)
            self.assertEqual(reopened.check_wsl().state, "Restart required")
        with patch.object(setup, "boot_session", return_value="200"), \
                patch.object(setup, "run", return_value=result()):
            self.assertEqual(reopened.check_wsl().state, "Ready")
        self.assertNotIn("restart_boot", reopened.settings_path.read_text())

    @unittest.skipUnless(sys.platform == "win32", "The window's lock is a Windows byte-range lock")
    def test_settings_save_while_the_window_holds_its_lock(self):
        import msvcrt

        # As Spike2Vpx.pyw's main() holds it for as long as the window is open.
        with self.app.window_lock_path.open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            self.app.settings["native_lcd"] = True
            self.app.save()
            self.app.update_settings(lambda settings: settings.update(vr=True) or True)
        saved = setup.Setup(self.app.data, log_to_file=False).settings
        self.assertTrue(saved["native_lcd"])
        self.assertTrue(saved["vr"])

    def test_wsl_failure_has_a_retry_and_does_not_set_a_restart(self):
        def checks():
            return {"wsl": self.app.probe("wsl", self.app.check_wsl)}

        with patch.object(self.app, "checks", side_effect=checks), \
                patch.object(setup, "boot_session", return_value="100"), \
                patch.object(setup, "elevated", return_value=result(1)), \
                patch.object(setup, "run", return_value=result(1)):
            check = self.app.repair("wsl", "install_wsl")["wsl"]
        self.assertEqual((check.state, check.action), ("Setup failed", "install_wsl"))
        self.assertNotIn("restart_boot", self.app.settings)
        self.assertIn("Elevated WSL command", self.app.log_path.read_text(encoding="utf-8"))

    def test_wsl_install_prompt_offers_automated_install_even_on_success_exit(self):
        prompt = "To install, run 'wsl.exe --install'.".encode("utf-16-le")
        with patch.object(setup, "run", return_value=result(output=prompt)):
            check = self.app.check_wsl()
        self.assertEqual((check.state, check.action), ("Missing", "install_wsl"))

    def test_wsl_virtualization_error_offers_firmware_guidance(self):
        for code in (b"HCS_E_HYPERV_NOT_INSTALLED", b"0x80370102"):
            with patch.object(setup, "run", return_value=result(output=code)):
                check = self.app.check_wsl()
            self.assertEqual(check.state, "Needs attention")
            self.assertIn("Intel VT-x or AMD-V", check.detail)

        with patch.object(setup, "distro_registration", return_value=(self.app.runtime_dir, 2)), \
                patch.object(self.app, "wsl", return_value=result(1, b"HCS_E_HYPERV_NOT_INSTALLED")):
            check = self.app.probe("runtime", self.app.check_runtime)
        self.assertEqual(check.state, "Needs attention")
        self.assertIn("BIOS/UEFI", check.detail)

    def test_wslg_requires_session_sockets_for_ready(self):
        version = result(output="WSL version: 2.6.0\r\nWSLg version: 1.0.71\r\n".encode("utf-16-le"))
        with patch.object(setup, "run", return_value=version), \
                patch.object(self.app, "wsl", side_effect=[result(1), result()]):
            self.assertEqual(self.app.check_wslg(setup.Check("Missing", "")).state, "Detected")
            self.assertEqual(self.app.check_wslg(setup.Check("Ready", "")).state, "Needs attention")
            self.assertEqual(self.app.check_wslg(setup.Check("Ready", "")).state, "Ready")

    def test_wslg_detects_localized_version_output(self):
        text = "Version WSL : 3.0.5.0\r\nVersion du noyau : 6.18.58.1-1\r\nVersion WSLg\xa0:\xa01.0.79\r\n"
        with patch.object(setup, "run", return_value=result(output=text.encode("utf-16-le"))):
            check = self.app.check_wslg(setup.Check("Missing", ""))
        self.assertEqual(check.state, "Detected")
        self.assertIn("WSLg 1.0.79", check.detail)

    def test_runtime_only_accepts_its_own_full_wsl2_distro(self):
        with patch.object(setup, "distro_registration", return_value=(Path("another"), 2)), \
                patch.object(self.app, "wsl") as wsl:
            self.assertEqual(self.app.check_runtime().state, "Needs attention")
            wsl.assert_not_called()
        with patch.object(setup, "distro_registration", return_value=(self.app.runtime_dir, 1)):
            self.assertEqual(self.app.check_runtime().action, "convert_runtime")
        manifest = result(output=(
            f'{{"runtime_version": {setup.runtime.RUNTIME_VERSION}, "variant": "full"}}'.encode()
        ))
        with patch.object(setup, "distro_registration", return_value=(self.app.runtime_dir, 2)), \
                patch.object(self.app, "wsl", side_effect=[manifest, result(output=b"/mnt/c/Program Files"), result()]) as wsl, \
                patch.object(self.app, "arm_execution", return_value=result()) as arm:
            self.assertEqual(self.app.check_runtime().state, "Ready")
        self.assertEqual(wsl.call_args.args[-1], "/mnt/c/Program Files")
        arm.assert_called_once_with("/mnt/c/Program Files", "check")

    def test_missing_runtime_disk_offers_reinstall_only_for_an_empty_owned_folder(self):
        base = self.app.runtime_dir
        disk = base / "ext4.vhdx"
        with patch.object(setup, "distro_registration", return_value=(base, 2)), \
                patch.object(self.app, "wsl", return_value=mount_error(disk)) as wsl:
            check = self.app.check_runtime()
            self.assertEqual((check.state, check.action, check.missing_disk),
                             ("Repair needed", setup.REINSTALL_RUNTIME, disk))
            base.mkdir()
            self.assertEqual(self.app.check_runtime().action, setup.REINSTALL_RUNTIME)
            disk.touch()
            check = self.app.check_runtime()
            self.assertEqual((check.state, check.action), ("Needs attention", ""))
            disk.unlink()
            wsl.return_value = mount_error(disk, "CreateVm/HCS/ERROR_PATH_NOT_FOUND")
            check = self.app.probe("runtime", self.app.check_runtime)
            self.assertEqual((check.state, check.action), ("Check failed", ""))
            wsl.return_value = mount_error(disk.with_name("system.vhdx"))
            self.assertEqual(self.app.probe("runtime", self.app.check_runtime).action, "")

    def test_runtime_reinstall_verifies_archive_before_unregister_and_uses_selected_folder(self):
        base = self.app.data / "runtime"
        disk = base / "ext4.vhdx"
        selected = self.app.data / "new runtime"
        operations = Mock()
        operations.verify.return_value = (True, "")
        operations.unregister.return_value = result()
        with patch.object(setup.storage, "installed_folder", return_value=selected), \
                patch.object(setup, "distro_registration", side_effect=[(base, 2), (base, 2), None]), \
                patch.object(self.app, "wsl", return_value=mount_error(disk, "MountVhd/HCS/ERROR_FILE_NOT_FOUND")), \
                patch.object(setup.payloads, "verify", operations.verify), \
                patch.object(setup.runtime, "_need_room"), \
                patch.object(setup, "run", operations.unregister), \
                patch.object(setup.runtime, "import_image", operations.import_image):
            self.app.reinstall_runtime(disk, None)
        self.assertEqual([call[0] for call in operations.mock_calls], ["verify", "unregister", "import_image"])
        operations.unregister.assert_called_once_with(["wsl.exe", "--unregister", setup.DISTRO], timeout=120)
        self.assertEqual(operations.import_image.call_args.args[1], str(selected.resolve()))
        self.assertEqual(self.app.settings["runtime_dir"], str(selected.resolve()))

    def test_runtime_reinstall_keeps_registration_if_download_fails_or_disk_returns(self):
        base = self.app.runtime_dir
        disk = base / "ext4.vhdx"

        def restored_disk(progress):
            base.mkdir()
            disk.touch()
            return self.app.data / "download.tar"

        with patch.object(setup, "distro_registration", return_value=(base, 2)), \
                patch.object(self.app, "wsl", return_value=mount_error(disk)), \
                patch.object(setup, "run") as run:
            with patch.object(self.app, "runtime_archive", side_effect=RuntimeError("Download failed")):
                with self.assertRaisesRegex(RuntimeError, "Download failed"):
                    self.app.reinstall_runtime(disk, None)
            with patch.object(self.app, "runtime_archive", side_effect=restored_disk):
                with self.assertRaisesRegex(RuntimeError, "needs an empty folder"):
                    self.app.reinstall_runtime(disk, None)
            run.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_desktop_title_uses_the_version_beside_the_app(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        release = (setup.APP / "VERSION").read_text(encoding="ascii").strip()
        self.assertEqual(desktop["window_title"](), f"SPIKE 2 VPX {release}")

        installed = self.app.data
        (installed / "VERSION").write_text("0.7.1-beta\n", encoding="ascii")
        with patch.object(desktop["support"], "__file__", str(installed / "spike2_vpx" / "support.py")), \
                patch.object(sys, "executable", str(installed / "python" / "python.exe")), \
                patch("winreg.OpenKey") as registry:
            self.assertEqual(desktop["window_title"](), "SPIKE 2 VPX 0.7.1-beta")
            registry.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_installed_desktop_without_version_file_uses_registry(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        installed = self.app.data
        with patch.object(desktop["support"], "__file__", str(installed / "spike2_vpx" / "support.py")), \
                patch.object(sys, "executable", str(installed / "python" / "python.exe")), patch("winreg.OpenKey"), \
                patch("winreg.QueryValueEx", return_value=("0.6.0", 1)) as version:
            self.assertEqual(desktop["window_title"](), "SPIKE 2 VPX 0.6.0")
        self.assertEqual(version.call_args.args[1], "DisplayVersion")

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_desktop_setup_runs_automatic_steps_and_requires_runtime_confirmation(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        player = desktop["PlayerWindow"]
        disk = self.app.runtime_dir / "ext4.vhdx"
        checks = {"runtime": setup.Check("Repair needed", "", setup.REINSTALL_RUNTIME, disk),
                  "controller": setup.Check("Missing", "", "register_controller")}
        self.assertEqual(player.next_step(checks), ("controller", "register_controller"))
        checks["controller"] = setup.Check("Ready", "")
        self.assertIsNone(player.next_step(checks))
        window = Mock(checks=checks)
        player.setup_finished(window, checks)
        window.fix_setup_item.assert_called_once_with("runtime")

        with patch.object(desktop["messagebox"], "askyesno", side_effect=[False, True]) as confirm:
            player.fix_setup_item(window, "runtime")
            window.start.assert_not_called()
            player.fix_setup_item(window, "runtime")
        self.assertEqual(confirm.call_args.kwargs["default"], desktop["messagebox"].NO)
        window.start.assert_called_once()
        window.start.call_args.args[0]()
        window.setup.repair.assert_called_once_with("runtime", setup.REINSTALL_RUNTIME,
                                                    progress=window.report_activity, missing_disk=disk)

    def test_runtime_converts_only_its_own_wsl1_distribution_as_the_player(self):
        with patch.object(setup, "distro_registration", return_value=(Path("another"), 1)), \
                patch.object(setup, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "this app's"):
                self.app.convert_runtime()
            run.assert_not_called()
        with patch.object(setup, "distro_registration", return_value=(self.app.runtime_dir, 1)), \
                patch.object(setup, "run", return_value=result()) as run:
            self.app.convert_runtime()
        run.assert_called_once_with(["wsl.exe", "--set-version", setup.DISTRO, "2"], timeout=1800)

    def test_runtime_repairs_missing_arm_handler_and_only_reports_ready_after_probe(self):
        manifest = result(output=(
            f'{{"runtime_version": {setup.runtime.RUNTIME_VERSION}, "variant": "full"}}'.encode()
        ))
        for recovery, expected in ((result(), ("Ready", "")),
                                   (result(1, b"registration refused"), ("Repair needed", "repair_arm"))):
            with patch.object(setup, "distro_registration", return_value=(self.app.runtime_dir, 2)), \
                    patch.object(self.app, "wsl", side_effect=[manifest, result(output=b"/rig"), result()]), \
                    patch.object(self.app, "arm_execution", side_effect=[result(10), recovery]) as arm:
                check = self.app.check_runtime()
            self.assertEqual((check.state, check.action), expected)
            self.assertEqual([call.args for call in arm.call_args_list], [("/rig", "check"), ("/rig", "repair")])

    def test_missing_runtime_import_uses_verified_file_and_private_storage(self):
        with patch.object(setup, "distro_registration", return_value=None), \
                patch.object(setup.payloads, "verify", return_value=(True, "")), \
                patch.object(setup.runtime, "import_image") as import_image:
            self.app.install_runtime()
        distro, target, archive = import_image.call_args.args
        self.assertEqual(distro, "SPIKE2-VPX")
        self.assertEqual(Path(target), self.app.runtime_dir.resolve())
        self.assertEqual(Path(archive).parent, self.app.data / "downloads")

    def test_runtime_install_reports_download_verification_and_import(self):
        events = []

        def download(image, destination, *, log, progress, verifying):
            progress(image.size, image.size)
            verifying()

        with patch.object(setup, "distro_registration", return_value=None), \
                patch.object(setup.payloads, "verify", return_value=(False, "missing")), \
                patch.object(setup.runtime, "_need_room"), patch.object(setup.runtime, "import_image"), \
                patch.object(setup.payloads, "download", side_effect=download):
            self.app.install_runtime(lambda *event: events.append(event))

        size = setup.runtime.IMAGE.size
        self.assertEqual(events, [
            ("Checking for a verified SPIKE 2 runtime archive…",),
            ("Downloading the SPIKE 2 runtime…", 0, size),
            ("Downloading the SPIKE 2 runtime…", size, size),
            ("Verifying the runtime download…",),
            ("Installing the SPIKE 2 runtime in WSL…",),
        ])

    def test_offline_installer_imports_bundled_runtime_without_copy_or_download(self):
        events = []
        bundled = self.app.data / "App" / setup.runtime.BUNDLED_RUNTIME / setup.runtime.IMAGE.filename
        bundled.parent.mkdir(parents=True)
        bundled.write_bytes(b"bundled runtime tarball")

        # verify() is true only for the bundled file, so the cache miss uses
        # that file directly and never reaches payloads.download.
        def verify(path, image):
            return (True, "") if Path(path) == bundled else (False, "missing")

        with patch.object(setup, "APP", self.app.data / "App"), \
                patch.object(setup, "distro_registration", return_value=None), \
                patch.object(setup.payloads, "verify", side_effect=verify), \
                patch.object(setup.runtime, "_need_room") as need_room, \
                patch.object(setup.runtime, "import_image") as import_image, \
                patch.object(setup.payloads, "download") as download:
            self.app.install_runtime(lambda *event: events.append(event))

        download.assert_not_called()
        need_room.assert_not_called()
        archive = Path(import_image.call_args.args[2])
        self.assertEqual(archive, bundled)
        self.assertEqual(archive.read_bytes(), b"bundled runtime tarball")
        self.assertIn(("Using the bundled SPIKE 2 runtime…",), events)

    @unittest.skipUnless(sys.platform == "win32", "Windows installer paths")
    def test_installer_runtime_folder_is_used_for_import_and_remembered(self):
        install = self.app.data / "App"
        install.mkdir()
        selected = self.app.data / "Another drive folder"
        config = install / "storage.ini"
        config.write_text(f"[Storage]\nruntime = {selected}\n", encoding="utf-8-sig")
        with patch.object(setup, "APP", install), \
                patch.object(setup, "distro_registration", return_value=None), \
                patch.object(setup.payloads, "verify", return_value=(True, "")), \
                patch.object(setup.runtime, "import_image") as import_image:
            self.assertTrue(self.app.owns_runtime(self.app.data / "runtime"))
            self.app.install_runtime()
            self.assertEqual(Path(import_image.call_args.args[1]), selected.resolve())
            config.write_text("[Storage]\nruntime =\n", encoding="utf-8")
            reopened = setup.Setup(self.app.data)
            self.addCleanup(reopened.log.handlers[0].close)
            self.assertTrue(reopened.owns_runtime(selected))
            self.assertFalse(reopened.owns_runtime(self.app.data / "runtime"))

    def test_vpx_checks_the_default_folder_and_prefers_a_saved_selection(self):
        default = self.app.data / "VisualPinbal" / "VPinballX64.exe"
        path = self.app.data / "VPinballX64.exe"
        with patch.object(setup, "VPX_DEFAULT_DIR", default.parent), \
                patch.object(setup.vpxsetup, "vpx_version", return_value=(10, 8, 0)):
            self.assertEqual(self.app.check_vpx().state, "Missing")
            default.parent.mkdir()
            default.touch()
            self.assertEqual(self.app.vpx_executable(), default)
            self.assertEqual(self.app.check_vpx().state, "Ready")
            path.touch()
            self.app.choose_vpx(path)
            self.assertEqual(self.app.vpx_executable(), path.resolve())
            path.unlink()
            self.assertEqual(self.app.check_vpx().state, "Missing")
            self.assertEqual(self.app.vpx_executable(), path.resolve())
            path.touch()
        with patch.object(setup.vpxsetup, "vpx_version", side_effect=[(10, 7, 4), (10, 8, 0)]):
            self.assertEqual(self.app.check_vpx().state, "Needs attention")
            self.assertEqual(self.app.check_vpx().state, "Ready")
        self.assertEqual(self.app.settings["vpx_dir"], str(path.parent.resolve()))

    def test_one_folder_gives_directx_for_desktop_and_opengl_for_vr(self):
        folder = Path(self.app.data).resolve()
        dx9, gl = folder / "VPinballX64.exe", folder / "VPinballX_GL64.exe"
        dx9.touch()
        gl.touch()
        self.app.choose_vpx(folder)
        self.assertEqual(self.app.vpx_executable(), dx9)
        self.assertEqual(self.app.vpx_executable(vr=True), gl)
        self.assertEqual(self.app.settings["vpx_exe"], str(dx9))   # what earlier versions read
        with patch.object(setup.vpxsetup, "vpx_version", return_value=(10, 8, 0)) as version, \
                patch.object(setup.vpxsetup, "vr_runtime", return_value=("SteamVR", "")) as runtime:
            check = self.app.check_vpx()
        version.assert_called_once_with(dx9)
        runtime.assert_called_once_with(str(folder))
        self.assertEqual(check.state, "Ready")
        self.assertEqual(self.app.vr, ("SteamVR", ""))
        self.assertIn("SteamVR", check.detail)                     # the row names what drives the headset

    def test_a_folder_without_opengl_is_desktop_only(self):
        folder = Path(self.app.data).resolve()
        (folder / "VPinballX64.exe").touch()
        self.app.choose_vpx(folder / "VPinballX64.exe")       # picking a player picks its folder
        self.assertIsNone(self.app.vpx_executable(vr=True))
        with patch.object(setup.vpxsetup, "vpx_version", return_value=(10, 8, 0)), \
                patch.object(setup.vpxsetup, "vr_runtime", return_value=("SteamVR", "")) as runtime:
            check = self.app.check_vpx()
        runtime.assert_not_called()                           # no VR player: no runtime to ask about
        self.assertEqual(check.state, "Ready")                # desktop play is still ready
        self.assert_vr_unavailable(check)

    def test_bgfx_selection_requires_its_own_vr_support_even_with_opengl_present(self):
        folder = Path(self.app.data).resolve()
        bgfx = folder / "VPinballX_BGFX64.exe"
        (folder / "VPinballX64.exe").touch()
        bgfx.touch()
        self.app.choose_vpx(bgfx)
        self.assertEqual(self.app.vpx_executable(), bgfx)
        with patch.object(setup.vpxsetup, "vpx_version", return_value=(10, 9, 0)):
            check = self.app.check_vpx()
        self.assertEqual(check.state, "Ready")
        self.assertIn("native LCD plugin requires VPX", check.detail)
        gl = folder / "VPinballX_GL64.exe"
        gl.touch()
        self.assertIsNone(self.app.vpx_executable(vr=True))

    def test_mixed_folder_preserves_the_legacy_selection_and_saves_an_explicit_switch(self):
        folder = Path(self.app.data).resolve()
        dx9, gl, bgfx = [folder / name for name in
                         ("VPinballX64.exe", "VPinballX_GL64.exe", "VPinballX_BGFX64.exe")]
        for exe in (dx9, gl, bgfx):
            exe.touch()
        self.app.settings["vpx_exe"] = str(dx9)
        self.assertEqual(self.app.vpx_executable(), dx9)
        self.app.choose_vpx(folder)
        self.assertEqual(self.app.vpx_executable(), dx9)
        self.assertEqual(self.app.vpx_executable(vr=True), gl)
        self.assertEqual(set(self.app.vpx_choices()), {dx9, gl, bgfx})
        self.app.choose_vpx(bgfx)
        restored = setup.Setup(self.app.data)
        self.assertEqual(restored.vpx_executable(), bgfx)
        self.assertEqual(restored.settings["vpx_exe"], str(bgfx))

    def assert_vr_unavailable(self, check):
        runtime, why = self.app.vr
        self.assertEqual(runtime, "")
        self.assertTrue(why)
        self.assertIn(why, check.detail)                      # the row says why

    def test_opengl_alone_serves_desktop_and_vr(self):
        folder = Path(self.app.data).resolve()
        (folder / "VPinballX_GL64.exe").touch()
        self.app.choose_vpx(folder)
        self.assertEqual(self.app.vpx_executable(), folder / "VPinballX_GL64.exe")
        self.assertEqual(self.app.vpx_executable(vr=True), folder / "VPinballX_GL64.exe")

    def test_bgfx_native_lcd_opt_in_enables_openxr_within_the_selected_version(self):
        folder = Path(self.app.data).resolve()
        bgfx = folder / "VPinballX_BGFX64.exe"
        bgfx.touch()
        gl = folder / "VPinballX_GL64.exe"
        gl.touch()
        self.app.choose_vpx(folder)
        self.assertIsNone(self.app.vpx_executable(vr=True))
        self.app.set_native_lcd(True)
        with patch.object(setup.vpxsetup, "native_lcd_installed", return_value=True), \
                patch.object(setup.vpxsetup, "vpx_file_version", return_value=setup.vpxsetup.NATIVE_LCD_MIN_BUILD), \
                patch.object(setup.vpxsetup, "openxr_runtime", return_value="SteamVR OpenXR"):
            self.assertEqual(self.app.vpx_executable(vr=True), bgfx)
            self.assertEqual(self.app.vr_status(), ("SteamVR OpenXR", ""))
        self.app.set_native_lcd(False)
        self.assertIsNone(self.app.vpx_executable(vr=True))

    def test_setup_installs_the_bundled_plugin_and_selects_openxr_for_a_newer_build(self):
        root = Path(self.app.data).resolve()
        vx = setup.vpxsetup
        bgfx = root / vx.VPX_BGFX
        bgfx.touch()
        self.app.choose_vpx(root)
        kit = root / "app" / "tools" / "spike2_emu" / "vpx"
        bundle = root / "app" / "plugins" / "spike2lcd"
        bundle.mkdir(parents=True)
        for name in vx.NATIVE_LCD_FILES:
            (bundle / name).write_text(name, encoding="ascii")
        with patch.object(vx, "HERE", str(kit)), \
                patch.object(vx.padvpx, "vpx_ini_path", return_value=str(root / "prefs" / "VPinballX.ini")), \
                patch.object(vx, "vpx_file_version", return_value=(10, 9, 0, 7091)) as version, \
                patch.object(vx, "openxr_runtime", return_value="OpenXR"):
            self.assertIn("requires VPX 10.9.0.7092 or newer", self.app.check_vpx().detail)
            self.assertFalse(vx.native_lcd_user_folder().exists())
            version.return_value = (10, 9, 0, 7093)
            self.assertIn("Native LCD ready", self.app.check_vpx().detail)
            self.assertEqual(self.app.vr_status(), ("OpenXR", ""))
            self.assertTrue(self.app.native_lcd_available())
            self.assertTrue(self.app.native_lcd_wanted())
            self.app.set_vr(True)
            self.assertEqual(self.app.vpx_executable(vr=True), bgfx)
            self.assertTrue(self.app.native_lcd_wanted())
            for name in vx.NATIVE_LCD_FILES:
                self.assertEqual((vx.native_lcd_user_folder() / name).read_text(encoding="ascii"), name)
            dll = "plugin-spike2lcd64.dll"
            (bundle / dll).write_bytes(b"updated plugin with TCP support")
            self.assertIn("Native LCD ready", self.app.check_vpx().detail)
            self.assertEqual((vx.native_lcd_user_folder() / dll).read_bytes(), b"updated plugin with TCP support")
            self.app.set_vr(False)
            self.app.set_native_lcd(False)
            self.assertFalse(setup.Setup(root).native_lcd_wanted())

    def test_any_other_file_picks_its_folders_player(self):
        folder = Path(self.app.data).resolve()
        (folder / "VPinballX64.exe").touch()
        (folder / "B2SBackglassServerEXE.exe").touch()
        self.app.choose_vpx(folder / "B2SBackglassServerEXE.exe")
        self.assertEqual(self.app.settings["vpx_dir"], str(folder))
        self.assertEqual(self.app.settings["vpx_exe"], str(folder / "VPinballX64.exe"))

    def test_choose_vpx_refuses_a_folder_without_a_player(self):
        (self.app.data / "VPinballX.exe").touch()
        with self.assertRaises(ValueError):
            self.app.choose_vpx(self.app.data)
        self.assertNotIn("vpx_dir", self.app.settings)

    def test_an_older_saved_exe_is_read_as_its_folder(self):
        folder = Path(self.app.data).resolve()
        (folder / "VPinballX64.exe").touch()
        (folder / "VPinballX_GL64.exe").touch()
        self.app.settings["vpx_exe"] = str(folder / "VPinballX64.exe")
        self.assertEqual(self.app.vpx_executable(vr=True), folder / "VPinballX_GL64.exe")

    def test_vr_runtime_follows_the_openvr_loader_beside_vpx(self):
        vx = setup.vpxsetup
        folder = Path(self.app.data)
        dll = folder / "openvr_api64.dll"
        dll.write_bytes(b"MZ ... OpenComposite ... xrCreateInstance")
        def unavailable(result):
            return result[0] == "" and bool(result[1])

        with patch.object(vx, "openxr_runtime", return_value="VirtualDesktopXR"), \
                patch.object(vx, "openvr_runtime", return_value="C:/SteamVR"):
            runtime, why = vx.vr_runtime(str(folder))
            self.assertIn("VirtualDesktopXR", runtime)
            self.assertEqual(why, "")
        with patch.object(vx, "openxr_runtime", return_value=""), \
                patch.object(vx, "openvr_runtime", return_value="C:/SteamVR"):
            self.assertTrue(unavailable(vx.vr_runtime(str(folder))))     # SteamVR is not what it loads
        dll.write_bytes(b"MZ ... OpenVR Loader DLL")
        with patch.object(vx, "openvr_runtime", return_value="C:/SteamVR"):
            self.assertEqual(vx.vr_runtime(str(folder))[1], "")
        with patch.object(vx, "openvr_runtime", return_value=""):
            self.assertTrue(unavailable(vx.vr_runtime(str(folder))))

    def test_openvr_runtime_reads_what_steamvr_registered(self):
        vx = setup.vpxsetup
        local = Path(self.app.data) / "local"
        runtime = local / "SteamVR"
        runtime.mkdir(parents=True)
        (local / "openvr").mkdir()
        (local / "openvr" / "openvrpaths.vrpath").write_text(
            '{"runtime": ["%s", "%s"]}' % ("C:/gone", str(runtime).replace("\\", "/")), encoding="utf-8")
        with patch.dict(setup.vpxsetup.os.environ, {"LOCALAPPDATA": str(local)}):
            self.assertEqual(Path(vx.openvr_runtime()), runtime)
        with patch.dict(setup.vpxsetup.os.environ, {"LOCALAPPDATA": str(local / "none")}):
            self.assertEqual(vx.openvr_runtime(), "")

    def test_the_vpx_row_says_whether_vr_can_be_played(self):
        folder = Path(self.app.data).resolve()
        (folder / "VPinballX64.exe").touch()
        self.app.choose_vpx(folder)
        with patch.object(setup.vpxsetup, "vpx_version", return_value=(10, 8, 0)):
            self.assert_vr_unavailable(self.app.check_vpx())
            (folder / "VPinballX_GL64.exe").touch()             # installed since: the next check sees it
            with patch.object(setup.vpxsetup, "vr_runtime", return_value=("SteamVR", "")):
                self.assertIn("SteamVR", self.app.check_vpx().detail)
        self.assertEqual(self.app.vr, ("SteamVR", ""))
        self.assertFalse(self.app.vr_wanted())
        self.app.set_vr(True)
        self.assertTrue(setup.Setup(self.app.data).vr_wanted())

    def test_players_are_matched_by_name_whatever_the_case(self):
        self.assertTrue(setup.vpxsetup.vpx_player("C:/VPX/vpinballx_gl64.EXE")["vr"])
        self.assertIsNone(setup.vpxsetup.vpx_player("C:/VPX/VPinballX.exe"))
        self.assertEqual(setup.vpxsetup.vpx_exe_for(""), "")

    def test_controller_probe_never_offers_to_take_over_another_installation(self):
        with patch.object(setup, "run", side_effect=[
            result(output=b'["Needs attention","PAD.Controller belongs to another installation."]'),
            result(output=b'["Missing","Register the bundled server."]'),
        ]):
            self.assertEqual(self.app.check_controller().action, "")
            self.assertEqual(self.app.check_controller().action, "register_controller")

    @unittest.skipUnless(sys.platform == "win32", "Windows registry")
    def test_controller_mutations_refuse_foreign_machine_registration(self):
        import standalone_controller as controller

        with patch.object(controller, "registration", return_value="foreign"), \
                patch.object(controller.padcontroller, "main") as change:
            with self.assertRaisesRegex(RuntimeError, "another installation"):
                controller.change("register")
            controller.change("unregister")
            change.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
class UnsavedChangesTest(unittest.TestCase):
    """The Cabinet and Settings tabs say when what they show isn't what's saved."""

    def setUp(self):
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
        window = Mock(saved_volume=Mock(return_value=80))
        window.player.vpx_arguments.return_value = "-c1 x"
        window.saved_settings = lambda: self.player.saved_settings(window)
        return window

    def settings_unsaved(self, volume, cache, arguments):
        window = self.settings_window()
        window.volume.get.side_effect = volume if isinstance(volume, Exception) else None
        window.volume.get.return_value = volume
        window.cache.get.return_value = cache
        window.vpx_arguments.get.return_value = arguments
        with patch.object(self.desktop["padlaunch"], "cache_on", return_value=True):
            self.player.check_settings(window)
        (unsaved,), _ = window.settings_unsaved.show.call_args
        return unsaved

    def test_settings_are_unsaved_only_when_one_differs_from_the_saved_value(self):
        self.assertFalse(self.settings_unsaved(80, True, "-c1 x"))
        self.assertTrue(self.settings_unsaved(50, True, "-c1 x"))
        self.assertTrue(self.settings_unsaved(80, False, "-c1 x"))
        self.assertTrue(self.settings_unsaved(80, True, ""))
        self.assertTrue(self.settings_unsaved(self.desktop["tk"].TclError(), True, "-c1 x"))

    def test_revert_puts_the_saved_settings_back(self):
        window = self.settings_window()
        with patch.object(self.desktop["padlaunch"], "cache_on", return_value=False):
            self.player.revert_settings(window)
        window.volume.set.assert_called_once_with(80)
        window.cache.set.assert_called_once_with(False)
        window.vpx_arguments.set.assert_called_once_with("-c1 x")

    def test_revert_shows_the_saved_layout_again(self):
        window = Mock()
        self.player.revert_layout(window)
        window.player.layout.assert_called_once_with(window.screens)
        window.set_screen_choices.assert_called_once_with(window.player.layout.return_value)

