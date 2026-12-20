"""Windows-native VPX launch preparation and settings."""

from contextlib import ExitStack
from pathlib import Path
import subprocess
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"))
import padvpx  # noqa: E402
import play_spike2 as play  # noqa: E402


def test_deep_vpx_directory_supports_vpmu_selection_and_table_reading(tmp_path, monkeypatch):
    pytest.importorskip("olefile")
    import cfbwrite
    import vpxfile
    from spike2_vpx import vpmu

    script = 'Const cGameName = "demo_100"\r\nLoadVPM "03000000", "spike2.vbs", 3.61\r\n'
    code = script.encode()
    data = vpxfile.biff_record("CODE", struct.pack("<I", len(code)) + code)
    data += vpxfile.biff_record("ENDB", b"")
    streams = {("GameStg", "Version"): struct.pack("<I", 1080), ("GameStg", "GameData"): data}
    streams.update({("GameStg", f"GameItem{i}"): b"item" for i in range(1200)})
    table = tmp_path / "deep.vpx"
    cfbwrite.write(str(table), streams)

    content = bytearray(table.read_bytes())
    directory = (struct.unpack_from("<I", content, 48)[0] + 1) * cfbwrite.SECTOR
    count = len(streams)
    struct.pack_into("<I", content, directory + 128 + 76, 2)
    for sid in range(2, count + 2):
        entry = directory + sid * 128
        struct.pack_into("<II", content, entry + 68, cfbwrite.NOSTREAM,
                         sid + 1 if sid < count + 1 else cfbwrite.NOSTREAM)
    table.write_bytes(content)
    before = table.read_bytes()

    rom = vpmu.RomSet("demo_100", "demo", "1.00", {})
    monkeypatch.setattr(vpmu, "catalog", lambda: {rom.name: rom})
    assert vpmu.table_set(table, "demo", rom.name) == rom
    parsed = vpxfile.VpxTable(str(table))
    try:
        assert parsed.script() == script
        assert len(parsed.items) == 1200
    finally:
        parsed.ole.close()
    assert table.read_bytes() == before


def test_vr_capture_fits_on_assigned_monitor_left_of_primary(tmp_path, monkeypatch):
    display = play.vpx_lcd.padisplay
    monkeypatch.setattr(display, "load", lambda _: {"mode": "region", "monitor": 2})
    monkeypatch.setattr(display, "monitors", lambda: [
        dict(n=1, x=0, y=0, w=1920, h=1080, primary=True),
        dict(n=2, x=-800, y=-100, w=800, h=480),
    ])
    x, y, right, bottom = play.vpx_lcd.vr_target(tmp_path)
    assert -800 < x < right < 0
    assert -100 < y < bottom < 380
    assert x + right == -800 and y + bottom == 280


def test_staged_beatles_script_passes_the_player_handle_with_legacy_dof(tmp_path, monkeypatch):
    original = tmp_path / "The Beatles.vbs"
    script = ("Sub Table1_Init\r\n"
              "    Controller.Run ' start the controller\r\n"
              "End Sub\r\n"
              "'==== PAD: the Spike 2 emulator drives this table (patch_beatles.py)\r\n")
    original.write_bytes(script.encode("utf-8-sig"))
    stage = tmp_path / "stage"
    stage.mkdir()
    table = stage / "The Beatles.vpx"
    staged_script = table.with_suffix(".vbs")
    staged_script.write_bytes(original.read_bytes())

    def unexpected_embed(_):
        raise AssertionError("The active VPX sidecar must take precedence")

    monkeypatch.setattr(play, "embedded_script", unexpected_embed)
    play._stage_native_dof_scripts(table, use_native=False)

    assert staged_script.read_bytes() == script.replace(
        "Controller.Run ", "Controller.Run GetPlayerHWnd ").encode("utf-8-sig")
    assert original.read_bytes() == script.encode("utf-8-sig")


class ResolveVpxTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows launcher")
    def test_missing_runtime_fails_before_preparing_or_opening_a_table(self):
        argv = ["play_spike2", "--table", "Table.vpx"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stderr") as stderr, \
                patch("native_session.configured_runtime", return_value=None), \
                patch.object(play, "prepare_launch_table") as prepare:
            self.assertEqual(play.main(), 1)
            prepare.assert_not_called()
        self.assertTrue(any("Windows-native SPIKE 2 runtime is not configured" in str(call)
                            for call in stderr.write.call_args_list))

    def test_controller_requires_native_runtime_without_an_active_session(self):
        bridge = play.padcontroller.Bridge()
        with patch.object(bridge, "_find_player"), \
                patch("native_rig.NativeRig.discover", return_value=None), \
                patch("native_session.configured_runtime", return_value=None), \
                self.assertRaisesRegex(RuntimeError, "Windows-native SPIKE 2 runtime"):
            bridge.run()
        self.assertFalse(bridge.running)

    def test_importing_the_native_launcher_does_not_query_wsl(self):
        launcher_dir = Path(play.__file__).resolve().parent
        code = """
import sys
from unittest.mock import patch

sys.path[:0] = sys.argv[1:]
import padpath
with patch.object(padpath, '_wsl', side_effect=AssertionError('WSL probe during native import')):
    import play_spike2
    import native_session
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, str(launcher_dir), str(launcher_dir.parent)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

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

    @unittest.skipUnless(sys.platform == "win32", "Windows launcher")
    def test_standalone_launcher_forwards_perf_log_and_software_video(self):
        import native_session
        import vpxsetup

        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / "Table.vpx"
            table.touch()
            dx9 = root / "VPinballX64.exe"
            dx9.touch()
            card = root / "card.raw"
            card.touch()
            seen = {}

            def fake_launch(title, card_arg, *, runtime=None, hardware_video=True, perf_log=False, **_kw):
                seen.update(title=title, card=card_arg, runtime=runtime,
                            hardware_video=hardware_video, perf_log=perf_log)
                return SimpleNamespace()

            argv = ["play_spike2", "--table", str(table), "--card", str(card),
                    "--vpx-exe", str(dx9), "--native-runtime", str(root),
                    "--perf-log", "--software-video"]
            with patch.object(sys, "argv", argv), \
                    patch.object(play, "embedded_script", return_value=""), \
                    patch.object(play, "read_title", return_value="godzilla_le"), \
                    patch.object(play.padlaunch, "table_map", return_value={"platform": "spike2", "table": {}}), \
                    patch.object(vpxsetup, "vpx_file_version", return_value=(10, 8, 0, 2051)), \
                    patch.object(vpxsetup, "_is_amd64_pe", return_value=True), \
                    patch.object(vpxsetup, "vpx_is_bgfx", return_value=False), \
                    patch.object(play, "prune_table_cache"), \
                    patch.object(play, "prepare_launch_table", return_value=(table, [])), \
                    patch.object(native_session, "NativeLaunch", side_effect=fake_launch), \
                    patch.object(play, "play_native", return_value=0):
                self.assertEqual(play.main(), 0)
            self.assertEqual(seen, {"title": "godzilla_le", "card": card, "runtime": root,
                                    "hardware_video": False, "perf_log": True})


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
                with ExitStack() as cleanup:
                    staged, _ = play.prepare_launch_table(
                        cleanup, table, "script", "godzilla_le", True, False, cache_dir=cache, stage_table=True)
                    self.assertEqual(configure.call_count, 2)
                    self.assertEqual(configure.call_args.args[0], str(staged))
                    self.assertEqual(configure.call_args.kwargs, {"native": False, "vr": True})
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
            b2s_settings = root / "B2STableSettings.xml"
            b2s_settings.write_bytes(b"<B2STableSettings><ArePluginsOn>1</ArePluginsOn></B2STableSettings>")
            (root / "music").mkdir()
            (root / "music" / "theme.ogg").write_bytes(b"music")
            with ExitStack() as cleanup, patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]) as configure:
                staged, _ = play.prepare_launch_table(cleanup, table, "script", "godzilla_le", True, True)
                self.assertNotEqual(staged, table)
                self.assertEqual(staged.with_name("PADSPIKE2.vbs").read_bytes(), b"helper")
                self.assertEqual(staged.with_suffix(".directb2s").read_bytes(), b"backglass")
                self.assertEqual(staged.with_suffix(".ini").read_bytes(), b"preferences")
                self.assertEqual((staged.parent / "B2STableSettings.xml").read_bytes(),
                                 b2s_settings.read_bytes())
                self.assertEqual((staged.parent / "music" / "theme.ogg").read_bytes(), b"music")
                self.assertEqual(configure.call_args.args[0], str(staged))
                self.assertEqual(configure.call_args.kwargs, {"native": True, "vr": True})
                staged.write_bytes(b"changed")
            self.assertFalse(staged.exists())
            self.assertEqual(table.read_bytes(), b"original")
            self.assertIn(b"<ArePluginsOn>1</ArePluginsOn>", b2s_settings.read_bytes())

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

    def test_switching_mode_or_updating_table_leaves_only_active_cache_file(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / "Table.vpx"
            cache = root / "native-tables"
            table.write_bytes(b"v1")

            with patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]):
                with ExitStack() as cleanup:
                    play.prepare_launch_table(cleanup, table, "script", "godzilla_le", True, True, cache_dir=cache)
                scope_dir = cache / play.table_cache_scope(table)
                vr_files = list(scope_dir.glob("*.vpx"))
                self.assertEqual(len(vr_files), 1)
                self.assertTrue(vr_files[0].name.startswith("godzilla_le-table-vr-"))
                (scope_dir / "leftover.tmp").write_bytes(b"junk")

                with ExitStack() as cleanup:
                    play.prepare_launch_table(cleanup, table, "script", "godzilla_le", False, True, cache_dir=cache)
                desktop_files = list(scope_dir.glob("*.vpx"))
                self.assertEqual(len(desktop_files), 1)
                self.assertTrue(desktop_files[0].name.startswith("godzilla_le-table-desktop-"))
                self.assertFalse(vr_files[0].exists())
                self.assertFalse((scope_dir / "leftover.tmp").exists())
                self.assertTrue((scope_dir / play._SCOPE_META).is_file())

    def test_prepared_table_cache_name_stays_short_for_long_names(self):
        # The cache lives under the user's profile; a long title and table
        # name must not push the file name toward MAX_PATH.
        with TemporaryDirectory() as folder:
            root = Path(folder)
            table = root / ("Teenage Mutant Ninja Turtles LE with Glider and a very long name" + " x" * 40 + ".vpx")
            table.write_bytes(b"v1")
            path = play._prepared_table_path(root / "cache", table, "script", {}, "turtles_le_glider_" * 5,
                                             False, True)
            self.assertLessEqual(len(path.name), 24 + 1 + 24 + 1 + len("desktop") + 1 + 32 + len(".vpx"))
            self.assertTrue(path.name.startswith("turtles_le_glider_turtle-teenage-mutant-ninja-tur-desktop-"))

    def test_prune_table_cache_removes_legacy_stale_and_superseded_cli_scopes(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / "native-tables"
            old_v1 = root / "Godzilla v1 (PAD).vpx"
            new_v2 = root / "Godzilla v2 (PAD).vpx"
            saved_table = root / "Saved (PAD).vpx"
            old_v1.write_bytes(b"v1")
            new_v2.write_bytes(b"v2")
            saved_table.write_bytes(b"saved")

            with patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]):
                for table in (old_v1, new_v2, saved_table):
                    with ExitStack() as cleanup:
                        play.prepare_launch_table(cleanup, table, "script", "godzilla_le", False, True, cache_dir=cache)

            legacy_scope = cache / ("a" * 24)
            legacy_scope.mkdir()
            (legacy_scope / "desktop-legacy.vpx").write_bytes(b"old")
            smoke_file = cache / "smoke.vpx"
            smoke_file.write_bytes(b"fixture")

            old_scope = cache / play.table_cache_scope(old_v1)
            new_scope = cache / play.table_cache_scope(new_v2)
            saved_scope = cache / play.table_cache_scope(saved_table)

            # Corrupt app_hash on a stale scope and remove source of another? First test CLI prune:
            with patch.object(play, "_saved_library_tables", return_value={saved_scope.name}):
                play.prune_table_cache(cache, active_title="godzilla_le", keep_scope=new_scope.name)

            self.assertFalse(legacy_scope.exists())
            self.assertFalse(old_scope.exists())
            self.assertTrue(new_scope.exists())
            self.assertTrue(saved_scope.exists())
            self.assertTrue(smoke_file.is_file())

            # Mutating source on disk invalidates its cache entry on prune.
            new_v2.write_bytes(b"v2 modified")
            play.prune_table_cache(cache, active_tables=[new_v2, saved_table])
            self.assertFalse(new_scope.exists())
            self.assertTrue(saved_scope.exists())

            # Unmounted library drive is preserved by CLI prune when in protected_scopes,
            # while a missing file inside a mounted parent folder is removed.
            unmounted_dir = root / "usb-drive"
            unmounted_table = unmounted_dir / "MissingDrive (PAD).vpx"
            unmounted_dir.mkdir()
            unmounted_table.write_bytes(b"usb")
            with patch.object(play, "prepare_in_place", return_value=[]), \
                    patch("vrfit.backbox_in_place", return_value=[]):
                with ExitStack() as cleanup:
                    play.prepare_launch_table(cleanup, unmounted_table, "script", "rush_le",
                                              False, True, cache_dir=cache)
            usb_scope = cache / play.table_cache_scope(unmounted_table)
            unmounted_table.unlink()
            unmounted_dir.rmdir()
            with patch.object(play, "_saved_library_tables", return_value={saved_scope.name, usb_scope.name}):
                play.prune_table_cache(cache, active_title="godzilla_le", keep_scope=saved_scope.name)
            self.assertTrue(usb_scope.exists())
            unmounted_dir.mkdir()
            with patch.object(play, "_saved_library_tables", return_value={saved_scope.name, usb_scope.name}):
                play.prune_table_cache(cache, active_title="godzilla_le", keep_scope=saved_scope.name)
            self.assertFalse(usb_scope.exists())

            count, total_bytes = play.table_cache_usage(cache)
            self.assertEqual(count, 1)
            self.assertGreater(total_bytes, 0)
            play.clear_table_cache(cache)
            self.assertEqual(play.table_cache_usage(cache), (0, 0))
            self.assertFalse(saved_scope.exists())
            self.assertTrue(smoke_file.is_file())


class DesktopLaunchTest(unittest.TestCase):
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

    def test_a_directx_launch_leaves_the_ini_alone(self):
        play.desktop_ini(Path("VPX/VPinballX64.exe"), self.ini)
        self.assertEqual(self.ini.read_text(encoding="utf-8"), self.INI)

    def test_a_runs_own_ini_copy_takes_the_keys_and_the_users_is_untouched(self):
        copy = self.folder / "copy.ini"
        copy.write_text(self.INI, encoding="utf-8")
        play.desktop_ini(Path("VPX/VPinballX_GL64.exe"), copy)
        self.assertEqual(self.keys("PlayerVR", "AskToTurnOn", path=copy), {"AskToTurnOn": "2"})
        self.assertEqual(self.ini.read_text(encoding="utf-8"), self.INI)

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


class BgfxLaunchTest(unittest.TestCase):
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
        rig = SimpleNamespace(how="native engine", dump="native tables", label="native engine")
        with patch("native_rig.NativeRig.discover", return_value=rig), \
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

    def test_legacy_vr_runtime_selects_loader_beside_player(self):
        import json
        import os
        import vpxsetup

        with TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder):
            paths = Path(folder) / "openvr" / "openvrpaths.vrpath"
            paths.parent.mkdir()
            self.assertFalse(vpxsetup.legacy_vr_runtime(folder)[0])
            paths.write_text(json.dumps({"runtime": [folder]}))
            self.assertEqual(vpxsetup.legacy_vr_runtime(folder), ("SteamVR", ""))
            (Path(folder) / "openvr_api64.dll").write_bytes(b"OpenComposite")
            with patch.object(vpxsetup, "openxr_runtime", return_value=""):
                self.assertIn("OpenXR", vpxsetup.legacy_vr_runtime(folder)[1])
            with patch.object(vpxsetup, "openxr_runtime", return_value="VDXR"):
                self.assertEqual(vpxsetup.legacy_vr_runtime(folder), ("VDXR through OpenComposite", ""))

    def test_openxr_runtime_honors_xr_runtime_json_env(self):
        import vpxsetup

        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "openxr.json"
            manifest.write_text('{"runtime": {"name": "VirtualDesktopXR"}}', encoding="utf-8")
            with patch.dict(play.os.environ, {"XR_RUNTIME_JSON": str(manifest)}, clear=False):
                self.assertEqual(vpxsetup.openxr_runtime(), "VirtualDesktopXR")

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
