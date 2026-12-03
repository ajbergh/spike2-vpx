"""DOF delivery, ownership handoff and fast edges through the shared bridge."""

from pathlib import Path
import struct
import sys
from threading import Event
import time
from unittest.mock import Mock

import pytest

VPX = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path[:0] = [str(VPX), str(VPX.parent)]
import padcontroller as pc  # noqa: E402


class Sink:
    def __init__(self):
        self.events = []

    def Init(self, *_args):
        pass

    def Finish(self):
        pass

    def UpdateTableElement(self, kind, number, value):
        self.events.append((kind, number, value))

    def B2SSetData(self, number, value):
        self.UpdateTableElement("E", number, value)

    def values(self, kind, number):
        return [value for k, n, value in self.events if (k, n) == (kind, number)]


def frame(level=0):
    data = bytearray(pc.READ_N)
    struct.pack_into("<II", data, 0, pc.coilmap.PADLED_MAGIC, 9)
    data[20 + 96 + 2] = level
    return bytes(data)


def cabinet_bridge():
    bridge = pc.Bridge()
    bridge.cab["dof_start"] = 190
    bridge.cab_leds["start"] = [(1, 2)]
    return bridge


@pytest.mark.parametrize("native", [False, True])
def test_failed_cabinet_off_retries_without_a_new_poll(native):
    released, rejected = Event(), Event()

    class FlakySink(Sink):
        def UpdateTableElement(self, kind, number, value):
            if (kind, number, value) == ("E", 190, 0) and not rejected.is_set():
                rejected.set()
                raise OSError("transient DOF failure")
            super().UpdateTableElement(kind, number, value)
            if (kind, number, value) == ("E", 190, 0):
                released.set()

    bridge, sink = cabinet_bridge(), FlakySink()
    if native:
        assert bridge.dof_init("spike2", "test.vpx", lambda: sink)
    else:
        assert bridge.b2s_attach(sink, direct=True)
    try:
        bridge._poll_cabinet(frame(255))
        bridge._poll_cabinet(frame())
        assert rejected.wait(2)
        assert released.wait(2)
    finally:
        bridge.dof_finish()
        bridge.b2s_finish()
    assert sink.values("E", 190) == [255, 0]


def test_delivery_ignores_a_failed_level_that_was_superseded():
    output = pc._DofOutput()
    on = output.put(("E", 190, 255), stateful=True)
    assert output.take() is on
    off = output.put(("E", 190, 0), stateful=True)
    output.failed(on)
    output.close()
    assert output.take() is off
    assert output.take() is None


def test_brightness_backlog_keeps_latest_levels_and_orders_pulses():
    output = pc._DofOutput()
    for tick in range(120):
        for number in range(200, 248):
            output.put(("E", number, tick), stateful=True, brightness=True)
    pulses = [("E", 901, 1), ("S", 7, 1), ("E", 901, 0), ("S", 7, 0)]
    for event in pulses:
        output.put(event)
    output.close()
    drained = [event.args for event in iter(output.take, None)]
    assert drained[:len(pulses)] == pulses
    lights = drained[len(pulses):]
    assert len(lights) <= pc._DofOutput.BRIGHTNESS_BACKLOG + 2 * 48
    assert {number: value for _, number, value in lights} == dict.fromkeys(range(200, 248), 119)


@pytest.mark.parametrize("already_requested", [False, True])
def test_handoff_waits_for_b2s_to_deliver_off_before_replaying_on_pad(already_requested):
    entered, resume = Event(), Event()
    order = []

    class Route(Sink):
        def __init__(self, name):
            super().__init__()
            self.name = name

        def UpdateTableElement(self, kind, number, value):
            if self.name == "B2S" and value == 0:
                entered.set()
                assert resume.wait(3)
            super().UpdateTableElement(kind, number, value)
            order.append((self.name, value))

    bridge, outgoing, incoming = cabinet_bridge(), Route("B2S"), Route("PAD")
    assert bridge.b2s_attach(outgoing, direct=True)
    try:
        bridge._poll_cabinet(frame(255))
        if already_requested:
            bridge._poll_cabinet(frame())
        assert bridge.dof_init("spike2", "test.vpx", lambda: incoming)
        bridge._poll_cabinet(frame(255))
        assert entered.wait(2)
        assert not incoming.events
        resume.set()
        deadline = time.monotonic() + 2
        while not incoming.events and time.monotonic() < deadline:
            bridge._poll_cabinet(frame(255))
            time.sleep(.002)
    finally:
        resume.set()
        bridge.dof_finish()
        bridge.b2s_finish()
    assert order == [("B2S", 255), ("B2S", 0), ("PAD", 255)]


