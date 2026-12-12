"""The native session on Linux: native_posix and linux-engine/s2v-engine.

Runs with plain `python3 -m unittest tests.test_linux_engine` on Linux.
"""
from contextlib import ExitStack
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
RIG = ROOT / "tools" / "spike2_emu"
sys.path.insert(0, str(RIG / "vpx"))
sys.path.insert(0, str(RIG))


def load_engine():
    loader = SourceFileLoader("s2v_engine", str(RIG / "linux-engine" / "s2v-engine"))
    module = module_from_spec(spec_from_loader("s2v_engine", loader))
    loader.exec_module(module)
    return module


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
class NativePosixTest(unittest.TestCase):
    def setUp(self):
        import native_posix
        self.posix = native_posix
        self.tmp = Path(tempfile.mkdtemp())

    def test_the_session_lock_is_exclusive_until_released(self):
        lock = self.tmp / "locks" / "session.lock"
        with ExitStack() as first:
            self.posix.session_lock(first, lock)
            with ExitStack() as second, self.assertRaisesRegex(RuntimeError, "already holds session.lock"):
                self.posix.session_lock(second, lock)
        with ExitStack() as again:
            self.posix.session_lock(again, lock)

    def test_a_process_is_its_pid_and_start_time(self):
        child = subprocess.Popen(["sleep", "30"])
        try:
            process = self.posix.open_process(child.pid)
            self.assertTrue(self.posix.process_alive(process))
            stamp = self.posix.process_stamp(process)
            self.assertTrue(stamp)
            self.assertTrue(self.posix.player_matches(0, child.pid, stamp))
            self.assertFalse(self.posix.process_stopped(child.pid, stamp))
            self.assertTrue(self.posix.process_stopped(child.pid, stamp + "0"))
        finally:
            child.kill()
            child.wait()
        self.assertFalse(self.posix.process_alive(process))
        self.assertTrue(self.posix.process_stopped(child.pid, stamp))

    def test_closing_the_engine_ends_its_whole_process_group(self):
        log = self.tmp / "engine.log"
        marker = self.tmp / "grandchild.pid"
        script = "sleep 60 & echo $! > %s; wait" % marker
        job, process, pid = self.posix.start_engine(["/bin/sh", "-c", script], log, dict(os.environ))
        self.assertIsNone(job)
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        grandchild = int(marker.read_text())
        self.posix.close_engine(job, process)
        self.assertFalse(process.alive())
        self.assertIsNotNone(self.posix.exit_code(process))
        time.sleep(0.1)
        self.assertFalse(Path("/proc/%d" % grandchild).exists()
                         and b"sleep" in Path("/proc/%d/cmdline" % grandchild).read_bytes())

    def test_a_block_must_have_its_size_and_magic(self):
        good = self.tmp / "padled"
        good.write_bytes(b"PLED" + bytes(16380))
        identity, view = self.posix.map_block(good, 16384, b"PLED")
        self.assertEqual(identity[2], 16384)
        self.assertEqual(view[:4], b"PLED")
        view.close()
        with self.assertRaisesRegex(RuntimeError, "Invalid native padled"):
            self.posix.map_block(good, 4096, b"PLED")
        with self.assertRaisesRegex(RuntimeError, "Invalid native padled"):
            self.posix.map_block(good, 16384, b"XXXX")


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
class EngineTest(unittest.TestCase):
    def setUp(self):
        self.engine = load_engine()
        self.tmp = Path(tempfile.mkdtemp())

    def test_the_session_reads_the_rig_dump_and_blocks(self):
        volatile, dump = self.tmp / "volatile", self.tmp / "rig" / "dump"
        dump.mkdir(parents=True)
        staged = volatile / "dump" / "tables" / "godzilla_le" / "switch_list.txt"
        staged.parent.mkdir(parents=True)
        staged.write_text("1 2 3 4\n")
        kept = dump / "tables" / "other" / "switch_list.txt"
        kept.parent.mkdir(parents=True)
        kept.write_text("rig's own\n")
        self.engine.link_session(volatile, dump)
        self.assertEqual((volatile / "dump").resolve(), dump.resolve())
        self.assertEqual((dump / "tables" / "godzilla_le" / "switch_list.txt").read_text(), "1 2 3 4\n")
        self.assertEqual(kept.read_text(), "rig's own\n")
        for name in ("padsw", "padled"):
            self.assertEqual(os.readlink(volatile / "dev" / "shm" / name), str(dump / name))
        self.engine.link_session(volatile, dump)        # a second attempt in the same tree
        self.assertEqual((volatile / "dump").resolve(), dump.resolve())

    def test_the_plugin_lcd_file_wins_over_the_session_one(self):
        old = dict(os.environ)
        try:
            os.environ.update(PAD_NATIVE_LCD="/session/lcd.rgb", PAD_VPX_LCD="/dev/shm/plugin/lcd.rgb")
            env = self.engine.rig_env(Path("/cards/g.raw"), self.tmp)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(env["PAD_NATIVE_LCD"], "/dev/shm/plugin/lcd.rgb")
        self.assertEqual(env["PAD_CARD"], "/cards/g.raw")
        self.assertEqual(env["LOG"], str(self.tmp / "rig-game.log"))

    def test_a_vpx_run_has_no_ball_feeder_or_button_presser(self):
        old = dict(os.environ)
        try:
            os.environ.update(PAD_BALL_FEED="1", PAD_AUTO_ATTRACT="1", PAD_SELECT="1")
            env = self.engine.rig_env(Path("/c.raw"), self.tmp)
            self.assertEqual((env["PAD_BALL_FEED"], env["PAD_AUTO_ATTRACT"], env["PAD_SELECT"]), ("0", "0", "0"))
            # UnSpike's own HOME, never the runner's (which is /root as root)
            given = ["PAD_BALL_FEED=1", "LD_PRELOAD=/opt/unspike/lib/hwshim.so", "HOME=/opt/unspike/home"]
            env = self.engine.rig_env(Path("/c.raw"), self.tmp, given)
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(env["PAD_BALL_FEED"], "1")       # upstream's own value wins
        self.assertNotEqual(env.get("LD_PRELOAD"), "/opt/unspike/lib/hwshim.so")
        self.assertEqual(env.get("HOME"), old.get("HOME"))

    def test_list_prints_type_flags_and_names(self):
        import parts
        saved = parts.part_offset, parts._entries
        parts.part_offset = lambda card, n: 4096
        parts._entries = lambda card, offset, path: [(".", 0o040755), ("spk", 0o040755),
                                                     ("game", 0o120777), ("x.bin", 0o100644)]
        out = io.BytesIO()
        stdout = sys.stdout
        sys.stdout = type("Out", (), {"buffer": out})()
        try:
            code = self.engine.inspect("card.raw", "3", "list", "/")
        finally:
            sys.stdout = stdout
            parts.part_offset, parts._entries = saved
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), b"5spk\x002game\x000x.bin\x00")

    def test_follow_tolerates_missing_log_before_stop(self):
        import threading

        log_path = self.tmp / "rig-game.log"
        log_path.write_text("boot\n", encoding="utf-8")
        stop = threading.Event()

        def remove_then_stop():
            time.sleep(0.05)
            log_path.unlink(missing_ok=True)
            time.sleep(0.1)
            stop.set()

        t = threading.Thread(target=remove_then_stop)
        t.start()
        try:
            self.engine.follow(log_path, stop)
        finally:
            t.join(timeout=2)


