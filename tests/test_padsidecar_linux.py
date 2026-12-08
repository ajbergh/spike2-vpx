"""padsidecar's line protocol: what the VPX plugin on Linux sends and reads."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
import padsidecar  # noqa: E402


class FakeBridge:
    """The Bridge members the sidecar calls, recording what they were given."""

    def __init__(self):
        self.calls = []
        self.running = False
        self.paused = False
        self.switches = {}
        self.fail_run = None
        self.frame_lamps = None
        self.frame = [[3, 1], [12, 255], ["mech:0", 40]]

    def set_switch(self, n, v):
        self.calls.append(("sw", n, v))
        self.switches[n] = v

    def get_switch(self, n):
        return self.switches.get(n, 0)

    def changed_lamps(self):
        return [(3, 1), (12, 0)]

    def changed_solenoids(self):
        return []

    def lamp_frame(self):
        frame, self.frame = self.frame, None
        return frame

    def lamp(self, n):
        return 255 if n == 7 else 0

    def solenoid(self, n):
        raise RuntimeError("no such coil")

    def get_mech(self, n):
        return n * 10

    def set_game(self, title):
        self.calls.append(("game", title))

    def set_pause(self, level):
        self.paused = bool(level)

    def own_solenoid(self, n, where):
        self.calls.append(("padsol", n, where))

    def status(self):
        return {"running": self.running, "note": "two\nlines"}

    def run(self):
        if self.fail_run:
            raise RuntimeError(self.fail_run)
        self.running = True

    def stop(self):
        self.calls.append(("stop",))
        self.running = False


def talk(bridge, *lines):
    out, log = io.StringIO(), []
    padsidecar.serve(io.StringIO("".join(l + "\n" for l in lines)), out, bridge, log.append)
    return out.getvalue().splitlines(), log


class SidecarProtocolTest(unittest.TestCase):
    def test_one_reply_per_question_none_for_the_rest(self):
        b = FakeBridge()
        replies, _ = talk(b, "game JP's Deadpool v7", "sw 23 1", "getsw 23", "getsw 24",
                          "lamps", "sols", "lamp 7", "mech 4", "pause 1", "paused",
                          "padsol 9 1 4", "running")
        self.assertEqual(replies, ["1", "0", "3 1 12 0", "", "255", "40", "1", "0"])
        self.assertIn(("game", "JP's Deadpool v7"), b.calls)
        self.assertIn(("padsol", 9, (1, 4)), b.calls)

    def test_run_and_stop(self):
        b = FakeBridge()
        replies, _ = talk(b, "run", "running", "stop", "running", "stop")
        self.assertEqual(replies, ["ok", "1", "ok", "0", "ok"])
        self.assertEqual(b.calls.count(("stop",)), 1)   # a second stop has nothing to stop

    def test_a_failed_run_says_why_on_one_line(self):
        b = FakeBridge()
        b.fail_run = "no card for deadpool_pro"
        replies, log = talk(b, "run")
        self.assertEqual(replies, ["err no card for deadpool_pro"])
        self.assertTrue(any("run failed" in line for line in log))

    def test_a_failing_question_still_gets_its_reply(self):
        replies, log = talk(FakeBridge(), "sol 5", "lamp x", "getsw 1")
        self.assertEqual(replies, ["0", "0", "0"])
        self.assertEqual(len(log), 2)

    def test_the_batched_calls(self):
        b = FakeBridge()
        replies, _ = talk(b, "framelamps 3 12 40", "swbatch 1070 1 1071 0 1092 1",
                          "getsws 1070 1071 0 1092", "lampframe", "lampframe")
        self.assertEqual(b.frame_lamps, {3, 12, 40})
        self.assertEqual([c for c in b.calls if c[0] == "sw"],
                         [("sw", 1070, 1), ("sw", 1071, 0), ("sw", 1092, 1)])
        # the mechanism's row stays behind: the plugin's arrays are numbers only
        self.assertEqual(replies, ["1 0 0 1", "3 1 12 255", ""])

    def test_a_bad_batch_is_logged_and_its_question_answered(self):
        b = FakeBridge()
        replies, log = talk(b, "swbatch 1070", "getsws 1 x 3")
        self.assertEqual(replies, ["0 0 0"])
        self.assertEqual(len(log), 2)
        self.assertEqual(b.calls, [])

    def test_status_is_one_line_of_json(self):
        replies, _ = talk(FakeBridge(), "status")
        self.assertEqual(len(replies), 1)
        self.assertEqual(json.loads(replies[0])["note"], "two\nlines")

    def test_unknown_and_empty_lines_are_logged_or_ignored(self):
        replies, log = talk(FakeBridge(), "", "frobnicate 1", "paused")
        self.assertEqual(replies, ["0"])
        self.assertEqual(len(log), 1)

    def test_a_stray_print_cannot_reach_the_replies(self):
        # The plugin reads stdout; the rig's prints must land on stderr.
        code = ("import sys; sys.path.insert(0, %r); import padsidecar\n"
                "out = padsidecar._replies()\n"
                "print('rig chatter')\n"
                "out.write('reply\\n'); out.flush()\n" % str(VPX))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env=dict(os.environ, PAD_VPX_NATIVE="1"), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "reply\n")
        self.assertIn("rig chatter", r.stderr)


if __name__ == "__main__":
    unittest.main()
