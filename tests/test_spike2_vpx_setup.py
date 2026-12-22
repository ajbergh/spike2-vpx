from pathlib import Path
import runpy
import struct
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import spike2_vpx_setup as setup


def result(code=0, output=b""):
    return CompletedProcess([], code, output, b"")


def write_x64_exe(path):
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", 0x8664)
    path.write_bytes(headers)


class StandaloneSetupTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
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
            self.app.update_settings(lambda settings: settings.update(volume=75) or True)
        saved = setup.Setup(self.app.data, log_to_file=False).settings
        self.assertTrue(saved["vr"])
        self.assertEqual(saved["volume"], 75)

    def test_setup_checks_exclude_wsl_and_report_missing_native_runtime(self):
        self.assertEqual(list(setup.ROWS), ["runtime", "vpx", "controller", "dof"])
        self.assertEqual(setup.REQUIRED_ROWS, ("runtime", "vpx", "controller"))
        with patch.object(setup.native_session, "configured_runtime", return_value=None), \
                patch.object(self.app, "check_vpx", return_value=setup.Check("Missing", "Choose VPX")), \
                patch.object(self.app, "check_controller", return_value=setup.Check("Ready", "OK")), \
                patch.object(self.app, "check_dof", return_value=setup.Check("Not configured", "Optional")):
            checks = self.app.checks()
        self.assertEqual(set(checks), {"runtime", "vpx", "controller", "dof"})
        self.assertEqual(checks["runtime"].state, "Missing")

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
            self.assertEqual(self.app.checks()["runtime"].state, "Ready")
            self.assertEqual(probe.call_count, len(setup.ROWS))

    @unittest.skipUnless(sys.platform == "win32" and sys.getwindowsversion().build >= setup.MIN_WINDOWS_BUILD,
                         "Setup checks run on supported Windows builds")
    def test_dof_recheck_reuses_only_a_verified_runtime(self):
        verified = setup.Check("Ready", "Verified")
        with patch.object(self.app, "check_native_runtime", return_value=setup.Check("Ready", "Hashed")) as runtime, \
                patch.object(self.app, "check_vpx", return_value=setup.Check("Ready", "VPX")), \
                patch.object(self.app, "check_controller", return_value=setup.Check("Ready", "OK")), \
                patch.object(self.app, "check_dof", return_value=setup.Check("Ready", "DOF")) as dof:
            checks = self.app.checks(verified_runtime=verified)
            self.assertIs(checks["runtime"], verified)
            runtime.assert_not_called()
            dof.assert_called_once_with()
            for previous in (None, setup.Check("Repair needed", "Bad hash")):
                self.assertEqual(self.app.checks(verified_runtime=previous)["runtime"].detail, "Hashed")
            self.assertEqual(self.app.checks()["runtime"].detail, "Hashed")
        self.assertEqual(runtime.call_count, 3)

    def test_native_runtime_verifies_manifest_and_hashes(self):
        runtime = Path(self.app.data) / "native-engine"
        required = (
            "s2v-engine.exe", "libEGL.dll", "libGLESv2.dll", "runtime/guest/lib/hwshim.so",
            "runtime/guest/gl/libEGL.so.1", "runtime/guest/gl/libGLESv2.so.2",
        )
        files = {}
        for name in required:
            target = runtime / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(name.encode("ascii"))
            files[name] = setup.payloads.file_sha256(target)
        manifest = runtime / "manifest.json"
        manifest.write_text(setup.json.dumps({
            "unspike": "5593939cc09480655f437fb255fef1cc3a5e1734",
            "files": files,
        }), encoding="utf-8")
        with patch.object(setup.native_session, "configured_runtime", return_value=runtime):
            self.assertEqual(self.app.check_native_runtime().state, "Ready")
            (runtime / "s2v-engine.exe").write_bytes(b"modified")
            check = self.app.check_native_runtime()
            self.assertEqual(check.state, "Repair needed")
            self.assertNotIn("unspike", check.detail.lower())
            (runtime / "s2v-engine.exe").unlink()
            check = self.app.check_native_runtime()
            self.assertEqual(check.state, "Missing")
            self.assertNotIn("unspike", check.detail.lower())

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
    def test_desktop_setup_runs_automatic_steps_and_prompts_for_vpx(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        player = desktop["PlayerWindow"]
        checks = {
            "runtime": setup.Check("Ready", "Verified"),
            "vpx": setup.Check("Missing", "Choose VPX"),
            "controller": setup.Check("Missing", "", "register_controller"),
        }
        self.assertEqual(player.next_step(checks), ("controller", "register_controller"))
        checks["controller"] = setup.Check("Ready", "")
        self.assertIsNone(player.next_step(checks))
        window = Mock(checks=checks)
        player.setup_finished(window, checks)
        window.prompt_for_vpx.assert_called_once_with()

    def test_vpx_checks_the_default_bgfx_folder_and_prefers_a_saved_selection(self):
        default = self.app.data / "VisualPinbal" / setup.vpxsetup.VPX_BGFX
        path = self.app.data / setup.vpxsetup.VPX_BGFX
        default.parent.mkdir()
        write_x64_exe(default)
        write_x64_exe(path)
        with patch.object(setup, "VPX_DEFAULT_DIR", default.parent), \
                patch.object(setup.vpxsetup, "vpx_file_version", return_value=(10, 9, 0, 7122)), \
                patch.object(setup.vpxsetup, "install_native_lcd"), \
                patch.object(setup.vpxsetup, "native_lcd_installed", return_value=True), \
                patch.object(setup.vpxsetup, "openxr_runtime", return_value="OpenXR"):
            self.assertEqual(self.app.vpx_executable(), default)
            self.assertEqual(self.app.check_vpx().state, "Ready")
            self.app.choose_vpx(path)
            self.assertEqual(self.app.vpx_executable(), path.resolve())
            path.unlink()
            self.assertEqual(self.app.check_vpx().state, "Missing")
            self.assertIsNone(self.app.vpx_executable())
            write_x64_exe(path)
        with patch.object(setup.vpxsetup, "vpx_file_version", return_value=(10, 8, 0, 2051)), \
                patch.object(setup.vpxsetup, "install_native_lcd"), \
                patch.object(setup.vpxsetup, "native_lcd_installed", return_value=True), \
                patch.object(setup.vpxsetup, "openxr_runtime", return_value=""):
            self.assertEqual(self.app.check_vpx().state, "Needs attention")
        with patch.object(setup.vpxsetup, "vpx_file_version", return_value=(10, 9, 0, 7122)), \
                patch.object(setup.vpxsetup, "install_native_lcd"), \
                patch.object(setup.vpxsetup, "native_lcd_installed", return_value=True), \
                patch.object(setup.vpxsetup, "openxr_runtime", return_value=""):
            self.assertEqual(self.app.check_vpx().state, "Ready")
        self.assertEqual(self.app.settings["vpx_dir"], str(path.parent.resolve()))

    def test_vpx_switches_between_supported_players_without_installing_a_plugin_for_10_8(self):
        folder = Path(self.app.data).resolve()
        dx9, gl, bgfx = [folder / name for name in
                         ("VPinballX64.exe", "VPinballX_GL64.exe", setup.vpxsetup.VPX_BGFX)]
        for exe in (dx9, gl, bgfx):
            write_x64_exe(exe)
        builds = {dx9: (10, 8, 0, 2051), gl: (10, 8, 1, 0), bgfx: (10, 9, 0, 7122)}
        with patch.object(setup.vpxsetup, "vpx_file_version", side_effect=builds.get), \
                patch.object(setup.vpxsetup, "install_native_lcd") as install, \
                patch.object(setup.dof_migration, "discover_legacy_dof", return_value=()):
            self.app.choose_vpx(folder)
            self.assertEqual(self.app.vpx_executable(), bgfx)
            self.assertEqual(self.app.vpx_choices(), [bgfx, dx9, gl])
            self.app.set_vr(True)
            for exe in (dx9, gl):
                self.app.choose_vpx(exe)
                self.assertEqual(self.app.vpx_executable(), exe)
                self.assertEqual(self.app.check_vpx().state, "Ready")
                self.assertEqual(self.app.check_dof().state, "Not configured")
                self.assertEqual(self.app.dof_assessment.vpx_context.vpx_exe, bgfx)
                self.assertFalse(self.app.native_lcd_available())
                self.assertTrue(self.app.vr_wanted())
                self.assertEqual(self.app.vpx_executable(vr=True), gl)
            install.assert_not_called()
            self.app.choose_vpx(bgfx)
            self.assertTrue(self.app.vr_wanted())

    def test_setup_installs_the_bundled_plugin_and_selects_openxr_for_a_newer_build(self):
        root = Path(self.app.data).resolve()
        vx = setup.vpxsetup
        bgfx = root / vx.VPX_BGFX
        write_x64_exe(bgfx)
        kit = root / "app" / "tools" / "spike2_emu" / "vpx"
        bundle = root / "app" / "plugins" / "spike2lcd"
        bundle.mkdir(parents=True)
        for name in vx.NATIVE_LCD_FILES:
            (bundle / name).write_text(name, encoding="ascii")
        with patch.object(vx, "HERE", str(kit)), \
                patch.object(vx.padvpx, "vpx_ini_path", return_value=str(root / "prefs" / "VPinballX.ini")), \
                patch.object(vx, "vpx_file_version", return_value=(10, 9, 0, 7091)) as version, \
                patch.object(vx, "openxr_runtime", return_value="OpenXR"):
            with self.assertRaisesRegex(ValueError, "build 7092"):
                self.app.choose_vpx(bgfx)
            self.assertFalse(vx.native_lcd_user_folder().exists())
            version.return_value = (10, 9, 0, 7093)
            self.app.choose_vpx(bgfx)
            self.assertIn("Native LCD ready", self.app.check_vpx().detail)
            self.assertEqual(self.app.vr_status(), ("OpenXR", ""))
            self.assertTrue(self.app.native_lcd_available())
            self.assertTrue(self.app.native_lcd_wanted())
            self.app.set_vr(True)
            self.assertEqual(self.app.vpx_executable(vr=True), bgfx)
            for name in vx.NATIVE_LCD_FILES:
                self.assertEqual((vx.native_lcd_user_folder() / name).read_text(encoding="ascii"), name)
            dll = "plugin-spike2lcd64.dll"
            (bundle / dll).write_bytes(b"updated plugin with TCP support")
            self.assertIn("Native LCD ready", self.app.check_vpx().detail)
            self.assertEqual((vx.native_lcd_user_folder() / dll).read_bytes(), b"updated plugin with TCP support")

    def test_any_other_file_picks_its_folders_bgfx_player(self):
        folder = Path(self.app.data).resolve()
        bgfx = folder / setup.vpxsetup.VPX_BGFX
        write_x64_exe(bgfx)
        (folder / "B2SBackglassServerEXE.exe").touch()
        with patch.object(setup.vpxsetup, "vpx_file_version", return_value=(10, 9, 0, 7122)):
            self.app.choose_vpx(folder / "B2SBackglassServerEXE.exe")
        self.assertEqual(self.app.settings["vpx_dir"], str(folder))
        self.assertEqual(self.app.settings["vpx_exe"], str(bgfx))

    def test_choose_vpx_refuses_a_folder_without_bgfx(self):
        (self.app.data / "VPinballX.exe").touch()
        with self.assertRaises(ValueError):
            self.app.choose_vpx(self.app.data)
        self.assertNotIn("vpx_dir", self.app.settings)

    def test_controller_probe_never_offers_to_take_over_another_installation(self):
        with patch.object(setup, "run", side_effect=[
            result(output=b'["Needs attention","PAD.Controller belongs to another installation."]'),
            result(output=b'["Missing","Register the bundled server."]'),
        ]):
            self.assertEqual(self.app.check_controller().action, "")
            self.assertEqual(self.app.check_controller().action, "register_controller")

    def test_controller_registration_uses_per_user_without_elevation(self):
        with patch.object(setup, "run", return_value=result()) as run:
            self.app.controller("register")
        self.assertIn("--per-user", run.call_args.args[0])

    def test_stale_controller_signature_requires_missing_app_and_exact_server_metadata(self):
        import standalone_controller as controller

        old = Path(self.app.data) / "removed-install"
        kit = old / "tools" / "spike2_emu" / "vpx"
        server_exe = old / "python" / "pythonw.exe"
        server_script = old / "python" / "Lib" / "site-packages" / "win32com" / "server" / "localserver.py"
        server = f'"{server_exe}" "{server_script}" {controller.controller_id.CLSID}'
        description = "SPIKE 2 VPX controller for Visual Pinball"
        owner = controller.stale_registration_candidate(
            "", description, "padcontroller.PadController", str(kit), server)
        self.assertEqual(owner, old)

        (kit / "padcontroller.py").parent.mkdir(parents=True)
        (kit / "padcontroller.py").touch()
        self.assertIsNone(controller.stale_registration_candidate(
            controller.controller_id.CLSID, description, "padcontroller.PadController", str(kit), server))
        (kit / "padcontroller.py").unlink()
        self.assertIsNone(controller.stale_registration_candidate(
            "", description, "other.Controller", str(kit), server))
        self.assertIsNone(controller.stale_registration_candidate(
            "", "PAD Spike 2 emulator controller for Visual Pinball",
            "padcontroller.PadController", str(kit), server))

    def test_cleanup_removes_only_a_stale_spike_registration(self):
        import standalone_controller as controller

        class FakeRegistry:
            HKEY_CURRENT_USER = "HKCU"
            HKEY_LOCAL_MACHINE = "HKLM"
            KEY_READ = 0x20019
            KEY_WOW64_64KEY = 0x100
            KEY_WOW64_32KEY = 0x200

            class Key:
                def __init__(self, root, view, path):
                    self.root, self.view, self.path = root, view, path

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

            def __init__(self):
                self.nodes = set()
                self.values = {}

            def add(self, root, view, path, value=None):
                parts = path.split("\\")
                for index in range(1, len(parts) + 1):
                    self.nodes.add((root, view, "\\".join(parts[:index])))
                if value is not None:
                    self.values[(root, view, path)] = value

            def OpenKey(self, root, path, _reserved, access):
                view = access & (self.KEY_WOW64_64KEY | self.KEY_WOW64_32KEY)
                if (root, view, path) not in self.nodes:
                    raise FileNotFoundError(path)
                return self.Key(root, view, path)

            def QueryValueEx(self, key, _name):
                entry = (key.root, key.view, key.path)
                if entry not in self.values:
                    raise FileNotFoundError(key.path)
                return self.values[entry], 1

            def EnumKey(self, key, index):
                prefix = key.path + "\\"
                children = sorted({
                    path[len(prefix):].split("\\", 1)[0]
                    for root, view, path in self.nodes
                    if root == key.root and view == key.view and path.startswith(prefix)
                })
                if index >= len(children):
                    error = OSError("no more keys")
                    error.winerror = 259
                    raise error
                return children[index]

            def DeleteKeyEx(self, root, path, view):
                self.nodes.remove((root, view, path))
                self.values.pop((root, view, path), None)

        registry = FakeRegistry()
        view = registry.KEY_WOW64_64KEY
        clsid = controller.controller_id.CLSID
        clsid_key = rf"CLSID\{clsid}"
        old = Path(self.app.data) / "removed-install"
        kit = old / "tools" / "spike2_emu" / "vpx"
        exe = old / "python" / "pythonw.exe"
        script = old / "python" / "Lib" / "site-packages" / "win32com" / "server" / "localserver.py"
        register = registry.add
        for root in (registry.HKEY_CURRENT_USER, registry.HKEY_LOCAL_MACHINE):
            register(root, view, controller.CLASSES + rf"{controller.controller_id.PROGID}\CLSID", clsid)
            register(root, view, controller.CLASSES + clsid_key,
                     "SPIKE 2 VPX controller for Visual Pinball")
            register(root, view, controller.CLASSES + clsid_key + r"\PythonCOM", "padcontroller.PadController")
            register(root, view, controller.CLASSES + clsid_key + r"\PythonCOMPath", str(kit))
            register(root, view, controller.CLASSES + clsid_key + r"\LocalServer32",
                     f'"{exe}" "{script}" {clsid}')
            register(root, view, controller.CLASSES + clsid_key + r"\Debugging")
        user = registry.HKEY_CURRENT_USER
        register(user, view, controller.CLASSES + r"PAD.Controller\CLSID", "{unrelated}")
        with patch.dict(sys.modules, {"winreg": registry}), \
                patch.object(controller, "ctypes_admin", return_value=True):
            controller.cleanup_stale_controller_registrations()

        for root in (registry.HKEY_CURRENT_USER, registry.HKEY_LOCAL_MACHINE):
            self.assertNotIn((root, view, controller.CLASSES + clsid_key), registry.nodes)
            self.assertNotIn((root, view, controller.CLASSES + controller.controller_id.PROGID), registry.nodes)
        self.assertIn((user, view, controller.CLASSES + r"PAD.Controller\CLSID"), registry.nodes)

    def test_cleanup_leaves_live_spike_registration_untouched(self):
        import standalone_controller as controller

        class FakeRegistry:
            HKEY_CURRENT_USER = "HKCU"
            HKEY_LOCAL_MACHINE = "HKLM"
            KEY_READ = 0x20019
            KEY_WOW64_64KEY = 0x100
            KEY_WOW64_32KEY = 0x200

            class Key:
                def __init__(self, root, view, path):
                    self.root, self.view, self.path = root, view, path

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

            def __init__(self):
                self.nodes = set()
                self.values = {}

            def add(self, root, view, path, value=None):
                parts = path.split("\\")
                for index in range(1, len(parts) + 1):
                    self.nodes.add((root, view, "\\".join(parts[:index])))
                if value is not None:
                    self.values[(root, view, path)] = value

            def OpenKey(self, root, path, _reserved, access):
                view = access & (self.KEY_WOW64_64KEY | self.KEY_WOW64_32KEY)
                if (root, view, path) not in self.nodes:
                    raise FileNotFoundError(path)
                return self.Key(root, view, path)

            def QueryValueEx(self, key, _name):
                entry = (key.root, key.view, key.path)
                if entry not in self.values:
                    raise FileNotFoundError(key.path)
                return self.values[entry], 1

        registry = FakeRegistry()
        view = registry.KEY_WOW64_64KEY
        clsid = controller.controller_id.CLSID
        clsid_key = rf"CLSID\{clsid}"
        live = Path(self.app.data) / "Previous SPIKE2 VPX"
        kit = live / "tools" / "spike2_emu" / "vpx"
        exe = live / "python" / "pythonw.exe"
        script = live / "python" / "Lib" / "site-packages" / "win32com" / "server" / "localserver.py"
        (kit).mkdir(parents=True)
        (kit / "padcontroller.py").touch()
        (live / "Spike2Vpx.pyw").touch()
        exe.parent.mkdir(parents=True)
        exe.touch()
        script.parent.mkdir(parents=True)
        script.touch()

        user = registry.HKEY_CURRENT_USER
        registry.add(user, view, controller.CLASSES + rf"{controller.controller_id.PROGID}\CLSID", clsid)
        registry.add(user, registry.KEY_WOW64_32KEY,
                     controller.CLASSES + rf"{controller.controller_id.PROGID}\CLSID", clsid)
        registry.add(user, view, controller.CLASSES + clsid_key, "SPIKE 2 VPX controller for Visual Pinball")
        registry.add(user, view, controller.CLASSES + clsid_key + r"\PythonCOM", "padcontroller.PadController")
        registry.add(user, view, controller.CLASSES + clsid_key + r"\PythonCOMPath", str(kit))
        short_app = live.with_name("PREVIO~1")
        short_exe = short_app / "python" / "pythonw.exe"
        short_script = short_app / "python" / "Lib" / "site-packages" / "win32com" / "server" / "localserver.py"
        registry.add(user, view, controller.CLASSES + clsid_key + r"\LocalServer32",
                     f'{short_exe} "{short_script}" {clsid}')

        with patch.dict(sys.modules, {"winreg": registry}):
            stale, unrecognized = controller.stale_controller_registrations()
            self.assertEqual((stale, unrecognized), ([], False))
            controller.cleanup_stale_controller_registrations()
        self.assertIn((user, view, controller.CLASSES + clsid_key), registry.nodes)

        registry.add(user, view, controller.CLASSES + clsid_key + r"\PythonCOM", "other.Controller")
        with patch.dict(sys.modules, {"winreg": registry}):
            with self.assertRaisesRegex(RuntimeError, "could not be verified"):
                controller.cleanup_stale_controller_registrations()

    @unittest.skipUnless(sys.platform == "win32", "Windows registry")
    def test_orphaned_stale_controller_is_reported_as_repairable(self):
        import standalone_controller as controller

        with patch.object(controller.padcontroller, "pythoncom", Mock()), \
                patch.object(controller, "registration", return_value="foreign"), \
                patch.object(controller, "stale_controller_registrations",
                             return_value=([("HKCU", 1, 2)], False)), \
                patch.object(controller, "replacement_candidate", return_value=None):
            check = controller.check()
        self.assertEqual(check[0], "Missing")
        self.assertIn("Set up can clean it up", check[1])

    def test_controller_repair_checks_activation_after_replacing_verified_install(self):
        old = str(self.app.data / "Previous Install")
        probe = result(output=setup.json.dumps(
            ["Needs attention", "Controller files are missing.", ["repair", old]]).encode())
        with patch.object(setup, "run", return_value=probe):
            check = self.app.check_controller()
        self.assertEqual((check.action, check.controller_install), ("repair_controller", old))

        ready = {"controller": setup.Check("Ready", "Activated")}
        with patch.object(setup, "run", return_value=result()) as run, \
                patch.object(self.app, "checks", return_value=ready) as verify:
            self.assertEqual(self.app.repair("controller", check.action, controller_install=old), ready)
        self.assertEqual(run.call_args.args[0][-4:], [str(self.app.controller_log), "repair", old, "--per-user"])
        verify.assert_called_once_with()

    @unittest.skipUnless(sys.platform == "win32", "Windows desktop setup")
    def test_switch_controller_requires_confirmation_for_the_displayed_install(self):
        desktop = runpy.run_path(str(setup.APP / "Spike2Vpx.pyw"))
        player = desktop["PlayerWindow"]
        old = str(self.app.data / "Previous Install")
        checks = {"controller": setup.Check("Needs attention", "", "switch_controller", old)}
        self.assertIsNone(player.next_step(checks))
        window = Mock(checks=checks, setup=self.app)
        window.with_library_snapshot.side_effect = lambda work: work
        with patch.object(desktop["messagebox"], "askyesno", side_effect=[False, True]) as confirm, \
                patch.object(self.app, "repair") as repair:
            player.fix_setup_item(window, "controller")
            window.start.assert_not_called()
            player.fix_setup_item(window, "controller")
            self.assertIn(old, confirm.call_args.args[1])
            window.start.call_args.args[0]()
        repair.assert_called_once_with("controller", "switch_controller", progress=window.report_activity,
                                       controller_install=old)

    @unittest.skipUnless(sys.platform == "win32", "Windows registry")
    def test_controller_replacement_requires_matching_per_user_identity_and_paths(self):
        import standalone_controller as controller
        import winreg

        old = self.app.data / "Previous Install"
        kit = old / "tools" / "spike2_emu" / "vpx"
        exe = old / "python" / "pythonw.exe"
        clsid = controller.controller_id.CLSID
        keys = {
            r"Spike2Vpx.Controller\CLSID": clsid,
            rf"CLSID\{clsid}\PythonCOM": "padcontroller.PadController",
            rf"CLSID\{clsid}\PythonCOMPath": str(kit),
            rf"CLSID\{clsid}\LocalServer32": f'"{exe}" "localserver.py" {clsid}',
        }

        def user_value(root, key):
            self.assertEqual(root, winreg.HKEY_CURRENT_USER)
            try:
                return keys[key.removeprefix(controller.CLASSES)]
            except KeyError as exc:
                raise FileNotFoundError(key) from exc

        with patch.object(winreg, "QueryValue", side_effect=user_value), \
                patch.object(winreg, "OpenKey", side_effect=FileNotFoundError) as machine:
            self.assertEqual(controller.replacement_candidate(), ("repair", old))
            kit.mkdir(parents=True)
            exe.parent.mkdir()
            exe.touch()
            (kit / "padcontroller.py").touch()
            self.assertEqual(controller.replacement_candidate(), ("switch", old))

            machine.side_effect = None
            self.assertIsNone(controller.replacement_candidate())
            machine.side_effect = FileNotFoundError
            keys[rf"CLSID\{clsid}\LocalServer32"] = str(self.app.data / "elsewhere" / "pythonw.exe")
            self.assertIsNone(controller.replacement_candidate())
            keys[rf"CLSID\{clsid}\LocalServer32"] = str(exe)
            keys[rf"CLSID\{clsid}\PythonCOM"] = "other.Controller"
            self.assertIsNone(controller.replacement_candidate())

    @unittest.skipUnless(sys.platform == "win32", "Windows registry")
    def test_controller_replacement_revalidates_owner_and_requires_live_switch(self):
        import ctypes
        import standalone_controller as controller
        import winreg

        old = self.app.data / "Previous Install"
        with patch.object(controller, "registration", side_effect=["foreign", "absent"] * 3), \
                patch.object(controller, "replacement_candidate", return_value=("switch", old)), \
                patch.object(winreg, "CreateKeyEx") as registry, \
                patch.object(ctypes, "WinDLL") as dll, patch.object(controller.padcontroller, "main") as change:
            for request in (("repair", old), ("switch", old.with_name("Another Install"))):
                with self.assertRaises(controller.RegistrationChanged):
                    controller.change_user("register", replacement=request)
            change.assert_not_called()
            registry.assert_not_called()
            registry.return_value.__enter__.return_value = 123
            dll.return_value.RegOverridePredefKey.return_value = 0
            controller.change_user("register", replacement=("switch", old))
        change.assert_called_once_with(["--register"])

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

    def settings_unsaved(self, volume, arguments):
        window = self.settings_window()
        window.volume.get.side_effect = volume if isinstance(volume, Exception) else None
        window.volume.get.return_value = volume
        window.vpx_arguments.get.return_value = arguments
        self.player.check_settings(window)
        (unsaved,), _ = window.settings_unsaved.show.call_args
        return unsaved

    def test_settings_are_unsaved_only_when_one_differs_from_the_saved_value(self):
        self.assertFalse(self.settings_unsaved(80, "-c1 x"))
        self.assertTrue(self.settings_unsaved(50, "-c1 x"))
        self.assertTrue(self.settings_unsaved(80, ""))
        self.assertTrue(self.settings_unsaved(self.desktop["tk"].TclError(), "-c1 x"))

    def test_revert_puts_the_saved_settings_back(self):
        window = self.settings_window()
        self.player.revert_settings(window)
        window.volume.set.assert_called_once_with(80)
        window.vpx_arguments.set.assert_called_once_with("-c1 x")

    def test_unspike_audio_output_saves_endpoint_and_can_restore_default(self):
        from tkinter import ttk

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        setting = self.desktop["native_session"].AUDIO_OUTPUT_SETTING
        outputs = {"device-1": "Speakers", "device-2": "Speakers"}
        with TemporaryDirectory() as folder:
            app = setup.Setup(folder, log_to_file=False)
            window = Mock(root=root, setup=app)

            def save_output(index):
                self.player._audio_output_dialog(window, outputs)
                dialog, = root.winfo_children()
                body, = dialog.winfo_children()
                selection = next(w for w in body.winfo_children() if isinstance(w, ttk.Combobox))
                save = next(w for w in body.winfo_children()[-1].winfo_children()
                            if isinstance(w, ttk.Button) and w.cget("text") == "Save output")
                selection.current(index)
                save.invoke()

            save_output(2)
            self.assertEqual(app._read_settings()[setting], "device-2")
            save_output(0)
            self.assertNotIn(setting, app._read_settings())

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
                patch.object(self.desktop["padisplay"], "monitors", return_value=[screen]):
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

    def test_supported_tables_map_button_imports_without_a_selected_game(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            app = setup.Setup(folder, log_to_file=False)
            window = self.player(root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.open_tab(window.tables_page)
            self.assertIs(window.map_button.master.master, window.tables_page)
            self.assertEqual(window.map_button.cget("text"), "Import Map")
            self.assertIsNone(window.game)
            source = Path(folder) / "map.json"
            source.write_text('{"title":"custom_table","game":"mando_le","table":{"name":"Custom Table 1.0"}}',
                              encoding="utf-8")
            self.assertTrue(window.map_button.instate(["!disabled"]))
            window.table_filter.set("hide this row")
            with patch.object(self.desktop["filedialog"], "askopenfilename",
                              return_value=str(source)) as choose, \
                    patch.object(window, "start", side_effect=lambda work, done, _: done(work())):
                window.map_button.invoke()
            choose.assert_called_once()
            self.assertEqual(choose.call_args.kwargs["filetypes"], [("Table map", "*.json")])
            rows = [window.catalog.item(row, "values") for row in window.catalog.get_children()]
            self.assertIn(("Mando LE", "Custom Table 1.0", "Untested", "Untested", "Untested",
                           "Stern SPIKE 2", "Mando LE", "Imported map"), rows)
            self.assertEqual(window.summary.cget("text"), "Map imported into Supported Tables.")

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
            self.assertGreaterEqual(list(headings(root)).count(expected), 2)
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
            game = Game("deadpool_le", str(Path(folder) / "card.raw"), preferred_engine="vpmu",
                        vpmu_table=str(table))
            plan = add_table.Review(game, table, add_table.READY, "dpool_116h", "Checked", (), None)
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
                with patch("spike2_vpx.dif_page.webbrowser.open") as browser:
                    wizard.discord.invoke()
                    window.dif.discord.invoke()
                    self.assertEqual(browser.call_count, 2)
                    browser.assert_called_with("https://discord.gg/7p3n6wugn")
                suggestion = (Path(folder) / "test.shadow.json", "Demo")
                def offer(work, done, heading, failed):
                    failed(add_table.MapAvailable(suggestion))
                with patch.object(window, "start", side_effect=offer), \
                        patch.object(add_table_ui.messagebox, "askokcancel", side_effect=[False, True]), \
                        patch.object(wizard, "check") as retry:
                    wizard.run(None, None, "")
                    retry.assert_not_called()
                    wizard.run(None, None, "")
                    retry.assert_called_once_with(bundled=suggestion)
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

    def test_test_play_confirms_switch_only_on_success_and_can_switch_back(self):
        from dataclasses import replace
        from spike2_vpx.player import Game

        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            image, old, new = [Path(folder) / name for name in ("game.raw", "old.vpx", "new.vpx")]
            for path in (image, old, new):
                path.touch()
            game = Game("deadpool_le", str(image), table=str(old))
            trial = replace(game, preferred_engine="vpmu", vpmu_table=str(new))
            window.player.save(game)
            window.reload_library(game)
            with patch.object(window, "start", side_effect=lambda work, done, *_: done(work())), \
                    patch.object(window.player, "preflight", return_value=[]), \
                    patch.object(window.player, "vpmu_display_plan", return_value=()), \
                    patch.object(window.player, "play", side_effect=[1, 0, 0]), \
                    patch.object(window, "_recent_log_attention", return_value=""), \
                    patch.object(self.desktop["messagebox"], "askyesno", side_effect=[False, True]) as confirm:
                window.play(trial=trial)
                confirm.assert_not_called()
                window.play(trial=trial)
                self.assertEqual(window.player.library(), [game])
                window.play(trial=trial)
                self.assertEqual(window.player.library(), [trial])
                window.switch_back.invoke()
                self.assertEqual(window.game.active_table, str(old))
                self.assertEqual(window.game.vpmu_table, str(new))

    def test_vpmu_launch_confirms_replacing_display_files(self):
        from spike2_vpx.player import Game
        from spike2_vpx.vpmu_display import Change

        game = Game("deadpool_le", "card.zip", preferred_engine="vpmu", vpmu_table="table.vpx")
        window = Mock(game=game)
        window.player.preflight.return_value = []
        window.player.vpmu_display_plan.return_value = (Change(Path("table.ini"), b"custom", b"new"),)
        with patch.object(self.desktop["messagebox"], "askokcancel", return_value=False) as confirm:
            self.player.play(window)
        self.assertIn("table.ini", confirm.call_args.args[1])
        self.assertIn("not be retained", confirm.call_args.args[1])
        window.start.assert_not_called()

    def test_supported_tables_filters_platforms_and_separates_roms_from_maps(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            window = self.player(root, setup.Setup(folder, log_to_file=False))
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            window.filter_supported_tables()
            tree = window.catalog
            self.assertEqual({tree.set(i, "platform") for i in tree.get_children()},
                             set(window.table_platform["values"][1:]))
            window.table_platform.set("Chicago Gaming")
            window.table_filter.set("pulpf_102")
            rom = next(i for i in tree.get_children() if tree.set(i, "identifier") == "pulpf_102")
            self.assertEqual(tree.set(rom, "support"), "VPMU plugin")
            tree.selection_set(rom)
            window.show_supported_table()
            self.assertIn("Pulp Fiction", window.catalog_detail.cget("text"))
            window.table_support.set("Paired VPMU sets")
            window.filter_supported_tables()
            self.assertFalse(tree.get_children())
            window.table_support.set("Missing requirements")
            window.filter_supported_tables()
            self.assertEqual(tree.get_children(), (rom,))
            tree.selection_set(rom)
            window.show_supported_table()
            with patch.object(self.desktop["add_table_ui"], "Wizard") as launch:
                window.catalog_add.invoke()
                launch.assert_called_once_with(window, expected="pulpf_102", convert=False)
            self.assertTrue(window.table_test_buttons["working"].instate(["disabled"]))
            window.table_platform.set("Stern SPIKE 1")
            window.table_filter.set("gbust_117h")
            self.assertFalse(tree.get_children())
            window.table_support.set("ROM builder only")
            window.filter_supported_tables()
            self.assertIn("ROM builder only", [tree.set(i, "support") for i in tree.get_children()])
            tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "identifier") == "gbust_117h"))
            window.show_supported_table()
            self.assertTrue(window.catalog_add.instate(["disabled"]))
            window.compat_view.set(True)
            window.table_filter.set("")
            self.assertEqual(set(tree.get_children()), {row.map_key for row in window.table_rows})
            self.assertTrue(window.table_support.instate(["disabled"]))
            window.compat_view.set(False)
            window.filter_supported_tables()
            self.assertEqual(window.table_support.get(), "ROM builder only")
            self.assertTrue(window.table_support.instate(["readonly"]))

    def test_supported_tables_records_replaces_and_clears_a_local_result(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            app = setup.Setup(folder, log_to_file=False)
            exe = Path(folder) / "VPinballX64.exe"
            write_x64_exe(exe)
            with patch.object(setup.vpxsetup, "vpx_file_version", return_value=(10, 8, 0, 2051)) as version:
                window = self.player(root, app)
                self.addCleanup(window.preview_executor.shutdown, wait=False)
                window.open_tab(window.tables_page)
                self.assertTrue(window.table_test_buttons["working"].instate(["disabled"]))
                app.choose_vpx(exe)
                window.filter_supported_tables()
                row = next(row for row in window.table_rows if row.map_id == "godzilla_le")
                window.catalog.selection_set(row.map_key)
                window.show_supported_table()
                self.assertTrue(window.table_test_buttons["working"].instate(["!disabled"]))
                self.assertIn("VPX 10.8.0.2051 DirectX 9", window.table_test_label.cget("text"))

                window.table_test_buttons["working"].invoke()
                self.assertEqual(window.catalog.selection(), (row.map_key,))
                self.assertEqual(window.catalog.set(row.map_key, "10.8-dx9"), "Working")
                window.table_test_buttons["not_working"].invoke()
                self.assertEqual(window.catalog.set(row.map_key, "10.8-dx9"), "Not working")

                version.return_value = (10, 8, 1, 2083)
                window.filter_supported_tables()
                self.assertEqual(window.catalog.set(row.map_key, "10.8-dx9"), "Untested")
                self.assertTrue(window.table_test_buttons[None].instate(["disabled"]))
                version.return_value = (10, 8, 0, 2051)
                window.filter_supported_tables()
                self.assertEqual(window.catalog.set(row.map_key, "10.8-dx9"), "Not working")
                window.table_test_buttons[None].invoke()
                self.assertEqual(window.catalog.set(row.map_key, "10.8-dx9"), "Untested")
                self.assertNotIn("table_test_results", app.settings)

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
            with patch.object(self.desktop["Player"], "prune_table_cache") as prune:
                window = self.player(root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            prune.assert_not_called()  # the first setup check prunes, off the UI thread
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

            app.settings["games"][0]["table"] = str(Path(folder) / "pad.vpx")
            window.library_filter.set("Review UnSpike conversions")
            window.reload_library()
            self.assertEqual(len(window.card_buttons), 1)
            self.assertEqual(window.game.title, "godzilla_le")
            self.assertIn("Locate the original VPX", window.card_buttons[0][1].cget("text"))
            self.assertIn("Convert to VPMU", window.patch_button.cget("text"))

    def test_game_card_status_names_selected_ready_engine(self):
        from dataclasses import replace
        from spike2_vpx.player import Game

        native = Game("deadpool_le", "card.raw", table="native.vpx", vpmu_table="vpmu.vpx")
        vpmu = replace(native, preferred_engine="vpmu")
        window = Mock(busy=False, vpmu_player_ready=True)
        window.file_present.return_value = True
        window.engine_ready.return_value = True
        window.ready.return_value = True
        window.availability.issues = {}
        self.assertEqual(self.player.library_status(window, native), "Ready with UnSpike")
        self.assertEqual(self.player.library_status(window, vpmu), "Ready with VPMU")
        window.availability.issues[vpmu] = "Missing script"
        self.assertEqual(self.player.library_status(window, vpmu), "Check VPMU setup")
        window.file_present.side_effect = lambda path: path != "vpmu.vpx"
        self.assertEqual(self.player.library_status(window, vpmu), "Needs table")

    def test_first_check_offers_raw_upgrade_once_and_allows_deferral(self):
        root = self.desktop["tk"].Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder, patch.object(self.player, "check_again"):
            app = setup.Setup(folder, log_to_file=False)
            image = Path(folder) / "old.raw"
            image.write_bytes(b"original")
            app.settings["games"] = [{"title": "godzilla_le", "image": str(image)}]
            app.save()
            window = self.player(root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            checks = {"vpx": setup.Check("Ready", "")}
            with patch.object(self.desktop["batch_ui"], "Dialog") as wizard:
                for _ in range(2):
                    window.show_checks(window.with_library_snapshot(lambda: checks)())
                    root.update_idletasks()
                wizard.assert_called_once()
                entries = wizard.call_args.kwargs["upgrade"]
                self.assertEqual([r.source for r in entries], [image])
            dialog = self.desktop["batch_ui"].Dialog(window, upgrade=entries)
            self.assertEqual(dialog.buttons["Close"].cget("text"), "Ask later")
            with patch.object(window.player, "import_home", side_effect=ValueError("Configure VPX 10.9")), \
                    patch.object(self.desktop["messagebox"], "showerror") as error:
                dialog.buttons["Share ROMs"].invoke()
                error.assert_called_once()
            dialog.buttons["Close"].invoke()
            self.assertEqual(app._read_settings()["games"][0]["image"], str(image))
            self.assertNotIn("keep_raw_cards", app.settings)
            self.assertEqual(image.read_bytes(), b"original")

    def test_first_check_prunes_the_table_cache_once_in_its_worker(self):
        window = Mock(prune_pending=True)
        window.player.library.return_value = []
        work = self.player.with_library_snapshot(window, lambda: "checked")
        self.assertEqual(work(), "checked")
        self.assertEqual(work(), "checked")
        window.player.prune_table_cache.assert_called_once_with()
        self.assertFalse(window.prune_pending)

    def test_native_ui_omits_wsl_controls_and_uses_in_table_lcd_mode(self):
        tk = self.desktop["tk"]
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            if "init.tcl" in str(exc) or "Tcl wasn't installed properly" in str(exc):
                self.skipTest(f"Tcl/Tk is unavailable on this runner: {exc}")
            raise
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder:
            app = setup.Setup(folder, log_to_file=False)
            with patch.object(self.desktop["PlayerWindow"], "check_again"):
                window = self.desktop["PlayerWindow"](root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)
            self.assertEqual(list(window.labels), ["runtime", "vpx", "controller", "dof"])
            self.assertFalse(hasattr(window, "cache"))
            self.assertFalse(hasattr(window, "native_lcd_check"))
            window.lcd_mode.set(self.desktop["LCD_IN_TABLE_MODE"])
            window.check_layout()
            self.assertEqual(window.cabinet_hint.cget("text"),
                             "VPX will render the Stern LCD inside the table.")
            report = self.desktop["support"].report(app, app.checks())
            self.assertIn("Runtime: Windows-native", report)
            self.assertNotIn("Runtime package version", report)

    def test_settings_diagnostics_cache_clear_and_glider_details(self):
        tk = self.desktop["tk"]
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            if "init.tcl" in str(exc) or "Tcl wasn't installed properly" in str(exc):
                self.skipTest(f"Tcl/Tk is unavailable on this runner: {exc}")
            raise
        root.withdraw()
        self.addCleanup(root.destroy)
        with TemporaryDirectory() as folder:
            app = setup.Setup(folder, log_to_file=False)
            with patch.object(self.desktop["PlayerWindow"], "check_again"):
                window = self.desktop["PlayerWindow"](root, app)
            self.addCleanup(window.preview_executor.shutdown, wait=False)

            window.hardware_video_var.set(False)
            window.toggle_hardware_video()
            window.perf_log_var.set(True)
            window.toggle_perf_log()
            self.assertFalse(app.hardware_video_enabled())
            self.assertTrue(app.perf_log_enabled())

            # Glider row shows builds_on guidance in Supported Tables. The catalog fills
            # from the event loop after a background load; no mainloop runs here.
            window.filter_supported_tables()
            glider = next(row for row in window.table_rows if row.map_id == "turtles_le_glider")
            window.catalog.selection_set(glider.map_key)
            window.show_supported_table()
            self.assertIn("Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx",
                          window.catalog_detail.cget("text"))

            # Cache summary and Clear table cache action.
            scope = Path(folder) / "native-tables" / ("a" * 24)
            scope.mkdir(parents=True)
            (scope / "desktop-test.vpx").write_bytes(b"cached")
            window.refresh_cache_summary()
            self.assertIn("1 table", window.cache_summary.cget("text"))
            window.clear_table_cache()
            self.assertEqual(window.cache_summary.cget("text"), "Prepared table cache: empty")
            self.assertFalse(scope.exists())

            # Check last log and Perf report dialogs inspect logs/native.
            native_logs = Path(folder) / "logs" / "native"
            native_logs.mkdir(parents=True)
            (native_logs / "run.log").write_text("[video] decoder: software (no D3D11 video device)\n",
                                                 encoding="utf-8")
            (native_logs / "run.jsonl").write_text(
                '{"hdr":1,"version":"1.0.0","jit":"vita3k","game":"godzilla_le","cpu":"CPU","ncpu":8,"ram_mb":16384,"wall":1000}\n'
                '{"t":2,"wall":3000,"fps":60.0,"ft":{"avg":16.6,"p50":16.6,"p95":17.0,"max":18.0},"hitch":[],"wait":0.1,"ring_kb":50,"ring_kb_max":60,"cmds":20,"cpu":1.0,"priv_mb":200,"ws_mb":220,"pf":5,"rd_mb":0.1,"wr_mb":0.0,"sys_busy":0.1,"avail_mb":10000,"ctr":{"inval":0,"inval_kb":0,"thr_new":0,"thr_reuse":0,"zero_mb":0,"mmap_mb":0,"view_mb":0},"thr":[["guest main",100.0,1]],"sysn":10,"sys":[["futex",5,1.0]]}\n',
                encoding="utf-8",
            )
            shown = []
            with patch.object(window, "_show_text_dialog", side_effect=lambda *a: shown.append(a)):
                window.check_last_log()
                window.show_perf_report()
            self.assertEqual(len(shown), 2)
            self.assertIn("no D3D11 video device", shown[0][2])
            self.assertIn("godzilla_le", shown[1][2])

