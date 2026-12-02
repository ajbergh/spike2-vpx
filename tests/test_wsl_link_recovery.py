"""Reconnect to the WSL runtime without releasing the fallback's switches."""

from io import BytesIO
from pathlib import Path
import sys
from unittest.mock import Mock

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
