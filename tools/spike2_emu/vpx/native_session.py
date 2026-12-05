"""Own one Windows-native Stern runtime from startup through shutdown."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import threading
from tempfile import TemporaryDirectory
import time

import native_card
import padlaunch
import padsw


LED_HEADER = b"PLED" + struct.pack("<I", 9)
SW_HEADER = struct.pack("<I", padsw.MAGIC)
SWITCH_ROW = re.compile(rb"^\[sw\] id=\s*(\d+)\s+num=\s*(\d+)\s+node=\s*(\d+)\s+bit=\s*(\d+)")
DEFAULT_RUNTIME = Path(padlaunch.RIG).parents[1] / "native-engine"


def configured_runtime():
    configured = padlaunch.kit_load().get("native_runtime")
    if configured:
        return Path(configured).resolve()
    installed = (DEFAULT_RUNTIME.parent / "native-install.txt").is_file()
    return DEFAULT_RUNTIME if installed or DEFAULT_RUNTIME.is_dir() else None


def runtime_folder():
    return configured_runtime() or DEFAULT_RUNTIME


def registered_card(title):
    card = padlaunch.card_for(title)
    if card:
        return card
    settings = Path(padlaunch.DATA_ROOT) / "setup.json"
    try:
        saved = json.loads(settings.read_text(encoding="utf-8")).get("games", ())
        game = padlaunch.game_for(title)
        return next((row["image"] for row in saved if row.get("title") == game
                     and row.get("image") and Path(row["image"]).is_file()), None)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def open_player(window):
    """Keep the exact VPX process identity even after its window is gone."""
    import win32api
    import win32process

    _, pid = win32process.GetWindowThreadProcessId(window)
    handle = win32api.OpenProcess(0x100410, False, pid)  # SYNCHRONIZE | QUERY_INFORMATION | VM_READ
    try:
        return Path(win32process.GetModuleFileNameEx(handle, 0)), handle
    except BaseException:
        handle.Close()
        raise


def process_alive(handle):
    import win32event

    return handle is not None and win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT


def process_stamp(handle):
    import win32process

    return win32process.GetProcessTimes(handle)["CreationTime"].isoformat()


def session_lock(cleanup, path):
    import pywintypes
    import win32file

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = win32file.CreateFile(str(path), 0xC0000000, 0, None, 4, 0x80, None)
    except pywintypes.error as exc:
        if exc.winerror in (32, 33):
            raise RuntimeError(f"A SPIKE 2 VPX session already holds {path.name}.") from exc
        raise
    cleanup.callback(handle.Close)


def start_engine(command, logfile, env):
    """Assign a suspended engine to the job before any guest code can run."""
    import msvcrt

    import pywintypes
    import win32api
    import win32con
    import win32event
    import win32job
    import win32process

    with ExitStack() as failure:
        job = win32job.CreateJobObject(None, "")
        failure.callback(job.Close)
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        with open(logfile, "ab", buffering=0) as output, open("NUL", "rb") as empty:
            handles = []
            with ExitStack() as inherited:
                for stream in (empty, output):
                    current = win32api.GetCurrentProcess()
                    handle = win32api.DuplicateHandle(current, msvcrt.get_osfhandle(stream.fileno()),
                                                      current, 0, True, win32con.DUPLICATE_SAME_ACCESS)
                    inherited.callback(handle.Close)
                    handles.append(handle)
                startup = win32process.STARTUPINFO()
                startup.dwFlags = win32con.STARTF_USESTDHANDLES
                startup.hStdInput, startup.hStdOutput = handles
                startup.hStdError = startup.hStdOutput
                process, thread, pid, _ = win32process.CreateProcess(
                    command[0], subprocess.list2cmdline(command), None, None, True,
                    win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
                    env, str(Path(command[0]).parent), startup,
                )
        failure.callback(process.Close)

        def terminate():
            try:
                win32process.TerminateProcess(process, 1)
            except pywintypes.error:
                pass
            win32event.WaitForSingleObject(process, 5000)

        failure.callback(terminate)
        try:
            win32job.AssignProcessToJobObject(job, process)
            win32process.ResumeThread(thread)
        finally:
            thread.Close()
        failure.pop_all()
    return job, process, pid


def block_header(path, size, header):
    try:
        with path.open("rb") as stream:
            return stream.seek(0, 2) == size and stream.seek(0) == 0 and stream.read(len(header)) == header
    except OSError:
        return False


class NativeLaunch:
    def __init__(self, title, card, *, runtime=None, data=None, mains_hz=60, owner=None):
        self.title = title
        self.card = Path(card).resolve()
        self.runtime = Path(runtime or runtime_folder()).resolve()
        self.data = Path(data or padlaunch.DATA_ROOT).resolve()
        self.mains_hz = mains_hz
        self.owner = owner
        self.direct = owner is not None
        self.display_rect = None
        self.cancelled = threading.Event()
        self._cleanup = ExitStack()
        if owner is not None:
            self._cleanup.callback(owner.Close)
        self.process = None
        self.switch_ids = {}
        self._offset = 0
        self.ready = False
        self.mapped = False
        self._mechguard_ready = None

    def start(self):
        native = self.data / "native"
        try:
            session_lock(self._cleanup, native / "locks" / "session.lock")
            self.profile = native_card.derive_profile(self.runtime, self.card, self.title, native / "profiles")
            self.profile = replace(self.profile, boot_switches=native_card.boot_switches_for(self.profile, self.title))
            if self.cancelled.is_set() or not self.owner_alive():
                raise RuntimeError("The native launch was cancelled.")
            session_lock(self._cleanup, native / "locks" / (self.profile.game + ".lock"))
            upper = native / "saves" / self.profile.game / self.profile.elf_sha256
            upper.mkdir(parents=True, exist_ok=True)
            if self.profile.node_identities:
                identity = upper / "unspike" / "node_ident.txt"
                identity.parent.mkdir(exist_ok=True)
                identity.write_text(self.profile.node_identities, encoding="ascii")
            scratch_root = native / "sessions"
            scratch_root.mkdir(parents=True, exist_ok=True)
            folder = self._cleanup.enter_context(TemporaryDirectory(dir=scratch_root))
            self.session = Path(folder)
            self.scratch = self.session / "volatile"
            self.shm = self.scratch / "dev" / "shm"
            self.native_lcd = native / "direct-lcd.rgb" if self.direct else self.session / "lcd.rgb"
            if self.direct:
                for suffix in ("", ".port", ".tmp", ".port.tmp"):
                    frame_file = self.native_lcd.with_name(self.native_lcd.name + suffix)
                    frame_file.unlink(missing_ok=True)
                    self._cleanup.callback(frame_file.unlink, missing_ok=True)
            logs = self.data / "logs" / "native"
            logs.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            self.logfile = logs / f"{stamp}-{self.profile.game}-{self.session.name}.log"
            self.logfile.write_text(f"Card {self.card}\n{self.profile.build_label}\n"
                                    f"ELF SHA-256 {self.profile.elf_sha256}\n", encoding="utf-8")
            command = native_card.engine_command(self.runtime, self.card, self.profile, upper,
                                                 self.scratch, self.mains_hz)
            env = dict(os.environ, PAD_NATIVE_LCD=str(self.native_lcd),
                       PAD_AUDIO_CTL=str(self.data / "audio.json"))
            if self.display_rect:
                env.pop("PAD_NATIVE_LCD_HIDE", None)
            else:
                env["PAD_NATIVE_LCD_HIDE"] = "1"
            if self.profile.guarded_adjustments:
                adjustments = self.session / "guarded-adjustments.txt"
                adjustments.write_text(self.profile.guarded_adjustments, encoding="ascii")
                env["PAD_NATIVE_MECHGUARD"] = str(adjustments)
                env["PAD_NATIVE_PLUNGER_SAVE"] = str(upper / "unspike" / "timed-plunger.txt")
                self._mechguard_ready = self.session / "guest-ready"
                env["PAD_NATIVE_MECHGUARD_READY"] = str(self._mechguard_ready)
                (upper / "unspike").mkdir(exist_ok=True)
            else:
                for key in ("PAD_NATIVE_MECHGUARD", "PAD_NATIVE_PLUNGER_SAVE", "PAD_NATIVE_MECHGUARD_READY"):
                    env.pop(key, None)
            job, self.process, self.pid = start_engine(command, self.logfile, env)
            self._cleanup.callback(self._close_engine, job, self.process)
            self.record = {"pid": self.pid, "created": process_stamp(self.process), "title": self.profile.game,
                           "session": str(self.session), "log": str(self.logfile)}
            active = native / "active.json"
            next_record = self.session / "active.json"
            next_record.write_text(json.dumps(self.record), encoding="utf-8")
            next_record.replace(active)
            self._cleanup.callback(active.unlink, missing_ok=True)
        except BaseException:
            self.stop()
            raise

    @staticmethod
    def _close_engine(job, process):
        import win32event

        try:
            job.Close()
            win32event.WaitForSingleObject(process, win32event.INFINITE)
        finally:
            process.Close()

    def owner_alive(self):
        return not self.direct or process_alive(self.owner)

    def alive(self):
        return process_alive(self.process)

    def poll_ready(self):
        if not self.alive():
            return False
        with self.logfile.open("rb") as stream:
            stream.seek(self._offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                self._offset += len(line)
                row = SWITCH_ROW.match(line)
                if row:
                    sid, number, node, bit = map(int, row.groups())
                    self.switch_ids[(node, bit)] = (sid, number)
        if not self.mapped:
            self.mapped = (block_header(self.shm / "padsw", 4096, SW_HEADER)
                           and block_header(self.shm / "padled", 16384, LED_HEADER))
        # A validated switch table is a guest readiness signal. The upstream
        # [input] prefix is also used by host keyboard setup before guest boot.
        if not self.ready and self.mapped and self.switch_ids:
            if self._mechguard_ready is not None:
                self._mechguard_ready.touch()
            self.ready = True
        return self.ready

    def wait_ready(self, timeout):
        deadline = time.monotonic() + timeout
        while self.alive() and time.monotonic() < deadline:
            if self.poll_ready():
                return
            time.sleep(0.05)
        missing = []
        if not block_header(self.shm / "padsw", 4096, SW_HEADER):
            missing.append("padsw ABI")
        if not block_header(self.shm / "padled", 16384, LED_HEADER):
            missing.append("padled ABI")
        if not self.switch_ids:
            missing.append("guest switch table")
        problem = "timed out during boot" if self.alive() else "exited during boot"
        detail = f" Waiting for {', '.join(missing)}." if missing else ""
        raise RuntimeError(f"The native Stern runtime {problem}.{detail} See {self.logfile}.")

    def place_display(self):
        if not self.display_rect:
            return
        import win32con
        import win32gui
        import win32process

        x, y, right, bottom = self.display_rect

        def place(window, _):
            if (win32process.GetWindowThreadProcessId(window)[1] == self.pid
                    and win32gui.GetClassName(window) == "unspike-display"):
                win32gui.SetWindowLong(window, win32con.GWL_STYLE, win32con.WS_POPUP | win32con.WS_VISIBLE)
                win32gui.SetWindowPos(window, win32con.HWND_TOPMOST, x, y, right - x, bottom - y,
                                      win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED)

        win32gui.EnumWindows(place, None)

    def stop(self):
        try:
            self._cleanup.close()
        finally:
            self.process = None
            self.owner = None
