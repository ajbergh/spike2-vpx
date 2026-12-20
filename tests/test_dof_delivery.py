"""DOF delivery, ownership handoff and fast edges through the shared bridge."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace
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


def test_native_dof_uses_original_table_and_reuses_launch_plan(tmp_path, monkeypatch):
    session = tmp_path / "session"
    session.mkdir()
    original = str(tmp_path / "Original Table.vpx")
    (session / "session.json").write_text(json.dumps({"session": str(session), "original_table": original,
                                                     "dof_strips": [240, 12, 432]}), encoding="utf-8")
    bridge = pc.Bridge()
    host = Mock(return_value=SimpleNamespace(up=True, rom="cabinet_rom"))
    resolve = Mock(return_value="cabinet_rom")
    plan = Mock(side_effect=AssertionError("Native DOF settings were scanned again"))
    monkeypatch.setattr(pc.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(pc, "DofHost", host)
    monkeypatch.setattr(pc, "dof_rom_for", resolve)
    monkeypatch.setattr(pc.dof_config, "auto_configure", plan)
    assert bridge.dof_init("cabinet_rom", str(session / "Staged Table.vpx"), native_run=str(session))
    resolve.assert_called_once_with("cabinet_rom", original)
    host.assert_called_once_with("cabinet_rom", original, factory=None)
    plan.assert_not_called()
    assert (bridge.cab["dof_strips"], bridge.cab["strip_parts"]) == (240, 12)


@pytest.mark.parametrize(("legacy_player", "use_b2s"), [(True, False), (False, False), (True, True)])
def test_native_shadow_routes_dof_through_one_host(legacy_player, use_b2s, tmp_path, monkeypatch):
    bridge = pc.Bridge()
    bridge.title = "cabinet_rom"
    bridge.b2s = Mock(up=True) if use_b2s else None
    init = Mock(return_value=True)
    send = Mock()
    monkeypatch.setattr(bridge, "dof_init", init)
    monkeypatch.setattr(bridge, "dof_send", send)
    monkeypatch.setattr(pc, "_dof_backend_preference", lambda: "native")
    monkeypatch.setattr(pc, "_dof_dirs", lambda **_: [tmp_path])
    if use_b2s:
        (tmp_path / "DirectOutput.dll").touch()
    assert bridge.shadow_dof_init("session", legacy_player=legacy_player) is not use_b2s
    if use_b2s:
        init.assert_not_called()
        monkeypatch.setattr(bridge, "_cabinet_route_ready", lambda _: True)
        bridge.b2s_dof(126, 1)
        bridge.b2s.data.assert_called_once_with(126, 1, repeat=True)
        send.assert_not_called()
    else:
        init.assert_called_once_with("cabinet_rom", "", native_run="session")
        bridge.b2s_dof(126, 1)
        send.assert_called_once_with("E", 126, 1)


def test_managed_10_8_session_owns_dof_even_with_classic_b2s_plugin(tmp_path, monkeypatch):
    bridge = pc.Bridge()
    bridge.title = "cabinet_rom"
    bridge.b2s = Mock(up=True)
    init = Mock(return_value=True)
    monkeypatch.setattr(bridge, "dof_init", init)
    monkeypatch.setattr(pc, "_dof_backend_preference", lambda: "native")
    monkeypatch.setattr(pc, "_dof_dirs", lambda **_: [tmp_path])
    (tmp_path / "DirectOutput.dll").touch()
    import native_session
    monkeypatch.setattr(native_session, "dof_context",
                        lambda _session: ("cabinet_rom", "base", "native", "vpx109"))
    monkeypatch.setattr(native_session, "b2s_plugins_off", lambda _session: True)

    assert bridge.shadow_dof_init("managed-session", legacy_player=True)
    init.assert_called_once_with("cabinet_rom", "", native_run="managed-session")


def test_managed_10_8_session_leaves_dof_to_b2s_when_its_plugins_stayed_on(tmp_path, monkeypatch):
    # B2STableSettings.xml could not be changed (malformed, not staged): the
    # classic B2S still loads DirectOutput, so a second host must not start.
    bridge = pc.Bridge()
    bridge.title = "cabinet_rom"
    bridge.b2s = Mock(up=True)
    init = Mock(return_value=True)
    monkeypatch.setattr(bridge, "dof_init", init)
    monkeypatch.setattr(pc, "_dof_backend_preference", lambda: "native")
    monkeypatch.setattr(pc, "_dof_dirs", lambda **_: [tmp_path])
    (tmp_path / "DirectOutput.dll").touch()
    import native_session
    monkeypatch.setattr(native_session, "dof_context",
                        lambda _session: ("cabinet_rom", "base", "native", "vpx109"))
    monkeypatch.setattr(native_session, "b2s_plugins_off", lambda _session: False)

    assert not bridge.shadow_dof_init("managed-session", legacy_player=True)
    init.assert_not_called()


def test_session_record_says_whether_b2s_plugins_were_turned_off(tmp_path):
    import native_session
    import padcabinet

    session = tmp_path / "session"
    session.mkdir()
    record = session / native_session.SESSION_RECORD
    record.write_text(json.dumps({"session": str(session), "b2s_plugins_off": True}), encoding="utf-8")
    assert native_session.b2s_plugins_off(str(session))
    record.write_text(json.dumps({"session": str(session)}), encoding="utf-8")
    assert not native_session.b2s_plugins_off(str(session))
    assert not native_session.b2s_plugins_off("")

    tables = tmp_path / "tables"
    tables.mkdir()
    assert padcabinet.b2s_plugins_on(str(tables)) is None
    assert padcabinet.set_b2s_plugins(str(tables), False)
    assert padcabinet.b2s_plugins_on(str(tables)) is False
    (tables / "B2STableSettings.xml").write_text("<not xml", encoding="utf-8")
    assert not padcabinet.set_b2s_plugins(str(tables), False)
    assert padcabinet.b2s_plugins_on(str(tables)) is None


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


def test_release_keeps_an_off_waiting_for_retry():
    output = pc._DofOutput()
    off = output.put(("E", 190, 0), stateful=True)
    assert output.take() is off
    output.failed(off)
    assert output.release() == (off,)
    output.close()
    assert output.take() is off
    assert output.take() is None


def test_b2s_release_takes_priority_over_a_failed_backglass_light(monkeypatch):
    output = pc._DofOutput()
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    light = output.put(("B2SSetIllumination", "backbox", 1), stateful=True, brightness=True)
    assert output.take() is light
    output.failed(light)
    output.put(("B2SSetData", 126, 1), stateful=True)
    off, = output.release("B2SSetData")
    clock.return_value += 1
    assert output.take() is off
    assert off.args == ("B2SSetData", 126, 0)
    assert output.take() is light


@pytest.mark.parametrize("route", ["direct", "b2s", "b2s-replacement"])
def test_output_loss_discards_queued_actuations(route):
    entered, unblock, released = Event(), Event(), Event()

    class SlowSink(Sink):
        def UpdateTableElement(self, kind, number, value):
            if (kind, number, value) == ("E", 126, 1):
                entered.set()
                assert unblock.wait(3)
            super().UpdateTableElement(kind, number, value)
            if (kind, number, value) == ("E", 901, 0):
                released.set()

    bridge, sink = pc.Bridge(), SlowSink()
    if route == "direct":
        assert bridge.dof_init("foo", "test.vpx", lambda: sink)

        def send(number, level):
            bridge.dof_send("E", number, level)
    else:
        assert bridge.b2s_attach(sink, direct=True)
        send = bridge.b2s_dof
    try:
        send(126, 1)
        assert entered.wait(2)
        send(126, 0)
        send(901, 1)
        send(901, 0)
        send(126, 1)
        if route == "b2s-replacement":
            assert bridge.b2s_attach(Sink(), direct=True)
        else:
            bridge._output_loss(immediate=True)
        unblock.set()
        assert released.wait(2)
    finally:
        unblock.set()
        bridge.dof_finish()
        bridge.b2s_finish()
    assert sink.values("E", 126) == [1, 0]
    assert sink.values("E", 901) == [0]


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
def test_handoff_waits_for_b2s_to_deliver_off_before_replaying_on_pad(already_requested, wait_for_output):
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
        wait_for_output(lambda: outgoing.values("E", 190) == [255])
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


def test_b2s_replacement_keeps_retrying_off_before_activating_new_host(wait_for_output):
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
        wait_for_output(lambda: old.values("E", 190) == [255])
        assert bridge.b2s_attach(new, direct=True)
        assert repeated_failure.wait(2)
        bridge._poll_cabinet(frame(255))
        assert not new.events
        assert not bridge._retiring_b2s.closed
        recover.set()
        bridge._retiring_b2s._thread.join(2)
        assert bridge._retiring_b2s.closed
        bridge._poll_cabinet(frame(255))
        wait_for_output(lambda: new.values("E", 190) == [255])
    finally:
        recover.set()
        bridge.b2s_finish()
    assert order == [("old", 255), ("old", 0), ("new", 255), ("new", 0)]


@pytest.mark.parametrize("disconnect_before_replacement", [False, True])
def test_disconnected_b2s_replacement_clears_output_before_replaying(disconnect_before_replacement, wait_for_output):
    clearing, cleared, replayed = Event(), Event(), Event()

    class Disconnected(OSError):
        hresult = -2147417848  # RPC_E_DISCONNECTED

    class Outgoing(Sink):
        def B2SSetData(self, number, value):
            if not value:
                raise Disconnected("B2S object has disconnected")
            super().B2SSetData(number, value)

    class Incoming(Sink):
        def B2SSetData(self, number, value):
            if not value:
                clearing.set()
                assert cleared.wait(3)
            super().B2SSetData(number, value)
            if value:
                replayed.set()

    bridge, old, new = cabinet_bridge(), Outgoing(), Incoming()
    assert bridge.b2s_attach(old, direct=True)
    old_host = bridge.b2s
    try:
        bridge._poll_cabinet(frame(255))
        wait_for_output(lambda: old.values("E", 190) == [255])
        if disconnect_before_replacement:
            bridge._poll_cabinet(frame())
            old_host._thread.join(2)
            assert old_host.closed
            bridge._poll_cabinet(frame(255))  # Remember the lost output with no destination yet.
        assert bridge.b2s_attach(new, direct=True)
        old_host._thread.join(2)
        assert old_host.closed and old_host.disconnected
        bridge._poll_cabinet(frame(255))
        assert clearing.wait(2)
        bridge._poll_cabinet(frame(255))
        assert not new.events
        cleared.set()
        deadline = time.monotonic() + 2
        while not replayed.is_set() and time.monotonic() < deadline:
            bridge._poll_cabinet(frame(255))
            replayed.wait(.002)
        assert replayed.is_set()
    finally:
        cleared.set()
        bridge.b2s_finish()
    assert old.values("E", 190) == [255]
    assert new.values("E", 190) == [0, 255, 0]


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


def test_light_sharing_a_coils_number_leaves_the_coils_dof_event_alone(wait_for_output):
    coil, shared, free = (9, 3), (8, 71), (8, 72)
    sink, bridge = Sink(), pc.Bridge()
    # the coil's DOF number is its `dof`, not its key
    bridge.map.load_mapping({"solenoids": {"12": {"coil": list(coil), "dof": 5}},
                             "lamps": {"f5": {"leds": [list(shared)]}, "f6": {"leds": [list(free)]}}})
    assert bridge.map.leds(pc.lamp_number(*shared)) == [shared]     # the table still finds its light
    lit = bytearray(frame())
    for node, index in (shared, free):
        lit[20 + 96 * node + index] = 200
    assert bridge.dof_init("test", "test.vpx", lambda: sink)
    try:
        bridge._poll_dof(frame())
        bridge._poll_dof(bytes(lit))
        bridge._coil_set(coil, 1)
        bridge._coil_set(coil, 0)
        bridge._poll_dof(frame())
        wait_for_output(lambda: len(sink.values("S", 6)) >= 3)
    finally:
        bridge.dof_finish()
    assert sink.values("S", 5) == [0, 1, 0]
    assert sink.values("S", 6) == [0, 200, 0]


def test_no_bundled_map_sends_a_coil_and_a_light_as_one_dof_event():
    paths = [path for pattern in ("*.shadow.json", "*.vpxmap.json") for path in VPX.glob(pattern)]
    maps = {path.name: pc.padlaunch.read_table_map(str(path)) for path in paths}
    maps.update(pc._stern_dof_maps())
    assert paths
    for name, table_map in maps.items():
        mapping = pc.VpxMap()
        mapping._load_dof(table_map)
        assert not mapping.dof_sols.keys() & mapping.dof_flashers.keys(), name


def test_engine_loss_turns_off_scripted_shaker_and_rejects_late_on(wait_for_output):
    sink, bridge = Sink(), pc.Bridge()
    bridge.set_game("foo_fighters_pro")
    bridge.dof_init("foo", "test.vpx", lambda: sink)
    try:
        for value in (1, 0, 1, 1):
            bridge.dof_send("E", 126, value)
        wait_for_output(lambda: len(sink.events) >= 4)
        bridge._output_loss(immediate=True)
        bridge.dof_send("E", 126, 1)
    finally:
        bridge.dof_finish()
    assert sink.values("E", 126) == [1, 0, 1, 1, 0]


@pytest.mark.parametrize("ending", ["loss", "replacement", "finish"])
def test_b2s_releases_scripted_dof(ending, wait_for_output):
    sink, bridge = Sink(), pc.Bridge()
    assert bridge.b2s_attach(sink, direct=True)
    host = bridge.b2s
    try:
        for level in (1, 0, 1, 1):
            bridge.b2s_dof(126, level)
        wait_for_output(lambda: len(sink.events) >= 4)
        if ending == "loss":
            bridge._output_loss(immediate=True)
            bridge.b2s_dof(126, 1)
        elif ending == "replacement":
            assert bridge.b2s_attach(Sink(), direct=True)
            host._thread.join(2)
            assert host.closed
    finally:
        bridge.b2s_finish()
    assert sink.values("E", 126) == [1, 0, 1, 1, 0]


def test_scripted_dof_releases_over_marshaled_b2s(wait_for_output):
    pythoncom = pytest.importorskip("pythoncom")
    from win32com.server.util import wrap

    class Backglass(Sink):
        _public_methods_ = ["B2SSetData"]

    bridge, sink = pc.Bridge(), Backglass()
    pythoncom.CoInitialize()
    try:
        dispatch = wrap(sink, iid=pythoncom.IID_IDispatch)
        assert bridge.b2s_attach(dispatch)
        bridge.b2s_dof(126, 1)
        wait_for_output(lambda: sink.events, pump=pythoncom.PumpWaitingMessages)
        bridge._output_loss(immediate=True)
        wait_for_output(lambda: len(sink.events) >= 2, pump=pythoncom.PumpWaitingMessages)
        assert sink.values("E", 126) == [1, 0]
    finally:
        # Releasing the marshaled proxy also calls back into this apartment.
        # Keep pumping it while finish waits for the B2S worker to exit.
        finish = Thread(target=bridge.b2s_finish, daemon=True)
        finish.start()
        deadline = time.monotonic() + 6
        while finish.is_alive() and time.monotonic() < deadline:
            pythoncom.PumpWaitingMessages()
            finish.join(.005)
        pythoncom.CoUninitialize()
        assert not finish.is_alive()


def test_foo_fighters_shadow_routes_scripted_shaker_through_b2s(tmp_path):
    import vpxshadow

    cscript = shutil.which("cscript.exe")
    if not cscript:
        pytest.skip("Requires Windows Script Host")
    mapping = pc.padlaunch.table_map("foo_fighters_pro")
    script, _ = vpxshadow.patch("Const myVersion = \"0.50\"", mapping)
    start = script.index("Dim PadB2S, PadManagedB2SDOF")
    end = script.index("End Sub", script.index("Sub PadSendShadowDOF"))
    wiring = script[start:end + len("End Sub")]
    shaker_start = script.index("Sub PadShaker(")
    shaker = script[shaker_start:script.index("\n", shaker_start)]
    harness = """
