"""Reconnect to the WSL runtime without releasing the fallback's switches."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO
from pathlib import Path
import struct
import subprocess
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


def test_switch_pipe_requests_keep_before_closing_input():
    pipe = pc.SwitchPipe(None)
    stream = BytesIO()
    stream.close = Mock()
    pipe._p = process = Mock(stdin=stream)
    process.poll.return_value = None
    pipe.close(keep=True)
    assert stream.getvalue() == b"keep\n"
    stream.close.assert_called_once_with()


def test_switch_release_during_fallback_replay_reaches_the_helper(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    link = pc.RigLink(None, spawn=lambda: None)
    for line in ("HELLO padlink", "F 00", "G 00"):
        assert link.feed(line)
    monkeypatch.setattr(link, "_write", Mock(return_value=True))
    assert link.set(66, 1)

    fallback = Mock()
    monkeypatch.setattr(pc, "SwitchPipe", Mock(return_value=fallback))

    def release_during_replay(sw, level):
        assert (sw, level) == (66, 1)
        assert link.set(66, 0)

    fallback.set.side_effect = release_during_replay
    link._give_up("test EOF")
    assert link.set(66, 1)
    assert fallback.mock_calls == [call.set(66, 1), call._send(b"66 0\n"), call._send(b"66 1\n")]


def test_switch_release_during_hello_replays_after_the_older_press(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    link = pc.RigLink(None, spawn=lambda: None)
    assert link.set(66, 1)

    def inject_release(line, *, forward_on_failure):
        assert not forward_on_failure
        assert link.state == "hello"
        if line == b"66 1\n":
            assert link.set(66, 0)
        return True

    write = Mock(side_effect=inject_release)
    monkeypatch.setattr(link, "_write", write)
    for line in ("HELLO padlink", "F 00", "G 00"):
        assert link.feed(line)

    assert write.call_args_list == [
        call(b"66 1\n", forward_on_failure=False),
        call(b"66 0\n", forward_on_failure=False),
    ]
    assert link.state == "up"
    assert link.held[66] == 0


def test_failed_hello_replay_does_not_forward_an_obsolete_press(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    link = pc.RigLink(None, spawn=lambda: None)
    process = link._p = Mock()
    process.poll.return_value = 0
    process.stdin.write.side_effect = BrokenPipeError
    fallback = Mock()
    monkeypatch.setattr(pc, "SwitchPipe", Mock(return_value=fallback))
    assert link.set(66, 1)
    assert link.set(66, 0)
    for line in ("HELLO padlink", "F 00", "G 00"):
        assert link.feed(line)

    assert link.state == "down"
    fallback.set.assert_called_once_with(66, 0)
    fallback._send.assert_not_called()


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


def test_resume_survives_link_failure_before_hello(monkeypatch, pause_bridge):
    bridge, _, clock = pause_bridge
    fallback = bridge.pipe
    link = bridge.pipe = pc.RigLink(bridge.rig, spawn=lambda: None)
    read = Mock(side_effect=[pause_snapshot(1), pause_snapshot(1), pause_snapshot(0, 1)])
    monkeypatch.setattr(pc, "read_block", read)
    monkeypatch.setattr(pc, "SwitchPipe", Mock(return_value=fallback))

    bridge.set_pause(False)
    bridge._retry_pause()
    assert not link._queue
    assert bridge._pending_pause == 0
    link._give_up("no HELLO")
    clock.return_value += 0.25
    bridge._retry_pause()
    fallback.pause.assert_called_once()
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


def test_unshared_poll_reconnects_and_uses_pushed_pause_state(monkeypatch, pause_bridge):
    bridge, process, clock = pause_bridge
    bridge.rig.share = False
    old = bridge.pipe = Mock(state="down")
    replacement = Mock(state="up", pause_status=(1, 7, 7))
    replacement.pause.return_value = process
    replacement.blocks.return_value = None
    bridge._relink = Mock(side_effect=lambda _: setattr(bridge, "pipe", replacement))
    monkeypatch.setattr(pc, "read_block", Mock(return_value=None))

    bridge.set_pause(False)
    bridge._poll_once()
    bridge._relink.assert_called_once_with(old)
    replacement.pause.assert_not_called()

    bridge._poll_once()
    replacement.pause.assert_called_once()
    replacement.pause_status = (0, 8, 8)
    clock.return_value += 0.25
    bridge._poll_once()
    bridge.rig.wsl_read.assert_not_called()
    assert bridge._pending_pause is None


def test_link_pushes_pause_status_with_snapshots_and_when_it_changes(monkeypatch):
    out = StringIO()
    state = bytearray(pause_snapshot(1, 7, 7))
    led = Mock(n=4)
    led.read.return_value = b"PLED"
    led.moved.return_value = False
    sw = Mock()
    sw.read.side_effect = lambda start, end: bytes(state[start:end])
    holder = Mock()
    holder.sw.again = holder.sw.lost = 0
    helper = padlink.Link(out, led, sw, holder)
    controller = pc.RigLink(None, spawn=lambda: None)
    monkeypatch.setattr(pc, "log", Mock())
    helper.hello()
    for line in out.getvalue().splitlines():
        assert controller.feed(line)
    assert controller.pause_status == (1, 7, 7)
    process = controller._p = Mock(stdin=BytesIO())
    assert controller.pause() is process
    assert process.stdin.getvalue() == b"pause\n"

    out.seek(0)
    out.truncate(0)
    state[:] = pause_snapshot(0, 8, 8)
    helper.look()
    for line in out.getvalue().splitlines():
        assert controller.feed(line)
    assert controller.pause_status == (0, 8, 8)
    assert controller.feed("S 0 8")
    assert controller.pause_status == (0, 8, None)


def test_link_omits_diagnostics_but_publishes_lamps_coils_and_mechs(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    data = bytearray(pc.READ_N)
    struct.pack_into("<II", data, 0, pc.coilmap.PADLED_MAGIC, 9)
    out = StringIO()
    led = Mock(n=len(data))
    led.read.side_effect = lambda: bytes(data)
    led.moved.return_value = False
    sw = Mock()
    sw.read.side_effect = lambda start, end: bytes(end - start)
    helper = padlink.Link(out, led, sw, Mock(), clock=lambda: 0)
    helper.next_ping = 100
    bridge = pc.Bridge()
    bridge.set_game("metallica_spike")
    bridge.sw_ids = {(0, 0): 1}
    bridge.pipe = pc.RigLink(None, spawn=lambda: None)

    def read_lines():
        lines = out.getvalue().splitlines()
        for line in lines:
            assert bridge.pipe.feed(line)
        out.seek(0)
        out.truncate(0)
        return lines

    helper.hello()
    read_lines()
    bridge._poll_once()
    bridge.changed_lamps()
    bridge.changed_solenoids()
    struct.pack_into("<I", data, 8, 99)  # padled diagnostic generation
    struct.pack_into("<I", data, pc.coilmap.RULE_SETS_OFF, 9)
    helper.look()
    assert not read_lines()
    assert padlink.vpx_led_diff(bytes(data), bytes(data)) == []

    data[20] = 255
    data[pc.coilmap.COIL_OFF] = 1
    data[pc.coilmap.STEP_READ] = 3
    helper.look()
    assert read_lines()
    bridge._poll_once()
    assert bridge.lamp(1000)
    assert bridge.solenoid(1000)
    assert bridge.get_mech(bridge.map.magnet_mode_mech) == 3
    # Expire the pulse even if padled has sent no other updates.
    clock.return_value += .1
    bridge._poll_once()
    assert not bridge.solenoid(1000)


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


@pytest.mark.parametrize("version", [4, 9])
def test_coil_counters_survive_link_reconnect_and_reseed_when_the_game_restarts(monkeypatch, version):
    bridge = pc.Bridge()
    bridge.sw_ids = {(1, 0): 1}
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc.time, "monotonic", lambda: 100.0)
    led = bytearray(pc.READ_N)
    struct.pack_into("<II", led, 0, pc.coilmap.PADLED_MAGIC, version)
    sw = Mock()
    sw.read.side_effect = lambda start, end: bytes(end - start)
    out = StringIO()
    source = Mock(n=len(led))
    source.read.side_effect = lambda: bytes(led)
    helper = padlink.Link(out, source, sw, Mock(), clock=lambda: 0.0)
    helper.next_ping = helper.next_remap = 1000.0

    def set_counter(count, total, origin):
        led[pc.coilmap.COIL_OFF] = count
        struct.pack_into("<I", led, pc.coilmap.COIL_DECODED_OFF, total)
        if version >= 5:
            struct.pack_into("<II", led, pc.coilmap.DRIVE_T0_OFF, origin, 1000)

    def publish(reconnect=False):
        if reconnect:
            bridge.pipe = pc.RigLink(None, spawn=lambda: None)
            helper.hello()
        else:
            helper.look()
        for line in out.getvalue().splitlines():
            assert bridge.pipe.feed(line)
        out.seek(0)
        out.truncate(0)
        bridge._poll_once()

    set_counter(255, 0xFFFFFFFF, 1000)
    publish(reconnect=True)
    assert not bridge.solenoid(1000)
    # Reconnect in the same run as both counters wrap. The real fire still arrives.
    set_counter(0, 0, 1000)
    publish(reconnect=True)
    assert bridge.solenoid(1000)
    set_counter(1, 1, 1000)
    publish()
    assert bridge.solenoid(1000)
    # A new game can already have fired other coils by the first readable frame.
    fresh_total = 2 if version >= 5 else 0
    set_counter(0, fresh_total, 2000)
    publish()
    assert not bridge.solenoid(1000)
    set_counter(1, fresh_total + 1, 2000)
    publish()
    assert bridge.solenoid(1000)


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


@pytest.mark.parametrize("transport", ["shared-file", "link", "link-fallback"])
def test_stop_aborts_stalled_helper_before_closing_its_input(monkeypatch, transport):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    bridge.INPUT_DRAIN_S = 0.05
    bridge.INPUT_CLOSE_S = 1
    blocked = Event()
    stream_closed = Event()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"],
                             stdin=subprocess.PIPE, creationflags=pc._CREATE_NO_WINDOW)
    raw = child.stdin

    class StalledInput:
        def write(self, line):
            raw.write(line)

        def flush(self):
            blocked.set()
            raw.write(b"\0" * (4 * 1024 * 1024))
            raw.flush()

        def close(self):
            raw.close()
            stream_closed.set()

    child.stdin = StalledInput()
    if transport == "shared-file":
        helper = bridge.pipe = pc.SwitchPipe(None)
    else:
        link = bridge.pipe = pc.RigLink(None, spawn=lambda: None)
        if transport == "link":
            helper = link
            link.state = "up"
        else:
            helper = link._fallback = pc.SwitchPipe(None)
            link.state = "down"
    helper._p = child
    bridge._start_input_worker()
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            bridge.set_switch(1066, True)
            assert blocked.wait(2)
            executor.submit(bridge.stop).result(timeout=3)
            assert child.wait(timeout=2) != 0
            assert bridge.pipe is None
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)
            if not stream_closed.is_set():
                try:
                    raw.close()
                except OSError:
                    pass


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


def test_unshared_reconnect_serializes_replay_and_preserves_switches_at_eof(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    old = bridge.pipe = Mock(held={66: 1, 67: 1})
    old.fallback_ready.return_value = True
    replacement = Mock(state="starting", held={})
    monkeypatch.setattr(pc, "RigLink", Mock(return_value=replacement))
    levels = old.held.copy()

    def retire_old_pipe(keep=False):
        assert bridge._input_lock.locked()
        assert bridge.pipe is old
        if not keep:
            levels.update({sw: 0 for sw in old.held})

    def apply_switch(sw, level):
        assert bridge._input_lock.locked()
        levels[sw] = level
        replacement.held[sw] = level
        return True

    old.close.side_effect = retire_old_pipe
    replacement.set.side_effect = apply_switch
    bridge._relink(old)
    bridge.set_switch(1066, False)

    assert bridge.pipe is replacement
    assert levels == {66: 0, 67: 1}
    old.close.assert_called_once_with(keep=True)


@pytest.mark.parametrize("shared", [False, True])
def test_reconnect_waits_for_old_fallback_to_finish_replay(monkeypatch, shared):
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc, "LINK_ON", True)
    bridge = pc.Bridge()
    old = bridge.pipe = pc.RigLink(None, spawn=lambda: None)
    assert old.set(66, 1)
    replacement = Mock(state="up", held={})
    replacement.alive.return_value = True
    replacement.set.return_value = True
    factory = Mock(return_value=replacement)
    monkeypatch.setattr(pc, "RigLink", factory)
    fallback = Mock()
    monkeypatch.setattr(pc, "SwitchPipe", Mock(return_value=fallback))

    if shared:
        bridge._standby_link = replacement
        reconnect_link = bridge._relink_beside
    else:
        reconnect_link = bridge._relink

    def release_while_old_link_is_closing():
        old._kill.side_effect = None
        reconnect_link(old)
        assert bridge.pipe is old
        replacement.set.assert_not_called()
        bridge.set_switch(1066, False)

    old._kill = Mock(side_effect=release_while_old_link_is_closing)
    old._give_up("test EOF")

    assert old.fallback_ready()
    assert fallback.mock_calls == [call.set(66, 1), call._send(b"66 0\n")]
    reconnect_link(old)

    assert bridge.pipe is replacement
    replacement.set.assert_called_once_with(66, 0)
    fallback.close.assert_called_once_with(keep=True)


def test_closed_link_cannot_start_fallback_replay(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    link = pc.RigLink(None, spawn=lambda: None)
    fallback_factory = Mock()
    monkeypatch.setattr(pc, "SwitchPipe", fallback_factory)
    assert link.set(66, 1)

    def discard_link():
        link._kill.side_effect = None
        link.close(keep=True)

    link._kill = Mock(side_effect=discard_link)
    link._give_up("test EOF")

    fallback_factory.assert_not_called()
    assert not link.fallback_ready()


@pytest.fixture
def reconnect(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc, "LINK_ON", True)
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    bridge = pc.Bridge()
    old = bridge.pipe = Mock(held={61: 1, 62: 0})
    old.fallback_ready.return_value = True
    candidate = Mock(state="starting")
    candidate.alive.return_value = False
    candidate.set.return_value = True
    factory = Mock(return_value=candidate)
    monkeypatch.setattr(pc, "RigLink", factory)
    bridge._relink_beside(old)
    factory.assert_not_called()
    clock.return_value += bridge.RELINK_S
    bridge._relink_beside(old)
    factory.assert_called_once_with(bridge.rig)
    return bridge, old, candidate, factory, clock


def test_reconnect_keeps_using_fallback_until_the_replacement_is_ready(reconnect):
    bridge, old, candidate, _, _ = reconnect
    bridge._relink_beside(old)
    assert bridge.pipe is old
    old.close.assert_not_called()
    old.held[63] = 1
    candidate.alive.return_value = True
    bridge._relink_beside(old)
    assert bridge.pipe is candidate
    assert [call.args for call in candidate.set.call_args_list] == [(61, 1), (62, 0), (63, 1)]
    old.close.assert_called_once_with(keep=True)


def test_failed_replacement_backs_off_while_the_fallback_remains_active(reconnect):
    bridge, old, candidate, factory, clock = reconnect
    candidate.state = "down"
    bridge._relink_beside(old)
    candidate.close.assert_called_once_with()
    clock.return_value += bridge.RELINK_S
    bridge._relink_beside(old)
    assert factory.call_count == 1
    clock.return_value += bridge.RELINK_S
    bridge._relink_beside(old)
    assert factory.call_count == 2
    assert bridge.pipe is old
    old.close.assert_not_called()


def test_failed_switch_transfer_does_not_replace_the_fallback(reconnect):
    bridge, old, candidate, _, _ = reconnect
    candidate.alive.return_value = True
    candidate.set.side_effect = [True, False]
    bridge._relink_beside(old)
    assert bridge.pipe is old
    old.close.assert_not_called()
    candidate.close.assert_called_once_with(keep=True)


def test_replacement_that_drops_during_switch_transfer_is_discarded(reconnect):
    bridge, old, candidate, _, _ = reconnect
    candidate.alive.side_effect = [True, False]
    bridge._relink_beside(old)
    assert candidate.set.call_count == 2
    assert bridge.pipe is old
    old.close.assert_not_called()
    candidate.close.assert_called_once_with(keep=True)
