from contextlib import ExitStack
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Event, Lock, Thread
import time
from types import SimpleNamespace

import pytest

VPX = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
import native_card
import native_rig
import native_session


def test_layout_identifies_root_and_logical_games_tree(monkeypatch):
    monkeypatch.setattr(native_card.parts, "table", lambda _: [
        (1, 0x0C, 16, 8), (2, 0x83, 24, 16), (3, 0x83, 40, 16), (4, 0x0F, 56, 24),
    ])
    monkeypatch.setattr(native_card.parts, "logical", lambda _: [(5, 0x83, 57, 23, 56)])

    class Reader:
        entries_by_location = {
            (2, "/"): {"lib": "5", "usr": "5"},
            (3, "/"): {"spk": "5", "other": "5"},
            (5, "/"): {"img10": "5", "img2": "5"},
            (5, "/img2"): {"spk": "5", "godzilla_le": "5"},
            (5, "/img2/godzilla_le"): {"game": "2"},
            (5, "/img10"): {"spk": "5", "godzilla_le": "5"},
            (5, "/img10/godzilla_le"): {"game": "0"},
        }

        def entries(self, part, path="/"):
            return self.entries_by_location.get((part, path), {})

    assert native_card._layout("any name.raw", "godzilla_le", Reader()) == (
        2, 1, (5, "/img2", "/img2/godzilla_le")
    )


def test_command_keeps_unicode_windows_paths_and_partition_mounts(tmp_path):
    runtime, card = tmp_path / "engine path", tmp_path / "怪獣 image.raw"
    profile = native_card.CardProfile("godzilla_le", 2, 1, 5, "/img2/godzilla_le", "hash",
                                      {"PAD_GAME": "godzilla_le", "PAD_NB_OBJS": "0x007bceb0"}, "", False)
    args = native_card.engine_command(runtime, card, profile, tmp_path / "save", tmp_path / "tmp", 50)
    assert args[0] == str(runtime / native_card.ENGINE_EXE)
    assert args[args.index("--card") + 1] == str(card)
    assert args[args.index("--part") + 1] == "5:/img2/godzilla_le:/games/godzilla_le"
    assert args[args.index("--mains-hz") + 1] == "50"
    assert "PAD_NB_OBJS=0x007bceb0" in args
    assert args[-2:] == ["--", "./game"]
    assert profile.build_label == "Untested card build"


