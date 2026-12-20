"""Regression tests for PAD-2027 TMNT with Glider Remix, vpxmerge, and builds_on."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
if str(VPX) not in sys.path:
    sys.path.insert(0, str(VPX))

import padcontroller  # noqa: E402
import padvpx  # noqa: E402
import patch_turtles_le as ptl  # noqa: E402
import vpxmerge  # noqa: E402
import vpxsetup  # noqa: E402

GLIDER = VPX / "turtles_le_glider.vpxmap.json"
LE = VPX / "turtles_le.vpxmap.json"
OWN = {
    "_", "title", "output", "output_was", "table", "retrofit_timers", "repatch", "builds_on",
    "raw_coil_rewrite", "glider", "listed", "game",
    "dof_only_solenoids", "dof_only_switches", "switch_rewrite",
}


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def test_the_glider_map_is_the_le_map_plus_the_glider():
    g, le = _load(GLIDER), _load(LE)
    assert g["title"] == "turtles_le_glider" and g["game"] == "turtles_le" == le["title"]
    for k in set(g) | set(le):
        if k not in OWN:
            assert g.get(k) == le.get(k), k
    assert "listed" not in g
    assert g["dof_only_solenoids"] == le["dof_only_solenoids"]
    assert g["dof_only_switches"] == le["dof_only_switches"]
    assert g["switch_rewrite"] == le["switch_rewrite"]
    assert g["raw_coil_rewrite"]["990"] == [9, 0]
    assert g["glider"]["servo"] == 990 and g["glider"]["opto"] == 91
    lt = le["retrofit_timers"]
    assert {k: v for k, v in g["retrofit_timers"].items() if k != "PadGliderTimer"} == lt
    assert g["retrofit_timers"]["PadGliderTimer"]["interval_ms"] == 20
    assert g["repatch"][1:] == le["repatch"]
    assert g["repatch"][0]["absent"].startswith("' PAD: the glider")
    assert g["builds_on"]["url"].startswith("https://drive.google.com/drive/folders/")
    assert g["output"] == "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx"
    assert g["table"]["name"] == "Teenage Mutant Ninja Turtles LE with Glider"
    assert g["glider"]["centre"]["angle"] == 4 and g["glider"]["centre"]["model"] == 4


def test_the_glider_map_is_listed_and_loads_raw_coil_rewrite():
    info = padvpx.maps()["turtles_le_glider"]
    assert info["listed"] and info["game"] == "turtles_le"
    assert info["detect"] == padvpx.maps()["turtles_le"]["detect"]
    vm = padcontroller.VpxMap(None)
    vm.load(str(GLIDER))
    assert vm.raw_coil_rewrite[990] == (9, 0)
    assert not (VPX / "turtles_le_glider.shadow.json").exists()


def _glider_vbs():
    return "\n".join(ptl.glider_subs(_load(GLIDER)["glider"]))


def test_the_glider_code_follows_the_servo_and_reports_the_opto():
    vbs = _glider_vbs()
    assert ptl.GLIDER_MARK in vbs and _load(GLIDER)["repatch"][0]["absent"] == ptl.GLIDER_MARK
    assert "lvl = LampState(990)" in vbs
    assert "If lvl > 0 And lvl <= 170 Then" in vbs and "ElseIf lvl >= 210 Then" in vbs
    assert "Controller.Switch(1091) = on91" in vbs
    assert "GL_Timer.Enabled = False" in vbs and "GL_SetDiverter dir" in vbs
    assert "GL_SetDiverter 1" in vbs and "GL_SetDiverter 0" not in vbs
    assert "If padGliderOn = 1 Then PadGliderSteer 0" in vbs
    assert "GL_Diverter.StartAngle = 4 : GL_Diverter.EndAngle = 4 : GL_Diverter.RotateToEnd" in vbs
    assert "GL_primGlider.RotY = 4 : GL_primGlider2.RotY = 4" in vbs
    # centring overwrites the table's angles: they go back before a turn
    save = "padGliderA0 = GL_Diverter.StartAngle : padGliderA1 = GL_Diverter.EndAngle"
    assert vbs.index(save) < vbs.index("\tGL_SetDiverter 1")
    restore = ("If Not IsEmpty(padGliderA0) Then GL_Diverter.StartAngle = padGliderA0 : "
               "GL_Diverter.EndAngle = padGliderA1")
    assert vbs.index(restore) < vbs.index("\t\tGL_SetDiverter dir")
    assert "padGliderHeld.Exists(k)" in vbs and "GameTime - padGliderT0 < 3000" in vbs
    assert "If padGliderOn = 0 Then PadGliderTimer.Enabled = False" in vbs


@pytest.mark.skipif(
    not (sys.platform == "win32" and shutil.which("cscript")),
    reason="compiles the glider VBScript under cscript",
)
def test_the_glider_code_compiles_under_windows_vbscript(tmp_path):
    vbs = _glider_vbs()
    p = tmp_path / "glider.vbs"
    p.write_bytes(
        (
            "Option Explicit\r\nWScript.Quit 0\r\nDim LampState(3000), PadGliderTimer, GL_Timer, GL_Diverter, GL_primGlider, GL_primGlider2\r\n"
            "Function GetBalls : GetBalls = Array() : End Function\r\n"
            "Sub GL_SetDiverter(d) : End Sub\r\nDim Controller, GameTime\r\n"
            + vbs.replace("\r\n", "\n").replace("\n", "\r\n")
            + "\r\n"
        ).encode("latin-1")
    )
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "error" not in (r.stdout + r.stderr).lower(), r.stdout + r.stderr


def test_a_pad_table_shared_as_a_file_is_known_by_its_script(monkeypatch):
    fits = [(t, padvpx.maps()[t]) for t in ("turtles_pro", "turtles_le", "turtles_le_glider")]
    words = " ".join(padvpx.maps()["turtles_pro"]["detect"])
    assert padvpx.script_title('Const cGameName = "turtles_pro"\n') == "turtles_pro"
    assert padvpx.script_title('\tController.GameName = "turtles_le"\n') == "turtles_le"
    assert padvpx.script_title("no title here") == ""
    texts = {
        "mike": 'Const cGameName = "turtles_pro"\n' + words,
        "other": 'Const cGameName = "jaws_le"\n' + words,
        "bare": 'Const cGameName = "turtles_pro"\n',
    }
    monkeypatch.setattr(padvpx, "_table_script", lambda p: texts[p])
    assert padvpx.patch_of_this("mike", fits)
    assert not padvpx.patch_of_this("other", fits)
    assert not padvpx.patch_of_this("bare", fits)


def test_the_glider_title_waits_for_the_authors_table(monkeypatch, tmp_path, capsys):
    info = padvpx.maps()["turtles_le_glider"]
    src = tmp_path / "TMNT.vpx"
    src.write_bytes(b"")
    monkeypatch.setattr(padvpx, "fitting", lambda p, user_maps=None: [("turtles_le_glider", info)])
    monkeypatch.setattr(padvpx, "subprocess", None)
    assert padvpx.patch(str(src), title="turtles_le_glider") == 2
    out = capsys.readouterr().out
    assert "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx" in out and "drive.google.com" in out


def test_the_glider_map_keeps_its_earlier_output_name():
    info = padvpx.maps()["turtles_le_glider"]
    assert padvpx.output_names(info) == [
        "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx",
        "Teenage Mutant Ninja Turtles with Glider (PAD).vpx",
    ]


def test_patch_again_patches_a_table_under_its_earlier_name_in_place(monkeypatch, tmp_path):
    # A player's table patched before the map renamed its output keeps its
    # name (the library pairs the game with that path) and is patched again.
    info = padvpx.maps()["turtles_le_glider"]
    old_name, new_name = info["output_was"][0], info["output"]
    src = tmp_path / "TMNT.vpx"
    src.write_bytes(b"download")
    old = tmp_path / old_name
    old.write_bytes(b"his glider table")
    monkeypatch.setattr(padvpx, "fitting", lambda p, user_maps=None: [("turtles_le_glider", info)])
    monkeypatch.setattr(padvpx, "same_download", lambda out, table: False)
    monkeypatch.setattr(padvpx, "patch_of_this", lambda out, fits: out == str(old))
    monkeypatch.setattr(padvpx, "copy_backglass", lambda *a: None)

    def run(cmd, **_):
        work = Path(cmd[3])                 # padvpx.patch_cmd: py, patcher, table, outdir
        (work / new_name).write_bytes(b"fresh patch")
        (work / (new_name[:-4] + ".script.vbs")).write_text("' fresh\n", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(padvpx, "subprocess", SimpleNamespace(run=run))
    kept = []
    monkeypatch.setattr(padvpx, "keep_edits",
                        lambda table, out, fresh, work, fits, log=None: kept.append((out, fresh)))

    assert padvpx.patch(str(src), title="turtles_le_glider") == 0
    (out, fresh), = kept
    assert out == str(old)
    assert Path(fresh).name == old_name
    assert not (tmp_path / new_name).exists()


def test_the_patched_glider_table_is_found_under_its_earlier_name(tmp_path):
    info = padvpx.maps()["turtles_le_glider"]
    assert padvpx.existing_output(info, str(tmp_path)) == ""
    (tmp_path / info["output_was"][0]).write_bytes(b"")
    assert padvpx.existing_output(info, str(tmp_path)) == info["output_was"][0]
    (tmp_path / info["output"]).write_bytes(b"")
    assert padvpx.existing_output(info, str(tmp_path)) == info["output"]


def test_a_shared_pad_table_is_read_for_its_patch_again_marks(tmp_path):
    g = _load(GLIDER)
    (tmp_path / (g["output"][:-4] + ".script.vbs")).write_text("' an older patch\n", encoding="utf-8")
    assert g["repatch"][0]["why"] in vpxsetup.missed_fixes(str(tmp_path), g["output"], g["repatch"])
    assert vpxsetup.patched_script(str(tmp_path), "Missing (PAD).vpx") == ""


def test_vpxmerge_three_way_script_merge_prefers_ours_on_clash():
    base = "line1\nline2\nline3\n"
    theirs = "line1\nline2\nline3\nSub GL_Timer_Timer : End Sub\n"
    ours = "line1\nline2_pad\nline3\n"
    merged, clashes = vpxmerge.merge_text(base, theirs, ours)
    assert "line2_pad" in merged
    assert "Sub GL_Timer_Timer : End Sub" in merged
    assert clashes == []

    merged2, clashes2 = vpxmerge.merge_text(base, "line1\nline2_user\nline3\n", ours)
    assert "line2_pad" in merged2 and "line2_user" not in merged2
    assert clashes2 == [2]
