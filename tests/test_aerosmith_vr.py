"""Aerosmith's VPX 10.9 VR polling and flipper response."""

import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

VPX = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
import vpxfile  # noqa: E402
import vpxshadow  # noqa: E402


def _map():
    return json.loads((VPX / "aerosmith.shadow.json").read_text(encoding="utf-8"))


def _script(m):
    return vpxshadow.patch("""Sub Table1_Init : End Sub
Sub SolLFlipper(e) : End Sub
Sub SolRFlipper(e) : End Sub
Sub Drain_Hit : End Sub
""", m)[0]


def test_timer_is_off_until_vr_init():
    record = vpxfile.biff_record
    timer = (struct.pack("<i", 2) + record("NAME", vpxfile.wide("PulseTimer"))
             + record("TMON", struct.pack("<i", 1)) + record("TMIN", struct.pack("<i", 5))
             + record("ENDB", b""))
    table = SimpleNamespace(items=[timer], item_info=vpxfile.VpxTable.item_info)
    timers = {}
    for item in vpxshadow.retrofit_items(table, _map()):
        fields = {k: v for k, v, _ in vpxfile.biff_records(item, 4)}
        timers[table.item_info(item)[1]] = tuple(struct.unpack("<i", fields[k])[0] for k in ("TMON", "TMIN"))
    assert timers == {"PadVrPoll": (0, -2), "PinMAMETimer": (1, 1), "PadTestTimer": (1, 100)}


def test_polling_is_opt_in_and_keeps_the_switches_coils_and_dof():
    m = _map()
    out = _script(m)
    assert out.index("\tPadLampsInit\n") < out.index("\tPadInitVrPolling\n")
    assert "PadInitFrame PadLamps, PadCalls" in out
    assert any(r.get("absent") == "Sub PadVrPoll_Timer" for r in m["repatch"])
    assert "Sub PadVrPoll_Timer" in out and "PadVrLcd" not in out
    for side, key, sw, letter, dof in [(0, "Left", 1065, "L", 101), (1, "Right", 1064, "R", 102)]:
        for state in ("True", "False"):
            assert (f"If KeyCode = {key}FlipperKey Then Controller.Switch({sw}) = {state}"
                    f" : PadVrButton {side}, {state}") in out
        assert f"Sol{letter}Flipper e\n\tPadVrCoil {side}, e" in out
        assert f"If e Then PadDOF {dof}, 1, DOFFlippers Else PadDOF {dof}, 0, DOFFlippers" in out

    del m["retrofit_timers"]["PadVrPoll"], m["after_init"]
    plain = _script(m)
    assert "PadVr" not in plain
    assert "If KeyCode = LeftFlipperKey Then Controller.Switch(1065) = True\n" in plain


def _poll_scenario():
    out = _script(_map())
    code = (VPX / "vr_poll.vbs").read_text(encoding="ascii")
    assert code in out
    for name in ("PadFlip_sLLFlipper", "PadFlip_sLRFlipper"):
        code += re.search(rf"(?ms)^Sub {name}\(e\).*?^End Sub\n", out)[0]
    return """Option Explicit
Class FakeTimer
    Public Enabled
End Class
Dim PadVrPoll, PinMAMETimer, GameTime, FrameIndex, calls, i
Dim RenderingMode, VersionMajor, VersionMinor, PadBatchApi
Set PadVrPoll = New FakeTimer
Set PinMAMETimer = New FakeTimer
PinMAMETimer.Enabled = True
Sub PinMAMETimer_Timer : calls = calls + 1 : End Sub
Sub SolLFlipper(e) : End Sub
Sub SolRFlipper(e) : End Sub
Const DOFFlippers = 0
Sub PadDOF(n, value, kind) : End Sub
Sub Check(ok, label)
    If Not ok Then Err.Raise 5, "VR polling", label
End Sub
""" + code + """
VersionMajor = 10 : VersionMinor = 9 : PadBatchApi = True
For i = 0 To 1
    RenderingMode = i : PadInitVrPolling
    Check Not PadVrPoll.Enabled, "desktop or cabinet"
Next
RenderingMode = 2 : VersionMinor = 8 : PadInitVrPolling
Check Not PadVrPoll.Enabled, "10.8"
VersionMinor = 9 : PadBatchApi = False : PadInitVrPolling
Check Not PadVrPoll.Enabled, "older controller"
PadBatchApi = True : PadInitVrPolling
Check PadVrPoll.Enabled And PinMAMETimer.Enabled, "wait for the first callback"
FrameIndex = 1 : GameTime = 10 : calls = 0
PadVrPoll_Timer : PadVrPoll_Timer
Check calls = 0 And Not PinMAMETimer.Enabled, "defer"
For i = 3 To 12 : PadVrPoll_Timer : Next
Check calls = 1, "one normal poll"
FrameIndex = 2 : GameTime = 20 : PadVrPoll_Timer
FrameIndex = 3 : GameTime = 22 : PadVrPoll_Timer
Check calls = 2, "short frame"
GameTime = 37 : PadVrPoll_Timer : PadVrPoll_Timer
Check calls = 2, "no duplicate poll"
GameTime = 38 : PadVrPoll_Timer
Check calls = 3, "stalled rendering"
PadVrButton 0, True : PadVrButton 1, True : PadVrPoll_Timer
PadFlip_sLLFlipper 255 : PadFlip_sLRFlipper 0 : PadVrPoll_Timer
PadFlip_sLRFlipper 1 : PadVrPoll_Timer
Check calls = 5, "independent coils, ignore stale edge"
PadVrButton 0, False : PadVrPoll_Timer : PadFlip_sLLFlipper 0 : PadVrPoll_Timer
Check calls = 6, "release"
PadVrButton 1, False
GameTime = 77 : PadVrPoll_Timer
GameTime = 78 : PadVrPoll_Timer
Check calls = 7, "bounded wait without a coil"
WScript.Echo "ok"
"""


@pytest.mark.skipif(not shutil.which("cscript"), reason="requires Windows Script Host")
def test_vr_polling_trace(tmp_path):
    path = tmp_path / "poll.vbs"
    path.write_text(_poll_scenario(), encoding="ascii")
    r = subprocess.run(["cscript", "//nologo", str(path)], capture_output=True, text=True, timeout=15)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
