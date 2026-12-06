"""Regression tests for Windows-native gameplay latency fixes."""

from pathlib import Path
import struct
import sys
from threading import Lock
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
EMU = ROOT / "tools" / "spike2_emu"
for _p in (str(ROOT), str(VPX), str(EMU)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import native_rig  # noqa: E402
import padcontroller as pc  # noqa: E402
import padsw  # noqa: E402


class _NoFlushView(bytearray):
    def flush(self):
        raise AssertionError("NativeRig shared-memory writes must not trigger NTFS FlushViewOfFile")


def _fake_native_rig():
    rig = native_rig.NativeRig.__new__(native_rig.NativeRig)
    rig.lock = Lock()
    rig.write_lock = Lock()
    rig._lost = False
    rig._confirmer = None
    rig.held = {}
    rig.alive = lambda: True
    view = _NoFlushView(4096)
    struct.pack_into("<I", view, padsw.OFF_MAGIC, padsw.MAGIC)
    struct.pack_into("<I", view, padsw.OFF_GUEST_T0, 12345)  # guest clock active
    rig.sw = SimpleNamespace(view=view)
    rig.led = SimpleNamespace(view=bytearray(16384))
    return rig, view


def test_native_rig_switch_burst_is_nonblocking_and_avoids_ntfs_flush():
    rig, view = _fake_native_rig()
    t0 = time.perf_counter()
    # Unadopted 20-switch burst (mrg[] stays 0): must NOT block for 250 ms per switch!
    for sid in range(10, 30):
        rig.set(sid, 1)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0, f"Switch burst stalled for {elapsed_ms:.1f} ms"
    assert rig._confirmer.pending() == 20
    for sid in range(10, 30):
        assert view[padsw.OFF_SCR_HELD + sid] == 1

    # Simulate guest adopting switches; tick_inputs() clears pending confirmations without flushing.
    for sid in range(10, 30):
        view[padsw.OFF_MRG + sid] = 1
    rig.tick_inputs()
    assert rig._confirmer.pending() == 0


def test_native_rig_confirmer_retries_unadopted_switch_via_tick_inputs():
    rig, view = _fake_native_rig()
    now = [100.0]
    rig._confirmer = padsw.Confirmer(view, confirm_s=0.25, retry_s=0.012, clock=lambda: now[0], flush=False)
    rig.set(59, 1)
    assert view[padsw.OFF_SCR_HELD + 59] == 1

    # After retry_s without adoption, tick flips scr_held to 0 (opposite level) for one pass
    now[0] += 0.015
    rig.tick_inputs()
    assert view[padsw.OFF_SCR_HELD + 59] == 0
    assert rig._confirmer.again == 1

    # Next retry pass restores scr_held to 1
    now[0] += 0.015
    rig.tick_inputs()
    assert view[padsw.OFF_SCR_HELD + 59] == 1

    # Guest adopts level -> confirmation completes
    view[padsw.OFF_MRG + 59] = 1
    rig.tick_inputs()
    assert rig._confirmer.pending() == 0


def test_native_poll_wait_uses_2ms_interval_instead_of_8ms(monkeypatch):
    slept = []
    monkeypatch.setattr(pc.time, "sleep", slept.append)
    bridge = pc.Bridge()
    rig, _ = _fake_native_rig()
    bridge.pipe = rig
    bridge._poll_wait()
    assert slept == [0.002]


def test_dof_output_prioritizes_solenoid_ahead_of_small_brightness_burst():
    output = pc._DofOutput()
    # Queue only 10 brightness updates (well below BRIGHTNESS_BACKLOG=64), then a flipper/bumper solenoid
    for n in range(200, 210):
        output.put(("E", n, 128), stateful=True, brightness=True)
    output.put(("S", 48, 1), stateful=True, brightness=False)
    output.put(("S", 48, 0), stateful=True, brightness=False)
    output.close()

    drained = [ev.args for ev in iter(output.take, None)]
    assert drained[:2] == [("S", 48, 1), ("S", 48, 0)]
    assert len(drained) == 12


def test_dof_output_take_batch_drains_burst_and_preserves_priority():
    output = pc._DofOutput()
    for n in range(200, 220):
        output.put(("E", n, 255), stateful=True, brightness=True)
    output.put(("S", 7, 1), stateful=True, brightness=False)
    output.close()

    batch = output.take_batch(64)
    assert batch[0].args == ("S", 7, 1)
    assert len(batch) == 21
    assert output.take_batch(64) == []


def test_dof_host_uses_batched_delivery_when_supported():
    batches = []

    class BatchedSink:
        def Init(self, *_args):
            pass

        def UpdateTableElements(self, batch):
            batches.append(list(batch))

        def Finish(self):
            pass

    host = pc.DofHost("godzilla", "test.vpx", factory=BatchedSink)
    try:
        assert host.up
        for n in range(200, 216):
            host.send_state("E", n, 128, brightness=True)
        deadline = time.monotonic() + 2
        while sum(len(b) for b in batches) < 16 and time.monotonic() < deadline:
            time.sleep(0.005)
    finally:
        host.finish()
    delivered = [item for b in batches for item in b]
    assert len(delivered) == 16


def test_place_player_skips_disk_read_when_hwnd_is_zero(monkeypatch):
    bridge = pc.Bridge()
    bridge.player_hwnd = 0
    load = Mock(side_effect=AssertionError("kit_load must not be called without a player HWND"))
    monkeypatch.setattr(pc.padlaunch, "kit_load", load)
    bridge._place_player()
    load.assert_not_called()


def test_libdof_batched_live_if_vpx109_present(tmp_path):
    real_dll = Path(r"D:\VPX 10.9\plugins\dof\dof64.dll")
    if not real_dll.is_file():
        pytest.skip("VPX 10.9 dof64.dll not present on this machine")
    base = tmp_path / "vpx109"
    cfg = base / "directoutputconfig"
    cfg.mkdir(parents=True)
    log_file = tmp_path / "libdof-batch.log"
    (cfg / "GlobalConfig_B2SServer.xml").write_text(
        f"<GlobalConfig><LogFilePattern>{log_file}</LogFilePattern><EnableLogging>true</EnableLogging></GlobalConfig>",
        encoding="utf-8",
    )
    proc = pc._LibDofProcess(str(real_dll), str(base))
    proc.Init("B2SServer", "test.vpx", "godzilla")
    try:
        batch = [("E", n, 255) for n in range(200, 264)]
        proc.UpdateTableElements(batch)
        proc.UpdateTableElements([("E", n, 0) for n in range(200, 264)])
    finally:
        proc.Finish()
    assert log_file.is_file()


def test_native_poll_idle_fast_path_skips_redundant_decodes_and_wakes_on_change(monkeypatch):
    bridge = pc.Bridge()
    rig, sw_view = _fake_native_rig()
    led = bytearray(pc.READ_N)
    struct.pack_into("<II", led, 0, pc.coilmap.PADLED_MAGIC, 9)
    rig.led = SimpleNamespace(view=bytes(led))
    rig.sw = SimpleNamespace(view=sw_view)
    rig.blocks = lambda n: (bytes(rig.led.view[:n]), bytes(sw_view[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]))
    bridge.rig = rig
    bridge.pipe = rig
    bridge.sw_ids = {(8, 3): 61}

    poll_cab = Mock()
    monkeypatch.setattr(bridge, "_poll_cabinet", poll_cab)

    # First poll decodes and publishes normally
    bridge._poll_once()
    assert poll_cab.call_count == 1
    assert bridge.polls == 1

    # Second identical idle poll hits fast path (skips cabinet/lamp/coil decode)
    bridge._poll_once()
    assert poll_cab.call_count == 1
    assert bridge.polls == 2

    # Mutating a lamp byte immediately invalidates the idle mark and decodes
    led[20] = 255
    rig.led = SimpleNamespace(view=bytes(led))
    bridge._poll_once()
    assert poll_cab.call_count == 2
    assert bridge.polls == 3


def test_runtime_exit_message_identifies_stern_watchdog_exit_5(tmp_path):
    import native_session

    normal_log = tmp_path / "normal.log"
    normal_log.write_text("[eglshim] 740 frames\n", encoding="utf-8")
    assert "The native Stern runtime exited." in native_session.runtime_exit_message(normal_log, 1)

    watchdog_by_code = native_session.runtime_exit_message(normal_log, 5)
    assert "watchdog" in watchdog_by_code and "exit 5" in watchdog_by_code

    watchdog_log = tmp_path / "watchdog.log"
    watchdog_log.write_text("[exit] status=5 from 0x1c354 tid=1000\n", encoding="utf-8")
    watchdog_by_log = native_session.runtime_exit_message(watchdog_log, None)
    assert "watchdog" in watchdog_by_log and "exit 5" in watchdog_by_log


def test_switch_writer_drains_burst_under_single_lock_pass():
    import queue

    bridge = pc.Bridge()
    rig, view = _fake_native_rig()
    bridge.pipe = rig
    delivered = []
    orig_set = rig.set

    def track(sid, level):
        delivered.append((sid, level))
        orig_set(sid, level)

    rig.set = track
    lock_acquires = 0
    real_lock = bridge._input_lock

    class CountingLock:
        def __enter__(self):
            nonlocal lock_acquires
            lock_acquires += 1
            return real_lock.__enter__()

        def __exit__(self, *args):
            return real_lock.__exit__(*args)

    bridge._input_lock = CountingLock()
    q = queue.Queue()
    bridge._input_queue = q
    for sid in range(10, 18):
        q.put((sid, 1))
    q.put(None)
    bridge._send_inputs(q)
    assert delivered == [(sid, 1) for sid in range(10, 18)]
    assert lock_acquires == 1
    assert q.unfinished_tasks == 0


def test_player_grips_hides_over_borderless_fullscreen_and_shows_when_windowed(monkeypatch):
    grips = pc.PlayerGrips.__new__(pc.PlayerGrips)
    grips.player = 1234
    grips.hwnd = 5678
    grips.placed = None
    shown = []
    positioned = []
    grips.u = SimpleNamespace(
        IsZoomed=lambda _h: 0,  # VPX 10.9 BGFX borderless fullscreen is not WS_MAXIMIZE
        ShowWindow=lambda h, cmd: shown.append(cmd),
        SetWindowPos=lambda h, _after, x, y, w, hgt, flags: positioned.append((x, y, w, hgt, flags)),
    )

    # Full-monitor borderless playfield -> hidden to preserve DXGI Independent Flip
    monkeypatch.setattr(pc.Bridge, "_client_on_screen", staticmethod(lambda _h: (0, 0, 3840, 2160)))
    monkeypatch.setattr(pc.PlayerGrips, "_covers_monitor", staticmethod(lambda _h, rect: rect == (0, 0, 3840, 2160)))
    grips._follow()
    assert shown == [0]
    assert positioned == []

    # Smaller windowed playfield -> grips shown and positioned normally
    monkeypatch.setattr(pc.Bridge, "_client_on_screen", staticmethod(lambda _h: (100, 100, 1280, 720)))
    grips._follow()
    assert positioned == [(100, 100, 1280, 720, 0x0010 | 0x0040)]



