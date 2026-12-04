#!/usr/bin/env python3
"""Hold switches from a persistent stdin pipe inside WSL.

The VPX controller uses this helper on the shared-file fallback path.
padlink.py uses the same parser and holder on the pushed link.

    <id> <level>         set a numbered game switch in padsw's script region
    cab <name> <level>   set a boot-menu button by name, before IDs are known
    pause               request a pause toggle from padglhost
    keep                preserve held levels when retiring this helper

padsw.Confirmer reads back game switches and retries unconfirmed edges
without blocking the next line. EOF normally releases held switches and
cabinet buttons. During a link handoff, the controller sends "keep" so
closing the old helper does not release switches held by the replacement.
"""
import os
import sys

import padsw

padsw.set_source('p')   # the playfield's keyboard; PAD_SW_SRC overrides


def parse(line):
    """Return a (kind, switch ID or button name, level) command tuple.

    Pause and keep have two None operands. Ignore unrecognized lines.
    """
    p = line.split()
    if p == ["pause"]:
        return ("pause", None, None)
    if p == ["keep"]:
        return ("keep", None, None)
    try:
        if len(p) == 3 and p[0] == "cab":
            if p[1] not in padsw.CAB_NAMES:
                return None
            return ("cab", p[1], int(p[2]))
        if len(p) == 2:
            sw, val = int(p[0]), int(p[1])
            if 0 < sw < padsw.MAX_ID:
                return ("sw", sw, val)
    except ValueError:
        pass
    return None


class Holder:
    """What this helper holds, and the writes behind it: padsw.Confirmer for
    the switches (PAD-1306: each edge is read back off the merge and written
    again until the game has it), the cabinet bytes as they were. padlink.py
    takes its lines through the same holder."""

    def __init__(self, m, on_lost=None):
        self.m = m
        self.sw = padsw.Confirmer(m, on_lost=on_lost)
        self.cab_held = {}
        self.keep = False

    def handle(self, edge):
        kind, what, val = edge
        if kind == "keep":
            self.keep = True        # handed over: EOF must not release (PAD-1617)
        elif kind == "pause":
            padsw.request_pause(self.m)
        elif kind == "cab":
            padsw.set_cab(self.m, what, val)
            self.cab_held[what] = val
        else:
            self.sw.set(what, val)

    def tick(self):
        self.sw.tick()

    def release(self):
        """Release held switches and buttons unless this helper handed them off."""
        if self.keep:
            return
        self.sw.release()
        for name, val in self.cab_held.items():
            if val:
                padsw.set_cab(self.m, name, 0)
        self.cab_held.clear()


def lines(stdin, tick, idle_s=0.004):
    """stdin's lines, with `tick()` run between them while it is quiet (a
    switch waiting on the game is checked every few ms even when no key
    moves). A stand-in stdin with no file behind it is read as it comes."""
    import select
    try:
        fd = stdin.fileno()
    except (AttributeError, OSError, ValueError):
        for line in stdin:
            yield line
            tick()
        return
    buf = b""
    while True:
        r, _w, _x = select.select([fd], [], [], idle_s)
        if r:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                yield line.decode("ascii", "replace") + "\n"
        tick()
    if buf:
        yield buf.decode("ascii", "replace")


def main():
    m = padsw.open_block()
    if m is None:
        print("no switch block", file=sys.stderr)
        return 1
    # The parent waits for this line before trusting the pipe, so a missing
    # block fails its first key edge into the spawn fallback rather than
    # silently eating every press.
    print("ready", flush=True)
    hold = Holder(m, on_lost=lambda sw, val: print(
        "switch %d never reached %d in the game" % (sw, val), file=sys.stderr, flush=True))
    try:
        for line in lines(sys.stdin, hold.tick):
            edge = parse(line)
            if edge is not None:
                hold.handle(edge)
    finally:
        hold.release()
        m.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
