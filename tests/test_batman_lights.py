"""Batman 66 backboard and billboard lighting."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

VPX = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
import vpxshadow  # noqa: E402

def _patch():
    m = json.loads((VPX / "batman.shadow.json").read_text(encoding="utf-8"))
    return vpxshadow.patch("", m)[0]


def _sub(out, name):
    return re.search(rf"(?ims)^Sub {name}\b.*?^End Sub\b", out)[0] + "\n"


def test_panel_callbacks_are_registered_before_batch_filtering():
    out = _patch()
    init = _sub(out, "PadLampsInit")
    for led, slot in [(1859, 5), (1900, 0), (1902, 4), (1903, 1), (1904, 2), (1905, 3)]:
        call = f'PadCalls.Add "{led}", Array(Array(GetRef("PadPanel"), {slot}))'
        assert init.index(call) < init.index("PadInitFrame PadLamps, PadCalls")
    for led, first in [(1937, 1), (1942, 4)]:
        assert f'PadCalls.Add "{led}", Array(Array(GetRef("PadBillboard"), {first}))' in init
    assert "PadRefreshPanel" in _sub(out, "PadReassertLamps")
    assert init.index("PadInitBulbs") < init.index("PadInitFrame PadLamps, PadCalls")
    assert 'PadLamps.Add "1940", Array(lJokerR)' in init


def test_local_lane_rotation_cannot_replace_the_game_signals():
    m = json.loads((VPX / "batman.shadow.json").read_text(encoding="utf-8"))
    assert {"RotateLaneLightsLeft", "RotateLaneLightsRight"} <= set(m["quiet_subs"])
    init = _sub(_patch(), "PadLampsInit")
    for bulb in range(7, 13):
        assert f'PadCalls.Add "{1998 + bulb}", Array(Array(GetRef("PadLightBulb"), {bulb}))' in init


def _lamp_scenario():
    out = _patch()
    objects = [f"{prefix}{i}" for prefix in ("pFiliment", "pFBase", "l")
               for i in (80, 81, 82, 83, 84, 85, 7, 8, 9, 10, 11, 12)]
    objects += ["BackwallArt", "flshBatSignal", "flshBat1", "flshBat2", "flshBat3"]
    declarations = "\n".join(f"Dim {o} : Set {o} = New Part" for o in objects)
    end = out.index("End Sub", out.index("Sub PadRefreshPanel")) + len("End Sub")
    code = out[out.index("Dim PadFilaments"):end]
    return """Option Explicit
Class Part
    Public Visible, TimerEnabled, Image
End Class
Class Fader
    Public level(12)
    Public Property Let State(ByVal i, ByVal value)
        level(i) = value
    End Property
End Class
Dim Lampz, mask, bit, first, value, i
Set Lampz = New Fader
Sub Check(ok, label)
    If Not ok Then Err.Raise 5, "panel", label
End Sub
""" + declarations + "\n" + code + """
PadInitBulbs
Check IsObject(PadBases(12)) And IsObject(PadFilaments(1)), "bulb objects"
PadPanel 5, 1 : PadRefreshPanel
Check flshBatSignal.Visible, "beacon before panel"
PadPanel 5, 0 : PadRefreshPanel
Check Not flshBatSignal.Visible, "beacon off"
For mask = 0 To 63
    For bit = 0 To 5 : PadPanel bit, (mask And 2^bit) : Next
    flshBat1.TimerEnabled = True : flshBat2.Visible = Not flshBat2.Visible
    PadRefreshPanel
    Check Not flshBat1.TimerEnabled, "old timer"
    Check CBool(BackwallArt.Image = "B66_BackwallGION") = CBool(mask And 1), "GI"
    Check flshBat1.Visible = CBool(mask And 2), "left"
    Check flshBat2.Visible = CBool(mask And 4), "center"
    Check flshBat3.Visible = CBool(mask And 8), "right"
    Check flshBatSignal.Visible = CBool(mask And 48), "combined beacon and flash"
    For first = 1 To 4 Step 3
        value = 0
        For bit = 0 To 2
            If mask And 2^(bit+first-1) Then value = value + 255*256^bit
        Next
        PadBillboard first, CLng(value)
    Next
    For i = 1 To 6
        Check CBool(Lampz.level(i)) = CBool(mask And 2^(i-1)), "billboard"
    Next
Next
WScript.Echo "ok"
"""


@pytest.mark.skipif(not shutil.which("cscript"), reason="requires Windows Script Host")
def test_lamp_in_vbscript(tmp_path):
    path = tmp_path / "batman.vbs"
    path.write_text(_lamp_scenario(), encoding="ascii")
    r = subprocess.run(["cscript", "//nologo", str(path)], capture_output=True, text=True, timeout=15)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
