"""Run Setup's WSLg session check against sockets that appear late, as WSLg's do."""

import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spike2_vpx_setup as setup  # noqa: E402


@unittest.skipUnless(sys.platform == "linux", "Requires Unix sockets and sh")
class WslgSessionTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.x11 = self.folder / "X11"
        self.x11.mkdir()
        self.pulse = self.folder / "PulseServer"
        self.app = setup.Setup(self.folder / "data", log_to_file=False)
        self.env = dict(os.environ, DISPLAY=":0", PULSE_SERVER=f"unix:{self.pulse}")

    def listen(self, path, after=0.0):
        def bind():
            time.sleep(after)
            server = socket.socket(socket.AF_UNIX)
            server.bind(str(path))
            self.addCleanup(server.close)

        thread = threading.Thread(target=bind)
        thread.start()
        if not after:
            thread.join()
        return thread

    def check(self, wait=3):
        def wsl(*command, timeout):
            return subprocess.run(command, env=self.env, capture_output=True, timeout=timeout)

        with patch.object(setup, "WSLG_WAIT", wait), patch.object(setup, "WSLG_X11", str(self.x11)), \
                patch.object(self.app, "wsl", side_effect=wsl):
            return self.app.check_wslg_session()

    def test_ready_when_both_sockets_are_there(self):
        self.listen(self.x11 / "X0")
        self.listen(self.pulse)
        self.assertEqual(self.check().state, "Ready")

    def test_waits_for_a_socket_that_appears_after_the_distro_starts(self):
        self.listen(self.x11 / "X0")
        late = self.listen(self.pulse, after=1.0)
        self.assertEqual(self.check(wait=5).state, "Ready")
        late.join()

    def test_gives_up_after_the_wait_and_names_what_is_missing(self):
        self.listen(self.x11 / "X0")
        started = time.monotonic()
        check = self.check(wait=2)
        self.assertGreaterEqual(time.monotonic() - started, 1)          # it did wait
        self.assertEqual(check.state, "Needs attention")
        out = subprocess.run(["sh", "-c", setup.WSLG_SESSION, "sh", "1", str(self.x11)],
                             env=self.env, capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ["audio"])                 # display is there

    def test_no_display_name_counts_as_no_display(self):
        self.listen(self.x11 / "X0")
        self.listen(self.pulse)
        del self.env["DISPLAY"]
        out = subprocess.run(["sh", "-c", setup.WSLG_SESSION, "sh", "1", str(self.x11)],
                             env=self.env, capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout.split()), (1, ["display"]))


if __name__ == "__main__":
    unittest.main()
