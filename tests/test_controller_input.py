"""Controller input, pause, and shared switch protocol tests."""

from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
import struct
import sys
from threading import Event
from unittest.mock import Mock, call

import pytest

RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
sys.path[:0] = [str(RIG), str(RIG / "vpx")]
import padsw  # noqa: E402
import padcontroller as pc  # noqa: E402
import padlink  # noqa: E402
import swkeys  # noqa: E402
from test_spike2_switch_delivery import Block, Shim  # noqa: E402


def test_switch_helper_keeps_held_switch_at_eof():
    block = Block(4096)
    Shim(padsw, block).prime()
    holder = swkeys.Holder(block)
    holder.handle(swkeys.parse("66 1"))
    assert block[padsw.OFF_SCR_HELD + 66] == 1
    holder.handle(swkeys.parse("keep"))
    holder.release()
    assert block[padsw.OFF_SCR_HELD + 66] == 1


@pytest.fixture
def pause_bridge(monkeypatch):
    bridge = pc.Bridge()
    bridge.attached = True
    process = Mock()
    process.poll.return_value = None
    bridge.pipe = Mock(spec=["pause"])
    bridge.pipe.pause.return_value = process
    bridge.rig = Mock(share=True)
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc, "kit_window_in_front", lambda: False)
    monkeypatch.setattr(bridge, "_release_buttons", Mock())
    return bridge, process, clock


def pause_snapshot(paused, requests=0, handled=None):
    data = bytearray(padsw.PAUSE_STATUS_SIZE)
    struct.pack_into("<III", data, padsw.OFF_PAUSED, paused, 0, requests)
    if handled is not None:
        struct.pack_into("<II", data, padsw.OFF_PAUSE_ACK, handled, 1)
    return bytes(data)


@pytest.mark.parametrize("data", [None, bytes(padsw.OFF_PAUSED + 1), pause_snapshot(2)])
def test_pause_ignores_unavailable_or_invalid_flag(monkeypatch, pause_bridge, data):
    bridge, _, _ = pause_bridge
    monkeypatch.setattr(pc, "read_block", Mock(return_value=data))

    bridge.set_pause(False)
    bridge._retry_pause()

    bridge.pipe.pause.assert_not_called()
    assert bridge._pending_pause == 0


def test_pending_resume_waits_for_confirmation(monkeypatch, pause_bridge):
    bridge, _, clock = pause_bridge
    flag_reads = iter([None, pause_snapshot(1), pause_snapshot(1, 1), pause_snapshot(0, 1)])
    monkeypatch.setattr(pc, "read_block",
                        lambda path, size: next(flag_reads) if size == padsw.PAUSE_STATUS_SIZE else None)

    bridge.set_pause(False)
    bridge._poll_once()
    bridge.pipe.pause.assert_not_called()

    clock.return_value += 0.25
    bridge._poll_once()
    assert bridge._pending_pause == 0
    clock.return_value += 0.25
    bridge._poll_once()
    assert bridge._pending_pause == 0
    clock.return_value += 0.25
    bridge._poll_once()

    bridge.pipe.pause.assert_called_once_with()
    assert bridge._pending_pause is None


def test_new_pause_request_waits_for_an_inflight_resume(monkeypatch, pause_bridge):
    bridge, process, clock = pause_bridge
    read = Mock(side_effect=[pause_snapshot(1), pause_snapshot(1, 1),
                             pause_snapshot(0, 1), pause_snapshot(1, 2)])
    monkeypatch.setattr(pc, "read_block", read)

    bridge.set_pause(False)
    bridge._retry_pause()
    bridge.set_pause(True)
    process.poll.return_value = 0
    bridge._retry_pause()
    bridge.pipe.pause.assert_called_once()
    assert bridge._pending_pause == 1

    clock.return_value += 0.25
    process.poll.return_value = None
    bridge._retry_pause()
    assert bridge.pipe.pause.call_count == 2
    clock.return_value += 0.25
    bridge._retry_pause()
    assert bridge._pending_pause is None


