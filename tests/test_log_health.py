from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "tools" / "spike2_emu" / "vpx")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import vpxsetup  # noqa: E402
from spike2_vpx import log_health  # noqa: E402

VID = "[vid] ch0 handed the game 62 frames in 2000 ms (30.9/s)  late 0  early 1  worst gap {gap} ms  handoff avg 89 us worst 4761 us"


def test_summary_separates_expected_noise_from_attention():
    text = "\n".join((
        "ExchangeData: read failed (received 0, expected length=13), timed ou" + VID.format(gap=190),
        "[nbsilent] t=9649 node=2 want=13 ctr=0",
        "[ERR] Error in opening firmware binary file",
        "[eglshim] 20 frames in 6794 ms = 2.9 fps",
        "[eglshim] 600 frames in 25000 ms = 22.0 fps",
        "(process:1): GStreamer-WARNING **: plugin failed",
    ))
    findings = "\n".join(log_health.summarize(text))
    assert "2 node-board probe line(s)" in findings
    assert "1 GStreamer plugin-scan" in findings
    assert "VPU firmware" in findings
    assert "22.0 fps" in findings and "2.9" not in findings
    assert "1 video interval(s)" in findings


def test_healthy_log_has_no_attention_findings():
    text = "[eglshim] 600 frames in 20000 ms = 29.8 fps\n" + VID.format(gap=33)
    assert log_health.summarize(text) == []


def test_dof_hint_for_missing_cabinet_xml():
    assert log_health.dof_hints("launch: DOF auto strips: No Cabinet.xml detected.")
    assert log_health.dof_hints("everything fine") == []


def test_renderer_advice_only_for_opengl_with_directx9_beside_it(tmp_path, monkeypatch):
    monkeypatch.setattr(vpxsetup, "legacy_native_player_supported", lambda _exe: True)
    gl = tmp_path / "VPinballX_GL64.exe"
    gl.touch()
    assert vpxsetup.renderer_advice(gl) == ""
    (tmp_path / "VPinballX64.exe").touch()
    assert "DirectX 9" in vpxsetup.renderer_advice(gl)
    assert vpxsetup.renderer_advice(tmp_path / "VPinballX64.exe") == ""


def test_summary_tracks_host_display_fps_video_gpu_fallback_and_vr_advice():
    text = "\n".join((
        "[video] decoder: software (no D3D11 video device)",
        "[video] ch0 GPU decoding failed (decode error): software for this clip",
        "[display] 20.5 fps (1200 frames)",
    ))
    desktop = "\n".join(log_health.summarize(text))
    opengl_with_dx9 = "\n".join(log_health.summarize(text, renderer_hint="Try VPinballX64.exe"))
    vr = "\n".join(log_health.summarize(text, vr=True, renderer_hint="Try VPinballX64.exe"))
    assert "software (no D3D11 video device)" in desktop
    assert "GPU video decoding failed 1 time(s)" in desktop
    assert "DirectX 9" not in desktop
    assert "DirectX 9" in opengl_with_dx9
    assert "DirectX 9" not in vr
    assert "20.5 fps" in vr


def test_summary_ignores_display_startup_and_single_transient_dip():
    boot_only = "[display] 10.3 fps (31 frames)\n"
    assert log_health.summarize(boot_only) == []

    recovered = "\n".join((
        "[display] 10.3 fps (31 frames)",
        "[display] 18.0 fps (90 frames)",
        "[display] 60.0 fps (180 frames)",
        "[display] 60.0 fps (180 frames)",
    ))
    assert log_health.summarize(recovered) == []
