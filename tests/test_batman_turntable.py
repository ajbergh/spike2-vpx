"""Batman 66 1.1.0. Only synthetic handlers and balls are needed."""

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

SAMPLE = """Const myVersion = "1.1.0"
Sub Table1_Init : End Sub
Sub tmrTurntable_Timer()
    If tmrTurntable.UserValue > CurMechPos Then
    End If
End Sub
Sub UpdateJokerMech(a,b,c)
    RotatingPFAGuard.IsDropped=False
End Sub
Sub UpdatePFA_Timer
    If bGameInPlay = False Then ' test
        EmptyBallLock
    End If
    UpdateObjects
End Sub
Sub tmrFake_Timer
End Sub
Sub EmptyBallLock
    vpmTimer.AddTimer 3000, "RPFA_BallLockPos1.Collidable=True:RPFA_BallLockPost.Visible=True '"
End Sub
Sub Other
    UpdateObjects
    RotatingPFAGuard.IsDropped = False
End Sub
"""


def _patch(text=SAMPLE):
    m = json.loads((VPX / "batman.shadow.json").read_text(encoding="utf-8"))
    return vpxshadow.patch(text, m)[0]


def _sub(out, name):
    return re.search(rf"(?ims)^Sub {name}\b.*?^End Sub\b", out)[0] + "\n"


def test_lock_hooks_preserve_helper_guard_and_other_subs():
    out = _patch(SAMPLE.replace("\n", "\r\n")).replace("\r\n", "\n")
    assert "PadPickUp" in _sub(out, "tmrTurntable_Timer")
    assert "PadGuardClear()" in _sub(out, "UpdateJokerMech")
    assert "PadAlignPost" in _sub(out, "UpdatePFA_Timer")
    assert "UpdateObjects\n\tPadMoveLocks" in _sub(out, "UpdatePFA_Timer")
    assert "Not UpdatePFA.Enabled Then PadMoveLocks" in _sub(out, "tmrFake_Timer")
    assert "PadPostUntil = GameTime + 3000" in _sub(out, "EmptyBallLock")
    assert "vpmTimer.AddTimer 3000" not in out
    assert _sub(out, "Other") == _sub(SAMPLE, "Other")
    assert "Controller.PadGetSwitches(Array(" in out
    assert 'SolCallback(8) = "PadLockRelease"' in out
    assert "And Not tmrTurntable.Enabled And Not UpdatePFA.Enabled" in _sub(out, "PadApplyGate")
    for i in range(1, 4):
        for event, state in [("Hit", True), ("UnHit", False)]:
            handler = _sub(out, f"trgBallLock{i}_{event}")
            assert handler.index("If PadHelperBall() Then Exit Sub") < handler.index(f"PadLockEdge {i}, {state}")


@pytest.mark.parametrize("replacement", ["OtherCall", "UpdateObjects\n    UpdateObjects"])
def test_missing_or_ambiguous_animation_hook_stops_preparation(replacement):
    with pytest.raises(ValueError, match="UpdatePFA_Timer"):
        _patch(SAMPLE.replace("UpdateObjects", replacement, 1))


def test_incomplete_table_cannot_skip_all_the_animation_hooks():
    with pytest.raises(ValueError, match="tmrTurntable_Timer"):
        _patch("Sub Table1_Init : End Sub")


