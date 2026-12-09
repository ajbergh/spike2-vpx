"""The process and file handling of a native session on Linux.

native_session.py and native_rig.py own a Stern runtime through Windows
handles: a job object that ends the engine with the launcher, a process
handle and its creation time that identify the engine and the player, and
share-mode file opens for the lock and the shared blocks. On Linux the same
jobs are done here with a process group, the process's start time in
/proc, flock and a plain mmap; native_session imports these in place of its
Windows functions, so the session itself (the card profile, the scratch
tree, the readiness rules, the record) stays one implementation.
"""

import errno
import fcntl
import os
from pathlib import Path
import signal
import subprocess


def _start_time(pid):
    """The process's start time in clock ticks since boot, as a string, or
    None when there's no such process. A recycled PID has another one."""
    try:
        with open("/proc/%d/stat" % pid, "rb") as stat:
            text = stat.read()
    except OSError:
        return None
    # the command name is in parentheses and may hold spaces: count after it
    fields = text[text.rindex(b")") + 2:].split()
    return fields[19].decode("ascii")


class Process:
    """A process, identified by its PID and start time; the handle the
    Windows code gets from OpenProcess. Close() lets it go without ending it."""

    def __init__(self, pid, popen=None):
        self.pid = pid
        self.popen = popen
        self.created = _start_time(pid) or ""

    def alive(self):
        if self.popen is not None:
            return self.popen.poll() is None
        return bool(self.created) and _start_time(self.pid) == self.created

    def exit_code(self):
        if self.popen is None:
            return None
        return self.popen.poll()

    def Close(self):                                        # noqa: N802  the pywin32 handle's name
        pass


def open_process(pid):
    """A Process for a running pid, or OSError."""
    process = Process(pid)
    if not process.created:
        raise OSError(errno.ESRCH, "No process %d" % pid)
    return process


def owner():
    """The process that owns a session the sidecar starts: Visual Pinball,
    which started the sidecar. The session ends with it."""
    return open_process(os.getppid())


def process_alive(handle):
    return handle is not None and handle.alive()


def process_stamp(handle):
    return handle.created


def player_matches(window, pid, created):
    return bool(pid) and _start_time(pid) == created


def session_lock(cleanup, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(fd)
        raise RuntimeError(f"A SPIKE 2 VPX session already holds {path.name}.") from exc
    except BaseException:
        os.close(fd)
        raise
    cleanup.callback(os.close, fd)


def process_stopped(pid, created):
    if type(pid) is not int or pid <= 0 or not isinstance(created, str) or not created:
        return False
    return _start_time(pid) != created


def start_engine(command, logfile, env):
    """The engine in a process group of its own, so stopping it stops what it
    started (the rig's watch.sh, qemu, the LCD host) too."""
    with open(logfile, "ab", buffering=0) as output:
        popen = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, env=env,
                                 cwd=str(Path(command[0]).parent), start_new_session=True)
    return None, Process(popen.pid, popen), popen.pid


#: how long the engine has to stop the game after SIGTERM before SIGKILL
STOP_GRACE_S = 60


def close_engine(_job, process):
    """End the engine's process group: SIGTERM, then SIGKILL if it lingers."""
    popen = process.popen
    if popen is None or popen.poll() is not None:
        return
    try:
        os.killpg(popen.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        popen.wait(STOP_GRACE_S)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(popen.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        popen.wait()


def exit_code(process):
    return None if process is None else process.exit_code()


def map_block(path, size, magic, write=False):
    """(identity, mmap) of a shared block, after checking its size and ABI."""
    import mmap

    fd = os.open(path, os.O_RDWR if write else os.O_RDONLY)
    try:
        stat = os.fstat(fd)
        identity = stat.st_dev, stat.st_ino, stat.st_size
        if identity[2] != size or os.read(fd, len(magic)) != magic:
            raise RuntimeError(f"Invalid native {Path(path).name} block or ABI version.")
        view = mmap.mmap(fd, size, access=mmap.ACCESS_WRITE if write else mmap.ACCESS_READ)
    finally:
        os.close(fd)
    return identity, view

