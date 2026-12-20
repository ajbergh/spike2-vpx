"""Regression checks for the native engine video decode/seek patch and perf-report tool."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "tools" / "native-engine" / "unspike.patch"
REPORT = ROOT / "tools" / "native-engine" / "perf-report.py"


@pytest.mark.skipif(shutil.which("git") is None, reason="requires git")
def test_unspike_patch_is_valid():
    assert b"\r\n" not in PATCH.read_bytes()
    result = subprocess.run(
        ["git", "apply", "--numstat", str(PATCH)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def _load_report():
    spec = importlib.util.spec_from_file_location("perf_report", REPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_unspike_patch_includes_gpu_video_seek_fix_and_perf_monitor():
    text = PATCH.read_text(encoding="utf-8")

    # CMake links D3D11/DXGI for DXVA video decoding and compiles perf.cpp.
    assert "src/perf.cpp" in text
    assert "d3d11 dxgi" in text

    # Video decoder: D3D11 DXVA device manager + software fallback + reposition() seek avoidance.
    assert "IMFDXGIDeviceManager* gpu_manager()" in text
    assert "bool reposition(u32 start_ms)" in text
    assert "UNSPIKE_VIDEO_HW" in text
    assert "UNSPIKE_VIDEO_REOPEN" in text
    assert "Open g_clips[CHANNELS]" in text

    # Performance monitor (--perf / UNSPIKE_PERF) and guest thread naming, without unspike-vpx.dll.
    assert "+++ b/src/perf.h" in text
    assert "+++ b/src/perf.cpp" in text
    assert 'if (a == "--perf" && i + 1 < argc) wperf = wide_argv[++i];' in text
    assert '_wgetenv(L"UNSPIKE_PERF")' in text
    assert "perf::frame(" in text
    assert "src/vpx/controller.cpp" not in text


def test_perf_report_summarizes_jsonl_without_vpx_sidecar(tmp_path, monkeypatch, capsys):
    perf_report = _load_report()
    log = tmp_path / "20261210-190000-metallica.jsonl"
    rows = [
        {"hdr": 1, "version": "1.0.0", "jit": "vita3k", "game": "metallica_spike",
         "cpu": "Test CPU", "ncpu": 16, "ram_mb": 32768, "wall": 1000},
        # Skipped startup sample (t == 1)
        {"t": 1, "wall": 2000, "fps": 10.0,
         "ft": {"avg": 100.0, "p50": 100.0, "p95": 100.0, "max": 100.0},
         "hitch": [[1.0, 100.0]], "wait": 0.9, "ring_kb": 120.0, "ring_kb_max": 120.0, "cmds": 50.0,
         "cpu": 1.0, "priv_mb": 200.0, "ws_mb": 220.0, "pf": 100.0, "rd_mb": 5.0, "wr_mb": 0.1,
         "sys_busy": 0.2, "avail_mb": 20000.0,
         "ctr": {"inval": 5, "inval_kb": 10, "thr_new": 1, "thr_reuse": 0, "zero_mb": 0, "mmap_mb": 0, "view_mb": 0},
         "thr": [["guest main", 500.0, 1]], "sysn": 100, "sys": [["futex", 50, 10.0]]},
        # Good sample
        {"t": 25, "wall": 26000, "fps": 60.0,
         "ft": {"avg": 16.6, "p50": 16.6, "p95": 17.2, "max": 18.0},
         "hitch": [], "wait": 0.15, "ring_kb": 64.0, "ring_kb_max": 80.0, "cmds": 40.0,
         "cpu": 1.25, "priv_mb": 300.0, "ws_mb": 340.0, "pf": 10.0, "rd_mb": 0.2, "wr_mb": 0.0,
         "sys_busy": 0.15, "avail_mb": 19500.0,
         "gpu3d": 4.0, "gpu_vdec": 12.0, "gpu_mb": 48.0,
         "vpx": {"pid": 42, "cpu": 0.85, "priv_mb": 900.0, "ws_mb": 950.0, "gpu3d": 35.0, "gpu_mb": 600.0},
         "ctr": {"inval": 0, "inval_kb": 0, "thr_new": 0, "thr_reuse": 0, "zero_mb": 0, "mmap_mb": 0, "view_mb": 0},
         "thr": [["guest Video", 320.0, 1], ["host video 0", 45.0, 1]],
         "sysn": 200, "sys": [["read", 20, 4.0], ["futex", 80, 12.0]]},
        # Hitch sample to exercise bad-vs-good comparison
        {"t": 26, "wall": 27000, "fps": 22.0,
         "ft": {"avg": 45.0, "p50": 17.0, "p95": 120.0, "max": 120.0},
         "hitch": [[26.2, 120.0]], "wait": 0.75, "ring_kb": 70.0, "ring_kb_max": 90.0, "cmds": 42.0,
         "cpu": 1.8, "priv_mb": 310.0, "ws_mb": 350.0, "pf": 80.0, "rd_mb": 2.0, "wr_mb": 0.0,
         "sys_busy": 0.25, "avail_mb": 19400.0,
         "gpu3d": 5.0, "gpu_vdec": 18.0, "gpu_mb": 52.0,
         "vpx": {"pid": 42, "cpu": 0.9, "priv_mb": 905.0, "ws_mb": 955.0, "gpu3d": 36.0, "gpu_mb": 605.0},
         "ctr": {"inval": 4, "inval_kb": 8, "thr_new": 0, "thr_reuse": 1, "zero_mb": 0, "mmap_mb": 0, "view_mb": 0},
         "thr": [["guest Video", 610.0, 1], ["host video 0", 90.0, 1]],
         "sysn": 300, "sys": [["mprotect", 30, 15.0], ["futex", 100, 20.0]]},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    monkeypatch.setattr(sys, "argv", [str(REPORT), str(tmp_path), "--skip", "20"])
    perf_report.main()
    out = capsys.readouterr().out
    assert "metallica_spike" in out
    assert "s2v-engine.exe" in out
    assert "video decode 15 %" in out
    assert "1 seconds with a game-screen hitch or < 27 fps, against the 1 others" in out
    assert "mprotect +15" in out
    assert "25-26" in out