def _lock_scenario():
    out = _patch()
    code = out[out.index("Dim PadSlotId"):out.index("Function PadHelperBall")]
    return """Option Explicit
Const kTT_Batcave = 174, kTT_TV = -8, Pi = 3.14159265359
Class Part
    Public ID, X, Y, Z, Radius, VelX, VelY, VelZ, Enabled, Visible, Collidable
End Class
Class Switches
    Public state(1102)
    Public Property Let Switch(ByVal n, ByVal value)
        state(n) = value
    End Property
End Class
Dim Controller, ActiveBall, RotatingPFA, UpdatePFA, RPFA_BallLockPos1, RPFA_BallLockPost
Dim GameTime, InPos, ball(3), i, stepNo, loose, balls, dx, dy
Set Controller = New Switches
Set RotatingPFA = New Part : RotatingPFA.X = 309.7 : RotatingPFA.Y = 295.3
Set UpdatePFA = New Part
Set RPFA_BallLockPos1 = New Part : RPFA_BallLockPos1.X = 190.8 : RPFA_BallLockPos1.Y = 401.1 : Set RPFA_BallLockPost = New Part
Function GetBalls()
    GetBalls = balls
End Function
Sub Check(ok, label)
    If Not ok Then Err.Raise 5, "turntable", label
End Sub
""" + code + """
For i = 1 To 3
    Set ball(i) = New Part : Set ActiveBall = ball(i)
    ActiveBall.ID = i : ActiveBall.Radius = 24.5
    ActiveBall.X = 490 - 19*i : ActiveBall.Y = 357 - 46*i
    PadLockEdge i, True
Next
Set loose = New Part : loose.ID = 10 : loose.Radius = 24.5
Set ActiveBall = loose : PadLockEdge 1, False
Check Controller.state(1100), "unrelated unhit"
balls = Array(ball(1), ball(2), ball(3), loose)
InPos = kTT_Batcave : UpdatePFA.Enabled = True : PadPickUp
Check PadRiders = 3 And Not PadGuardClear(), "guard protects a loose ball"
balls = Array(ball(1), ball(2), ball(3))
Check PadGuardClear(), "all three aboard"
Set ActiveBall = ball(1) : PadLockEdge 1, False
Check Controller.state(1100), "fixed trigger unhit while moving"
For stepNo = 0 To 364
    InPos = kTT_Batcave - stepNo * 0.5
    PadMoveLocks
    For i = 1 To 3
        Check ball(i).Z = ball(i).Radius And ball(i).VelZ = 0, "unsupported"
        If i > 1 Then
            dx = ball(i).X - ball(i-1).X : dy = ball(i).Y - ball(i-1).Y
            Check dx*dx + dy*dy >= 2401, "overlap"
        End If
    Next
Next
UpdatePFA.Enabled = False : RPFA_BallLockPos1.Collidable = True
PadMoveLocks
Check PadRiders = 3, "wait for release"
GameTime = 100 : PadLockRelease True : PadAlignPost : PadMoveLocks
GameTime = 2110 : PadLockPostUp
Check PadLeaving = 3 And Not RPFA_BallLockPos1.Collidable, "held coil"
PadLockRelease False
For i = 1 To 3
    PadLockPostUp
    Check Not RPFA_BallLockPos1.Collidable, "post closed on a ball"
    Check ball(i).X > 140 And ball(i).X < 210, "wrong outlet"
    ball(i).X = 350 : PadCheckExit
    Check PadLeaving = 3-i And Not Controller.state(1099+i), "switch did not clear"
Next
PadLockPostUp
Check RPFA_BallLockPos1.Collidable And RPFA_BallLockPost.Visible, "post did not reset"
' One locked ball leaves while the disc's hidden ball (ID 0) rests in the lane.
Set loose = New Part : loose.ID = 0 : loose.Radius = 17.5 : loose.X = 243.9 : loose.Y = 226.3
Set ActiveBall = ball(1)
ActiveBall.X = 471 : ActiveBall.Y = 311 : PadLockEdge 1, True
balls = Array(loose, ball(1))
InPos = kTT_Batcave : UpdatePFA.Enabled = True : PadPickUp
Check PadRiders = 1, "one ball aboard"
InPos = kTT_TV : UpdatePFA.Enabled = False
PadLockRelease True : PadMoveLocks : PadLockRelease False : PadCheckExit
Check Controller.state(1100), "switch opened before the ball left"
ball(1).Y = 600 : PadCheckExit
Check PadLeaving = 0 And Not Controller.state(1100), "hidden ball held the lock switch"
' The release was asked for during the turn and its two seconds ran out before arrival.
GameTime = 10000 : PadLockPostUp
ActiveBall.X = 471 : ActiveBall.Y = 311 : PadLockEdge 1, True
InPos = kTT_Batcave : UpdatePFA.Enabled = True : PadPickUp
PadLockRelease True : PadLockRelease False
GameTime = 12100 : PadLockPostUp
InPos = kTT_TV : UpdatePFA.Enabled = False : PadAlignPost : PadMoveLocks
Check PadLeaving = 1, "late release"
ball(1).Y = ball(1).Y + 30 : PadCheckExit : PadLockPostUp
Check PadLeaving = 0 And Not RPFA_BallLockPos1.Collidable, "post closed above a leaving ball"
GameTime = 14200 : ball(1).Y = 401 : PadLockPostUp
Check Not RPFA_BallLockPos1.Collidable, "post closed through a slow ball"
ball(1).Y = 460 : PadLockPostUp
Check RPFA_BallLockPos1.Collidable, "post did not reset after the slow ball"
WScript.Echo "ok"
"""


@pytest.mark.skipif(not shutil.which("cscript"), reason="requires Windows Script Host")
def test_lock_in_vbscript(tmp_path):
    path = tmp_path / "batman.vbs"
    path.write_text(_lock_scenario(), encoding="ascii")
    r = subprocess.run(["cscript", "//nologo", str(path)], capture_output=True, text=True, timeout=15)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