def test_resume_retries_if_the_helper_exits_before_recording_the_toggle(monkeypatch, pause_bridge):
    bridge, process, clock = pause_bridge
    replacement = Mock()
    replacement.poll.return_value = None
    bridge.pipe.pause.side_effect = [process, replacement]
    read = Mock(side_effect=[pause_snapshot(1), pause_snapshot(1), pause_snapshot(0, 1)])
    monkeypatch.setattr(pc, "read_block", read)

    bridge.set_pause(False)
    bridge._retry_pause()
    process.poll.return_value = 0
    clock.return_value += 0.25
    bridge._retry_pause()
    assert bridge.pipe.pause.call_count == 2
    clock.return_value += 0.25
    bridge._retry_pause()
    assert bridge._pending_pause is None


def test_pause_retries_after_acknowledged_failure(monkeypatch, pause_bridge):
    bridge, _, clock = pause_bridge
    read = Mock(side_effect=[
        pause_snapshot(0, 0, 0),
        pause_snapshot(0, 1, 0),  # queued in the switch block
        pause_snapshot(0, 1, 1),  # the renderer finished, but could not pause
        pause_snapshot(1, 2, 1),  # new attempt is still waiting for the keeper
        pause_snapshot(1, 2, 2),  # the renderer finished and the rig is paused
    ])
    monkeypatch.setattr(pc, "read_block", read)
    bridge.set_pause(True)

    bridge._retry_pause()
    clock.return_value += 0.25
    bridge._retry_pause()
    bridge.pipe.pause.assert_called_once()
    clock.return_value += 0.25
    bridge._retry_pause()
    assert bridge.pipe.pause.call_count == 2
    clock.return_value += 0.25
    bridge._retry_pause()
    assert bridge._pending_pause == 1
    clock.return_value += 0.25
    bridge._retry_pause()

    assert bridge._pending_pause is None
    assert bridge.pipe.pause.call_count == 2


@pytest.mark.parametrize("removed", [True, False])
def test_helper_stops_publishing_when_its_led_file_disappears_or_is_replaced(monkeypatch, tmp_path, removed):
    path = tmp_path / "padled"
    path.write_bytes(b"PLED" + bytes(pc.READ_N - 4))
    led = padlink.Block(path, pc.READ_N)
    assert led.open()
    out, sw = StringIO(), Mock()
    sw.read.side_effect = lambda start, end: bytes(end - start)
    link = padlink.Link(out, led, sw, Mock(), clock=lambda: 10.0)
    try:
        link.hello()
        if removed:
            status = Mock(side_effect=FileNotFoundError(path))
        else:
            status = Mock(return_value=Mock(st_dev=led.ino[0], st_ino=led.ino[1] + 1))
        greeting = out.getvalue()
        with monkeypatch.context() as patch:
            patch.setattr(padlink.os, "stat", status)
            with pytest.raises(OSError):
                link.look()
        status.assert_called_once_with(path)
        assert out.getvalue() == greeting
    finally:
        led.close()


@pytest.mark.parametrize("chunk", [16, 64])
def test_delta_runs_span_an_eight_chunk_boundary_and_keep_the_partial_tail(chunk):
    original = bytes(16 * chunk + 3)
    updated = bytearray(original)
    offsets = (7 * chunk + 1, 8 * chunk + 1, 16 * chunk + 2)
    for offset in offsets:
        updated[offset] = 255
    assert padlink.diff(original, memoryview(updated), chunk) == [
        (7 * chunk, bytes(updated[7 * chunk:9 * chunk])),
        (16 * chunk, b"\0\0\xff"),
    ]