def test_native_mechguard_restore_waits_for_guest_readiness(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    monkeypatch.setattr(launch, "alive", lambda: True)
    launch.shm = tmp_path
    launch.session = tmp_path
    launch.logfile = tmp_path / "engine.log"
    ready = tmp_path / native_session.READY_FILE
    launch.logfile.write_bytes(b"[input] keyboard configured\n[sw] id=61 num=12 node=8 bit=3\n")
    assert not launch.poll_ready()
    assert not ready.exists()

    (tmp_path / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
    (tmp_path / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
    assert launch.poll_ready()
    assert ready.is_file()


def test_native_stop_records_shutdown_phases(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.logfile = tmp_path / "engine.log"
    launch.logfile.write_text("engine output\n", encoding="utf-8")
    phases = []
    monkeypatch.setattr(launch._cleanup, "close", lambda: phases.append(launch.logfile.read_text(encoding="utf-8")))

    launch.stop()
    launch.stop()

    assert len(phases) == 1
    assert "shutdown requested; the engine has no guest save-flush acknowledgement" in phases[0]
    log = launch.logfile.read_text(encoding="utf-8")
    assert log.count("[native] shutdown requested") == 1
    assert log.count("[native] engine process stopped") == 1


def test_native_stop_is_not_failed_by_an_unwritable_engine_log(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.logfile = tmp_path / "logs-removed" / "engine.log"     # its folder is gone
    closed = []
    monkeypatch.setattr(launch._cleanup, "close", lambda: closed.append(True))

    launch.stop()

    assert closed == [True]
    assert launch.process is None


@pytest.mark.parametrize("external_lcd", [False, True])
def test_native_attempt_carries_original_dof_settings_and_skips_unused_lcd_capture(tmp_path, monkeypatch, external_lcd):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.upper = tmp_path / "upper"
    launch.original_table = str(tmp_path / "Original Table.vpx")
    launch.dof_strips = (240, 12, 432)
    if external_lcd:
        launch.display_rect = (0, 0, 640, 360)
    profile = native_card.CardProfile("godzilla_le", 2, 1, 3, "/godzilla_le", "hash", {}, "", False)

    def start_engine(_command, _log, env):
        assert env["PAD_NATIVE_LCD"] == str(launch.native_lcd)
        if os.name == "nt":
            assert env["PAD_AUDIO_OUTPUT_ID"] == ""
        assert (env.get("PAD_NATIVE_LCD_NO_CAPTURE") == "1") is external_lcd
        assert (env.get("PAD_NATIVE_LCD_HIDE") == "1") is not external_lcd
        return None, None, 123

    monkeypatch.setattr(native_session, "start_engine", start_engine)
    monkeypatch.setattr(native_session, "process_stamp", lambda _: "stamp")
    monkeypatch.setattr(launch, "_close_engine", lambda *_: None)
    with launch._attempt:
        launch._start_attempt(profile)
        assert native_session.dof_settings(launch.session) == (launch.original_table, launch.dof_strips)


def test_native_audio_outputs_preserve_ids_for_devices_with_the_same_name(tmp_path, monkeypatch):
    engine = tmp_path / native_card.ENGINE_EXE
    engine.touch()
    monkeypatch.setattr(native_session, "runtime_folder", lambda: tmp_path)

    def run(command, **kwargs):
        assert command == [str(engine), "--list-audio-outputs"]
        assert kwargs["capture_output"]
        return SimpleNamespace(returncode=0, stdout="left\0Casque stéréo\0right\0Casque stéréo\0".encode())

    monkeypatch.setattr(native_session.subprocess, "run", run)
    assert native_session.audio_outputs() == {"left": "Casque stéréo", "right": "Casque stéréo"}


@pytest.mark.skipif(os.name != "nt", reason="Windows native audio output")
def test_native_attempt_uses_the_saved_audio_output(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.upper = tmp_path / "upper"
    profile = native_card.CardProfile("godzilla_le", 2, 1, 3, "/godzilla_le", "hash", {}, "", False)
    endpoint = "{0.0.0.00000000}.{example-render-endpoint}"
    (tmp_path / "setup.json").write_text(json.dumps({native_session.AUDIO_OUTPUT_SETTING: endpoint}), encoding="utf-8")

    def start_engine(_command, _log, env):
        assert env["PAD_AUDIO_OUTPUT_ID"] == endpoint
        assert env["PAD_AUDIO_CTL"] == str(tmp_path / "audio.json")
        return None, None, 123

    monkeypatch.setattr(native_session, "start_engine", start_engine)
    monkeypatch.setattr(native_session, "process_stamp", lambda _: "stamp")
    monkeypatch.setattr(launch, "_close_engine", lambda *_: None)
    with launch._attempt:
        launch._start_attempt(profile)


@pytest.mark.parametrize("scenario", ["retry", "retry-crashes", "timeout", "unrelated-crash",
                                       "non-segv", "tested", "disabled", "no-identities", "cancelled", "ready"])
def test_native_firmware_crash_retries_once_with_a_clean_session(tmp_path, monkeypatch, scenario):
    profile = native_card.CardProfile(
        "avengers_infinity_le", 2, 1, 3, "/avengers_infinity_le", "unknown-elf",
        {"PAD_NB_HEXREG": "0"} if scenario == "disabled" else {},
        "node=1\n" if scenario != "no-identities" else "", False,
    )
    monkeypatch.setattr(native_card, "derive_profile", lambda *_: profile)
    monkeypatch.setattr(native_card, "boot_switches_for", lambda *_: "")
    if scenario == "tested":
        monkeypatch.setattr(native_card, "_build_label", lambda *_a, **_kw: "Tested card build 1.0")
    monkeypatch.setattr(native_session, "session_lock", lambda *_: None)
    monkeypatch.setattr(native_session, "process_stamp", lambda process: str(process.pid))
    monkeypatch.setattr(native_session, "process_alive", lambda process: process is not None and process.alive)
    monkeypatch.setattr(native_session.NativeLaunch, "_close_engine", staticmethod(lambda _, p: setattr(p, "alive", False)))

    correction = b"[nbexp] node 1 claim corrected from the game's own image: variant 0x01->0x14\n"
    fault = b"[unspike] FATAL: tid 1033: SIGSEGV reading 00000010 (pc~0055c6ec)\n"
    attempts = []

    def start_engine(command, log, _env):
        first_attempt = not attempts
        process = SimpleNamespace(pid=len(attempts) + 100, alive=True)
        scratch = Path(command[command.index("--volatile") + 1])
        attempts.append((command, log, scratch))
        shm = scratch / "dev" / "shm"
        shm.mkdir(parents=True)
        (shm / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
        with log.open("ab") as stream:
            if first_attempt or scenario == "retry-crashes":
                if scenario != "unrelated-crash":
                    stream.write(correction)
                if scenario != "timeout":
                    stream.write(fault if scenario != "non-segv" else b"[unspike] FATAL: SIGABRT\n")
                process.alive = first_attempt and scenario in {"timeout", "ready"}
            else:
                assert "PAD_NB_HEXREG=0" in command
                assert not attempts[0][2].exists()
                assert (launch.upper / "unspike/node_ident.txt").read_text(encoding="ascii") == "node=1\n"
                (shm / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
                stream.write(b"[sw] id=61 num=12 node=8 bit=3\n")
        return None, process, process.pid

    monkeypatch.setattr(native_session, "start_engine", start_engine)
    owner = SimpleNamespace(alive=True, Close=lambda: None)
    launch = native_session.NativeLaunch(profile.game, tmp_path / "card.raw", runtime=tmp_path,
                                         data=tmp_path, owner=owner)
    try:
        launch.start()
        if scenario == "cancelled":
            launch.cancelled.set()
        if scenario == "ready":
            launch.ready = True
            launch.process.alive = False
        if scenario == "retry":
            launch.wait_ready(5)
            assert launch.ready
            assert launch.switch_ids == {(8, 3): (61, 12)}
        elif scenario == "timeout":
            with pytest.raises(RuntimeError, match="timed out"):
                launch.wait_ready(0.01)
        else:
            assert not launch.poll_ready()
            assert not launch.poll_ready()
        if scenario in {"retry", "retry-crashes"}:
            assert len(attempts) == 2
            assert "PAD_NB_HEXREG=0" in attempts[1][0]
            assert "Retrying startup" in attempts[0][1].read_text()
            assert str(attempts[0][1]) in launch.logfile.read_text()
            active = json.loads((tmp_path / "native/active.json").read_text())
            assert active["session"] == str(launch.session)
            assert active["pid"] == launch.process.pid
        else:
            assert len(attempts) == 1
    finally:
        launch.stop()
    assert not (tmp_path / "native/active.json").exists()
    assert all(not scratch.exists() for _, _, scratch in attempts)


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects and native file mapping")
def test_native_job_lock_and_block_replacement(tmp_path):
    pytest.importorskip("win32api")
    import win32event

    with ExitStack() as locks:
        native_session.session_lock(locks, tmp_path / "session.lock")
        with ExitStack() as contender, pytest.raises(RuntimeError, match="already holds"):
            native_session.session_lock(contender, tmp_path / "session.lock")

    session = tmp_path / "session path"
    shm = session / "volatile" / "dev" / "shm"
    shm.mkdir(parents=True)
    (shm / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
    (shm / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
    log = tmp_path / "runtime.log"
    log.write_bytes(b"[sw] id=61 num=12 node=8 bit=3\n")
    job, process, pid = native_session.start_engine(
        [sys.executable, "-c", "import time; time.sleep(60)"], log, dict(os.environ))
    try:
        record = dict(session=str(session), log=str(log), title="godzilla_le", pid=pid,
                      created=native_session.process_stamp(process))
        rig = native_rig.NativeRig(record)
        try:
            assert rig.switch_ids("godzilla_le") == {(8, 3): 61}
            assert rig.blocks(128)[0].startswith(native_session.LED_HEADER)
            rig.set(61, 1)
            led = shm / "padled"
            led.rename(shm / "stale-led")
            led.write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
            assert rig.blocks(128) == (None, None)
            led.unlink()
            (shm / "stale-led").rename(led)
            assert rig.blocks(128) == (None, None)  # Loss is terminal for this connection.
        finally:
            rig.close()
        assert (shm / "padsw").read_bytes()[native_session.padsw.OFF_SCR_HELD + 61] == 0
        off_abi = b"PLED" + struct.pack("<I", 8)
        (shm / "padled").write_bytes(off_abi.ljust(16384, b"\0"))
        with pytest.raises(RuntimeError, match="ABI version"):
            native_rig.NativeRig(record)
    finally:
        job.Close()
        try:
            assert win32event.WaitForSingleObject(process, 5000) == win32event.WAIT_OBJECT_0
        finally:
            process.Close()


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects")
def test_launcher_crash_stops_owned_processes_and_recovers_scratch(tmp_path):
    win32api = pytest.importorskip("win32api")
    import win32event
    import win32process
    import json

    child = """
import os, site, sys, time
from pathlib import Path
site.addsitedir(sys.argv[2])
sys.path.insert(0, sys.argv[3])
import native_card, native_session

data = Path(sys.argv[1])
profile = native_card.CardProfile("godzilla_le", 2, 1, 3, "/godzilla_le", "hash", {}, "", False)
native_card.derive_profile = lambda *_: profile
native_card.boot_switches_for = lambda *_: ""
sleeping = [sys.executable, "-c", "import time; time.sleep(60)"]
native_card.engine_command = lambda *_, **__: sleeping
launch = native_session.NativeLaunch(profile.game, data / "card.raw", runtime=data, data=data)
launch.start()
player_code = (
    "import pathlib, subprocess, sys, time; "
    "helper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); "
    "path = pathlib.Path(sys.argv[1]); pending = path.with_suffix('.tmp'); "
    "pending.write_text(str(helper.pid)); pending.replace(path); time.sleep(60)"
)
with launch.player([sys.executable, "-c", player_code, str(data / "helper-pid")], dict(os.environ)):
    (data / "launched").touch()
    time.sleep(60)
"""
    deps = Path(win32api.__file__).parents[1]
    launcher = subprocess.Popen(
        [sys.executable, "-c", child, str(tmp_path), str(deps), str(VPX)],
        creationflags=subprocess.CREATE_NO_WINDOW,
        stderr=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    native = tmp_path / "native"
    active = native / "active.json"
    lock_path = native / "locks" / "session.lock"
    started = []
    with launcher, ExitStack() as handles:
        try:
            deadline = time.monotonic() + 45
            helper_pid = tmp_path / "helper-pid"
            while (not (helper_pid.is_file() and (tmp_path / "launched").is_file())
                   and time.monotonic() < deadline and launcher.poll() is None):
                time.sleep(.02)
            if not (helper_pid.is_file() and (tmp_path / "launched").is_file()):
                if launcher.poll() is None:
                    launcher.kill()
                _, errors = launcher.communicate(timeout=5)
                pytest.fail(f"Test launcher did not start both processes: {errors.decode(errors='replace')}")
            record = json.loads(active.read_text())
            session, log = Path(record["session"]), Path(record["log"])
            for pid in (record["pid"], record["player_pid"], int(helper_pid.read_text())):
                handle = win32api.OpenProcess(0x101001, False, pid)
                handles.callback(handle.Close)
                started.append(handle)
                assert native_session.process_alive(handle)
            with ExitStack() as contender, pytest.raises(RuntimeError, match="already holds"):
                native_session.session_lock(contender, lock_path)

            launcher.kill()  # The launcher cannot run its Python finally blocks.
            launcher.wait(timeout=5)
            for handle in started[:2]:
                assert win32event.WaitForSingleObject(handle, 5000) == win32event.WAIT_OBJECT_0
            assert native_session.process_alive(started[2])
            assert session.is_dir() and active.is_file()
            lookalike = session.with_name(native_session.SESSION_PREFIX + "unowned")
            lookalike.mkdir()
            (lookalike / native_session.SESSION_RECORD).write_text(json.dumps(record))
            with ExitStack() as next_launch:
                native_session.session_lock(next_launch, lock_path)
                native_session._reap_crashed_sessions(session.parent)
            assert not session.exists() and not active.exists()
            assert lookalike.is_dir() and log.is_file()
        finally:
            if launcher.poll() is None:
                launcher.kill()
            for handle in started:
                if native_session.process_alive(handle):
                    win32process.TerminateProcess(handle, 1)
                    win32event.WaitForSingleObject(handle, 5000)


@pytest.mark.skipif(os.name != "nt", reason="Windows process identity and shared memory")
def test_launcher_publishes_player_before_resume_and_defers_attach(tmp_path, monkeypatch):
    pytest.importorskip("win32api")
    import win32event
    import win32process
    import json
    from padcontroller import Bridge

    monkeypatch.setattr(native_rig.padlaunch, "DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("PAD_NATIVE_SESSION", raising=False)
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.session = tmp_path / "native" / "session"
    shm = launch.session / "volatile" / "dev" / "shm"
    shm.mkdir(parents=True)
    active = launch.session.parent / "active.json"
    log = tmp_path / "engine.log"
    log.write_bytes(b"[sw] id=61 num=12 node=8 bit=3\n")
    job, engine, pid = native_session.start_engine(
        [sys.executable, "-c", "import time; time.sleep(60)"], log, dict(os.environ))
    launch._cleanup.callback(launch._close_engine, job, engine)
    launch.record = dict(session=str(launch.session), log=str(log), title="godzilla_le", pid=pid,
                         created=native_session.process_stamp(engine))
    player_code = (
        "import json, os, pathlib, sys; "
        "assert json.loads(pathlib.Path(sys.argv[1]).read_text())['player_pid'] == os.getpid()"
    )
    bridge = Bridge()
    try:
        # A Windows virtualenv redirector spawns a child with a different PID.
        with launch.player([sys._base_executable, "-c", player_code, str(active)], dict(os.environ)) as player:
            assert win32process.GetPriorityClass(player) == win32process.GetPriorityClass(engine)
            assert win32event.WaitForSingleObject(player, 5000) == win32event.WAIT_OBJECT_0
            assert win32process.GetExitCodeProcess(player) == 0
            record = json.loads(active.read_text())
            assert record["player_created"] == native_session.process_stamp(player)

            # Provide stable handles for discovery after the probe has exited.
            monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda hwnd: (1, hwnd))
            with pytest.raises(RuntimeError, match="another Visual Pinball player"):
                native_rig.NativeRig.discover("godzilla_le", window=pid)
            assert not native_session.player_matches(pid, pid, "a different creation time")
            # Use the still-live engine process as a stand-in for the correct window owner.
            record.update(player_pid=pid, player_created=record["created"])
            active.write_text(json.dumps(record))
            cancelled = Bridge()
            cancelled.rig = native_rig.NativeRig.discover("godzilla_le", window=pid)
            cancelled._early[61] = 1
            cancelled._stop_inputs()
            assert not cancelled._early and cancelled.rig.process is None

            bridge.set_game("godzilla_le")
            bridge.rig = native_rig.NativeRig.discover("godzilla_le", window=pid)
            bridge._early[61] = 1
            bridge._poll_starting()
            assert not bridge.attached

            (shm / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
            (shm / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
            (launch.session / native_session.READY_FILE).touch()
            bridge._poll_starting()
            assert bridge.attached
            assert bridge.rig.held[61] == 1
    finally:
        bridge._stop_inputs()
        launch.stop()
    assert not active.exists()


@pytest.mark.parametrize(("overlap", "retry_available", "outcome"), [
    (False, False, "ready"), (True, False, "ready"), (True, True, "ready"),
    (True, False, "engine-exit"), (True, False, "player-close"),
])
def test_native_launch_readiness_and_teardown(tmp_path, monkeypatch, overlap, retry_available, outcome):
    from contextlib import contextmanager
    from unittest.mock import Mock

    win32event = SimpleNamespace(WaitForSingleObject=lambda *_: None)
    win32process = SimpleNamespace(GetExitCodeProcess=lambda _: 0)
    monkeypatch.setitem(sys.modules, "win32event", win32event)
    monkeypatch.setitem(sys.modules, "win32process", win32process)
    import play_spike2 as play
    import vpxsetup

    order = []
    launch = Mock(ready=False, data=tmp_path / "custom-data", session=tmp_path, native_lcd=tmp_path / "lcd.rgb",
                  firmware_retry_available=retry_available)
    launch.start.side_effect = lambda: order.append("engine")
    launch.stop.side_effect = lambda: order.append("engine-closed")
    launch.alive.return_value = outcome != "engine-exit"
    launch.raise_boot_error.side_effect = RuntimeError("engine exited during boot")
    launch.place_display.side_effect = lambda: order.append("display")

    def ready(*_):
        launch.ready = True
        order.append("ready")
        return True

    launch.wait_ready.side_effect = launch.poll_ready.side_effect = ready

    @contextmanager
    def player(_args, _env):
        order.append("player")
        try:
            yield object()
        finally:
            order.append("player-closed")

    launch.player.side_effect = player
    checks = iter((outcome != "player-close", False))
    monkeypatch.setattr(native_session, "process_alive", lambda _: next(checks))
    monkeypatch.setattr(win32process, "GetExitCodeProcess", lambda _: 0)
    monkeypatch.setattr(win32event, "WaitForSingleObject", lambda *_: None)
    monkeypatch.setattr(vpxsetup, "native_player_supported", lambda _: True)
    monkeypatch.setattr(play, "require_native_lcd", lambda *_: None)
    monkeypatch.setattr(play, "require_native_lcd_flasher", lambda *_: None)
    monkeypatch.setattr(play, "check_controller", lambda **_: overlap)
    placement_target = Mock(return_value=None)
    monkeypatch.setattr(play.vpx_lcd, "placement_target", placement_target)
    monkeypatch.setattr(play, "bgfx_ini", lambda *_: tmp_path / "users.ini")
    monkeypatch.setattr(play, "bgfx_launch_ini", lambda *_a, **_kw: tmp_path / "vpx.ini")

    def run():
        return play.play_native(launch, tmp_path / "VPX.exe", tmp_path / "Table.vpx", 10)

    if outcome == "engine-exit":
        with pytest.raises(RuntimeError, match="exited during boot"):
            run()
    else:
        assert run() == 0
    placement_target.assert_called_once_with(launch.data / "rig-board")
    if outcome != "ready":
        assert order == ["engine", "player", "player-closed", "engine-closed"]
    elif overlap and not retry_available:
        assert order == ["engine", "player", "ready", "display", "player-closed", "engine-closed"]
    else:
        assert order == ["engine", "ready", "display", "player", "player-closed", "engine-closed"]


def test_native_launch_preserves_player_vpx_changes(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from unittest.mock import Mock

    win32event = SimpleNamespace(WaitForSingleObject=lambda *_: None)
    win32process = SimpleNamespace(GetExitCodeProcess=lambda _: 0)
    monkeypatch.setitem(sys.modules, "win32event", win32event)
    monkeypatch.setitem(sys.modules, "win32process", win32process)
    import padvpx
    import play_spike2 as play
    import vpxsetup
    from spike2_vpx import dof_config

    prefs = tmp_path / "10.9" / "VPinballX.ini"
    prefs.parent.mkdir()
    prefs.write_text("[Player]\nVolume = 80\n[PlayerVR]\nAskToTurnOn = 1\nRoomOffsetZ = -8\n",
                     encoding="utf-8")
    exe = tmp_path / "VPinballX_BGFX64.exe"
    exe.touch()

    launch = Mock(ready=True, data=tmp_path / "custom-data", session=tmp_path,
                  native_lcd=tmp_path / "lcd.rgb")
    launch.alive.return_value = True

    @contextmanager
    def player(args, _env):
        copy = Path(args[args.index("-Ini") + 1])
        padvpx.vpx_ini_set({"RoomOffsetZ": -50, "AskToTurnOn": 3}, section="PlayerVR", path=str(copy))
        padvpx.vpx_ini_set({"Enable": 1}, section="Plugin.Spike2LCD", path=str(copy))
        yield object()

    launch.player.side_effect = player
    checks = iter((False,))
    monkeypatch.setattr(padvpx, "vpx_ini_path", lambda: str(tmp_path / "VPinballX.ini"))
    monkeypatch.setattr(native_session, "process_alive", lambda _: next(checks))
    monkeypatch.setattr(win32process, "GetExitCodeProcess", lambda _: 0)
    monkeypatch.setattr(win32event, "WaitForSingleObject", lambda *_: None)
    monkeypatch.setattr(vpxsetup, "native_player_supported", lambda _: True)
    monkeypatch.setattr(play, "require_native_lcd", lambda *_: None)
    monkeypatch.setattr(play, "check_controller", lambda **_: False)
    monkeypatch.setattr(play.vpx_lcd, "placement_target", lambda _: (0, 0, 1280, 720))

    original = tmp_path / "original" / "Table.vpx"
    staged = tmp_path / "staged" / "Table.vpx"
    staged.parent.mkdir()
    staged.touch()
    staged.with_suffix(".vbs").write_text("' Test table without scripted DOF\n", encoding="utf-8")
    scan = Mock(return_value=SimpleNamespace(active=True, base=240, parts=12, summary_base=0, status="ready"))
    monkeypatch.setattr(play.padcontroller, "_dof_backend_preference", lambda: "legacy")
    monkeypatch.setattr(play.padlaunch, "kit_load", lambda: {})
    monkeypatch.setattr(play.padlaunch, "log", lambda _: None)
    monkeypatch.setattr(play.padcontroller, "_dof_dirs", lambda: [])
    monkeypatch.setattr(dof_config, "table_roms", lambda paths, **_: ["cabinet_rom"]
                        if paths == [str(original)] else [])
    monkeypatch.setattr(dof_config, "auto_configure", scan)
    assert play.play_native(launch, exe, staged, 10, original_table=original) == 0
    scan.assert_called_once_with([], {}, table_file=str(original), roms=["cabinet_rom"],
                                 sync=True, allowed_write_root=None)
    assert launch.dof_strips == (240, 12)
    saved = {key: value for key, (_, _, value) in padvpx.vpx_ini_values(prefs).items()}
    assert saved == {
        ("player", "volume"): "80",
        ("playervr", "asktoturnon"): "1",
        ("playervr", "roomoffsetz"): "-50",
    }

@pytest.mark.parametrize(("name", "disable_b2s", "override", "vr"), [
    ("VPinballX64.exe", False, False, False),
    ("VPinballX64.exe", True, True, False),
    ("VPinballX_GL64.exe", False, False, False),
    ("VPinballX_GL64.exe", True, True, True),
    ("VPinballX_GL64.exe", False, False, True),
])
def test_native_10_8_launch_uses_external_lcd_and_legacy_ini(tmp_path, monkeypatch, name, disable_b2s, override, vr):
    from contextlib import contextmanager
    from unittest.mock import Mock

    pytest.importorskip("win32event")
    import win32process
    import padvpx
    import play_spike2 as play
    import vpxsetup

    exe = tmp_path / name
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", 0x8664)
    exe.write_bytes(headers)
    prefs = tmp_path / "VPinballX.ini"
    custom = tmp_path / "custom.ini"
    bgfx = tmp_path / "10.9" / "VPinballX.ini"
    bgfx.parent.mkdir()
    for path, volume in ((prefs, 80), (custom, 70), (bgfx, 90)):
        path.write_text(f"[Player]\nVolume={volume}\n[PlayerVR]\nAskToTurnOn=0\n", encoding="utf-8")

    launch = Mock(data=tmp_path, session=tmp_path, native_lcd=tmp_path / "lcd.rgb")
    plugin = Mock(side_effect=AssertionError("10.8 should never use the LCD plugin"))
    monkeypatch.setattr(play, "require_native_lcd", plugin)
    monkeypatch.setattr(play, "require_native_lcd_flasher", plugin)
    monkeypatch.setattr(play, "bgfx_launch_ini", plugin)
    monkeypatch.setattr(play, "check_controller", lambda **_: False)
    monkeypatch.setattr(play.vpx_lcd, "placement_target", lambda _: None)
    monkeypatch.setattr(play.vpx_lcd.padisplay, "monitors", lambda: [
        {"n": 1, "x": 0, "y": 0, "w": 1920, "h": 1080}
    ])
    monkeypatch.setattr(play.padlaunch, "kit_load", dict)
    monkeypatch.setattr(padvpx, "vpx_ini_path", lambda: str(prefs))
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 8, 0, 2051))
    monkeypatch.setattr(vpxsetup, "legacy_vr_runtime", lambda _: ("SteamVR", ""))
    capturing = []

    @contextmanager
    def capture(rect):
        capturing.append(rect)
        try:
            yield
        finally:
            capturing.pop()

    monkeypatch.setattr(play.vpx_lcd, "capture_target", capture)
    monkeypatch.setattr(native_session, "process_alive", lambda _: False)
    monkeypatch.setattr(win32process, "GetExitCodeProcess", lambda _: 0)

    @contextmanager
    def player(args, env):
        assert "-ExtMinimized" in args and "-DisableTrueFullscreen" in args
        assert capturing == ([(280, 156, 1640, 924)] if vr else [])
        assert env["PAD_NATIVE_SESSION"] == str(tmp_path)
        assert args[-2:] == ["-play", str(tmp_path / "Table.vpx")]
        if disable_b2s or name == "VPinballX_GL64.exe":
            assert args.count("-Ini") == 1
            ini = Path(args[args.index("-Ini") + 1])
            assert ini not in (prefs, custom, bgfx)
            assert padvpx.vpx_ini_get(("Volume",), "Player", ini)["Volume"] == ("70" if override else "80")
            if disable_b2s:
                assert padvpx.vpx_ini_get(("ForceDisableB2S",), "Controller", ini)["ForceDisableB2S"] == "1"
            if name == "VPinballX_GL64.exe":
                assert padvpx.vpx_ini_get(("AskToTurnOn",), "PlayerVR", ini)["AskToTurnOn"] == ("0" if vr else "2")
                if vr:
                    keys = ("CaptureExternalDMD", "CapturePUP")
                    assert padvpx.vpx_ini_get(keys, "Player", ini) == dict.fromkeys(keys, "1")
            padvpx.vpx_ini_set({"Volume": 65}, "Player", ini)
        else:
            assert "-Ini" not in args
        yield object()

    launch.player.side_effect = player
    assert play.play_native(launch, exe, tmp_path / "Table.vpx", 10, vr=vr, disable_b2s=disable_b2s,
                            vpx_arguments="-Ini custom.ini" if override else "") == 0
    assert launch.display_rect == ((280, 156, 1640, 924) if vr else (1424, 16, 1904, 286))
    assert not capturing
    assert "Capture" not in custom.read_text()
    assert "Capture" not in prefs.read_text()
    launch.place_display.assert_called_once()
    plugin.assert_not_called()
    assert "Volume=90" in bgfx.read_text(encoding="utf-8")
    assert padvpx.vpx_ini_get(("Volume",), "Player", custom)["Volume"] == ("65" if override else "70")
    assert padvpx.vpx_ini_get(("Volume",), "Player", prefs)["Volume"] == (
        "65" if name == "VPinballX_GL64.exe" and not override else "80"
    )
    assert "AskToTurnOn=0" in prefs.read_text(encoding="utf-8")
    if name == "VPinballX64.exe":
        with pytest.raises(ValueError, match="OpenGL"):
            play.native_lcd_for_player(exe, vr=True)
        gl = tmp_path / "VPinballX_GL64.exe"
        with pytest.raises(ValueError, match="OpenGL"):
            play.resolve_vpx(exe, vr=True)
        gl.write_bytes(headers)
        assert play.resolve_vpx(exe, vr=True) == gl.resolve()
        monkeypatch.setattr(vpxsetup, "vpx_file_version",
                            lambda path: (10, 9, 0, 7122) if path == gl else (10, 8, 0, 2051))
        with pytest.raises(ValueError, match="OpenGL"):
            play.resolve_vpx(exe, vr=True)


def test_native_poll_continues_during_switch_confirmation(monkeypatch):
    rig = native_rig.NativeRig.__new__(native_rig.NativeRig)
    rig.lock, rig.write_lock = Lock(), Lock()
    rig._lost = False
    rig._confirmer = None
    rig.held = {}
    rig.alive = lambda: True
    rig.led = SimpleNamespace(view=native_session.LED_HEADER)
    rig.sw = SimpleNamespace(view=bytearray(4096))
    confirming, unblock, polled = Event(), Event(), Event()
    snapshots = []

    class SlowConfirmer(native_session.padsw.Confirmer):
        def set(self, sw, val):
            confirming.set()
            unblock.wait(3)
            super().set(sw, val)

    def poll():
        snapshots.append(rig.blocks(128))
        polled.set()

    monkeypatch.setattr(native_session.padsw, "Confirmer", SlowConfirmer)
    writer = Thread(target=rig.set, args=(61, 1))
    reader = Thread(target=poll)
    writer.start()
    try:
        assert confirming.wait(2)
        reader.start()
        assert polled.wait(1)
        assert snapshots[0][0] == native_session.LED_HEADER
    finally:
        unblock.set()
        writer.join()
        if reader.ident is not None:
            reader.join()


def test_native_controller_creates_first_run_log_directory(tmp_path, monkeypatch):
    import padcontroller

    log = tmp_path / "logs" / "play" / "controller.log"
    monkeypatch.setattr(padcontroller, "LOG", str(log))
    padcontroller._log_write(["native test startup\n"])
    assert log.read_text(encoding="utf-8") == "native test startup\n"


def test_engine_inspects_unicode_card_with_logical_ext4(tmp_path):
    import subprocess

    runtime = os.environ.get("SPIKE2_NATIVE_TEST_RUNTIME")
    if not runtime:
        pytest.skip("Set SPIKE2_NATIVE_TEST_RUNTIME to a built UnSpike runtime")
    engine = Path(runtime) / "s2v-engine.exe"
    image = bytearray(32 * 1024)

    def partition_entry(sector, slot, kind, start, count):
        struct.pack_into("<B3xII", image, sector * 512 + 450 + slot * 16, kind, start, count)
        image[sector * 512 + 510:sector * 512 + 512] = b"\x55\xaa"

    partition_entry(0, 0, 0x0F, 2, 62)
    partition_entry(2, 0, 0x83, 2, 60)
    base = 4 * 512
    block = 1024
    superblock = base + block
    struct.pack_into("<I", image, superblock + 0x14, 1)
    struct.pack_into("<I", image, superblock + 0x28, 16)
    struct.pack_into("<H", image, superblock + 0x38, 0xEF53)
    struct.pack_into("<I", image, superblock + 0x60, 2)
    struct.pack_into("<I", image, base + 2 * block + 8, 3)
    content = b"synthetic game file\r\n"
    for inode, mode, size, first in ((2, 0x41ED, block, 5), (3, 0x81A4, len(content), 6)):
        offset = base + 3 * block + (inode - 1) * 128
        struct.pack_into("<HHI", image, offset, mode, 0, size)
        struct.pack_into("<I", image, offset + 0x28, first)
    directory = base + 5 * block
    for offset, inode, length, kind, name in ((0, 2, 12, 2, b"."), (12, 2, 12, 2, b".."),
                                               (24, 3, block - 24, 1, b"game")):
        struct.pack_into("<IHBB", image, directory + offset, inode, length, len(name), kind)
        image[directory + offset + 8:directory + offset + 8 + len(name)] = name
    image[base + 6 * block:base + 6 * block + len(content)] = content
    card = tmp_path / "怪獣 card.raw"
    card.write_bytes(image)
    reader = native_card.CardReader(engine.parent, card)
    assert reader.entries(5) == {"game": "0"}
    assert reader._inspect(5, "read", "/game") == content
    assert reader._inspect(5, "read", "/missing") is None
    assert subprocess.run([engine, "--inspect-card", card, "6", "list", "/"],
                          capture_output=True, timeout=15).returncode == 3

@pytest.mark.parametrize("version,machine,expected", [
    ((10, 9, 0, 7092), 0x8664, True),
    ((10, 9, 0, 7091), 0x8664, False),
    ((10, 8, 0, 9999), 0x8664, False),
    ((10, 10, 0, 9999), 0x8664, False),
    ((10, 9, 0, 7092), 0x014C, False),
])
def test_native_player_requires_supported_bgfx_family_and_pe_machine(tmp_path, monkeypatch, version, machine, expected):
    import vpxsetup

    exe = tmp_path / vpxsetup.VPX_BGFX
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", machine)
    exe.write_bytes(headers)
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: version)
    assert vpxsetup.native_player_supported(exe) is expected
    assert not vpxsetup.native_player_supported(exe.with_name("VPinballX64.exe"))
    assert not vpxsetup.native_player_supported(exe.with_name("VPinballX_GL64.exe"))


@pytest.mark.skipif(os.name != "nt", reason="Windows executable metadata")
@pytest.mark.parametrize("machine,banner,resource,expected,supported", [
    (0x8664, b"v10.9.0 Beta (Rev. 7267 (6a54969e2), windows BGFX 64bits)", None, (10, 9, 0, 7267), True),
    (0x8664, b"v10.9.0 Beta (Rev. 7091 (6a54969e2), windows BGFX 64bits)", None, (10, 9, 0, 7091), False),
    (0x8664, b"10.9.0.7267", None, None, False),
    (0x8664, b"v10.9.0 Beta (Rev. 7267 (6a54969e2), windows OpenGL 64bits)", None, None, False),
    (0x014C, b"v10.9.0 Beta (Rev. 7267 (6a54969e2), windows BGFX 64bits)", None, None, False),
    (0x8664, b"v10.9.0 Beta (Rev. 7267 (6a54969e2), windows BGFX 64bits)", (10, 9, 0, 7091), (10, 9, 0, 7091), False),
])
def test_bgfx_beta_version_without_a_windows_resource(tmp_path, monkeypatch, machine, banner, resource,
                                                       expected, supported):
    import vpxsetup

    exe = tmp_path / vpxsetup.VPX_BGFX
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", machine)
    exe.write_bytes(headers + banner + b"\0")
    monkeypatch.setattr(vpxsetup, "_windows_file_version", lambda _: resource)
    assert vpxsetup.vpx_file_version(exe) == expected
    assert vpxsetup.native_player_supported(exe) is supported

def test_godzilla_fallback_seeds_interlock_and_six_trough_switches():
    profile = native_card.CardProfile("godzilla_le", 2, 1, 3, "/godzilla_le", "hash", {}, "", False)
    actions = dict(item.split("=") for item in native_card.boot_switches_for(profile, "godzilla_le").split(","))
    assert actions["interlock"] == "33"
    assert set(map(int, actions["trough"].split("+"))) == set(range(66, 72))

@pytest.mark.skipif(os.name != "nt", reason="Windows process handles and Job Objects")
def test_direct_poll_cleans_up_when_player_is_killed(tmp_path, monkeypatch):
    pytest.importorskip("win32api")
    import win32event
    import win32process
    from unittest.mock import Mock

    from padcontroller import Bridge

    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    job_player, player, _ = native_session.start_engine(command, tmp_path / "vpx.log", dict(os.environ))
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", owner=player)
    try:
        job_engine, engine, _ = native_session.start_engine(command, tmp_path / "engine.log", dict(os.environ))
        launch.process = engine
        stopped = []

        def stop_engine():
            job_engine.Close()
            try:
                stopped.append(win32event.WaitForSingleObject(engine, 5000))
            finally:
                engine.Close()

        launch._cleanup.callback(stop_engine)
        bridge = Bridge()
        bridge.launch = launch
        bridge.running = True
        output_loss = Mock()
        monkeypatch.setattr(bridge, "_output_loss", output_loss)
        assert launch.owner_alive()
        win32process.TerminateProcess(player, 1)
        assert win32event.WaitForSingleObject(player, 5000) == win32event.WAIT_OBJECT_0
        bridge._poll_loop()
        output_loss.assert_called_once_with(immediate=True)
        assert stopped == [win32event.WAIT_OBJECT_0]
        assert launch.owner is None
        assert not bridge.running
    finally:
        job_player.Close()
        launch.stop()


def test_bridge_stop_stops_direct_launch_when_poll_thread_is_busy(tmp_path):
    from unittest.mock import Mock
    from padcontroller import Bridge

    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw")
    closed = []
    launch._cleanup.callback(lambda: closed.append("stopped"))

    busy_thread = Mock()
    busy_thread.is_alive.return_value = True

    bridge = Bridge()
    bridge.launch = launch
    bridge.running = True
    bridge._thread = busy_thread

    bridge.stop()
    assert launch.cancelled.is_set()
    assert closed == ["stopped"]
    assert bridge.launch is None

    # Idempotent if the poll loop finally block calls stop() afterward.
    launch.stop()
    assert closed == ["stopped"]


def test_discover_without_active_session_does_not_require_pywintypes(tmp_path, monkeypatch):
    monkeypatch.setattr(native_rig.padlaunch, "DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("PAD_NATIVE_SESSION", raising=False)
    monkeypatch.setitem(sys.modules, "pywintypes", None)
    assert native_rig.NativeRig.discover("godzilla_le") is None
    monkeypatch.setenv("PAD_NATIVE_SESSION", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="has closed"):
        native_rig.NativeRig.discover("godzilla_le")


def test_native_choose_vpx_picks_bgfx_from_other_file_over_stale_dx9_selection(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import spike2_vpx_setup
    import vpxsetup

    vpx_dir = tmp_path / "vpx"
    vpx_dir.mkdir()
    dx9 = vpx_dir / "VPinballX64.exe"
    bgfx = vpx_dir / vpxsetup.VPX_BGFX
    other = vpx_dir / "B2SBackglassServerEXE.exe"
    headers = bytearray(80)
    headers[:2] = b"MZ"
    struct.pack_into("<I4sH", headers, 60, 64, b"PE\0\0", 0x8664)
    dx9.write_bytes(headers)
    bgfx.write_bytes(headers)
    other.touch()

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    app = spike2_vpx_setup.Setup(data_dir, log_to_file=False)
    app.settings["vpx_dir"] = str(vpx_dir)
    app.settings["vpx_exe"] = str(dx9)
    monkeypatch.setattr(native_session, "configured_runtime", lambda: tmp_path / "runtime")
    monkeypatch.setattr(vpxsetup, "vpx_file_version", lambda _: (10, 9, 0, 7122))

    app.choose_vpx(other)
    assert app.settings["vpx_dir"] == str(vpx_dir.resolve())
    assert app.settings["vpx_exe"] == str(bgfx.resolve())
    with pytest.raises(ValueError, match="VPX 10.9 BGFX"):
        app.choose_vpx(dx9)


def _arm_movw(rd, imm16):
    return 0xE3000000 | ((imm16 & 0xF000) << 4) | (rd << 12) | (imm16 & 0xFFF)


def _arm_movt(rd, imm16):
    return 0xE3400000 | ((imm16 & 0xF000) << 4) | (rd << 12) | (imm16 & 0xFFF)


def _synthetic_arm_elf(words, *, data_vaddr=0x00600000, data_filesz=0x1000, data_memsz=0x0B100000):
    ehdr_size = 52
    ph_size = 32
    code_off = ehdr_size + 2 * ph_size
    code_vaddr = 0x00008000 + code_off
    code_bytes = struct.pack(f"<{len(words)}I", *words)
    data_off = code_off + len(code_bytes)
    ehdr = bytearray(ehdr_size)
    ehdr[:16] = b"\x7fELF\x01\x01\x01" + b"\0" * 9
    struct.pack_into("<HHIIIIIHHHHHH", ehdr, 16, 2, 40, 1, code_vaddr, ehdr_size, 0, 0, ehdr_size, ph_size, 2, 0, 0, 0)
    ph_text = struct.pack("<8I", 1, 0, 0x00008000, 0x00008000, data_off, data_off, 5, 0x1000)
    ph_data = struct.pack("<8I", 1, data_off, data_vaddr, data_vaddr, data_filesz, data_memsz, 6, 0x1000)
    return bytes(ehdr) + ph_text + ph_data + code_bytes + (b"\0" * data_filesz)


def test_swstruct_derives_switch_globals_and_ignores_nbobjs(tmp_path):
    import swstruct

    nb_objs = 0x0B67C848
    sw_count = 0x0B67E5AC
    sw_struct = 0x0B680E90
    words = []
    for _ in range(3):
        words.extend([
            _arm_movw(3, sw_count & 0xFFFF),
            _arm_movt(3, sw_count >> 16),
            0xE5933000,  # ldr r3, [r3]
            0xE1500003,  # cmp r0, r3
            _arm_movw(3, sw_struct & 0xFFFF),
            _arm_movt(3, sw_struct >> 16),
            0xE5931000,  # ldr r1, [r3]
            0xE0811280,  # add r1, r1, r0, lsl #5
        ])
    # Also include 4 nbobjs-style *7 + lsl #5 lookups (no ldr dereference before add).
    for _ in range(4):
        words.extend([
            0xE0601180,  # rsb r1, r0, r0, lsl #3
            _arm_movw(3, nb_objs & 0xFFFF),
            _arm_movt(3, nb_objs >> 16),
            0xE0830281,  # add r0, r3, r1, lsl #5
        ])

    elf = tmp_path / "game"
    elf.write_bytes(_synthetic_arm_elf(words))
    assert swstruct.find_globals(elf) == (sw_struct, sw_count)

    # Fewer than 3 hits must return None rather than guessing.
    short_elf = tmp_path / "short_game"
    short_elf.write_bytes(_synthetic_arm_elf(words[:16]))
    assert swstruct.find_globals(short_elf) is None

    hexdir = tmp_path / "fw"
    hexdir.mkdir()
    env, _, _, fallback = native_card._analysis(elf, "rush_le", hexdir)
    assert env["PAD_NB_OBJS"] == f"0x{nb_objs:08x}"
    assert env["PAD_SW_STRUCT"] == f"0x{sw_struct:08x}"
    assert env["PAD_SW_COUNT"] == f"0x{sw_count:08x}"
    assert fallback == ""


def test_swstruct_globals_only_for_writable_spans_the_finder_skips(tmp_path):
    # hwshim's by-shape finder covers writable regions under 64 MiB, and there its table is the one it reads
    # correctly: on dungeons_and_dragons_le 1.11.0 (.data+.bss 0x17e064) swstruct's PAD_SW_STRUCT made the shim
    # read entry[] 8 bytes past the finder's table and no switch reached the game.
    sw_count = 0x0061E5AC
    sw_struct = 0x00620E90
    words = []
    for _ in range(3):
        words.extend([
            _arm_movw(3, sw_count & 0xFFFF),
            _arm_movt(3, sw_count >> 16),
            0xE5933000,  # ldr r3, [r3]
            0xE1500003,  # cmp r0, r3
            _arm_movw(3, sw_struct & 0xFFFF),
            _arm_movt(3, sw_struct >> 16),
            0xE5931000,  # ldr r1, [r3]
            0xE0811280,  # add r1, r1, r0, lsl #5
        ])
    elf = tmp_path / "game"
    elf.write_bytes(_synthetic_arm_elf(words, data_memsz=0x00200000))
    import swstruct
    assert swstruct.find_globals(elf) == (sw_struct, sw_count)   # found, but not needed
    assert native_card._writable_span(elf) == 0x00200000

    hexdir = tmp_path / "fw"
    hexdir.mkdir()
    env, _, _, _ = native_card._analysis(elf, "dungeons_and_dragons_le", hexdir)
    assert "PAD_SW_STRUCT" not in env
    assert "PAD_SW_COUNT" not in env

    big = tmp_path / "big_game"
    big.write_bytes(_synthetic_arm_elf(words, data_memsz=0x04000000))
    assert native_card._writable_span(big) == 0x04000000
    env, _, _, _ = native_card._analysis(big, "dungeons_and_dragons_le", hexdir)
    assert env["PAD_SW_STRUCT"] == f"0x{sw_struct:08x}"


def test_derive_profile_honors_cancellation(tmp_path):
    card = tmp_path / "card.raw"
    card.touch()
    with pytest.raises(RuntimeError, match="cancelled"):
        native_card.derive_profile(tmp_path, card, "rush_le", cancelled=lambda: True)


def test_native_launcher_retries_tested_build_firmware_crash_before_player(tmp_path, monkeypatch):
    profile = native_card.CardProfile(
        "avengers_infinity_le", 2, 1, 3, "/avengers_infinity_le", "tested-elf",
        {}, "node=1\n", False,
    )
    monkeypatch.setattr(native_card, "derive_profile", lambda *_, **__: profile)
    monkeypatch.setattr(native_card, "boot_switches_for", lambda *_: "")
    monkeypatch.setattr(native_card, "_build_label", lambda *_a, **_kw: "Tested card build 1.0")
    monkeypatch.setattr(native_session, "session_lock", lambda *_: None)
    monkeypatch.setattr(native_session, "process_stamp", lambda process: str(process.pid))
    monkeypatch.setattr(native_session, "process_alive", lambda process: process is not None and process.alive)
    monkeypatch.setattr(native_session.NativeLaunch, "_close_engine", staticmethod(lambda _, p: setattr(p, "alive", False)))

    attempts = []

    def start_engine(command, log, _env):
        first_attempt = not attempts
        process = SimpleNamespace(pid=len(attempts) + 100, alive=not first_attempt)
        scratch = Path(command[command.index("--volatile") + 1])
        attempts.append((command, log, scratch))
        shm = scratch / "dev" / "shm"
        shm.mkdir(parents=True)
        (shm / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
        with log.open("ab") as stream:
            if first_attempt:
                stream.write(b"[nbexp] node 1 claim corrected from the game's own image: variant 0x01->0x14\n")
                stream.write(b"[unspike] FATAL: tid 1033: SIGSEGV reading 00000010\n")
            else:
                (shm / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
                stream.write(b"[sw] id=61 num=12 node=8 bit=3\n")
        return None, process, process.pid

    monkeypatch.setattr(native_session, "start_engine", start_engine)
    launch = native_session.NativeLaunch(profile.game, tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    try:
        launch.start()
        assert not launch.firmware_retry_available
        launch.wait_ready(5)
        assert launch.ready
        assert len(attempts) == 2
        assert "PAD_NB_HEXREG=0" in attempts[1][0]
    finally:
        launch.stop()


def test_native_file_switch_table_uses_overlay_and_satisfies_readiness(tmp_path, monkeypatch):
    switch_text = "# test table\n61     12    8     3    SHOOTER LANE\n"
    profile = native_card.CardProfile(
        "stranger_things_le", 2, 1, 3, "/stranger_things_le", "elf",
        {"PAD_GAME": "stranger_things_le"}, "", False,
        fallback_switch_table=switch_text,
    )
    monkeypatch.setattr(native_card, "derive_profile", lambda *_, **__: profile)
    monkeypatch.setattr(native_card, "boot_switches_for", lambda *_: "")
    monkeypatch.setattr(native_session, "session_lock", lambda *_: None)
    monkeypatch.setattr(native_session, "process_stamp", lambda process: str(process.pid))
    monkeypatch.setattr(native_session, "process_alive", lambda process: process is not None and process.alive)
    monkeypatch.setattr(native_session.NativeLaunch, "_close_engine", staticmethod(lambda _, p: setattr(p, "alive", False)))

    def start_engine(command, log, _env):
        process = SimpleNamespace(pid=42, alive=True)
        scratch = Path(command[command.index("--volatile") + 1])
        overlays = [command[i + 1] for i, arg in enumerate(command) if arg == "--overlay"]
        fallback_dir = launch.session / native_session.FALLBACK_TABLES / "stranger_things_le"
        assert overlays[1] == f"{fallback_dir}:/dump/tables/stranger_things_le"
        staged = fallback_dir / "switch_list.txt"
        assert staged.read_text(encoding="utf-8") == switch_text
        assert not scratch.exists()
        shm = scratch / "dev" / "shm"
        shm.mkdir(parents=True)
        (shm / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
        (shm / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
        with log.open("ab") as stream:
            stream.write(b"[swfind] switch table loaded from /dump/tables/stranger_things_le/switch_list.txt: 1 switches, ids to 61\n")
        return None, process, process.pid

    monkeypatch.setattr(native_session, "start_engine", start_engine)
    launch = native_session.NativeLaunch(profile.game, tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    try:
        launch.start()
        launch.wait_ready(5)
        assert launch.ready
        assert launch.switch_ids == {(8, 3): (61, 12)}

        rig = native_rig.NativeRig.__new__(native_rig.NativeRig)
        rig.logfile = launch.logfile
        rig.session = launch.session
        rig.dump = str(launch.scratch / "dump")
        assert rig.switch_ids("stranger_things_le") == {(8, 3): 61}
    finally:
        launch.stop()


def test_native_rig_reads_fallback_switch_table_from_overlay_source(tmp_path):
    session = tmp_path / "session"
    fallback = session / native_session.FALLBACK_TABLES / "stranger_things_le" / "switch_list.txt"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("61 12 8 3 SHOOTER LANE\n", encoding="utf-8")
    log = tmp_path / "engine.log"
    log.write_bytes(b"")
    rig = native_rig.NativeRig.__new__(native_rig.NativeRig)
    rig.session = session
    rig.dump = str(session / "volatile" / "dump")
    rig.logfile = log

    assert rig.switch_ids("stranger_things_le") == {(8, 3): 61}


def test_raise_boot_error_reports_closed_lcd_window(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("rush_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.shm = tmp_path
    launch.logfile = tmp_path / "engine.log"
    launch.logfile.write_text("[display] window closed - stopping\n", encoding="utf-8")
    monkeypatch.setattr(launch, "alive", lambda: False)
    with pytest.raises(RuntimeError, match="LCD window was closed during boot"):
        launch.raise_boot_error()


@pytest.mark.parametrize("schema", [6, 7, 8, 10, None])
def test_derive_profile_ignores_old_or_incomplete_node_cache(tmp_path, schema):
    from dataclasses import asdict
    from hashlib import sha256

    game = "rush_le"
    card = tmp_path / "card.raw"
    card.touch()
    identity = native_card._card_identity(card.resolve())
    if schema is None:
        stale_key = native_card._profile_key(identity, game)
        nodes, env = "", {}
    else:
        stale_key = sha256(json.dumps([schema, identity, game], ensure_ascii=True).encode()).hexdigest()
        nodes, env = "node=1 type=pinnode\n", {"PAD_NB_IDENT": "/unspike/node_ident.txt"}
    stale = native_card.CardProfile(game, 2, 1, 3, f"/{game}", "elf", env, nodes, False)
    (tmp_path / f"{stale_key}.json").write_text(json.dumps(asdict(stale)), encoding="utf-8")

    # Reaching card parsing rejects the empty fixture rather than returning the cached profile.
    with pytest.raises((ValueError, SystemExit)):
        native_card.derive_profile(tmp_path, card, game, cache=tmp_path)


def test_analysis_omits_unverified_boot_switches_and_uses_aerosmith_map(tmp_path, monkeypatch):
    elf = tmp_path / "game"
    elf.write_bytes(b"\x7fELF")
    hexdir = tmp_path / "hex"
    hexdir.mkdir()
    device_order_rows = [
        (206, 0, 0, 23, "COIN DOOR INTERLOCK"),
        *[(244 + i, 0, 8, 32 + i, f"TROUGH {6 - i}") for i in range(6)],
        *[(251 + i, 0, 9, i, f"SWITCH {i}") for i in range(10)],
    ]
    monkeypatch.setattr(native_card.nbobjs, "find_base", lambda *_: 0x0067b4a0)
    monkeypatch.setattr(native_card.valsite, "read_code", lambda *_: b"")
    monkeypatch.setattr(native_card.valsite, "sites", lambda *_: None)
    monkeypatch.setattr(native_card, "_writable_span", lambda *_: 0)
    monkeypatch.setattr(native_card.nbdir, "derive", lambda *_, **__: ([(1,)], []))
    monkeypatch.setattr(native_card.nbdir, "emit",
                        lambda _r, _s, _e, out, **_kw: Path(out).write_text("node=1\n", encoding="ascii"))
    monkeypatch.setattr(native_card.nodecensus, "census", lambda *_: ({}, {}, 0))
    monkeypatch.setattr(native_card.nodecensus, "silent_nodes", lambda *_: ([], ""))
    monkeypatch.setattr(native_card.nodecensus, "optional_node4_in", lambda *_: set())
    monkeypatch.setattr(native_card.swelf, "rows",
                        lambda *_a, require_ids=False, **_kw: [] if require_ids else device_order_rows)

    _env, _nodes, boot_switches, fallback = native_card._analysis(elf, "aerosmith", hexdir)
    assert boot_switches == ""
    assert "COIN DOOR INTERLOCK" in fallback
    profile = native_card.CardProfile("aerosmith", 2, 1, 3, "/aerosmith", "elf", {}, "", False, boot_switches)
    resolved = dict(item.split("=") for item in native_card.boot_switches_for(profile, "aerosmith").split(","))
    assert resolved["interlock"] == "33"
    assert set(map(int, resolved["trough"].split("+"))) == set(range(71, 77))

def test_late_and_recreated_lcd_windows_are_placed_over_capture_target(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.pid = 7
    launch.display_rect = (-800, 20, -160, 380)
    windows, moves = [], []
    gui = SimpleNamespace(
        EnumWindows=lambda callback, extra: [callback(hwnd, extra) for hwnd in windows],
        IsWindow=windows.__contains__, IsWindowVisible=lambda _: visible,
        GetClassName=lambda _: "unspike-display",
        SetWindowLong=lambda *_: None, SetWindowPos=lambda *args: moves.append(args),
        GetWindow=lambda *_: 0)
    con = SimpleNamespace(GWL_STYLE=-16, WS_POPUP=1, WS_VISIBLE=2, HWND_TOPMOST=-1,
                          SWP_NOACTIVATE=16, SWP_FRAMECHANGED=32, GW_HWNDPREV=3)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", con)
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda _: (0, 7)))
    launch.place_display()
    assert moves == []
    for handle in (1, 2):
        windows[:] = [handle]
        visible = False
        launch.keep_display_on_top()
        assert launch._display_hwnd is None
        visible = True
        launch.keep_display_on_top()
        launch.keep_display_on_top()
    assert moves == [(hwnd, -1, -800, 20, 640, 360, 48) for hwnd in (1, 2)]


def test_display_is_raised_again_when_a_window_overlaps_it(tmp_path, monkeypatch):
    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.display_rect = (0, 0, 640, 360)
    launch.pid = 7
    launch._display_hwnd = 1
    raised = []
    stack = {1: 2, 2: 3, 3: 0}  # LCD (1) is below the B2S (2) and a far-away window (3).
    rects = {2: (100, 100, 800, 500), 3: (2000, 0, 3000, 500)}
    fake_gui = SimpleNamespace(
        IsWindow=lambda _: True, IsWindowVisible=lambda _: True, GetClassName=lambda _: "unspike-display",
        EnumWindows=lambda callback, extra: callback(1, extra),
        GetWindow=lambda window, _: stack[window], GetWindowRect=lambda window: rects[window],
        SetWindowPos=lambda *args: raised.append(args[0]))
    fake_con = SimpleNamespace(GW_HWNDPREV=3, HWND_TOPMOST=-1, SWP_NOACTIVATE=16, SWP_NOMOVE=2, SWP_NOSIZE=1)
    fake_process = SimpleNamespace(GetWindowThreadProcessId=lambda _: (0, 7))
    monkeypatch.setitem(sys.modules, "win32gui", fake_gui)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)
    monkeypatch.setitem(sys.modules, "win32process", fake_process)
    launch.keep_display_on_top()
    assert raised == [1]
    raised.clear()
    rects[2] = (2000, 0, 3000, 500)
    launch.keep_display_on_top()
    assert raised == []


def test_keep_display_on_top_ignores_vanished_window_errors(tmp_path, monkeypatch):
    class FakeWinError(OSError):
        pass

    def raise_win_error(*_args):
        raise FakeWinError(1400, "GetWindowRect", "Invalid window handle")

    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", runtime=tmp_path, data=tmp_path)
    launch.display_rect = (0, 0, 640, 360)
    launch.pid = 7
    launch._display_hwnd = 1
    fake_pywintypes = SimpleNamespace(error=FakeWinError)
    fake_gui = SimpleNamespace(
        IsWindow=lambda hwnd: hwnd == 1,
        IsWindowVisible=lambda _: True,
        GetClassName=lambda _: "unspike-display",
        EnumWindows=lambda callback, extra: callback(1, extra),
        GetWindow=lambda window, _: 2 if window == 1 else 0,
        GetWindowRect=raise_win_error,
        SetWindowPos=lambda *_args: None,
    )
    fake_con = SimpleNamespace(GW_HWNDPREV=3, HWND_TOPMOST=-1, SWP_NOACTIVATE=16, SWP_NOMOVE=2, SWP_NOSIZE=1)
    fake_process = SimpleNamespace(GetWindowThreadProcessId=lambda _: (0, 7))
    monkeypatch.setitem(sys.modules, "pywintypes", fake_pywintypes)
    monkeypatch.setitem(sys.modules, "win32gui", fake_gui)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)
    monkeypatch.setitem(sys.modules, "win32process", fake_process)
    launch.keep_display_on_top()
    assert launch._display_hwnd == 1

    valid = iter((True, False))
    fake_gui.IsWindow = lambda _: next(valid)
    fake_gui.GetWindow = raise_win_error
    launch.keep_display_on_top()
    assert launch._display_hwnd is None


def test_native_launch_sets_software_video_and_perf_log_env(tmp_path, monkeypatch):
    card = tmp_path / "card.raw"
    card.write_bytes(b"card")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    profile = native_card.CardProfile("godzilla_le", 2, 1, 3, "/godzilla", "elf", {}, "", False)
    seen = {}

    def fake_start_engine(command, logfile, env):
        seen["env"] = dict(env)
        return SimpleNamespace(Close=lambda: None), SimpleNamespace(Close=lambda: None), 123

    monkeypatch.delenv("UNSPIKE_PERF", raising=False)
    monkeypatch.delenv("UNSPIKE_VIDEO_HW", raising=False)
    monkeypatch.setattr(native_session, "_reap_crashed_sessions", lambda _: None)
    monkeypatch.setattr(native_card, "derive_profile", lambda *_a, **_kw: profile)
    monkeypatch.setattr(native_card, "boot_switches_for", lambda *_a: "")
    monkeypatch.setattr(native_session, "session_lock", lambda *_a: None)
    monkeypatch.setattr(native_session, "start_engine", fake_start_engine)
    monkeypatch.setattr(native_session, "process_stamp", lambda _: "stamp")
    monkeypatch.setattr(native_session.NativeLaunch, "_close_engine", staticmethod(lambda *_a: None))

    launch = native_session.NativeLaunch("godzilla_le", card, runtime=runtime, data=tmp_path,
                                         hardware_video=False, perf_log=True)
    launch.start()
    try:
        assert seen["env"]["UNSPIKE_VIDEO_HW"] == "0"
        assert launch.perf_file is not None
        assert seen["env"]["UNSPIKE_PERF"] == str(launch.perf_file)
        assert launch.perf_file.parent == tmp_path / "logs" / "native"
        assert launch.perf_file.suffix == ".jsonl"
    finally:
        launch.stop()


def test_native_player_reports_elevation_required_clearly(tmp_path, monkeypatch):
    class FakeWinError(OSError):
        def __init__(self, winerror, funcname, strerror):
            super().__init__(winerror, strerror)
            self.winerror = winerror

    fake_pywintypes = SimpleNamespace(error=FakeWinError)
    fake_con = SimpleNamespace(CREATE_SUSPENDED=4)
    fake_process = SimpleNamespace(
        STARTUPINFO=lambda: None,
        CreateProcess=lambda *_a, **_kw: (_ for _ in ()).throw(
            FakeWinError(740, "CreateProcess", "The requested operation requires elevation.")
        ),
    )
    fake_job = SimpleNamespace(Close=lambda: None)

    monkeypatch.setitem(sys.modules, "pywintypes", fake_pywintypes)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)
    monkeypatch.setitem(sys.modules, "win32event", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32job", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32process", fake_process)
    monkeypatch.setattr(native_session, "_kill_on_close_job", lambda **_kw: fake_job)

    launch = native_session.NativeLaunch("godzilla_le", tmp_path / "card.raw", data=tmp_path)
    with pytest.raises(RuntimeError, match=r"VPinballX64\.exe.*Administrator.*740.*Compatibility") as exc_info:
        with launch.player([r"C:\Visual Pinball\VPinballX64.exe", "-play", "table.vpx"], {}):
            pass
    assert "run SPIKE 2 VPX as Administrator" not in str(exc_info.value)
