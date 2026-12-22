"""Own one Windows-native Stern runtime from startup through shutdown."""

from contextlib import contextmanager, ExitStack
from dataclasses import replace
from datetime import datetime, timezone
import inspect
import json
import os
from pathlib import Path
import re
import shutil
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
FILE_TABLE_LOADED = re.compile(rb"^\[swfind\] switch table loaded from ")
FILE_TABLE_ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\b")
READY_FILE = "guest-ready"
SESSION_PREFIX = "spike2-"
CABINET_TABLES = "cabinet-tables"
SESSION_RECORD = "session.json"
FALLBACK_TABLES = "fallback-tables"
AUDIO_OUTPUT_SETTING = "unspike_audio_output"
DEFAULT_RUNTIME = Path(padlaunch.RIG).parents[1] / "native-engine"
#: On Linux the engine is the rig itself, behind UnSpike's command line.
LINUX_RUNTIME = Path(padlaunch.RIG) / "linux-engine"


def configured_runtime():
    configured = padlaunch.kit_load().get("native_runtime")
    if configured:
        return Path(configured).resolve()
    if os.name != "nt":
        return LINUX_RUNTIME
    installed = (DEFAULT_RUNTIME.parent / "native-install.txt").is_file()
    return DEFAULT_RUNTIME if installed or DEFAULT_RUNTIME.is_dir() else None


def runtime_folder():
    return configured_runtime() or DEFAULT_RUNTIME


def audio_output_id(settings):
    endpoint = settings.get(AUDIO_OUTPUT_SETTING) if isinstance(settings, dict) else None
    return endpoint if isinstance(endpoint, str) and "\0" not in endpoint else ""