def test_b2s_replacement_keeps_retrying_off_before_activating_new_host():
    recover, repeated_failure = Event(), Event()
    order = []

    class Outgoing(Sink):
        failures = 0

        def B2SSetData(self, number, value):
            if value == 0 and not recover.is_set():
                self.failures += 1
                if self.failures >= 3:
                    repeated_failure.set()
                raise OSError("outgoing B2S rejected OFF")
            super().B2SSetData(number, value)
            order.append(("old", value))

    class Incoming(Sink):
        def B2SSetData(self, number, value):
            super().B2SSetData(number, value)
            order.append(("new", value))

    bridge, old, new = cabinet_bridge(), Outgoing(), Incoming()
    assert bridge.b2s_attach(old, direct=True)
    try:
        bridge._poll_cabinet(frame(255))
        assert bridge.b2s_attach(new, direct=True)
        assert repeated_failure.wait(2)
        bridge._poll_cabinet(frame(255))
        assert not new.events
        assert not bridge._retiring_b2s.closed
        recover.set()
        bridge._retiring_b2s._thread.join(2)
        assert bridge._retiring_b2s.closed
        bridge._poll_cabinet(frame(255))
    finally:
        recover.set()
        bridge.b2s_finish()
    assert order == [("old", 255), ("old", 0), ("new", 255)]


def test_blocked_native_worker_prevents_new_host_until_cleanup(monkeypatch):
    entered, resume, released = Event(), Event(), Event()

    class Blocked(Sink):
        def UpdateTableElement(self, *_args):
            entered.set()
            assert resume.wait(3)

        def Finish(self):
            released.set()

    monkeypatch.setattr(pc.DofHost, "FINISH_WAIT_S", .01)
    bridge, b2s = cabinet_bridge(), Sink()
    new = Mock(return_value=Sink())
    assert bridge.dof_init("old", "old.vpx", Blocked)
    old_host = bridge.dof
    try:
        bridge.dof_send("E", 190, 1)
        assert entered.wait(2)
        assert not bridge.dof_init("next", "next.vpx", new)
        new.assert_not_called()
        assert bridge.b2s_attach(b2s, direct=True)
        bridge._poll_cabinet(frame(255))
        resume.set()
        old_host._thread.join(2)
        assert old_host.closed and released.is_set()
        assert bridge.dof_init("next", "next.vpx", new)
        new.assert_called_once_with()
    finally:
        resume.set()
        bridge.dof_finish()
        bridge.b2s_finish()
    assert not b2s.events


def test_between_poll_coil_pulse_reaches_dof():
    sink, bridge = Sink(), pc.Bridge()
    bridge.set_game("metallica_spike")
    number, coil = next(iter(bridge.map.dof_sols.items()))
    bridge._rule_coils[63] = [(coil, True)]
    assert bridge.dof_init("mtl_180h", "test.vpx", lambda: sink)
    try:
        bridge._poll_dof(frame())
        bridge._follow_switch(63, 1)
        bridge._follow_switch(63, 0)
        bridge._poll_dof(frame())
    finally:
        bridge.dof_finish()
    assert sink.values("S", number) == [0, 1, 0]


def test_guest_switch_pulse_and_script_echoes_reach_dof_once(monkeypatch):
    sink, bridge = Sink(), pc.Bridge()
    bridge.set_game("metallica_spike")
    sid, number = 63, 1
    assert number in bridge.map.dof_switches[sid]
    bridge.sw_ids = {(0, 0): sid}
    link = bridge.pipe = pc.RigLink(None, spawn=lambda: None)
    monkeypatch.setattr(link, "set", lambda n, level: link.held.update({n: level}))
    for line in ("HELLO padlink", "F " + frame().hex(), "G " + bytes(pc.padsw.MAX_ID).hex()):
        assert link.feed(line)
    assert bridge.dof_init("mtl_180h", "test.vpx", lambda: sink)
    try:
        bridge._poll_once()
        bridge.set_switch(1000 + sid, 1)
        bridge.set_switch(1000 + sid, 0)
        for level in (1, 0, 1, 0):  # The script's echo, then a separate guest press and release.
            assert link.feed("M %d:%02x" % (sid, level))
        bridge._poll_once()
    finally:
        bridge.dof_finish()
    assert sink.values("W", number) == [0, 1, 0, 1, 0]


def test_coil_only_poll_skips_led_scan_and_new_host_replays_lamps(monkeypatch):
    bridge, first, replacement = pc.Bridge(), Sink(), Sink()
    bridge.set_game("metallica_spike")
    number, lamps = next(iter(bridge.map.dof_lamps.items()))
    node, index = lamps[0]
    lit = bytearray(frame())
    lit[20 + 96 * node + index] = 255
    read_led = Mock(wraps=bridge._led_level)
    monkeypatch.setattr(bridge, "_led_level", read_led)
    assert bridge.dof_init("first", "test.vpx", lambda: first)
    try:
        bridge._poll_dof(bytes(lit))
        initial = read_led.call_count
        assert initial
        lit[pc.coilmap.COIL_OFF] = 1
        bridge._poll_dof(bytes(lit))
        assert read_led.call_count == initial
        assert bridge.dof_init("second", "test.vpx", lambda: replacement)
        bridge._poll_dof(bytes(lit))
        assert read_led.call_count == initial * 2
    finally:
        bridge.dof_finish()
    assert first.values("L", number) == replacement.values("L", number) == [1]
