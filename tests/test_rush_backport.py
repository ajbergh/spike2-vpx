"""Regression tests for the Rush LE lighting, ramp diverter, GI, and repatch backports."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
VPX_DIR = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX_DIR) not in sys.path:
    sys.path.insert(0, str(VPX_DIR))

import padcontroller  # noqa: E402
import vpxshadow  # noqa: E402


def _load_rush_map():
    return json.loads((VPX_DIR / "rush_le.shadow.json").read_text(encoding="utf-8"))


def _sample_script():
    return "\n".join([
        "Const cGameName = \"rushle\"",
        "Sub Table1_Init : LoadEM : End Sub",
        "Sub Table1_KeyDown(ByVal KeyCode): End Sub",
        "Sub Table1_KeyUp(ByVal KeyCode): End Sub",
        "Sub Drain_Hit : End Sub",
        "Sub LeftRampTrigger_Hit : End Sub",
        "Sub RightRampTrigger_Hit : End Sub",
        "Sub StartLightSeq : End Sub",
        "Sub GiEffect : End Sub",
        "Sub LightEffect : End Sub",
        "Sub GIUpdateTimer_Timer : End Sub",
        "",
    ])


def test_rush_map_preserves_downstream_dof_fields():
    m = _load_rush_map()
    assert m["dof_only_solenoids"] == {"900": [1, 0]}


def test_rush_inserts_flashers_and_pad1953_repatch_marker():
    m = _load_rush_map()
    lamps = m["lamps"]
    assert lamps["I001"]["leds"] == [[8, 17]]
    assert lamps["I004"]["leds"] == [[8, 18]]
    assert lamps["I022"]["leds"] == [[9, 71]]
    assert lamps["I020"]["leds"] == [[9, 32]]
    assert lamps["Fl7"]["leds"] == [[9, 54]]
    assert lamps["I099"]["leds"] == [[9, 76]]
    assert lamps["FlasherLight004"]["leds"] == [[9, 77]]
    assert lamps["Flasherlight3"]["leds"] == [[8, 28]]
    assert lamps["Flasherlight002"]["leds"] == [[8, 46]]

    out, _ = vpxshadow.patch(_sample_script(), m)
    assert 'PadLamps.Add "1817", Array(I001)' in out
    assert 'PadLamps.Add "1954", Array(Fl7)' in out
    for mark in m["repatch"]:
        if "absent" in mark:
            assert mark["absent"] in out, mark


def test_rush_pad1984_ramp_diverter_and_added_gi_ownership():
    m = _load_rush_map()
    assert m["switches"]["LeftRampTrigger"]["also"] == "PadRampEnter 0"
    assert m["switches"]["RightRampTrigger"]["also"] == "PadRampEnter 1"
    assert m["solenoids"]["8"]["callback"] == "PadRampDiverter"
    assert "PadRdvCatch" in m["retrofit_triggers"]
    assert "PadRdvTimer" in m["retrofit_timers"]

    ev = m["extra_vbs"]
    assert "Eval(" not in ev and "PadRdvOwnGI" not in ev and "RushGI" not in ev
    assert 'PadRdvFork = PadHasItems("AuxGateNormal AuxGateAlternate")' in ev

    bulbs = {k: v["leds"][0] for k, v in m["lamps"].items() if k.startswith("RushGI")}
    assert bulbs == {
        **{n: [8, 1] for n in ("RushGIUpper1", "RushGIUpper2", "RushGIUpper3",
                               "RushGIUpper4", "RushGIFlippers")},
        **{n: [9, 1] for n in ("RushGIBack1", "RushGIBack2", "RushGIBack3",
                               "RushGIBack4", "RushGIScoop", "RushGIFrontScoop")},
    }
    assert all(m["lamps"][k]["optional"] is True for k in bulbs)

    # Without Mike St P's extra objects, optional GI bulbs drop quietly and PadHasItems resolves to False.
    mc = json.loads(json.dumps(m))
    base_lights = {k.lower() for k in m["lamps"] if k != "_" and not k.startswith("RushGI")}
    assert vpxshadow.drop_missing_lights(mc, base_lights) == []
    assert "RushGIUpper1" not in mc["lamps"]
    mc["_names"] = base_lights
    out, _ = vpxshadow.patch(_sample_script(), mc)
    assert 'SolCallback(8) = "PadRampDiverter"' in out
    assert "PadRampEnter 0" in out
    assert "PadRampEnter 1" in out
    assert "Sub PadRdvTimer_Timer" in out
    assert "Sub PadRdvCatch_Hit" in out
    assert "PadRdvFork = False" in out
    assert "RushGIUpper1" not in out

    # When the extra GI bulbs and fork objects exist on the table, they are kept and PadHasItems resolves to True.
    mc_full = json.loads(json.dumps(m))
    mc_full["_names"] = {n.lower() for n in bulbs} | {"auxgatenormal", "auxgatealternate"}
    out_full, _ = vpxshadow.patch(_sample_script(), mc_full)
    assert "PadRdvFork = True" in out_full
    assert "RushGIUpper1" in out_full and "RushGIBack1" in out_full


def test_rush_pad1993_right_orbit_right_ramp_and_pad1994_upward_left_orbit():
    m = _load_rush_map()
    sw = {k: v["id"] for k, v in m["switches"].items() if k != "_"}
    assert sw["Trigger7"] == 84 and sw["LL7"] == 81 and sw["RightRampTrigger"] == 86
    assert "LL4" not in sw and "LL5" not in sw
    assert {"LL4_Hit", "LL5_Hit"} <= set(m["quiet_subs"])
    assert m["switches"]["LL1"]["id"] == 88 and m["switches"]["LL1"].get("up") is True
    assert m["full_colour"] is True
    arrows = [k for k, v in m["lamps"].items() if k != "_" and v["name"].startswith("SHOOT ME ")]
    assert sorted(arrows) == sorted(k for k in m["item_fields"] if k != "_")
    assert all(m["item_fields"][k]["BWTH"] >= 40.0 and m["item_fields"][k]["FAPO"] == 2.0 for k in arrows)
    assert vpxshadow.has_items('x = PadHasItems("A B")', {"a", "b"}) == "x = True"
    assert vpxshadow.has_items('x = PadHasItems("A B")', {"a"}) == "x = False"
    assert vpxshadow.has_items('x = PadHasItems("A")', None) == "x = False"

    script = _sample_script() + "Sub LL1_Hit : End Sub\n"
    out, _ = vpxshadow.patch(script, json.loads(json.dumps(m)))
    assert "If ActiveBall.VelY < 0 Then vpmTimer.PulseSw 1088" in out


def test_rush_pad1714_wrb_gi_and_padlamphome_restore():
    m = _load_rush_map()
    assert m["lamps"]["gi007"]["rgb"] == "WRB"
    assert m["lamps"]["gi24"]["rgb"] == "WRB"

    out, _ = vpxshadow.patch(_sample_script(), m)
    assert "PadLampHome.Exists(o.Name)" in out
    assert "If v = 1 And PadLampHome.Exists(o.Name) Then" in out

    vmap = padcontroller.VpxMap("rush_le")
    assert vmap.rgb_order[1901] == "WRB"
    assert vmap.rgb_order[1801] == "WRB"
