"""Regression tests for the TMNT mechanics and lighting backports."""

import json
from pathlib import Path
import struct
import sys
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
VPX_DIR = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX_DIR) not in sys.path:
    sys.path.insert(0, str(VPX_DIR))

import patch_turtles_le as tm  # noqa: E402
import vpxfile  # noqa: E402


def _load_map(name):
    return json.loads((VPX_DIR / f"{name}.vpxmap.json").read_text(encoding="utf-8"))


def _patch_sample(name, src=None):
    m = _load_map(name)
    if src is None:
        src = "\n".join([
            "SolCallback(1) = \"SolTrough\"",
            "Sub Table1_Init",
            "\tCreatBalls",
            '\t.CreateEvents "ttPizza"',
            "End Sub",
            "Sub SolLFlipper(Enabled)",
            "\tLeftFlipper.RotateToEnd : LeftFlipper1.RotateToEnd",
            "End Sub",
            "Sub UpdateLamps",
            "\tNFadeL 1, L1",
            "End Sub",
            "Sub LampFlasher",
            "\tIf LampState(61) = 1 Then",
            "\t\tflasher15.State = 1",
            "\t\tflasher16.State = 1",
            "\tElse",
            "\t\tflasher15.State = 0",
            "\t\tflasher16.State = 0",
            "\tEnd If",
            "End Sub",
            "Sub table1_KeyDown(ByVal keycode)",
            "End Sub",
            "Sub table1_KeyUp(ByVal keycode)",
            "End Sub",
            "Sub t25_Hit:vpmTimer.PulseSw(25):End Sub",
            "",
        ])
    out, rep = tm.patch_script(src, m)
    return out, rep, m


def test_tmnt_maps_preserve_downstream_dof_fields():
    le = _load_map("turtles_le")
    pro = _load_map("turtles_pro")
    assert le["dof_only_solenoids"] == {"900": [1, 0]}
    assert pro["dof_only_solenoids"] == {"900": [1, 0]}
    assert le["dof_only_switches"]["7"] == 45
    assert pro["dof_only_switches"]["7"] == 45
    assert le["switch_rewrite"]["7"] == 45
    assert pro["switch_rewrite"]["7"] == 45
    assert "f22" in le["lamps"]
    assert [9, 0] not in le["gi_leds"]["leds"]
    assert [9, 1] not in le["gi_leds"]["leds"]
    assert [9, 2] in le["gi_leds"]["leds"]


def test_tmnt_ramp_signs_lit_overlays_and_repatch_markers():
    for name in ("turtles_pro", "turtles_le"):
        out, _, m = _patch_sample(name)
        assert tm.FACE_MARK in out
        assert tm.DOME_MARK in out
        assert tm.PIZZA_MAG_MARK in out
        assert tm.UP_FLIP_MARK in out
        assert tm.HEAL_TICK_MARK in out
        assert "Sub PadLitOverlay(nr, obj)" in out
        assert "PadLitOverlay 1949, PadDomeTrainingLeft" in out
        assert "PadLitOverlay 1962, PadDomeTrainingRight" in out
        for mark in m["repatch"]:
            if "absent" in mark:
                assert mark["absent"] in out, (name, mark)
        if name == "turtles_le":
            assert "bsVan.InitKick sw41, 190, 7" in out
        else:
            assert "bsVan.InitKick PadVanExit, 180, 1" in out


def test_tmnt_pizza_magnet_and_pro_flipper_and_orbit_flashers():
    out, _, _ = _patch_sample("turtles_pro")
    assert 'SolCallback(8) = "PadPizzaMagnet"' in out
    assert "Set padPizzaMag = New cvpmMagnet" in out
    assert "padPizzaMag.InitMagnet PizzaTrigger, 25" in out
    assert "Sub PizzaTrigger_Hit" in out
    assert 'SolCallback(sULFlipper) = "SolULFlipper"' in out
    assert "LeftFlipper1.RotateToEnd" not in out.split("Sub SolLFlipper", 1)[1].split("End Sub", 1)[0]
    assert "Sub SolULFlipper(Enabled)" in out
    assert "bsVan.InitKick PadVanExit, 180, 1" in out
    assert tm.ORBIT_MARK in out
    assert "If LampState(1863) = 1 Then" in out
    assert "\tPadVanHeal" in out
    assert "GameTime - padLairArmT >" in out


def test_clip_mesh_and_lit_overlay_keep_uv_half_and_clear_static_flag():
    verts = [
        (0.0, 0.0, 10.0, 0.0, 0.0, 1.0, 0.0, 0.0),
        (10.0, 0.0, 10.0, 0.0, 0.0, 1.0, 1.0, 0.0),
        (10.0, 10.0, 10.0, 0.0, 0.0, 1.0, 1.0, 1.0),
        (0.0, 10.0, 10.0, 0.0, 0.0, 1.0, 0.0, 1.0),
    ]
    idx = (0, 1, 2, 0, 2, 3)
    cv, ci = tm.clip_mesh(verts, idx, (0.0, 0.0, 1.0, 0.47))
    assert ci and len(ci) % 3 == 0
    assert all(0.0 <= p[7] <= 0.47 + 1e-6 for p in cv)
    assert max(p[7] for p in cv) >= 0.47 - 1e-6

    vb = b"".join(struct.pack("<8f", *v) for v in verts)
    ib = struct.pack("<6H", *idx)
    cx, cj = zlib.compress(vb), zlib.compress(ib)
    src = b"dummy"
    records = [
        ("VPOS", struct.pack("<ff", 100.0, 200.0), 4),
        ("M3VN", struct.pack("<i", 4), 4),
        ("M3FN", struct.pack("<i", 6), 4),
        ("M3CX", cx, 4),
        ("M3CI", cj, 4),
        ("STRE", struct.pack("<i", 1), 4),
        ("DILT", struct.pack("<f", 0.5), 4),
    ]
    captured = {}

    def fake_set_fields(_item, fields):
        captured.update(fields)
        return b"patched"

    with patch.object(vpxfile, "item_records", return_value=records), \
            patch.object(vpxfile, "clone_item", return_value=b"cloned"), \
            patch.object(vpxfile, "set_fields", side_effect=fake_set_fields):
        out = tm.lit_overlay(src, "PadSignTrainingLeft", {"uv": [0.0, 0.0, 1.0, 0.47], "lift": 0.05})
    assert out == b"patched"
    assert struct.unpack("<i", captured["TVIS"])[0] == 0
    assert struct.unpack("<i", captured["ADDB"])[0] == 1
    assert struct.unpack("<i", captured["STRE"])[0] == 0
    assert struct.unpack("<f", captured["DILT"])[0] == 1.0
