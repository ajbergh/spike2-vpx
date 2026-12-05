from contextlib import ExitStack
import os
from pathlib import Path
import struct
import sys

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
    assert args[0] == str(runtime / "unspike.exe")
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
    launch.logfile = tmp_path / "engine.log"
    launch._mechguard_ready = tmp_path / "guest-ready"
    launch.logfile.write_bytes(b"[input] keyboard configured\n[sw] id=61 num=12 node=8 bit=3\n")
    assert not launch.poll_ready()
    assert not launch._mechguard_ready.exists()

    (tmp_path / "padled").write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
    (tmp_path / "padsw").write_bytes(native_session.SW_HEADER.ljust(4096, b"\0"))
    assert launch.poll_ready()
    assert launch._mechguard_ready.is_file()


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
            led = shm / "padled"
            led.rename(shm / "stale-led")
            led.write_bytes(native_session.LED_HEADER.ljust(16384, b"\0"))
            assert rig.blocks(128) == (None, None)
        finally:
            rig.close()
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

def test_engine_inspects_unicode_card_with_logical_ext4(tmp_path):
    import subprocess

    runtime = os.environ.get("SPIKE2_NATIVE_TEST_RUNTIME")
    if not runtime:
        pytest.skip("Set SPIKE2_NATIVE_TEST_RUNTIME to a built UnSpike runtime")
    engine = Path(runtime) / "unspike.exe"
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
