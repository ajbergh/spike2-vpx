#!/usr/bin/env python3
"""Push a run's lights, coils, switches and pause status from WSL to Windows.

This helper runs beside the game, maps padled and padsw, and checks for
changes every 2 ms by default. Spike2Vpx.Controller reads the changes from
stdout through wsl.exe and sends switch commands on stdin. The command
parser and switch holder are shared with swkeys.py.

THE LINES IT WRITES (one line = one coherent look at the blocks):

    HELLO padlink 1 led=<bytes> sw=<bytes>   the link is up; nothing before it counts
    F <hex>                     the whole padled read
    G <hex>                     the whole merged switch array mrg[]
    L <off>:<hex> ...           padled bytes that changed since the last look
    M <off>:<hex> ...           mrg[] bytes that changed
    S <paused> <requests> [handled]  pause flag and toggle counters
    P <looks> <frames> <again> <lost>   alive, every PING_S, with its counts
    LOST <id> <level>           a switch the game never took (padsw.Confirmer)
    ERR <words>                 and exit: a block is unavailable or replaced

The fire counters in padled are what make a short coil pulse visible, so a
look the host skips loses nothing; a look this side skips cannot either.

The wsl.exe process pipes carry the protocol. The controller waits for
HELLO and both initial snapshots. It treats EOF or six seconds of silence
as a failed link.

EOF on stdin releases held inputs unless the controller sent "keep" for a
handoff. The controller can keep using the shared-file fallback while a
replacement helper starts.

    PAD_LED_FILE / PAD_SW_FILE   other blocks than the run's (tests)
    PAD_LINK_LOOK_MS             how often the blocks are compared (2)
    PAD_LINK_READ                bytes of padled to carry (the controller's READ_N)
"""
import mmap
import os
import select
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import padpath  # noqa: E402
import padsw    # noqa: E402
import swkeys   # noqa: E402
import coilmap  # noqa: E402

padsw.set_source("v")   # Visual Pinball's tag; PAD_SW_SRC overrides

VERSION = 1
LED_MAGIC = b"PLED"
LOOK_S = float(os.environ.get("PAD_LINK_LOOK_MS") or 2) / 1000.0
PING_S = 2.0
REMAP_S = 1.0
CHUNK = 64              # compare unit: a run of changed chunks is one L entry
MRG = (padsw.OFF_MRG, padsw.OFF_MRG + padsw.MAX_ID)


def led_path():
    return os.environ.get("PAD_LED_FILE") or os.path.join(padpath.dump() or "", "padled")


def diff(old, new, chunk=CHUNK):
    """[(offset, bytes)] covering every byte where `new` differs from `old`
    (same length), changed chunks next to each other run together."""
    out = []
    if old == new:
        return out
    old, new = bytes(old), bytes(new)
    n = len(new)
    window = 8 * chunk
    start = None
    for base in range(0, n, window):
        limit = min(n, base + window)
        if old[base:limit] == new[base:limit]:
            if start is not None:
                out.append((start, new[start:base]))
                start = None
            continue
        for off in range(base, limit, chunk):
            end = min(n, off + chunk)
            if old[off:end] != new[off:end]:
                if start is None:
                    start = off
            elif start is not None:
                out.append((start, new[start:off]))
                start = None
    if start is not None:
        out.append((start, new[start:]))
    return out


def line(tag, runs):
    return "%s %s\n" % (tag, " ".join("%d:%s" % (o, b.hex()) for o, b in runs))


def vpx_led_diff(old, new):
    """Only the padled planes read by the VPX controller, at their wire offsets."""
    if old == new:
        return []
    ranges = ((0, 8), (20, coilmap.LVL_OFF), (coilmap.COIL_DECODED_OFF, coilmap.PADLED_READ),
              (coilmap.DRIVE_T0_OFF, coilmap.DRIVE_FIRES_OFF),
              (coilmap.HI_OFF, coilmap.HI_READ),
              (coilmap.RULE_PWR_OFF, coilmap.RULE_SETS_OFF),
              (coilmap.STEP_CFG_OFF, coilmap.MAG_MODE_READ))
    return [(start + offset, data) for start, end in ranges
            for offset, data in diff(old[start:end], new[start:end])]


