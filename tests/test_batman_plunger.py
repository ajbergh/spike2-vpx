"""Keep Batman 66's mechanism settings separate from the balls in play."""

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


def _launch_setting():
    m = json.loads((VPX / "batman.shadow.json").read_text(encoding="utf-8"))
    source = "Const BallSize = 49\nConst Ballmass = 1.3\n"
    generated = vpxshadow.patch(source, m)[0]
    assert source in generated
    init = re.search(r"(?ims)^Sub Table1_Init\b.*?^End Sub\b", generated)[0]
    assert "Plunger.MomentumXfer" not in init and "Plunger.MechStrength" not in init
    lines = [line.strip() for line in init.splitlines() if "BSize =" in line]
    assert len(lines) == 1
    return lines[0]


def test_only_stock_trough_balls_are_adjusted():
    assert _launch_setting() == (
        "If BSize = 24.5 And Abs(BMass - 1.3) < 0.0001 Then BSize = 25 : BMass = 1"
    )


def _plunger_scenario():
    return """Option Explicit
Const BallSize = 49, Ballmass = 1.3
Dim BSize, BMass
Sub ApplySetting
    """ + _launch_setting() + """
End Sub
Sub CheckBall(radius, mass, wantRadius, wantMass)
    BSize = radius : BMass = mass
    ApplySetting
    ApplySetting
    If BSize <> wantRadius Or Abs(BMass - wantMass) > 0.00001 Then Err.Raise 5
End Sub
CheckBall BallSize / 2, Ballmass, 25, 1
CheckBall 25, 1, 25, 1
CheckBall 25, 1.3, 25, 1.3
CheckBall 24.5, 1.1, 24.5, 1.1
CheckBall 24, 1.2, 24, 1.2
If BallSize <> 49 Or Abs(Ballmass * 1.375 - 1.7875) > 0.00001 Then Err.Raise 5
WScript.Echo "ok"
"""


@pytest.mark.skipif(not shutil.which("cscript"), reason="requires Windows Script Host")
def test_plunger_in_vbscript(tmp_path):
    path = tmp_path / "batman.vbs"
    path.write_text(_plunger_scenario(), encoding="ascii")
    r = subprocess.run(["cscript", "//nologo", str(path)], capture_output=True, text=True, timeout=15)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