class LinuxShutdownAndShimContractTest(unittest.TestCase):
    def test_sidecar_close_waits_longer_than_engine_sigterm_grace(self):
        import re

        native_posix_src = (RIG / "vpx" / "native_posix.py").read_text(encoding="utf-8")
        grace_match = re.search(r"^STOP_GRACE_S\s*=\s*(\d+)\b", native_posix_src, re.M)
        self.assertIsNotNone(grace_match)
        plugin_cpp = (ROOT / "plugins" / "spike2" / "spike2plugin.cpp").read_text(encoding="utf-8")
        match = re.search(r"void\s+Close\s*\(\s*int\s+waitMs\s*=\s*(\d+)\s*\)", plugin_cpp)
        self.assertIsNotNone(match)
        self.assertGreater(int(match.group(1)), int(grace_match.group(1)) * 1000)

    def test_hwshim_uses_readdir_d_name_offset_and_fills_dt_unknown(self):
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        self.assertIn("nm = (const char *)e + 11;", hwshim)
        self.assertIn("static void dt_fill(", hwshim)
        self.assertIn("void *shim_readdir(void *d)", hwshim)
        self.assertIn("void *shim_readdir64(void *d)", hwshim)

    def test_hwshim_switch_scan_accepts_data_segments_up_to_256_mib(self):
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        scan = hwshim[hwshim.index("sw_entry_ok((const unsigned char *)(unsigned long)a)") - 400:]
        self.assertIn("hi - lo < 0x10000000UL", scan[:400])

    def test_nvram_load_recovers_only_complete_generations(self):
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        read_start = hwshim.index("static int nv_read_file(const char *path)\n{")
        load_start = hwshim.index("static void nv_load(void)\n{", read_start)
        loader = hwshim[read_start:load_start]
        self.assertIn("got == SLOTSIZE", loader)
        self.assertIn("real_read(fd, &extra, 1) == 0", loader)
        save_start = hwshim.index("static int nv_save(void)\n{", load_start)
        load = hwshim[load_start:save_start]
        self.assertIn('snprintf(backup, sizeof backup, "%s.prev", path);', load)
        self.assertIn("nv_recovered = 1", load)
        # a short read leaves zeros, never the previous file's tail
        self.assertLess(loader.index("store[0][i] = 0"), loader.index("real_read(fd, store[0] + got"))

    def test_nvram_seeds_from_the_shared_file_only_when_no_generation_exists(self):
        # A short nvram-<title>.bin left by the pre-0.8.5 O_TRUNC save is still
        # this title's chip: it must not be replaced by the shared file, which
        # can be another title's EEPROM.
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        load_start = hwshim.index("static void nv_load(void)\n{")
        load = hwshim[load_start:hwshim.index("static int nv_save(void)\n{", load_start)]
        partial = load.index("if (loaded != 1 && (primary < 0 || previous < 0))")
        seed = load.index("loaded = nv_read_file(NV_PATH);")
        self.assertLess(partial, seed)
        self.assertIn("loaded = 1;", load[partial:seed])
        self.assertIn("if (loaded != 1 && !getenv(\"PAD_NV_BLANK\"))", load[partial:seed])

    def test_nvram_save_flushes_a_staged_generation_before_promotion(self):
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        save_start = hwshim.index("static int nv_save(void)\n{")
        save = hwshim[save_start:hwshim.index("static void nv_commit_pending(int force)\n{", save_start)]
        self.assertIn('snprintf(tmp, sizeof tmp, "%s.tmp", path);', save)
        self.assertIn("while (written < SLOTSIZE)", save)
        self.assertIn("real_fsync(fd)", save)
        self.assertLess(save.index("real_rename(path, backup)"), save.index("real_rename(tmp, path)"))
        patch = (ROOT / "tools" / "native-engine" / "unspike.patch").read_text(encoding="utf-8")
        self.assertIn("virtual int sync()", patch)
        self.assertIn("FlushFileBuffers(h_)", patch)
        self.assertIn("MOVEFILE_WRITE_THROUGH", patch)

    def test_nvram_save_keeps_the_new_generation_when_rotation_fails(self):
        # A .prev held open by antivirus costs the older generation, never the
        # flushed new one.
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        save_start = hwshim.index("static int nv_save(void)\n{")
        save = hwshim[save_start:hwshim.index("static void nv_commit_pending(int force)\n{", save_start)]
        rotate = save[save.index("real_rename(path, backup)"):save.index("real_rename(tmp, path)")]
        self.assertNotIn("return", rotate)
        self.assertIn("saving the new one anyway", rotate)

    def test_nvram_writes_are_coalesced_off_the_i2c_path(self):
        hwshim = (ROOT / "tools" / "spike2_emu" / "hwshim.c").read_text(encoding="utf-8")
        do_msg = hwshim[hwshim.index("static void do_msg(int slot, struct i2c_msg *m)\n{"):]
        do_msg = do_msg[:do_msg.index("\n}\n")]
        self.assertIn("nv_note_write();", do_msg)
        self.assertNotIn("nv_save()", do_msg)
        self.assertIn("nv_commit_pending(0);", do_msg)
        usleep = hwshim[hwshim.index("int shim_usleep(unsigned int us)\n{"):]
        self.assertIn("nv_commit_pending(0);", usleep[:usleep.index("\n}\n")])
        commit = hwshim[hwshim.index("static void nv_commit_pending(int force)\n{"):]
        commit = commit[:commit.index("\n}\n")]
        # cleared before the bytes are copied out, so a concurrent write is not lost
        self.assertLess(commit.index("nv_dirty = 0;"), commit.index("nv_save()"))
        self.assertIn("nv_dirty = 1;", commit)          # a failed commit is retried
        self.assertIn("__sync_lock_test_and_set(&nv_commit_lock, 1)", commit)

    def test_run_recordings_carry_the_previous_nvram_generation(self):
        import runrec

        with tempfile.TemporaryDirectory() as root:
            data = Path(root) / "data"
            data.mkdir()
            (data / "nvram-turtles_le.bin").write_bytes(b"now")
            (data / "nvram-turtles_le.bin.prev").write_bytes(b"before")
            rels = [rel for rel, _path in runrec.nvram_items(root, "turtles_le")]
        self.assertIn("nvram-turtles_le.bin", rels)
        self.assertIn("nvram-turtles_le.bin.prev", rels)


if __name__ == "__main__":
    unittest.main()
