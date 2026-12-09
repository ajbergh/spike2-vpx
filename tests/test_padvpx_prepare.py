"""`padvpx prepare`: a patched table made ready for VPX on Linux, where it is."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
sys.path.insert(0, str(Path(__file__).resolve().parent))   # vpxtables
import padmigrate  # noqa: E402
import padvpx  # noqa: E402
import scoredisplay  # noqa: E402
import vpxtables  # noqa: E402

HELPER_SCRIPT = 'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")\nSet Controller = CreateObject("Spike2Vpx.Controller")\n'
SHADOW_SCRIPT = 'Set Controller = CreateObject("Spike2Vpx.Controller")\nDigits = Array(digit001)\n'


class PrepareTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.table = os.path.join(self.dir, "Godzilla (PAD).vpx")
        self.helper = os.path.join(self.dir, "PADSPIKE2.vbs")
        self.steps = []

    def prepare(self, script, migrate=(), hide=()):
        def controller(path, s, **_):
            self.steps.append(("controller", path, s))
            return list(migrate)

        def score(path, s):
            self.steps.append(("score", path, s))
            return list(hide)

        with patch.object(padvpx.vpxfile, "VpxTable", lambda _: vpxtables.table(script=script)), \
                patch.object(padmigrate, "controller_in_place", controller), \
                patch.object(scoredisplay, "hide_in_place", score):
            return padvpx.prepare(self.table)

    def test_both_steps_run_on_the_tables_own_script(self):
        rep = self.prepare(SHADOW_SCRIPT, migrate=["controller: moved"],
                           hide=["score display hidden"])
        self.assertEqual([s[0] for s in self.steps], ["controller", "score"])
        self.assertTrue(all(s[1] == self.table and s[2] == SHADOW_SCRIPT for s in self.steps))
        self.assertEqual(rep, ["controller: moved", "score display hidden"])

    def test_the_helper_goes_beside_a_table_that_loads_it_once(self):
        self.assertEqual(self.prepare(HELPER_SCRIPT), ["put PADSPIKE2.vbs beside it"])
        with open(self.helper, "rb") as f, open(VPX / "PADSPIKE2.vbs", "rb") as g:
            self.assertEqual(f.read(), g.read())
        self.assertEqual(self.prepare(HELPER_SCRIPT), [])

    def test_an_old_helper_is_replaced(self):
        with open(self.helper, "w") as f:
            f.write("' an older PADSPIKE2.vbs\n")
        self.assertEqual(self.prepare(HELPER_SCRIPT), ["updated PADSPIKE2.vbs beside it"])

    def test_no_helper_for_a_table_that_does_not_load_one(self):
        self.assertEqual(self.prepare(SHADOW_SCRIPT), [])
        self.assertFalse(os.path.exists(self.helper))


class PrepareCommandTest(unittest.TestCase):
    def test_reports_each_table_and_stops_at_a_failure(self):
        seen = []

        def fake(path):
            seen.append(path)
            if path == "bad.vpx":
                raise OSError("does not verify")
            return [] if path == "done.vpx" else ["hidden"]

        with patch.object(padvpx, "prepare", fake), patch("builtins.print") as out:
            self.assertEqual(padvpx.main(["prepare", "a.vpx", "done.vpx"]), 0)
            self.assertEqual(padvpx.main(["prepare", "bad.vpx", "never.vpx"]), 1)
        self.assertEqual(seen, ["a.vpx", "done.vpx", "bad.vpx"])
        printed = [c.args[0] for c in out.call_args_list]
        self.assertEqual(printed[:2], ["a.vpx: hidden", "done.vpx: ready, nothing to change"])
        self.assertIn("does not verify", printed[2])

    def test_patch_on_the_command_line_prepares_where_no_launcher_does(self):
        calls = []
        with patch.object(padvpx, "patch", lambda *a, **kw: calls.append(kw) or 0):
            self.assertEqual(padvpx.main(["patch", "t.vpx"]), 0)
        self.assertEqual(calls[0]["prepare_for_vpx"], sys.platform != "win32")


if __name__ == "__main__":
    unittest.main()
