"""Reconnect to the WSL runtime without releasing the fallback's switches."""

from io import BytesIO
from pathlib import Path
import struct
import sys
from unittest.mock import Mock, call

import pytest

RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
sys.path[:0] = [str(RIG), str(RIG / "vpx")]
import padsw  # noqa: E402
import padcontroller as pc  # noqa: E402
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


@pytest.mark.parametrize("flag", [None, b"\0", struct.pack("<I", 2)])
def test_pause_ignores_unavailable_or_invalid_flag(monkeypatch, flag):
    bridge = pc.Bridge()
    bridge.attached = True
    bridge.pipe = Mock()
    bridge.rig = Mock(share=True)
    data = None if flag is None else bytes(padsw.OFF_PAUSED) + flag
    monkeypatch.setattr(pc, "read_block", Mock(return_value=data))
    monkeypatch.setattr(pc, "log", Mock())

    bridge.set_pause(False)

    bridge.pipe.pause.assert_not_called()


def test_resume_toggles_only_when_the_rig_is_paused(monkeypatch):
    bridge = pc.Bridge()
    bridge.attached = True
    bridge.pipe = Mock()
    bridge.rig = Mock(share=False)
    prefix = bytes(padsw.OFF_PAUSED)
    bridge.rig.wsl_read.side_effect = [prefix + struct.pack("<I", value) for value in (1, 0, 0)]
    monkeypatch.setattr(pc.time, "sleep", Mock())
    monkeypatch.setattr(pc, "log", Mock())

    bridge.set_pause(False)
    bridge.set_pause(False)

    bridge.pipe.pause.assert_called_once_with()


def test_pending_resume_is_retried_when_the_flag_becomes_readable(monkeypatch):
    bridge = pc.Bridge()
    bridge.attached = True
    bridge.pipe = Mock(spec=["pause"])
    bridge.rig = Mock(share=True)
    prefix = bytes(padsw.OFF_PAUSED)
    flag_reads = iter([None, prefix + struct.pack("<I", 1), prefix + struct.pack("<I", 0)])
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    monkeypatch.setattr(pc.time, "sleep", Mock())
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc, "read_block",
                        lambda path, size: next(flag_reads) if size == padsw.OFF_PAUSED + 4 else None)

    bridge.set_pause(False)
    bridge._poll_once()
    bridge.pipe.pause.assert_not_called()

    clock.return_value += 0.25
    bridge._poll_once()
    clock.return_value += 0.25
    bridge._poll_once()

    bridge.pipe.pause.assert_called_once_with()
    assert bridge._pending_pause is None


def test_new_pause_request_replaces_an_unapplied_resume(monkeypatch):
    bridge = pc.Bridge()
    bridge.attached = True
    bridge.pipe = Mock()
    bridge.rig = Mock(share=False)
    paused = bytes(padsw.OFF_PAUSED) + struct.pack("<I", 1)
    bridge.rig.wsl_read.side_effect = [None, paused]
    monkeypatch.setattr(pc, "kit_window_in_front", lambda: False)
    monkeypatch.setattr(bridge, "_release_buttons", Mock())
    monkeypatch.setattr(pc, "log", Mock())

    bridge.set_pause(False)
    bridge.set_pause(True)

    bridge.pipe.pause.assert_not_called()
    assert bridge._pending_pause is None


def test_unshared_reconnect_serializes_replay_and_preserves_switches_at_eof(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    bridge = pc.Bridge()
    old = bridge.pipe = Mock(held={66: 1, 67: 1})
    replacement = Mock(state="starting", held={})
    monkeypatch.setattr(pc, "RigLink", Mock(return_value=replacement))
    levels = old.held.copy()

    def retire_old_pipe(keep=False):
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


@pytest.fixture
def reconnect(monkeypatch):
    monkeypatch.setattr(pc, "log", Mock())
    monkeypatch.setattr(pc, "LINK_ON", True)
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(pc.time, "monotonic", clock)
    bridge = pc.Bridge()
    old = bridge.pipe = Mock(held={61: 1, 62: 0})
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
