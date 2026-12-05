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

    @staticmethod
    def discover(title):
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
            if record["title"] == title and (not expected or Path(record["session"]) == Path(expected)):
                return NativeRig(record)
        except (OSError, ValueError, KeyError, TypeError, pywintypes.error):
            if expected:
                raise RuntimeError("The native engine session has closed.")
        if expected:
            raise RuntimeError("The native engine session does not match this table.")
        return None

    def __init__(self, record):
        import win32api

        self.session = Path(record["session"])
        self.dump = str(self.session / "volatile" / "dump")
        self.logfile = Path(record["log"])
        self.title = record["title"]
        self.process = win32api.OpenProcess(0x101000, False, record["pid"])  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        self.lock = threading.RLock()
        self.held = {}
        self.led = self.sw = None
        try:
            if native_session.process_stamp(self.process) != record["created"] or not self.alive():
                raise OSError("The original Stern runtime exited.")
            self.led = _Block(Path(self.led_path()), 16384, native_session.LED_HEADER)
            self.sw = _Block(Path(self.sw_path()), 4096, native_session.SW_HEADER, write=True)
        except BaseException:
            self.close()
            raise

    def led_path(self):
        return str(self.session / "volatile" / "dev" / "shm" / "padled")

    def sw_path(self):
        return str(self.session / "volatile" / "dev" / "shm" / "padsw")

    def tables_dir(self, title):
        return str(Path(self.dump) / "tables" / title)

    def switch_ids(self, title):
        switches = {}
        with self.logfile.open("rb") as log:
            for line in log:
                row = native_session.SWITCH_ROW.match(line)
                if row:
                    sid, _, node, bit = map(int, row.groups())
                    if sid < padsw.MAX_ID:
                        switches[(node, bit)] = sid
        return switches

    def alive(self):
        import win32event

        return (self.process is not None
                and win32event.WaitForSingleObject(self.process, 0) == win32event.WAIT_TIMEOUT
                and (self.led is None or self.led.present())
                and (self.sw is None or self.sw.present()))

    def blocks(self, length):
        with self.lock:
            if not self.alive():
                return None, None
            data = self.led.view[:length]
            merged = self.sw.view[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
            if not self.alive() or not data.startswith(native_session.LED_HEADER):
                return None, None
            return data, merged

    def set(self, sid, level):
        with self.lock:
            if not 0 <= sid < padsw.MAX_ID or not self.alive():
                return
            self.held[sid] = level
            padsw.set_confirmed(self.sw.view, sid, level)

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
        with self.lock:
            if self.sw is not None:
                if self.alive():
                    for sid in self.held:
                        self.sw.view[padsw.OFF_SCR_HELD + sid] = 0
                    if self.held:
                        padsw.bump(self.sw.view)
                self.sw.close()
                self.sw = None
            if self.led is not None:
                self.led.close()
                self.led = None
            if self.process is not None:
                self.process.Close()
                self.process = None

    abort = close
