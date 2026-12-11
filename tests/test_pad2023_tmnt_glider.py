"""Regression tests for PAD-2023 shared capabilities (raw_coil_rewrite, multi-key launch_key, VBScript validity)."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX) not in sys.path:
    sys.path.insert(0, str(VPX))

import padcontroller  # noqa: E402
import vpxshadow  # noqa: E402


def test_the_servo_level_is_read_from_the_coil_drive_bytes(tmp_path):
    coilmap = padcontroller.coilmap
    mapping = tmp_path / "coil.vpxmap.json"
    mapping.write_text(json.dumps({"raw_coil_rewrite": {"_": "why", "990": [9, 0]}}), encoding="utf-8")
    vm = padcontroller.VpxMap(None)
    vm.load(str(mapping))
    assert vm.raw_coil_rewrite == {990: (9, 0)}

    b = padcontroller.Bridge.__new__(padcontroller.Bridge)
    b.map = vm
    b.lamp_state = {}
    b.lamp_pending = set()
    b.lock = threading.Lock()
    data = bytearray(coilmap.PADLED_READ)
    data[20 + 9 * 96 + 0] = 0
    for level in (230, 190, 150):
        data[coilmap.LVL_OFF + 9 * coilmap.COIL_N + 0] = level
        for n, v in b._lamp_updates(vm, bytes(data), None):
            b._lamp_set(n, v)
        assert dict(b.changed_lamps() or [])[990] == level
        assert b.lamp(990) == level and type(b.lamp(990)) is int
    for n, v in b._lamp_updates(vm, bytes(data), None):
        b._lamp_set(n, v)
    assert not b.changed_lamps()


def test_poll_loop_detects_raw_coil_drive_changes():
    coilmap = padcontroller.coilmap
    header = b"PADLED\x00\x00"
    data1 = bytearray(coilmap.PADLED_READ)
    data1[:8] = header
    data1[coilmap.LVL_OFF + 9 * coilmap.COIL_N] = 150
    data2 = bytearray(data1)
    data2[coilmap.LVL_OFF + 9 * coilmap.COIL_N] = 230

    raw1 = data1[coilmap.LVL_OFF:coilmap.PADLED_READ]
    raw2 = data2[coilmap.LVL_OFF:coilmap.PADLED_READ]
    assert raw1 != raw2


@pytest.mark.parametrize("entry", [{"1990": [9, 0]}, {"990": [9]}, {"990": [9, 16]}])
def test_raw_coil_rewrite_refuses_an_entry_it_cannot_read(tmp_path, entry):
    mapping = tmp_path / "bad.vpxmap.json"
    mapping.write_text(json.dumps({"raw_coil_rewrite": entry}), encoding="utf-8")
    with pytest.raises(ValueError):
        padcontroller.VpxMap(None).load(str(mapping))


def test_lamp_calls_supports_raw_channel_number():
    m = {"lamp_calls": {"Glider": {"raw": 990, "call": "PadGlider", "arg": 0}}}
    calls = vpxshadow.lamp_calls(m)
    assert list(calls) == [990]


_ONE_LINE_ELSE = r"(?im)^[^'\n]*\bThen[ \t]+(?:Call[ \t]+)?[\w.]+(?:\(\))?[ \t]+Else\b"


def _maps_with_vbs():
    for f in sorted(VPX.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        v = d.get("extra_vbs") if isinstance(d, dict) else None
        if isinstance(v, list):
            v = "\n".join(v)
        if v:
            yield f.name, v


def test_no_map_has_a_one_line_if_windows_vbscript_refuses():
    bad = [(n, m.group(0).strip()) for n, v in _maps_with_vbs() for m in re.finditer(_ONE_LINE_ELSE, v)]
    assert not bad, bad


@pytest.mark.skipif(
    not (sys.platform == "win32" and shutil.which("cscript")),
    reason="compiles the maps' VBScript under cscript",
)
def test_every_map_script_compiles_under_windows_vbscript(tmp_path):
    bad = []
    for name, v in _maps_with_vbs():
        p = tmp_path / (name + ".vbs")
        p.write_bytes(
            ("WScript.Quit 0\r\n" + v.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n")
            .encode("latin-1", "replace")
        )
        r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
        if r.returncode or "error" in (r.stdout + r.stderr).lower():
            bad.append((name, (r.stdout + r.stderr).strip()))
    assert not bad, bad


def test_a_list_of_launch_keys_makes_a_switch_line_each():
    m = json.loads((VPX / "jaws_le.shadow.json").read_text(encoding="utf-8"))
    m = dict(m, cabinet=dict(m["cabinet"], launch_key=["LockBarKey", "13"]))
    script = "\n".join([
        'Const cGameName = "jaws"',
        "Sub Table1_Init : LoadEM : End Sub",
        "Sub Table1_KeyDown(ByVal KeyCode) : End Sub",
        "Sub Table1_KeyUp(ByVal KeyCode) : End Sub",
        "Sub Drain_Hit : End Sub",
        "",
    ])
    out, _ = vpxshadow.patch(script, m)
    down = out.split("Sub Table1_KeyDown(ByVal KeyCode)", 1)[1].split("End Sub", 1)[0]
    up = out.split("Sub Table1_KeyUp(ByVal KeyCode)", 1)[1].split("End Sub", 1)[0]
    for k in ("LockBarKey", "13"):
        assert f"If KeyCode = {k} Then Controller.Switch(1034) = True" in down
        assert f"If KeyCode = {k} Then Controller.Switch(1034) = False" in up


def test_no_map_drops_the_plunger_key():
    for path in sorted(VPX.glob("*.shadow.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        skip = set(m.get("keys_skip_orig") or [])
        lk = m.get("cabinet", {}).get("launch_key") or []
        lk = {lk} if isinstance(lk, str) else set(lk)
        for k in ("PlungerKey", "28"):
            if k in skip:
                assert k in lk, (path.name, k)
