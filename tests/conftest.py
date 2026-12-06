from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep

import pytest

_VPX_DIR = str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx")
if _VPX_DIR not in sys.path:
    sys.path.insert(0, _VPX_DIR)

# Redirect controller logs for the entire pytest process (including the
# background padlog thread and its atexit flush) so running pytest never
# creates %LOCALAPPDATA%\Spike2Vpx.
_TEST_LOG_DIR = tempfile.TemporaryDirectory(prefix="spike2-vpx-test-logs-")
_TEST_LOG_PATH = str(Path(_TEST_LOG_DIR.name) / "controller.log")
for _mod_name in ("padlaunch", "padcontroller"):
    try:
        _mod = __import__(_mod_name)
    except ImportError:
        continue
    if hasattr(_mod, "LOG"):
        _mod.LOG = _TEST_LOG_PATH


@pytest.fixture
def wait_for_output():
    """Wait for delivery on the cabinet worker before changing its lifetime."""
    def wait(predicate, *, pump=None):
        deadline = monotonic() + 3
        while not predicate():
            assert monotonic() < deadline, "cabinet output was not delivered"
            if pump is not None:
                pump()
            sleep(.002)

    return wait