def test_bulk_coil_decode_preserves_pulse_duration_and_old_shim_flipper_rules(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    cm = pc.coilmap
    data = bytearray(cm.DRIVE_READ)
    struct.pack_into("<II", data, 0, cm.PADLED_MAGIC, 5)
    struct.pack_into("<I", data, cm.DRIVE_TPS_OFF, 3000)
    bridge._button_coils = {(0, 1): 0}
    bridge.sw_ids = {(0, 0): 66}
    bridge.pipe = Mock(held={66: 1})
    bridge._poll_coils(bytes(data), 10)
    assert bridge.solenoid(1001)
    assert not bridge.solenoid(1000)

    struct.pack_into("<I", data, cm.DRIVE_UNTIL_OFF, 500)
    struct.pack_into("<H", data, cm.DRIVE_PULSE_T_OFF, 62)
    struct.pack_into("<H", data, cm.DRIVE_HOLD_T_OFF, 64)
    bridge.pipe.held[66] = 0
    bridge._poll_coils(bytes(data), 20)
    assert not bridge.solenoid(1001)
    assert bridge.solenoid(1000)
    assert bridge._coil_off_at[(0, 0)] == pytest.approx(20.041)
    bridge._poll_coils(bytes(data), 20.040)
    assert bridge.solenoid(1000)
    bridge._poll_coils(bytes(data), 20.042)
    assert not bridge.solenoid(1000)


def test_off_command_ends_a_game_hold_before_the_rule_switch_flips_again(monkeypatch):
    # Jaws holds its mini flipper (a board-fired rule coil) by a long drive
    # command and drops it early with an OFF; the next flip must end with the button.
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    cm = pc.coilmap
    tps = 100
    data = bytearray(cm.RULE_READ)
    struct.pack_into("<II", data, 0, cm.PADLED_MAGIC, 7)
    struct.pack_into("<I", data, cm.DRIVE_TPS_OFF, tps)
    data[cm.RULE_PWR_OFF + 1] = 0xFF
    data[cm.RULE_IN_OFF + 1] = 0x40
    bridge.sw_ids = {(0, 0): 66}
    bridge.pipe = Mock(held={66: 0})
    bridge._poll_coils(bytes(data), 10)

    hold_ms = 30000
    struct.pack_into("<I", data, cm.DRIVE_UNTIL_OFF + 4, 500)
    struct.pack_into("<H", data, cm.DRIVE_HOLD_T_OFF + 2, hold_ms * tps // 1000)
    bridge._poll_coils(bytes(data), 20)
    assert bridge.solenoid(1001)

    struct.pack_into("<I", data, cm.DRIVE_UNTIL_OFF + 4, 0)
    bridge._poll_coils(bytes(data), 29)
    assert not bridge.solenoid(1001)

    bridge.pipe.held[66] = 1
    bridge._poll_coils(bytes(data), 31)
    assert bridge.solenoid(1001)
    bridge.pipe.held[66] = 0
    bridge._poll_coils(bytes(data), 32)
    assert not bridge.solenoid(1001)


def test_slow_switch_writer_does_not_block_table_and_keeps_edge_order(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    entered, release = Event(), Event()
    pipe = bridge.pipe = Mock(held={})
    bridge._rule_coils = {66: [((0, 0), True)]}

    def write(sw, level):
        if level:
            entered.set()
            assert release.wait(2)
        pipe.held[sw] = int(level)

    pipe.set.side_effect = write
    bridge._start_input_worker()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(bridge.set_switch, 1066, True).result(timeout=1)
            assert entered.wait(1)
            assert bridge.get_switch(1066)
            assert bridge.solenoid(1000)
            executor.submit(bridge.set_switch, 1066, False).result(timeout=1)
            assert not bridge.get_switch(1066)
            assert not bridge.solenoid(1000)
            assert pipe.set.call_count == 1
    finally:
        release.set()
        bridge.stop()
    assert pipe.set.call_args_list == [call(66, True), call(66, False)]
    assert pipe.held[66] == 0


def test_initial_attach_replays_boot_press_before_live_release(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    bridge.rig = Mock(how="test rig")
    monkeypatch.setattr(bridge, "_read_tables", Mock())
    bridge.set_switch(1066, True)
    bridge.set_switch(1067, True)
    pipe = Mock(held={})
    release_started = Event()

    def release_switch():
        release_started.set()
        bridge.set_switch(1067, False)

    with ThreadPoolExecutor(max_workers=1) as executor:
        def deliver(sw, level):
            pipe.held[sw] = int(level)
            if sw == 66:
                executor.submit(release_switch)
                assert release_started.wait(timeout=2)
                assert bridge.pipe is None
                assert bridge.get_switch(1067)
            return True

        pipe.set.side_effect = deliver
        bridge._attach(b"", pipe=pipe)

    assert pipe.set.call_args_list == [call(66, 1), call(67, 1), call(67, False)]
    assert bridge.pipe is pipe
    assert not bridge.get_switch(1067)
