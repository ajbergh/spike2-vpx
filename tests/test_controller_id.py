"""SPIKE 2 VPX's own controller name, and moving tables off the legacy one."""

from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

KIT = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(KIT))
import controller_id  # noqa: E402
import padmigrate  # noqa: E402

LEGACY_SCRIPT = ("' PAD.Controller once Table1_Init has run\n"
                 "\tSet Controller = CreateObject(\"PAD.Controller\")\n"
                 "\tIf Err Then MsgBox \"Can't load PAD.Controller: \" & Err.Description\n")

BATCHABLE_SCRIPT = """Sub PadLampsInit
	Set PadCalls = CreateObject("Scripting.Dictionary")
End Sub
Sub PadUpdateLamps
	Dim chg
	chg = Controller.ChangedLamps
End Sub
"""


class IdentityTest(unittest.TestCase):
    def test_nothing_in_the_kit_creates_the_legacy_controller(self):
        # PADSPIKE2.vbs is static text, so it can't import the name: this keeps it in step.
        made = re.compile(r'CreateObject\(\\?"([^"\\]+\.Controller)\\?"\)', re.I)
        for path in [*KIT.glob("*.py"), *KIT.glob("*.vbs")]:
            for name in made.findall(path.read_text(encoding="utf-8", errors="replace")):
                with self.subTest(path=path.name):
                    self.assertEqual(name, controller_id.PROGID)
        helper = (KIT / "PADSPIKE2.vbs").read_text(encoding="utf-8", errors="replace")
        self.assertIn('CreateObject("%s")' % controller_id.PROGID, helper)

    def test_every_scripted_table_is_prepared_with_the_apps_controller(self):
        # vpxshadow builds the line from PROGID, so the source scan above can't see it.
        from collections import defaultdict

        import padlaunch
        import play_spike2
        import vpxshadow

        for path in sorted(KIT.glob("*.shadow.json")):
            with self.subTest(map=path.name):
                script = vpxshadow.gen(padlaunch.read_table_map(path), defaultdict(bool))
                self.assertIn('CreateObject("%s")' % controller_id.PROGID, script)
                self.assertFalse(padmigrate.legacy(script))
                self.assertTrue(play_spike2.patched_script(script))