def audio_outputs():
    engine = runtime_folder() / native_card.ENGINE_EXE
    if not engine.is_file():
        raise ValueError("Set up the UnSpike runtime before choosing an audio output.")
    try:
        result = subprocess.run([str(engine), "--list-audio-outputs"], capture_output=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("UnSpike timed out while reading Windows audio outputs.") from exc
    if result.returncode:
        raise ValueError("Could not list Windows audio outputs. Check that the UnSpike runtime is up to date.")
    if not result.stdout:
        return {}
    fields = result.stdout.decode("utf-8").split("\0")
    if fields[-1] or len(fields) % 2 == 0:
        raise ValueError("UnSpike returned an invalid list of audio outputs.")
    return dict(zip(fields[:-1:2], fields[1:-1:2], strict=True))


def registered_card(title):
    card = padlaunch.card_for(title)
    if card:
        return card
    settings = Path(padlaunch.DATA_ROOT) / "setup.json"
    try:
        saved = json.loads(settings.read_text(encoding="utf-8")).get("games", ())
        game = padlaunch.game_for(title)
        return next((row["image"] for row in saved if row.get("title") == game
                     and (not row.get("imported_set") or row.get("native_pack"))
                     and row.get("image") and Path(row["image"]).is_file()), None)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def registered_guest(data, title, card):
    """Direct table launches do not have a Player instance to pass the companion."""
    import sys
    app = str(Path(__file__).resolve().parents[3])
    if app not in sys.path:
        sys.path.insert(0, app)
    from spike2_vpx import shared_rom
    from spike2_vpx.player import game_from_row

    rows = json.loads((data / "setup.json").read_text(encoding="utf-8")).get("games", [])
    for row in rows:
        game = game_from_row(row)
        if (game and game.title == padlaunch.game_for(title) and game.native_pack
                and Path(game.image).resolve() == card):
            return shared_rom.guest(data, game)
    raise ValueError("UnSpike requires a shared ROM with its local companion. Choose Share ROMs in Games.")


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


def player_matches(window, pid, created):
    import win32api
    import win32process

    if not window or win32process.GetWindowThreadProcessId(window)[1] != pid:
        return False
    process = win32api.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    try:
        return process_stamp(process) == created
    finally:
        process.Close()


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


def _kill_on_close_job(*, release_children=False):
    import win32job

    job = win32job.CreateJobObject(None, "")
    try:
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        flags = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if release_children:
            flags |= win32job.JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK
        info["BasicLimitInformation"]["LimitFlags"] |= flags
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        return job
    except BaseException:
        job.Close()
        raise


def _process_stopped(pid, created):
    import pywintypes
    import win32api
    import winerror

    if type(pid) is not int or pid <= 0 or not isinstance(created, str) or not created:
        return False
    try:
        handle = win32api.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    except pywintypes.error as exc:
        return exc.winerror == winerror.ERROR_INVALID_PARAMETER
    try:
        # A recycled PID cannot keep an old session alive.
        return not process_alive(handle) or process_stamp(handle) != created
    except pywintypes.error:
        return False
    finally:
        handle.Close()


def _reap_crashed_sessions(root):
    """Recover only recorded scratch owned by a stopped session. Caller holds session.lock."""
    active = root.parent / "active.json"
    for session in root.glob(f"{SESSION_PREFIX}*"):
        try:
            # Skip junctions, symlinks, and records that do not name this exact directory.
            if session.resolve(strict=True) != session or not session.is_dir():
                continue
            record_path = session / SESSION_RECORD
            if record_path.resolve(strict=True) != record_path:
                continue
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if Path(record["session"]) != session or not _process_stopped(record["pid"], record["created"]):
                continue
            if "player_pid" in record and not _process_stopped(record["player_pid"], record["player_created"]):
                continue
            shutil.rmtree(session)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            continue  # Keep anything we cannot verify or cannot safely remove.
        try:
            if json.loads(active.read_text(encoding="utf-8")) == record:
                active.unlink()
        except (OSError, ValueError):
            pass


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
        job = _kill_on_close_job()
        failure.callback(job.Close)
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


def runtime_exit_message(logfile, exit_code=None):
    """Describe why the native Stern runtime exited after startup."""
    watchdog = exit_code == 5
    if not watchdog and logfile:
        try:
            with Path(logfile).open("rb") as stream:
                size = stream.seek(0, 2)
                stream.seek(max(0, size - 65536))
                tail = stream.read()
            watchdog = bool(re.search(rb"(?m)^\[exit\] status=5\b", tail))
        except OSError:
            pass
    if watchdog:
        return (
            "The game stopped responding for 10 s and Stern's watchdog ended it "
            f"(exit 5: dispatch timeout). See {logfile}."
        )
    return f"The native Stern runtime exited. See {logfile}."


def dof_settings(session):
    """Read the original table and DOF plan before COM attaches to the rig."""
    if session:
        folder = Path(session)
        try:
            record = json.loads((folder / SESSION_RECORD).read_text(encoding="utf-8"))
            if Path(record["session"]) == folder:
                strips = record.get("dof_strips")
                return record.get("original_table", ""), tuple(strips) if strips is not None else None
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return "", None


def dof_context(session):
    """Return the title and the launching player's DOF configuration."""
    if session:
        folder = Path(session)
        try:
            record = json.loads((folder / SESSION_RECORD).read_text(encoding="utf-8"))
            if Path(record["session"]) == folder:
                return tuple(str(record.get(key) or "") for key in (
                    "title", "dof_base", "dof_backend", "dof_player_dir",
                ))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return "", "", "", ""


def b2s_plugins_off(session):
    """Whether the launch of *session* turned B2S.Server's plugins off, so a
    classic B2S backglass cannot load DirectOutput beside the session's DOF."""
    if session:
        folder = Path(session)
        try:
            record = json.loads((folder / SESSION_RECORD).read_text(encoding="utf-8"))
            if Path(record["session"]) == folder:
                return record.get("b2s_plugins_off") is True
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return False


class NativeLaunch:
    def __init__(self, title, card, *, runtime=None, data=None, mains_hz=60, owner=None,
                 hardware_video=True, perf_log=False, shared_guest=None):
        self.title = title
        self.shared_guest = shared_guest
        self.card = Path(card).resolve()
        self.runtime = Path(runtime or runtime_folder()).resolve()
        self.data = Path(data or padlaunch.DATA_ROOT).resolve()
        self.mains_hz = mains_hz
        self.owner = owner
        self.direct = owner is not None
        self.hardware_video = bool(hardware_video)
        self.perf_log = bool(perf_log)
        self.perf_file = None
        self.display_rect = None
        self._display_hwnd = None
        self.original_table = ""
        self.dof_strips = None
        self.dof_base = ""
        self.dof_backend = ""
        self.dof_player_dir = ""
        # play_spike2 turned B2S.Server's plugins off in the staged table
        # settings (and read them back off)
        self.b2s_plugins_off = False
        self.cancelled = threading.Event()
        self._cleanup_lock = threading.Lock()
        self._stopped = False
        self._cleanup = ExitStack()
        self._attempt = ExitStack()
        if owner is not None:
            self._cleanup.callback(owner.Close)
        self.process = None
        self.firmware_retry_available = False
        self._retried_firmware = False
        self.record = {}
        self.switch_ids = {}
        self._offset = 0
        self.ready = False
        self.mapped = False

    def start(self):
        native = self.data / "native"
        try:
            with self._cleanup_lock:
                if self._stopped or self.cancelled.is_set() or not self.owner_alive():
                    raise RuntimeError("The native launch was cancelled.")
                session_lock(self._cleanup, native / "locks" / "session.lock")
            scratch_root = native / "sessions"
            _reap_crashed_sessions(scratch_root)
            derive_kwargs = {}
            if "cancelled" in inspect.signature(native_card.derive_profile).parameters:
                derive_kwargs["cancelled"] = lambda: self.cancelled.is_set() or not self.owner_alive()
            if not self.shared_guest and self.card.suffix.lower() == ".zip":
                self.shared_guest = registered_guest(self.data, self.title, self.card)
            if self.shared_guest:
                self.profile = self.shared_guest.profile
                if self.profile.game != padlaunch.game_for(self.title):
                    raise ValueError("Shared ROM does not match the UnSpike table.")
            else:
                self.profile = native_card.derive_profile(self.runtime, self.card, self.title,
                                                          native / "profiles", **derive_kwargs)
            self.profile = replace(self.profile, boot_switches=native_card.boot_switches_for(self.profile, self.title))
            with self._cleanup_lock:
                if self._stopped or self.cancelled.is_set() or not self.owner_alive():
                    raise RuntimeError("The native launch was cancelled.")
                session_lock(self._cleanup, native / "locks" / (self.profile.game + ".lock"))
                self.upper = native / "saves" / self.profile.game / self.profile.elf_sha256
                self.upper.mkdir(parents=True, exist_ok=True)
                if self.profile.node_identities:
                    identity = self.upper / "unspike" / "node_ident.txt"
                    identity.parent.mkdir(exist_ok=True)
                    identity.write_text(self.profile.node_identities, encoding="ascii")
                self.firmware_retry_available = (
                    self.profile.build_label == native_card.UNTESTED_CARD_BUILD
                    and bool(self.profile.node_identities)
                    and not native_card.engine_environment(self.profile).get("PAD_NB_HEXREG", "1").startswith("0")
                )
                self._cleanup.callback(self._attempt.close)
                self._start_attempt(self.profile)
        except BaseException:
            self.stop()
            raise

    def _start_attempt(self, profile, previous_log=None):
        native = self.data / "native"
        scratch_root = native / "sessions"
        scratch_root.mkdir(parents=True, exist_ok=True)
        self.session = Path(self._attempt.enter_context(TemporaryDirectory(prefix=SESSION_PREFIX, dir=scratch_root)))
        self.scratch = self.session / "volatile"
        self.shm = self.scratch / "dev" / "shm"
        if getattr(profile, "device_table", ""):
            # The host reads cabinet metadata outside the engine's volatile tree.
            tables = self.session / CABINET_TABLES / profile.game
            tables.mkdir(parents=True, exist_ok=True)
            (tables / "device_xy.txt").write_text(profile.device_table, encoding="utf-8")
            if profile.node_identities:
                (tables / "node_ident.txt").write_text(profile.node_identities, encoding="ascii")
        fallback_table_dir = None
        if getattr(profile, "fallback_switch_table", ""):
            if os.name == "nt":
                fallback_table_dir = self.session / FALLBACK_TABLES / profile.game
                fallback_table_dir.mkdir(parents=True, exist_ok=True)
                table_file = fallback_table_dir / "switch_list.txt"
            else:
                table_file = self.scratch / "dump" / "tables" / profile.game / "switch_list.txt"
                table_file.parent.mkdir(parents=True, exist_ok=True)
            table_file.write_text(profile.fallback_switch_table, encoding="utf-8")
        self.native_lcd = native / "direct-lcd.rgb" if self.direct else self.session / "lcd.rgb"
        if self.direct:
            for suffix in ("", ".port", ".tmp", ".port.tmp"):
                frame_file = self.native_lcd.with_name(self.native_lcd.name + suffix)
                frame_file.unlink(missing_ok=True)
                self._attempt.callback(frame_file.unlink, missing_ok=True)
        logs = self.data / "logs" / "native"
        logs.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        self.logfile = logs / f"{stamp}-{profile.game}-{self.session.name}.log"
        retry_note = f"Retrying with SD-card node identities after a startup crash. First attempt: {previous_log}\n" if previous_log else ""
        node_count = sum(line.startswith("node=") for line in profile.node_identities.splitlines())
        identities = (f"Node identities: {node_count} derived from the card"
                      if node_count else "Node identities: no rows derived, using the guest's built-in table")
        self.logfile.write_text(f"Card {self.card}\n{profile.build_label}\n"
                                f"ELF SHA-256 {profile.elf_sha256}\n{identities}\n{retry_note}", encoding="utf-8")
        options = {}
        if self.shared_guest:
            if self.card.resolve() != self.shared_guest.rom.resolve():
                raise ValueError("The selected ROM differs from the verified guest.")
            if os.name == "nt":
                # Deny replacement and writes from verification through engine shutdown.
                import win32file
                for path in (self.card, self.shared_guest.pack):
                    handle = win32file.CreateFile(str(path), win32file.GENERIC_READ, win32file.FILE_SHARE_READ,
                                                  None, win32file.OPEN_EXISTING, 0, None)
                    self._attempt.callback(handle.Close)
            options["guest_index"] = self.shared_guest.stage(self.session, self.cancelled.is_set)
            options["companion"] = self.shared_guest.pack
        command = native_card.engine_command(self.runtime, self.card, profile, self.upper,
                                             self.scratch, self.mains_hz,
                                             fallback_table_dir=fallback_table_dir, **options)
        env = dict(os.environ, PAD_NATIVE_LCD=str(self.native_lcd),
                   PAD_AUDIO_CTL=str(self.data / "audio.json"))
        if os.name == "nt":
            try:
                settings = json.loads((self.data / "setup.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                settings = None
            env["PAD_AUDIO_OUTPUT_ID"] = audio_output_id(settings)
        if self.display_rect:
            env.pop("PAD_NATIVE_LCD_HIDE", None)
            env["PAD_NATIVE_LCD_NO_CAPTURE"] = "1"
        else:
            env["PAD_NATIVE_LCD_HIDE"] = "1"
            env.pop("PAD_NATIVE_LCD_NO_CAPTURE", None)
        if profile.guarded_adjustments:
            adjustments = self.session / "guarded-adjustments.txt"
            adjustments.write_text(profile.guarded_adjustments, encoding="ascii")
            env["PAD_NATIVE_MECHGUARD"] = str(adjustments)
            env["PAD_NATIVE_PLUNGER_SAVE"] = str(self.upper / "unspike" / "timed-plunger.txt")
            env["PAD_NATIVE_MECHGUARD_READY"] = str(self.session / READY_FILE)
            (self.upper / "unspike").mkdir(exist_ok=True)
        else:
            for key in ("PAD_NATIVE_MECHGUARD", "PAD_NATIVE_PLUNGER_SAVE", "PAD_NATIVE_MECHGUARD_READY"):
                env.pop(key, None)
        if not self.hardware_video:
            env["UNSPIKE_VIDEO_HW"] = "0"
        if self.perf_log and not env.get("UNSPIKE_PERF"):
            self.perf_file = logs / f"{stamp}-{profile.game}-{self.session.name}.jsonl"
            env["UNSPIKE_PERF"] = str(self.perf_file)
        elif env.get("UNSPIKE_PERF"):
            self.perf_file = Path(env["UNSPIKE_PERF"])
        else:
            self.perf_file = None
        job, self.process, self.pid = start_engine(command, self.logfile, env)
        self._attempt.callback(self._close_engine, job, self.process)
        self.record = {"pid": self.pid, "created": process_stamp(self.process), "title": profile.game,
                       "session": str(self.session), "log": str(self.logfile),
                       "original_table": self.original_table, "dof_strips": self.dof_strips,
                       "dof_base": self.dof_base, "dof_backend": self.dof_backend,
                       "dof_player_dir": self.dof_player_dir,
                       "b2s_plugins_off": bool(self.b2s_plugins_off)}
        self._write_record(self.session / SESSION_RECORD)
        if self.direct:
            self._publish(self._attempt)

    def _write_record(self, path):
        temporary = self.session / (path.name + ".tmp")
        temporary.write_text(json.dumps(self.record), encoding="utf-8")
        temporary.replace(path)

    def _publish(self, cleanup):
        active = self.data / "native" / "active.json"
        self._write_record(active)
        cleanup.callback(active.unlink, missing_ok=True)

    @contextmanager
    def player(self, command, env):
        """Publish the exact VPX process before its table can activate COM."""
        import pywintypes
        import win32con
        import win32event
        import win32job
        import win32process

        with ExitStack() as handles:
            # Own the player itself. Front-end and table helpers may have
            # an independent lifetime and must stay outside this job.
            job = _kill_on_close_job(release_children=True)
            handles.callback(job.Close)
            # Keep VPX at NORMAL priority alongside s2v-engine.exe so VPX cannot
            # starve the emulator's dynarmic JIT/scene loads past Stern's 10 s
            # dispatch watchdog (exit 5).
            flags = win32con.CREATE_SUSPENDED | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                process, thread, pid, _ = win32process.CreateProcess(
                    command[0], subprocess.list2cmdline(command), None, None, False,
                    flags, env,
                    str(Path(command[0]).parent), win32process.STARTUPINFO(),
                )
            except pywintypes.error as exc:
                if exc.winerror == 740:
                    raise RuntimeError(
                        f"{Path(command[0]).name} is set to run as Administrator (Windows error 740). "
                        "SPIKE 2 VPX runs as a normal user and cannot launch an elevated VPX process. "
                        "Clear 'Run this program as an administrator' in its Properties -> Compatibility tab."
                    ) from exc
                raise
            handles.callback(process.Close)
            try:
                try:
                    win32job.AssignProcessToJobObject(job, process)
                    self.record.update(player_pid=pid, player_created=process_stamp(process),
                                       dof_strips=self.dof_strips, dof_base=self.dof_base)
                    self._write_record(self.session / SESSION_RECORD)
                    self._publish(self._cleanup)
                    win32process.ResumeThread(thread)
                finally:
                    thread.Close()
                yield process
            finally:
                if process_alive(process):
                    try:
                        win32process.TerminateProcess(process, 1)
                    except pywintypes.error:
                        if process_alive(process):
                            raise
                    win32event.WaitForSingleObject(process, win32event.INFINITE)

    @staticmethod
    def _close_engine(job, process):
        if os.name != "nt":
            native_posix.close_engine(job, process)
            return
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

    def exit_code(self):
        if self.process is None or self.alive():
            return None
        if os.name != "nt":
            return native_posix.exit_code(self.process)
        try:
            import win32process

            return win32process.GetExitCodeProcess(self.process)
        except Exception:  # noqa: BLE001
            return None

    def exit_message(self):
        return runtime_exit_message(self.logfile, self.exit_code())

    def _retry_firmware_crash(self):
        can_retry = (
            self.firmware_retry_available
            or (
                not self._retried_firmware
                and not self.direct
                and "player_pid" not in self.record
                and bool(getattr(self, "profile", None) and self.profile.node_identities)
                and not native_card.engine_environment(self.profile).get("PAD_NB_HEXREG", "1").startswith("0")
            )
        )
        if not can_retry or self.ready or self.cancelled.is_set() or not self.owner_alive():
            return False
        changed_identity = False
        with self.logfile.open("rb") as stream:
            for line in stream:
                if line.startswith(b"[nbexp] node ") and b" claim corrected from the game's own image:" in line:
                    changed_identity = True
                elif changed_identity and line.startswith(b"[unspike] FATAL:") and b"SIGSEGV" in line:
                    break
            else:
                return False

        self.firmware_retry_available = False
        self._retried_firmware = True
        previous_log = self.logfile
        with previous_log.open("a", encoding="utf-8") as stream:
            stream.write("\nRetrying startup with SD-card node identities after a guest crash.\n")
        self._attempt.close()
        self.process = None
        if self.cancelled.is_set() or not self.owner_alive():
            return False
        self.switch_ids.clear()
        self._offset = 0
        self.mapped = False
        fallback = replace(self.profile, env={**self.profile.env, "PAD_NB_HEXREG": "0"})
        self._start_attempt(fallback, previous_log)
        return self.alive()

    def _load_staged_switch_table(self):
        scratch = getattr(self, "scratch", None)
        profile = getattr(self, "profile", None)
        if not scratch or not profile:
            return
        path = (self.session / FALLBACK_TABLES / profile.game / "switch_list.txt"
                if os.name == "nt"
                else scratch / "dump" / "tables" / profile.game / "switch_list.txt")
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        for raw in text.splitlines():
            if not raw or raw.startswith("#"):
                continue
            match = FILE_TABLE_ROW.match(raw)
            if not match:
                continue
            sid, number, node, bit = map(int, match.groups())
            if 0 < sid < 512 and node < 64 and bit < 256:
                self.switch_ids[(node, bit)] = (sid, number)

    def poll_ready(self):
        if not self.alive() and not self._retry_firmware_crash():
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
                elif not self.switch_ids and FILE_TABLE_LOADED.match(line):
                    self._load_staged_switch_table()
        if not self.mapped:
            self.mapped = (block_header(self.shm / "padsw", 4096, SW_HEADER)
                           and block_header(self.shm / "padled", 16384, LED_HEADER))
        # A validated switch table is a guest readiness signal. The upstream
        # [input] prefix is also used by host keyboard setup before guest boot.
        if not self.ready and self.mapped and self.switch_ids:
            (self.session / READY_FILE).touch()
            self.ready = True
        return self.ready

    def wait_ready(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.poll_ready():
                return
            if not self.alive():
                break
            time.sleep(0.05)
        self.raise_boot_error()

    def raise_boot_error(self):
        if not self.alive() and self.logfile:
            try:
                with Path(self.logfile).open("rb") as stream:
                    size = stream.seek(0, 2)
                    stream.seek(max(0, size - 65536))
                    tail = stream.read()
                if re.search(rb"(?m)^\[display\] window closed - stopping\b", tail):
                    raise RuntimeError(f"The Stern LCD window was closed during boot. See {self.logfile}.")
            except OSError:
                pass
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
        try:
            import pywintypes
            win_error = pywintypes.error
        except ImportError:
            win_error = OSError

        x, y, right, bottom = self.display_rect

        def place(window, _):
            try:
                if (win32process.GetWindowThreadProcessId(window)[1] == self.pid
                        and win32gui.GetClassName(window) == "unspike-display"
                        and win32gui.IsWindowVisible(window)):
                    # Wait for the engine's ShowWindow before caching placement.
                    win32gui.SetWindowLong(window, win32con.GWL_STYLE, win32con.WS_POPUP | win32con.WS_VISIBLE)
                    win32gui.SetWindowPos(window, win32con.HWND_TOPMOST, x, y, right - x, bottom - y,
                                          win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED)
                    self._display_hwnd = window
            except win_error:
                pass

        win32gui.EnumWindows(place, None)

    def keep_display_on_top(self):
        """Raise the Stern LCD again when another window (such as a B2S
        backglass) has been stacked above it. Place late or recreated windows
        once, without moving an already placed display."""
        if not self.display_rect:
            return
        import win32con
        import win32gui
        try:
            import pywintypes
            win_error = pywintypes.error
        except ImportError:
            win_error = OSError

        window = self._display_hwnd
        if not window or not win32gui.IsWindow(window):
            # Guest switch readiness can precede creation of the LCD. Raising
            # it alone would leave VPX capturing the empty VR target.
            self._display_hwnd = None
            try:
                self.place_display()
            except win_error:
                pass
            return
        x, y, right, bottom = self.display_rect
        try:
            above = win32gui.GetWindow(window, win32con.GW_HWNDPREV)
            while above:
                if win32gui.IsWindowVisible(above):
                    left, top, r, b = win32gui.GetWindowRect(above)
                    if left < right and r > x and top < bottom and b > y:
                        win32gui.SetWindowPos(window, win32con.HWND_TOPMOST, 0, 0, 0, 0,
                                              win32con.SWP_NOACTIVATE | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
                        return
                above = win32gui.GetWindow(above, win32con.GW_HWNDPREV)
        except win_error:
            if not win32gui.IsWindow(window):
                self._display_hwnd = None

    def stop(self):
        with self._cleanup_lock:
            if self._stopped:
                return
            self._stopped = True
            try:
                self._log_shutdown_phase(
                    "shutdown requested; the engine has no guest save-flush acknowledgement"
                )
            finally:
                try:
                    self._cleanup.close()
                finally:
                    self.process = None
                    self.owner = None
                    self._log_shutdown_phase("engine process stopped")

    def _log_shutdown_phase(self, phase):
        """Note a shutdown step in the engine log. Never in the way of stopping:
        a log that cannot be written (folder gone, disk full) is skipped."""
        logfile = getattr(self, "logfile", None)
        if logfile is not None:
            try:
                with logfile.open("ab") as stream:
                    stream.write(f"[native] {phase}\n".encode("utf-8"))
            except OSError:
                pass


if os.name != "nt":
    # Linux: the same session through a process group, /proc and flock.
    import native_posix
    from native_posix import (process_alive, process_stamp, player_matches,  # noqa: F811
                              session_lock, start_engine)
    _process_stopped = native_posix.process_stopped  # noqa: F811