Option Explicit
Dim Controller, B2SOn
Const DOFOn = 1
Const DOFOff = 0
Class TestController
    Public Sub PadB2SDOF(n, level)
        WScript.Echo "Managed " & n & " " & level
    End Sub
End Class
Class TestBackglass
    Public Sub B2SSetData(n, level)
        WScript.Echo "Direct " & n & " " & level
    End Sub
End Class
Set Controller = New TestController
Set PadB2S = New TestBackglass
ExecuteGlobal PadB2SText("Sub DOF(DOFevent, State)" & vbCrLf & _
    "    If B2SOn Then" & vbCrLf & _
    "        Controller.B2SSetData DOFevent, State" & vbCrLf & "    End If" & vbCrLf & "End Sub" & vbCrLf & _
    "Sub ShowScore(n, value)" & vbCrLf & _
    "    Controller.B2SSetData n, value" & vbCrLf & "End Sub")
PadManagedB2SDOF = True
PadB2SAttached = False
PadShaker True
PadShadowDOFOn = True
PadShaker True
PadShaker False
PadShadowDOFOn = False
PadB2SAttached = True
B2SOn = True
PadShaker True
PadShaker False
ShowScore 5, 67
PadManagedB2SDOF = False
PadShaker True
PadShaker False
"""
    fixture = tmp_path / "foo-shaker.vbs"
    fixture.write_text("\n".join((harness, wiring, shaker)), encoding="ascii")
    run = subprocess.run([cscript, "//NoLogo", str(fixture)], capture_output=True, text=True, timeout=10)
    if run.returncode and "Loading your settings failed" in run.stdout + run.stderr:
        pytest.skip("Windows Script Host is blocked in this session")
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout.splitlines() == ["Managed 126 1", "Managed 126 0",
                                       "Managed 126 1", "Managed 126 0", "Direct 5 67",
                                       "Direct 126 1", "Direct 126 0"]


@pytest.mark.parametrize(("ticks", "elapsed"), [(4, .05), (100, .30)])
def test_foo_fighters_shaker_turns_off_without_fresh_frames(monkeypatch, ticks, elapsed, wait_for_output):
    bridge, sink = pc.Bridge(), Sink()
    bridge.set_game("foo_fighters_pro")
    bridge.rig = Mock()
    bridge.sw_ids = {(0, 0): 1}
    led = bytearray(frame())
    coil_index = pc.coilmap.COIL_N  # Foo Fighters' shaker on node 1, output 0.
    struct.pack_into("<I", led, pc.coilmap.DRIVE_TPS_OFF, 100)
    struct.pack_into("<I", led, pc.coilmap.DRIVE_UNTIL_OFF + 4 * coil_index, 100)
    struct.pack_into("<H", led, pc.coilmap.DRIVE_PULSE_T_OFF + 2 * coil_index, ticks)
    snapshots = [frame(), None, bytes(led), None, None, None]
    monkeypatch.setattr(pc, "read_block", Mock(side_effect=snapshots))
    clock = Mock(return_value=100.0)
    assert bridge.dof_init("foo", "test.vpx", lambda: sink)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    try:
        bridge._poll_once()
        bridge.changed_solenoids()
        bridge._poll_once()
        assert [35, 1] in bridge.changed_solenoids()
        bridge.dof_send("E", 126, 1)  # The generated PadShaker callback.
        wait_for_output(lambda: sink.values("E", 126) == [1])
        bridge._poll_once()
        clock.return_value += elapsed
        bridge._poll_once()
        changes = bridge.changed_solenoids()
        assert [35, 0] in changes and [35, 1] not in changes
        bridge.dof_send("E", 126, 0)
        assert not bridge.solenoid(35)
        assert bridge._outputs_cleared == (elapsed >= bridge.OUTPUT_LOSS_GRACE_S)
    finally:
        bridge.dof_finish()
    assert sink.values("E", 126) == [1, 0]


def test_zero_length_drive_command_does_not_pulse_table_or_dof(monkeypatch):
    """Godzilla initializes its node boards with full power for 0 ticks on every coil."""
    bridge, sink = pc.Bridge(), Sink()
    bridge.set_game("foo_fighters_pro")
    bridge.rig = Mock()
    bridge.sw_ids = {(0, 0): 1}
    coil_index = pc.coilmap.COIL_N  # Foo Fighters' shaker on node 1, output 0.
    number = 35

    def drive(until, pulse_ticks=0, power=255):
        led = bytearray(frame())
        struct.pack_into("<I", led, pc.coilmap.DRIVE_TPS_OFF, 100)
        struct.pack_into("<I", led, pc.coilmap.DRIVE_UNTIL_OFF + 4 * coil_index, until)
        struct.pack_into("<H", led, pc.coilmap.DRIVE_PULSE_T_OFF + 2 * coil_index, pulse_ticks)
        led[pc.coilmap.DRIVE_PULSE_PWR_OFF + coil_index] = power if until else 0
        return bytes(led)

    blocks = [drive(0), drive(27491), drive(27491), drive(27600, 50), drive(0)]
    snapshots = [item for block in blocks for item in (block, None)]  # padled, then padsw
    monkeypatch.setattr(pc, "read_block", Mock(side_effect=snapshots))
    clock = Mock(return_value=100.0)
    assert bridge.dof_init("foo", "test.vpx", lambda: sink)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    try:
        bridge._poll_once()                      # seed
        (bridge.changed_solenoids() or [])
        bridge._poll_once()                      # power 255 for 0 ticks
        clock.return_value += 0.01
        bridge._poll_once()
        assert [number, 1] not in (bridge.changed_solenoids() or [])
        assert not bridge.solenoid(number)
        bridge._poll_once()                      # a real 500 ms fire
        assert [number, 1] in (bridge.changed_solenoids() or [])
        clock.return_value += 0.01
        bridge._poll_once()                      # cmd 4d before the pulse ends
        assert [number, 0] in (bridge.changed_solenoids() or [])
    finally:
        bridge.dof_finish()


@pytest.mark.parametrize("scripted", [(1, 0), (1, 0, 1)])
@pytest.mark.parametrize(("delayed", "echoed"), [(False, True), (True, True), (True, False)])
def test_guest_switch_pulse_and_script_echoes_reach_dof_once(monkeypatch, scripted, delayed, echoed):
    sink, bridge = Sink(), pc.Bridge()
    bridge.set_game("metallica_spike")
    sid, number = 63, 1
    assert number in bridge.map.dof_switches[sid]
    bridge.sw_ids = {(0, 0): sid}
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    bridge.pipe = Mock()
    merged = bytearray(pc.padsw.MAX_ID)

    def sample(level):
        merged[sid] = level
        bridge._poll_dof_switches(bytes(merged), clock(), ())

    assert bridge.dof_init("mtl_180h", "test.vpx", lambda: sink)
    try:
        sample(0)
        for level in scripted:
            bridge.set_switch(1000 + sid, level)
            if echoed:
                sample(level)
        if delayed:
            clock.return_value += pc.padsw.CONFIRM_S + 0.1
        if not echoed:
            sample(scripted[-1])
        guest = 1 - scripted[-1], scripted[-1]
        for level in guest:
            sample(level)
    finally:
        bridge.dof_finish()
    assert sink.values("W", number) == [0, *scripted, *guest]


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
