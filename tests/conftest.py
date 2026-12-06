from pathlib import Path
import sys
from time import monotonic, sleep

import pytest

_VPX_DIR = str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx")
if _VPX_DIR not in sys.path:
    sys.path.insert(0, _VPX_DIR)


@pytest.fixture(autouse=True)
def _isolate_controller_log(tmp_path, monkeypatch):
    """Keep test controller logs out of the user's %LOCALAPPDATA%/Spike2Vpx folder."""
    log_path = str(tmp_path / "controller.log")
    for name in ("padlaunch", "padcontroller"):
        mod = sys.modules.get(name)
        if mod is None:
            try:
                mod = __import__(name)
            except ImportError:
                continue
        if hasattr(mod, "LOG"):
            monkeypatch.setattr(mod, "LOG", log_path)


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
