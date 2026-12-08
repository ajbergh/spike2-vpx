"""debugfs on Debian: it lives in /usr/sbin, which a normal user's PATH there
does not include. padpath.sh (every rig script) and parts.py (the Python
side, the Linux engine's --inspect-card included) add the sbin folders."""

import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
RIG = ROOT / "tools" / "spike2_emu"
sys.path.insert(0, str(RIG))
import parts  # noqa: E402

DEBIAN_USER_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/local/games:/usr/games"
SBIN = [d for d in ("/usr/sbin", "/sbin") if os.path.isdir(d)]


@unittest.skipUnless(SBIN, "no sbin folders on this system")
class SbinPathTest(unittest.TestCase):
    def test_parts_appends_the_missing_sbin_folders(self):
        env = {"PATH": DEBIAN_USER_PATH}
        parts.sbin_on_path(env)
        self.assertEqual(env["PATH"], ":".join([DEBIAN_USER_PATH] + SBIN))

    def test_parts_leaves_a_path_that_has_them_alone(self):
        given = "/usr/sbin:/usr/bin:/sbin:/bin"
        env = {"PATH": given}
        parts.sbin_on_path(env)
        self.assertEqual(env["PATH"], given)

    def test_the_rig_scripts_get_them_from_padpath(self):
        out = subprocess.run(
            ["bash", "-c", '. "$1" >/dev/null 2>&1; printf %s "$PATH"', "-", str(RIG / "padpath.sh")],
            env={"HOME": os.environ.get("HOME", "/tmp"), "PATH": DEBIAN_USER_PATH},
            # No stdin: bash reads ~/.bashrc when its stdin is a socket (as
            # over ssh), and that would add the runner's own PATH.
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, timeout=60,
            check=True).stdout
        # Where only Fedora's cross compiler is installed, padpath.sh puts the
        # rig's xcc/ wrappers first; the user's own folders follow, unchanged.
        dirs = [d for d in out.split(":") if d != str(RIG / "xcc")]
        self.assertEqual(dirs[:5], DEBIAN_USER_PATH.split(":"))
        for d in SBIN:
            self.assertEqual(dirs.count(d), 1)


if __name__ == "__main__":
    unittest.main()
