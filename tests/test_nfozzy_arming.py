"""Regression tests for PAD-2018 automatic nFozzy flipper tricks arming."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX_DIR = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX_DIR) not in sys.path:
    sys.path.insert(0, str(VPX_DIR))

import vpxshadow  # noqa: E402


MINI_SHADOW = {
    "title": "mini",
    "detect": ["Mini"],
    "cabinet": {"start": 1001, "left_flipper": 1002, "right_flipper": 1003},
    "trough": {"drain": "Drain", "switches": [1], "balls": 1, "release": 1, "kick": [1, 1]},
    "switches": {"Drain": {"id": 1}},
    "solenoids": {"1": {"coil": [8, 0], "name": "TROUGH", "callback": "SolTrough"}},
    "lamps": {},
}

NFOZZY_TRIBUTE = "\n".join([
    'Const cGameName = "mini"',
    "Sub Table1_Init : LoadEM : End Sub",
    "Dim LFPress, RFPress",
    "Sub Table1_KeyDown(ByVal keycode)",
    "    If keycode = LeftFlipperKey Then FlipperActivate LeftFlipper, LFPress : SolLFlipper True",
    "    If keycode = RightFlipperKey Then FlipperActivate RightFlipper, RFPress : SolRFlipper True",
    "End Sub",
    "Sub Table1_KeyUp(ByVal keycode)",
    "    If keycode = LeftFlipperKey Then FlipperDeActivate LeftFlipper, LFPress : SolLFlipper False",
    "    If keycode = RightFlipperKey Then FlipperDeActivate RightFlipper, RFPress : SolRFlipper False",
    "End Sub",
    "Sub FlipperActivate(Flipper, FlipperPress) : FlipperPress = 1 : End Sub",
    "Sub FlipperDeactivate(Flipper, FlipperPress) : FlipperPress = 0 : End Sub",
    "Sub SolLFlipper(Enabled) : LeftFlipper.RotateToEnd : End Sub",
    "Sub SolRFlipper(Enabled) : RightFlipper.RotateToEnd : End Sub",
    "Sub Drain_Hit : End Sub",
    "",
])


def test_shadow_arms_nfozzy_from_the_machines_flipper_coils():
    out, rep = vpxshadow.patch(NFOZZY_TRIBUTE, json.loads(json.dumps(MINI_SHADOW)))
    for const, bat, press, sub in (
        ("sLLFlipper", "LeftFlipper", "LFPress", "SolLFlipper"),
        ("sLRFlipper", "RightFlipper", "RFPress", "SolRFlipper"),
    ):
        assert (
            f"Sub PadNfz_{const}(e)\n\tIf CBool(e) Then\n"
            f"\t\tIf {press} <> 1 Then FlipperActivate {bat}, {press}\n"
            f"\tElse\n"
            f"\t\tIf {press} = 1 Then FlipperDeActivate {bat}, {press}\n"
            f"\tEnd If\n\t{sub} e\nEnd Sub"
        ) in out
        assert f'SolCallback({const}) = "PadNfz_{const}"' in out
    assert any("nFozzy" in r for r in rep)
    assert out.count("End Sub") == len(re.findall(r"(?im)^\s*(?:public |private )?sub\s", out))

    m = json.loads(json.dumps(MINI_SHADOW))
    m["flipper_flag"] = "bGameInPlay"
    m["flipper_dof"] = {"sLLFlipper": 101}
    out, _ = vpxshadow.patch(NFOZZY_TRIBUTE, m)
    assert "Sub PadFlipOn_sLLFlipper(e)\n\tDim was : was = bGameInPlay\n\tbGameInPlay = True\n\tPadNfz_sLLFlipper e\n" in out
    assert "Sub PadFlip_sLLFlipper(e)\n\tPadFlipOn_sLLFlipper e\n" in out


def test_shadow_leaves_nfozzy_alone_where_it_is_armed_or_absent():
    plain = NFOZZY_TRIBUTE.replace("FlipperActivate", "NoOpActivate").replace("FlipperDeactivate", "NoOpDeactivate")
    out, rep = vpxshadow.patch(plain, json.loads(json.dumps(MINI_SHADOW)))
    assert "PadNfz" not in out and not any("nFozzy" in r for r in rep)

    m = json.loads(json.dumps(MINI_SHADOW))
    m["flippers"] = {"sLLFlipper": "PadLFlip", "sLRFlipper": "SolRFlipper"}
    m["extra_vbs"] = (
        "Sub PadLFlip(e)\n\tIf CBool(e) Then FlipperActivate LeftFlipper, LFPress "
        "Else FlipperDeActivate LeftFlipper, LFPress\n\tSolLFlipper e\nEnd Sub\n"
    )
    out, _ = vpxshadow.patch(NFOZZY_TRIBUTE, m)
    assert "Sub PadNfz_sLLFlipper" not in out and "Sub PadNfz_sLRFlipper" in out

    t = NFOZZY_TRIBUTE.replace(
        "Sub SolLFlipper(Enabled) : LeftFlipper.RotateToEnd : End Sub",
        "Sub SolLFlipper(Enabled) : FlipperActivate LeftFlipper, LFPress : LeftFlipper.RotateToEnd : End Sub",
    ).replace(
        "Sub SolRFlipper(Enabled) : RightFlipper.RotateToEnd : End Sub",
        "Sub SolRFlipper(Enabled) : RFPress = 1 : RightFlipper.RotateToEnd : End Sub",
    )
    out, _ = vpxshadow.patch(t, json.loads(json.dumps(MINI_SHADOW)))
    assert "PadNfz" not in out

    t_commented = NFOZZY_TRIBUTE.replace("Then FlipperActivate", "Then 'FlipperActivate")
    out, rep = vpxshadow.patch(t_commented, json.loads(json.dumps(MINI_SHADOW)))
    assert "PadNfz" not in out and any("never calls it" in r for r in rep)

    m_off = json.loads(json.dumps(MINI_SHADOW))
    m_off["nfozzy_arm"] = False
    assert "PadNfz" not in vpxshadow.patch(NFOZZY_TRIBUTE, m_off)[0]


def test_shadow_finds_nfozzys_bat_through_its_polarity_object_or_key():
    t = NFOZZY_TRIBUTE.replace(
        "Sub SolLFlipper(Enabled) : LeftFlipper.RotateToEnd : End Sub",
        "Sub SolLFlipper(Enabled) : LF.Fire : End Sub\nLF.Object = LeftFlipper",
    ).replace(
        "Sub SolRFlipper(Enabled) : RightFlipper.RotateToEnd : End Sub",
        "Sub SolRFlipper(Enabled) : RF.Fire : End Sub",
    )
    out, rep = vpxshadow.patch(t, json.loads(json.dumps(MINI_SHADOW)))
    assert "If LFPress <> 1 Then FlipperActivate LeftFlipper, LFPress" in out
    assert "If RFPress <> 1 Then FlipperActivate RightFlipper, RFPress" in out
    assert not any(r.startswith("WARNING: nFozzy") for r in rep)

    t2 = t.replace("LF.Object = LeftFlipper", 'LF.SetObjects "LF", LeftFlipper, TriggerLF')
    out, _ = vpxshadow.patch(t2, json.loads(json.dumps(MINI_SHADOW)))
    assert "If LFPress <> 1 Then FlipperActivate LeftFlipper, LFPress" in out

    t3 = (
        t.replace("Sub Table1_KeyDown(ByVal keycode)", "Sub Hook_KeyDown(ByVal keycode)")
        .replace(
            "Then FlipperActivate LeftFlipper, LFPress : SolLFlipper True",
            "Then LFPress = 1 : SolLFlipper True\n    If keycode = KeyUpperLeft Then Beep",
        )
        .replace(
            "Then FlipperActivate RightFlipper, RFPress : SolRFlipper True",
            "Then RFPress = 1 : SolRFlipper True",
        )
    )
    out, _ = vpxshadow.patch(t3, json.loads(json.dumps(MINI_SHADOW)))
    assert "Sub PadNfz_sLLFlipper(e)\n\tIf CBool(e) Then\n\t\tLFPress = 1\n\tElse\n\t\tLFPress = 0\n" in out
    assert "\t\tRFPress = 1\n" in out

    m = json.loads(json.dumps(MINI_SHADOW))
    m["nfozzy_arm"] = {"sLLFlipper": [["LeftFlipper", "LFPress"]]}
    out, _ = vpxshadow.patch(t, m)
    assert "Sub PadNfz_sLLFlipper" in out and "Sub PadNfz_sLRFlipper" not in out


def test_bats_moved_reads_code_not_comments():
    lines = [
        "Sub SolURFlipper(e)",
        "\tRightFlipper1.RotateToEnd 'rightflipper.rotatetoend",
        '\tPlaySound "it\'s" : UpperFlip.Fire',
        "End Sub",
    ]
    assert vpxshadow.bats_moved(lines, "SolURFlipper") == {"rightflipper1", "upperflip"}


@pytest.mark.skipif(
    not (sys.platform == "win32" and shutil.which("cscript")),
    reason="runs the bridge's VBScript under cscript",
)
def test_nfozzy_arming_follows_the_coils_edges(tmp_path):
    out, _ = vpxshadow.patch(NFOZZY_TRIBUTE, json.loads(json.dumps(MINI_SHADOW)))
    body = re.search(r"Sub PadNfz_sLLFlipper\(e\).*?End Sub", out, re.S).group(0)
    vbs = (
        "Dim LFPress, acts, deacts, flips\nacts = 0 : deacts = 0 : flips = 0\n"
        "Sub FlipperActivate(f, p) : p = 1 : acts = acts + 1 : End Sub\n"
        "Sub FlipperDeActivate(f, p) : p = 0 : deacts = deacts + 1 : End Sub\n"
        "Sub SolLFlipper(e) : flips = flips + 1 : End Sub\nDim LeftFlipper\n"
        + body
        + "\nPadNfz_sLLFlipper 0\nPadNfz_sLLFlipper 1\nPadNfz_sLLFlipper 255\n"
        "PadNfz_sLLFlipper 0\nPadNfz_sLLFlipper 0\n"
        'WScript.Echo acts & " " & deacts & " " & flips & " " & LFPress\n'
    )
    f = tmp_path / "nfz.vbs"
    f.write_text(vbs, encoding="utf-8")
    r = subprocess.run(["cscript", "//nologo", str(f)], capture_output=True, text=True)
    assert r.stdout.split() == ["1", "1", "5", "0"], r.stdout + r.stderr
