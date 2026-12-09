"""Regression tests for the John Wick fidelity and replaced_subs backports."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
VPX_DIR = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX_DIR) not in sys.path:
    sys.path.insert(0, str(VPX_DIR))

import vpxshadow  # noqa: E402


def _load_map(name):
    return json.loads((VPX_DIR / f"{name}.shadow.json").read_text(encoding="utf-8"))


def _sample_script():
    return "\n".join([
        "Const cGameName = \"john_wick\"",
        "Sub Table1_Init",
        "\tLoadEM",
        "\tpluie.visible = 1",
        "\tTenemy5.Enabled = 0",
        "End Sub",
        "Sub Table1_KeyDown(ByVal KeyCode): End Sub",
        "Sub Table1_KeyUp(ByVal KeyCode): End Sub",
        "Sub Drain_Hit : End Sub",
        "Sub Karche_Hit : Me.DestroyBall : End Sub",
        "Sub Kexitcoffre_Hit : End Sub",
        "Sub KArche1_Hit : End Sub",
        "Sub KArche2_Hit : End Sub",
        "Sub KArche3_Hit : End Sub",
        "Sub GIUpdateTimer_Timer : End Sub",
        "Sub GiOn : End Sub",
        "Sub GiOff : End Sub",
        "Sub StartBattle : End Sub",
        "Sub UpdateBonusXLights : End Sub",
        "Sub checkarche : End Sub",
        "",
    ])


def test_john_wick_maps_preserve_downstream_dof_fields():
    for name in ("john_wick_le", "john_wick_pro"):
        m = _load_map(name)
        assert m["dof_only_solenoids"] == {"900": [1, 0]}


def test_john_wick_le_car_crate_locks_and_repatch_markers():
    m = _load_map("john_wick_le")
    out, _ = vpxshadow.patch(_sample_script(), m)
    assert "Sub Karche_Hit_orig" in out
    assert "Karche.DestroyBall" in out
    assert "Sub Karche_Hit" in out
    assert "If Not PadLockDown Then lockarche.IsDropped = 0" in out
    assert "PadCarHome" in out
    assert "PadCarOut" in out
    assert "Sub PadCarTimer_Timer" in out
    assert "Sub PadCarPunch" in out
    assert "Sub PadCrate(e)" in out
    assert "Sub PadWickBackOff" in out
    assert "Krampcoude1.Kick 90, 3, 5" in out
    assert "'PAD neutered: pluie.visible = 1" in out
    assert "PadDim = v" in out
    for mark in m["repatch"]:
        if "absent" in mark:
            assert mark["absent"] in out, mark


def test_john_wick_pro_car_crate_vuk_and_repatch_markers():
    m = _load_map("john_wick_pro")
    out, _ = vpxshadow.patch(_sample_script(), m)
    assert "PadCarHome" in out
    assert "Krampcoude1.Kick 90, 3, 5" in out
    assert "Sub PadWickBackOff" in out
    assert "'PAD neutered: pluie.visible = 1" in out
    assert "PadDim = v" in out
    for mark in m["repatch"]:
        if "absent" in mark:
            assert mark["absent"] in out, mark


def test_replaced_subs_handles_missing_and_duplicate_definitions():
    m = {
        "title": "test_game",
        "cabinet": {"start": 1036, "launch": 1034, "tilt": 1038, "slam": 1045,
                    "left_flipper": 1065, "right_flipper": 1064, "coin": 1039},
        "trough": {"drain": "Drain", "release": "BallRelease", "switches": [71, 72], "kick": [90, 4]},
        "switches": {},
        "solenoids": {"1": {"coil": [8, 1], "name": "TROUGH", "callback": "bsTrough.SolOut"}},
        "replaced_subs": ["Karche_Hit", "MissingSub_Hit"],
        "extra_vbs": "Sub Karche_Hit\n\tPadCustom\nEnd Sub\n",
    }
    src = (
        "Sub Drain_Hit : End Sub\n"
        "Sub Karche_Hit : Me.DestroyBall : End Sub\n"
        "Sub Karche_Hit : Me.DestroyBall : End Sub\n"
    )
    out, rep = vpxshadow.patch(src, m)
    assert out.count("Sub Karche_Hit_orig") == 2
    assert "Karche.DestroyBall" in out
    assert "MissingSub_Hit_orig" not in out
    assert "Sub Karche_Hit\n\tPadCustom" in out
    assert any("Karche_Hit_orig (2 definitions)" in line for line in rep)


def test_trigger_winding_normalizes_clockwise_vs_counterclockwise():
    ccw = [[0, 0], [10, 0], [10, 10], [0, 10]]
    cw = list(reversed(ccw))
    assert vpxshadow.trigger_winding(ccw) == cw
    assert vpxshadow.trigger_winding(cw) == cw