class Block:
    """One file mapped read-only, with its identity checked during the run."""

    def __init__(self, path, want):
        self.path, self.want = path, want
        self.m = None
        self.ino = None
        self.n = 0

    def open(self):
        self.close()
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                self.m = mmap.mmap(f.fileno(), st.st_size, access=mmap.ACCESS_READ)
        except (OSError, ValueError):
            self.m = None
            return False
        self.ino = (st.st_dev, st.st_ino)
        self.n = min(self.want, st.st_size)
        return True

    def moved(self):
        st = os.stat(self.path)
        return (st.st_dev, st.st_ino) != self.ino

    def read(self, lo=0, hi=None):
        return bytes(self.m[lo:self.n if hi is None else hi])

    def close(self):
        if self.m is not None:
            try:
                self.m.close()
            except (OSError, ValueError, BufferError):
                pass
        self.m = None


class Link:
    def __init__(self, out, led, sw, hold, clock=time.monotonic):
        self.out, self.led, self.sw, self.hold = out, led, sw, hold
        self.clock = clock
        self.last_led = self.last_mrg = None
        self.last_pause = None
        self.looks = self.frames = 0
        self.next_ping = self.next_remap = 0.0

    def send(self, text):
        self.out.write(text)
        self.out.flush()

    def full(self):
        self.last_led = self.led.read()
        self.last_mrg = self.sw.read(*MRG)
        self.last_pause = None
        self.send("F %s\nG %s\n" % (self.last_led.hex(), self.last_mrg.hex()) + self.pause_update())

    def pause_update(self):
        state = padsw.pause_status(self.sw.read(0, padsw.PAUSE_STATUS_SIZE))
        if state is None or state == self.last_pause:
            return ""
        self.last_pause = state
        paused, requests, handled = state
        counts = "%d %d" % (paused, requests)
        return "S %s\n" % (counts if handled is None else "%s %d" % (counts, handled))

    def hello(self):
        self.send("HELLO padlink %d led=%d sw=%d\n" % (VERSION, self.led.n, MRG[1] - MRG[0]))
        self.full()

    def look(self):
        now = self.clock()
        self.looks += 1
        if now >= self.next_remap:
            self.next_remap = now + REMAP_S
            if self.led.moved():
                # Restart the helper so the LED and switch mappings come from the same run.
                raise OSError("padled was replaced")
        new = self.led.read()
        if new[:4] != LED_MAGIC:
            raise OSError("padled lost its header")
        if len(new) != len(self.last_led):
            self.full()
            return
        mrg = self.sw.read(*MRG)
        lr = vpx_led_diff(self.last_led, new)
        mr = diff(self.last_mrg, mrg, chunk=16)
        text = (line("L", lr) if lr else "") + (line("M", mr) if mr else "")
        text += self.pause_update()
        self.last_led, self.last_mrg = new, mrg
        if now >= self.next_ping:
            self.next_ping = now + PING_S
            c = self.hold.sw
            text += "P %d %d %d %d\n" % (self.looks, self.frames, c.again, c.lost)
        if text:
            if lr or mr:
                self.frames += 1
            self.send(text)


def main(stdin=None, out=None):
    out = out or sys.stdout
    led = Block(led_path(), int(os.environ.get("PAD_LINK_READ") or 1 << 20))
    if not led.open() or led.read(0, 4) != LED_MAGIC:
        out.write("ERR no padled at %s\n" % led.path)
        out.flush()
        return 1
    m = padsw.open_block()
    if m is None:
        out.write("ERR no switch block at %s\n" % padsw.block_path())
        out.flush()
        return 1

    class _Sw:                     # the switch block as read for the pushes
        def read(self, lo, hi):
            return bytes(m[lo:hi])

    link = None

    def lost(sw, val):
        if link is not None:
            link.send("LOST %d %d\n" % (sw, val))

    hold = swkeys.Holder(m, on_lost=lost)
    link = Link(out, led, _Sw(), hold)
    link.hello()
    fd = (stdin or sys.stdin).fileno()
    buf = b""
    try:
        while True:
            r, _w, _x = select.select([fd], [], [], LOOK_S)
            if r:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    ln, buf = buf.split(b"\n", 1)
                    edge = swkeys.parse(ln.decode("ascii", "replace"))
                    if edge is not None:
                        hold.handle(edge)
            hold.tick()
            link.look()
    except BrokenPipeError:
        pass                       # the controller went away: release below
    except OSError as exc:
        try:
            link.send("ERR %s\n" % exc)
        except BrokenPipeError:
            pass
    finally:
        hold.release()
        m.close()
        led.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