class MoveTest(unittest.TestCase):
    def test_beatles_init_passes_the_hidden_playfield_handle(self):
        import padlaunch
        import patch_beatles

        mapping = padlaunch.read_table_map(KIT / "beatles.vpxmap.json")
        source = """Sub Table1_Init
    With Controller
        With Other
            .Run
        End With
        .Run ' launch the controller
    End With
End Sub

Sub Unrelated
    Controller.Run
End Sub
"""
        prepared, _ = patch_beatles.patch_script(source, mapping)
        self.assertIn("        .Run GetPlayerHWnd ' launch the controller", prepared)
        self.assertIn("            .Run\n        End With", prepared)
        self.assertIn("Sub Unrelated\n    Controller.Run\nEnd Sub", prepared)

        old = prepared.replace(".Run GetPlayerHWnd '", ".Run '").replace("\n", "\r\n")
        expected = prepared.replace("\n", "\r\n")
        self.assertEqual(padmigrate.moved(old), expected)
        self.assertEqual(padmigrate.moved(expected), expected)
        self.assertEqual(padmigrate.moved(source), source)

    def test_metallica_cabinet_lamps_stay_out_of_the_vpx_script(self):
        import padcontroller
        import padlaunch
        import patch_metallica_spike

        mapping = padlaunch.read_table_map(KIT / "metallica_spike.vpxmap.json")
        current = "\r\n".join(patch_metallica_spike.gen_lamp_block(mapping))
        controller_map = padcontroller.VpxMap("metallica_spike")
        for offset in range(9):
            lamp = 901 + offset
            self.assertNotIn(f"Array(l{lamp})", current)
            self.assertEqual(controller_map.dof_lamps[lamp], [(9, 46 + offset)])
            mapping["lamps"][f"l{lamp}"] = {"leds": [[9, 46 + offset]]}
        self.assertEqual(controller_map.dof_sols[8], (1, 0))

        old = "\r\n".join(patch_metallica_spike.gen_lamp_block(mapping))
        custom = '\tPadLamps.Add "1946", Array(l901)\r\n'
        for newline in ("\r\n", "\n"):
            before = (custom + old).replace("\r\n", newline)
            expected = (custom + current).replace("\r\n", newline)
            self.assertEqual(padmigrate.moved(before), expected)
            self.assertEqual(padmigrate.moved(expected), expected)

    def test_generated_scripts_batch_the_known_hot_paths(self):
        from collections import defaultdict
        import padlaunch
        import patch_metallica_spike
        import vpxshadow

        for name, optimized in (("batman", "Controller.PadGetSwitches(Array("),
                                ("rush_le", "PadReadMech(0, 100)")):
            mapping = padlaunch.read_table_map(KIT / (name + ".shadow.json"))
            original = vpxshadow.gen(mapping, defaultdict(bool))
            prepared = padmigrate.batch_table_script(original)
            self.assertIn(optimized, prepared)
            self.assertIn("PadReadLampFrame = Controller.ChangedLamps", prepared)
            self.assertEqual(padmigrate.batch_table_script(prepared), prepared)

        mapping = padlaunch.read_table_map(KIT / "metallica_spike.vpxmap.json")
        script = "\n".join(patch_metallica_spike.gen_lamp_block(mapping)
                           + patch_metallica_spike.gen_magnet_timer(mapping)
                           + patch_metallica_spike.gen_test_timer())
        prepared = padmigrate.batch_table_script(script)
        self.assertIn("Controller.PadSwitchBatch edges", prepared)
        self.assertIn("Controller.Switch(edges(i)) = edges(i + 1)", prepared)
        self.assertIn("mode = PadReadMech(", prepared)
        self.assertEqual(padmigrate.batch_table_script(prepared), prepared)

    def test_metallica_batching_preserves_custom_switch_and_mech_code(self):
        import padlaunch
        import patch_metallica_spike

        mapping = padlaunch.read_table_map(KIT / "metallica_spike.vpxmap.json")
        switch = "\t\tController.Switch(DTArray(i).sw) = DTArray(i).isDropped"
        custom_switch = switch.replace("= DTArray", "= Not DTArray")
        custom_mech = "Sub CustomTimer_Timer\n\tDim mode\n\tmode = Controller.GetMech(2)\nEnd Sub\n"
        original = custom_mech + "\n".join(patch_metallica_spike.gen_lamp_block(mapping)
                                          + patch_metallica_spike.gen_magnet_timer(mapping)
                                          + patch_metallica_spike.gen_test_timer())
        prepared = padmigrate.batch_table_script(original.replace(switch, custom_switch))
        self.assertIn(custom_switch, prepared)
        self.assertNotIn("Controller.PadSwitchBatch edges", prepared)
        self.assertIn(custom_mech, prepared)
        self.assertIn("mode = PadReadMech(", prepared)

    def test_creation_and_its_error_message_move_and_comments_stay(self):
        moved = padmigrate.moved(LEGACY_SCRIPT)
        new, old = controller_id.PROGID, controller_id.LEGACY_PROGID
        self.assertEqual(moved.splitlines(), [
            LEGACY_SCRIPT.splitlines()[0],                                  # a comment: left as it is
            LEGACY_SCRIPT.splitlines()[1].replace(old, new),
            LEGACY_SCRIPT.splitlines()[2].replace(old, new)])
        self.assertFalse(padmigrate.legacy(moved))
        self.assertTrue(padmigrate.legacy('Set c = createobject("pad.controller")'))

    def test_a_current_table_is_left_alone(self):
        with TemporaryDirectory() as folder:
            table = Path(folder) / "Table (PAD).vpx"
            table.write_bytes(b"not read")
            self.assertEqual(padmigrate.controller_in_place(str(table), padmigrate.moved(LEGACY_SCRIPT)), [])
            self.assertEqual(table.read_bytes(), b"not read")

    def test_a_legacy_scripted_table_is_rewritten_and_re_signed_in_place(self):
        written = {}

        def patch_in_place(path, script=None):
            written["path"], written["script"] = path, script
            return True

        fake = SimpleNamespace(VpxTable=self.Table, patch_in_place=patch_in_place)
        with patch.dict(sys.modules, vpxfile=fake):
            report = padmigrate.controller_in_place("Table (PAD).vpx", LEGACY_SCRIPT)
        # The table's own copy is rewritten, not the caller's, which may differ in line endings.
        self.assertEqual(written, {"path": "Table (PAD).vpx", "script": padmigrate.moved(self.Table.EXACT)})
        self.assertEqual(len(report), 1)

    def test_a_table_that_does_not_verify_is_reported(self):
        fake = SimpleNamespace(VpxTable=self.Table, patch_in_place=lambda path, script=None: False)
        with patch.dict(sys.modules, vpxfile=fake), self.assertRaises(OSError):
            padmigrate.controller_in_place("Table (PAD).vpx", LEGACY_SCRIPT)

    def test_rejected_batch_is_reported_and_retried_after_the_source_changes(self):
        class Table(self.Table):
            EXACT = BATCHABLE_SCRIPT

        attempt = Mock(return_value=False)
        fake = SimpleNamespace(VpxTable=Table, patch_in_place=attempt)
        with TemporaryDirectory() as folder, patch.dict(sys.modules, vpxfile=fake):
            table = Path(folder) / "Table.vpx"
            cache = Path(folder) / "native-tables"
            table.write_bytes(b"original")

            def upgrade():
                return padmigrate.controller_in_place(str(table), BATCHABLE_SCRIPT, cache_dir=cache)

            self.assertIn("did not verify", upgrade()[0])
            self.assertIn("earlier verification failure", upgrade()[0])
            self.assertEqual(attempt.call_count, 1)
            table.write_bytes(b"modified table")
            self.assertIn("did not verify", upgrade()[0])
            self.assertEqual(attempt.call_count, 2)

    def test_transient_batch_error_is_reported_and_allows_a_later_retry(self):
        class Table(self.Table):
            EXACT = BATCHABLE_SCRIPT

        attempt = Mock(side_effect=[OSError("file is busy"), True])
        fake = SimpleNamespace(VpxTable=Table, patch_in_place=attempt)
        with patch.dict(sys.modules, vpxfile=fake):
            lines = padmigrate.controller_in_place("Table.vpx", BATCHABLE_SCRIPT)
            self.assertIn("file is busy", lines[0])
            self.assertIn("using scalar calls", lines[0])
            self.assertEqual(padmigrate.controller_in_place("Table.vpx", BATCHABLE_SCRIPT),
                             ["controller: batched lamp, switch and mechanism calls"])

    def test_optional_batch_failure_still_migrates_the_legacy_controller(self):
        class Table(self.Table):
            EXACT = LEGACY_SCRIPT + BATCHABLE_SCRIPT

        attempt = Mock(side_effect=[False, True])
        fake = SimpleNamespace(VpxTable=Table, patch_in_place=attempt)
        with patch.dict(sys.modules, vpxfile=fake):
            lines = padmigrate.controller_in_place("Table.vpx", Table.EXACT)
        self.assertIn("did not verify", lines[0])
        self.assertIn(controller_id.PROGID, lines[1])
        self.assertEqual(attempt.call_args.kwargs["script"], padmigrate.moved(Table.EXACT))

    class Table:
        EXACT = LEGACY_SCRIPT.replace("\n", "\r\n")

        def __init__(self, path):
            self.ole = SimpleNamespace(close=lambda: None)

        def script(self):
            return self.EXACT

    def test_a_rom_tables_legacy_helper_is_replaced_with_this_apps(self):
        script = 'LoadVPM "01000000","PADSPIKE2.vbs",3.10'
        with TemporaryDirectory() as folder:
            table = Path(folder) / "Godzilla (PAD).vpx"
            helper = Path(folder) / "PADSPIKE2.vbs"
            helper.write_text('Set Controller = CreateObject("%s")' % controller_id.LEGACY_PROGID, encoding="utf-8")
            self.assertEqual(len(padmigrate.controller_in_place(str(table), script)), 1)
            self.assertEqual(helper.read_bytes(), (KIT / "PADSPIKE2.vbs").read_bytes())
            self.assertEqual(padmigrate.controller_in_place(str(table), script), [])

    def test_a_rom_tables_current_prog_id_helper_is_refreshed(self):
        script = 'LoadVPM "01000000","PADSPIKE2.vbs",3.10'
        with TemporaryDirectory() as folder:
            table = Path(folder) / "Godzilla (PAD).vpx"
            helper = Path(folder) / "PADSPIKE2.vbs"
            helper.write_text('Set Controller = CreateObject("%s")' % controller_id.PROGID, encoding="utf-8")
            self.assertEqual(len(padmigrate.controller_in_place(str(table), script)), 1)
            self.assertEqual(helper.read_bytes(), (KIT / "PADSPIKE2.vbs").read_bytes())
            self.assertEqual(padmigrate.controller_in_place(str(table), script), [])


@unittest.skipUnless(sys.platform == "win32", "Windows registry")
class LegacyRegistrationTest(unittest.TestCase):
    def check_drop(self, path):
        import standalone_controller as controller

        registry = SimpleNamespace(HKEY_LOCAL_MACHINE=0, QueryValue=lambda root, key: path)
        register = SimpleNamespace(UnregisterServer=Mock())
        server = SimpleNamespace(register=register)
        with patch.dict(sys.modules, {"win32com": SimpleNamespace(server=server),
                                      "win32com.server": server, "win32com.server.register": register}):
            controller.drop_legacy(registry)
        return register.UnregisterServer

    def test_registering_drops_this_installations_legacy_name_only(self):
        self.check_drop(str(KIT)).assert_called_once_with(
            controller_id.LEGACY_CLSID, controller_id.LEGACY_PROGID)
        self.check_drop(r"D:\Program Files\Pinball Asset Decryptor\tools\spike2_emu\vpx").assert_not_called()
