"""Windows handle-backed connection to one native engine session."""

import json
import mmap
import os
from pathlib import Path
import threading

import native_session
import padlaunch
import padsw


def _identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size


class _Block:
    def __init__(self, path, size, magic, write=False):
        if os.name != "nt":
            import native_posix

            self.path = path
            self.identity, self.view = native_posix.map_block(path, size, magic, write)
            return
        import msvcrt

        import win32file

        self.path = path
        access = 0x80000000 | (0x40000000 if write else 0)
        handle = win32file.CreateFile(str(path), access, 7, None, 3, 0x80, None)
        try:
            fd = msvcrt.open_osfhandle(int(handle), os.O_BINARY)
            handle.Detach()
        except BaseException:
            handle.Close()
            raise
        try:
            self.identity = _identity(os.fstat(fd))
            if self.identity[2] != size or os.read(fd, len(magic)) != magic:
                raise RuntimeError(f"Invalid native {path.name} block or ABI version.")
            self.view = mmap.mmap(fd, size, access=mmap.ACCESS_WRITE if write else mmap.ACCESS_READ)
        finally:
            os.close(fd)

    def present(self):
        try:
            return _identity(self.path.stat()) == self.identity
        except OSError:
            return False

    def close(self):
        self.view.close()


class NativeRig:
    """A rig is tied to its original process and original shared files."""

    how = "native Windows engine"
    prepared_launch = True
    label = "native engine"
    share = True
    poll_s = 0.002

    @staticmethod
    def discover(title, window=0):
        if os.name != "nt":
            return None
        active = Path(padlaunch.DATA_ROOT) / "native" / "active.json"
        expected = os.environ.get("PAD_NATIVE_SESSION")
        if not active.is_file():
            if expected:
                raise RuntimeError("The native engine session has closed.")
            return None
        import pywintypes

        try:
            record = json.loads(active.read_text(encoding="utf-8"))
            rig = NativeRig(record, map_blocks=False)
        except (OSError, ValueError, KeyError, TypeError, pywintypes.error):
            if expected:
                raise RuntimeError("The native engine session has closed.")
            return None
        try:
            if rig.title != title or not native_session.player_matches(
                    window, record.get("player_pid"), record.get("player_created")):
                raise RuntimeError("The native engine session belongs to another Visual Pinball player.")
            return rig
        except BaseException:
            rig.close()
            raise

    def __init__(self, record, *, map_blocks=True):
        self.session = Path(record["session"])
        self.dump = str(self.session / "volatile" / "dump")
        self.logfile = Path(record["log"])
        self.title = record["title"]
        self.original_table = record.get("original_table", "")
        strips = record.get("dof_strips")
        self.dof_strips = tuple(strips) if strips is not None else None
        if os.name != "nt":
            import native_posix

            self.process = native_posix.open_process(record["pid"])
        else:
            import win32api

            self.process = win32api.OpenProcess(0x101000, False, record["pid"])  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.held = {}
        self.led = self.sw = None
        self._confirmer = None
        self._lost = False
        try:
            if native_session.process_stamp(self.process) != record["created"] or not self.alive():
                raise OSError("The original Stern runtime exited.")
            if map_blocks:
                self._map_blocks()
        except BaseException:
            self.close()
            raise

    def _map_blocks(self):
        self.led = _Block(Path(self.led_path()), 16384, native_session.LED_HEADER)
        self.sw = _Block(Path(self.sw_path()), 4096, native_session.SW_HEADER, write=True)

    def connect(self):
        """Map outputs after the launcher has confirmed guest readiness."""
        with self.lock:
            if self.led is not None and self.sw is not None:
                return True
            if not (self.session / native_session.READY_FILE).is_file():
                return False
            self._map_blocks()
            return True

    def led_path(self):
        return str(self.session / "volatile" / "dev" / "shm" / "padled")

    def sw_path(self):
        return str(self.session / "volatile" / "dev" / "shm" / "padsw")

    def tables_dir(self, title):
        return str(Path(self.dump) / "tables" / title)

    def cabinet_tables_dir(self, title):
        tables = self.session / native_session.CABINET_TABLES / title
        if (tables / "device_xy.txt").is_file():
            return str(tables)
        return self.tables_dir(title)

    def switch_ids(self, title):
        switches = {}
        with self.logfile.open("rb") as log:
            for line in log:
                row = native_session.SWITCH_ROW.match(line)
                if row:
                    sid, _, node, bit = map(int, row.groups())
                    if sid < padsw.MAX_ID:
                        switches[(node, bit)] = sid
        if not switches and title:
            table_path = Path(self.tables_dir(title)) / "switch_list.txt"
            if not table_path.is_file():
                table_path = self.session / native_session.FALLBACK_TABLES / title / "switch_list.txt"
            try:
                text = table_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            for line in text.splitlines():
                if not line or line.startswith("#"):
                    continue
                match = native_session.FILE_TABLE_ROW.match(line)
                if match:
                    sid, _, node, bit = map(int, match.groups())
                    if 0 < sid < padsw.MAX_ID and node < 64 and bit < 256:
                        switches[(node, bit)] = sid
        return switches

    def alive(self):
        return (not self._lost
                and native_session.process_alive(self.process)
                and (self.led is None or self.led.present())
                and (self.sw is None or self._switch_present()))

    def _switch_present(self):
        return (self.sw.present()
                and self.sw.view[:len(native_session.SW_HEADER)] == native_session.SW_HEADER)

    def blocks(self, length):
        with self.lock:
            if self._lost or self.led is None or self.sw is None:
                return None, None
            # Windows keeps the mapped files readable across replacement. Check
            # their identity and the process after copying, before publishing.
            data = self.led.view[:length]
            merged = self.sw.view[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            if not self.alive() or not data.startswith(native_session.LED_HEADER):
                self._lost = True
                return None, None
            return data, merged

    def set(self, sid, level):
        with self.write_lock:
            with self.lock:
                if not 0 <= sid < padsw.MAX_ID or not self.alive():
                    return
                self.held[sid] = level
                view = self.sw.view
                confirmer = getattr(self, "_confirmer", None)
                if confirmer is None or confirmer.m is not view:
                    # Windows MapViewOfFile shares RAM coherently across processes;
                    # skip NTFS FlushViewOfFile and confirm asynchronously via tick_inputs().
                    confirmer = padsw.Confirmer(view, flush=False)
                    self._confirmer = confirmer
            confirmer.set(sid, level)

    def tick_inputs(self):
        """Advance non-blocking switch confirmation retries without stalling new inputs."""
        confirmer = getattr(self, "_confirmer", None)
        if confirmer is None or not confirmer.pending():
            return
        with self.write_lock:
            with self.lock:
                if self.sw is None or not self.alive():
                    return
                confirmer = getattr(self, "_confirmer", None)
                if confirmer is None or confirmer.m is not self.sw.view:
                    return
            confirmer.tick()

    @property
    def pause_status(self):
        with self.lock:
            if self.alive():
                return padsw.pause_status(self.sw.view[:padsw.PAUSE_STATUS_SIZE])
        return None

    def pause(self):
        with self.lock:
            if self.alive():
                padsw.request_pause(self.sw.view)
        return None

    def close(self):
        with self.write_lock, self.lock:
            if self.sw is not None:
                # Loss of the output block does not invalidate the switch map.
                if (self.held and native_session.process_alive(self.process)
                        and self._switch_present()):
                    for sid in self.held:
                        self.sw.view[padsw.OFF_SCR_HELD + sid] = 0
                    padsw.bump(self.sw.view, flush=False)
                self.sw.close()
                self.sw = None
            self._confirmer = None
            if self.led is not None:
                self.led.close()
                self.led = None
            if self.process is not None:
                self.process.Close()
                self.process = None

    abort = close
