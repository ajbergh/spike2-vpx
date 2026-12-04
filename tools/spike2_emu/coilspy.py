#!/usr/bin/env python3
"""coilspy.py - watch a running SPIKE 2 game's switch and coil activity.

    python3 coilspy.py                    # everything, while a game runs
    python3 coilspy.py --shaker           # only the shaker (+ the switches before it)
    python3 coilspy.py --coil SHAKER --coil "AUTO PLUNGER"
    python3 coilspy.py --no-switches      # coils only
    python3 coilspy.py --csv events.csv   # also write every event to a CSV

Run it INSIDE the WSL distribution the game runs in, while a game is up
(started by the app or by Play-Spike2Vpx.ps1):

    wsl -d SPIKE2-VPX -e python3 /mnt/c/<pathToS2VTools>/coilspy.py

It only READS the run's shared blocks (dump/padled and dump/padsw), so it is
safe beside a running table and changes nothing the game, VPX or DOF see.

WHAT IT CAN SEE
  * coil fire counters on nodes 8 and 9, and changes in the drive state on
    other nodes. Pulse and hold settings are shown when the drive update is
    observed with the fire. Multiple changes between polls can be combined or
    missed.
  * coils the BOARD fires by itself from a rule (flippers, slingshots, pop
    bumpers: the game sends nothing per hit, only the rule once). These are
    inferred from the observed switch closure and the configured rule.
  * changes in the game's merged switch states (padsw mrg[]), named from the
    title's switch_list.txt. A switch that closes and opens between polls can
    be missed.

Coil lines can show switch closures in the same poll or the last earlier poll
that saw a closure. The times describe observations, and events seen in the
same poll have unknown order.

Options
  --dump DIR      the run's dump/ directory (default: the freshest padled found)
  --game TITLE    the title (default: dump/title, else the only one in tables/)
  --poll MS       poll interval in ms (default 2)
  --coil TEXT     only coils whose name contains TEXT (repeatable, any case)
  --shaker        same as --coil "SHAKER MOTOR" (or the unnamed cabinet shaker)
  --no-switches   do not print switch edges (they still feed "after ...")
  --csv FILE      append every printed event to FILE as CSV
"""
import argparse
import csv
import glob
import math
import mmap
import os
import signal
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import coilmap  # noqa: E402
import padpath  # noqa: E402
import padsw    # noqa: E402
import trough   # noqa: E402

READ_N = coilmap.RULE_READ          # everything up to the v7 rule plane


# ---------------------------------------------------------------- finding --

def find_dump(given):
    """The run's dump/ directory: the one given, else the freshest padled."""
    if given:
        return given
    cands = []
    d = padpath.dump()
    if d:
        cands.append(os.path.join(d, "padled"))
    for home in {os.path.expanduser("~"), "/root"} | set(glob.glob("/home/*")):
        cands.append(os.path.join(home, "spike2root", "dump", "padled"))
        cands.extend(glob.glob(os.path.join(home, "padslots", "*", "root", "dump", "padled")))
    best = None
    for p in cands:
        try:
            t = os.path.getmtime(p)
        except OSError:
            continue
        if best is None or t > best[0]:
            best = (t, p)
    return os.path.dirname(best[1]) if best else None


def find_title(dump, given):
    if given:
        return given
    try:
        with open(os.path.join(dump, "title")) as f:
            for line in f:
                k, _, v = line.partition("=")
                if k.strip() == "name" and v.strip():
                    return v.strip()
    except OSError:
        pass
    have = [os.path.basename(os.path.dirname(p))
            for p in glob.glob(os.path.join(dump, "tables", "*", "device_xy.txt"))]
    return have[0] if len(have) == 1 else None


def load_tables(dump, title):
    tdir = os.path.join(dump, "tables", title or "")
    dev = os.path.join(tdir, "device_xy.txt")
    coils = {}
    for row in coilmap.load(dev):
        if row.get("node") is not None and row["index"] < coilmap.COIL_N:
            coils[(row["node"], row["index"])] = row["name"]
    try:
        shaker = coilmap.shaker_address(dev)
    except Exception:                                   # noqa: BLE001
        shaker = None
    if shaker and shaker not in coils:
        coils[shaker] = coilmap.SHAKER + " (unnamed cabinet coil)"
    switches = {r["id"]: r for r in trough.load_list(os.path.join(tdir, "switch_list.txt"))}
    return coils, shaker, switches


# ---------------------------------------------------------------- reading --

class Block:
    """A shared file, mapped read-only, remapped when the run replaces it."""

    def __init__(self, path, size):
        self.path, self.size = path, size
        self.m = None
        self.file_id = None
        self.generation = 0

    def read(self):
        try:
            st = os.stat(self.path)
        except OSError:
            self.close()
            return None
        size = min(self.size, st.st_size)
        if not size:
            self.close()
            return None
        if self.m is None or (st.st_dev, st.st_ino) != self.file_id or len(self.m) != size:
            self.close()
            try:
                with open(self.path, "rb") as f:
                    opened = os.fstat(f.fileno())
                    size = min(self.size, opened.st_size)
                    if not size:
                        return None
                    self.m = mmap.mmap(f.fileno(), size, access=mmap.ACCESS_READ)
                self.file_id = opened.st_dev, opened.st_ino
                self.generation += 1
            except (OSError, ValueError):
                self.close()
                return None
        return self.m[:]

    def close(self):
        if self.m is not None:
            self.m.close()
            self.m = None


def drive(data, node, idx):
    """(pulse pwr, pulse ms, hold pwr, hold ms) of the coil's last fire, or None."""
    if len(data) < coilmap.DRIVE_READ:
        return None
    tps = struct.unpack_from("<I", data, coilmap.DRIVE_TPS_OFF)[0] or 100
    o = node * coilmap.COIL_N + idx
    pt = struct.unpack_from("<H", data, coilmap.DRIVE_PULSE_T_OFF + 2 * o)[0]
    ht = struct.unpack_from("<H", data, coilmap.DRIVE_HOLD_T_OFF + 2 * o)[0]
    return (data[coilmap.DRIVE_PULSE_PWR_OFF + o], pt * 1000 // tps,
            data[coilmap.DRIVE_HOLD_PWR_OFF + o], ht * 1000 // tps)


def rules(data):
    """{(node, board input): [coil key]}: the coils a node board fires by
    itself when that input closes (padled v7's rule plane)."""
    out = {}
    for node in range(coilmap.NODES):
        for idx in range(coilmap.COIL_N):
            r = coilmap.rule(data, node, idx)
            if r and r["power"] and r["input"] is not None:
                out.setdefault((node, r["input"]), []).append((node, idx))
    return out


# ------------------------------------------------------------------- main --

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dump")
    ap.add_argument("--game")
    ap.add_argument("--poll", type=float, default=2.0)
    ap.add_argument("--coil", action="append", default=[])
    ap.add_argument("--shaker", action="store_true")
    ap.add_argument("--no-switches", action="store_true")
    ap.add_argument("--csv")
    a = ap.parse_args()
    if not math.isfinite(a.poll) or a.poll <= 0:
        ap.error("--poll must be a finite positive number of milliseconds")

    dump = find_dump(a.dump)
    if not dump or not os.path.exists(os.path.join(dump, "padled")):
        sys.exit("coilspy: no running game found (no dump/padled). Start a game first, or pass --dump.")
    title = find_title(dump, a.game)
    coils, shaker, switches = load_tables(dump, title)

    def coil_name(key):
        return coils.get(key, "node %d coil %d" % key)

    wanted = [w.lower() for w in a.coil]
    if a.shaker:
        wanted.append(coilmap.SHAKER.lower())

    def coil_wanted(key):
        if not wanted:
            return True
        name = coil_name(key).lower()
        return any(w in name for w in wanted) or (a.shaker and key == shaker)

    def sw_name(sid):
        r = switches.get(sid)
        return r["name"] if r else "?"

    print("coilspy: %s, title %s" % (dump, title or "unknown (pass --game)"))
    print("coilspy: %d named coils, %d switches; shaker: %s"
          % (len(coils), len(switches), ("node %d coil %d" % shaker) if shaker else "none in the device table"))
    if not coils:
        print("coilspy: no device_xy.txt for this title yet - coils show as node/index only")
    print("coilspy: Ctrl-C to stop\n")

    out = fh = None
    if a.csv:
        new = not os.path.exists(a.csv)
        fh = open(a.csv, "a", newline="", encoding="utf-8")
        out = csv.writer(fh)
        if new:
            out.writerow(["t_s", "kind", "what", "id_or_node", "index", "detail", "after_switch", "after_ms"])

    led = Block(os.path.join(dump, "padled"), READ_N)
    swb = Block(os.path.join(dump, "padsw"), padsw.OFF_MRG + padsw.MAX_ID)

    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    t0 = time.monotonic()
    last_session = None
    last_cnt = last_mrg = last_until = last_rplane = last_glob3 = None
    last_closure = None                 # (time observed, switches closed in that poll)
    rule_by_input = {}                  # (node, input) -> [coil key] fired by board rule
    coil_count = coilmap.NODES * coilmap.COIL_N

    def emit(kind, what, a1, a2, detail, *, correlate=False):
        after, after_ms = "", ""
        if correlate and closures:
            detail += "; same poll as %s (order unknown)" % closures
        elif correlate and last_closure:
            prior_time, after = last_closure
            after_ms = int((observed - prior_time) * 1000)
        line = "%9.3f  %-11s %-34s %s" % (observed - t0, kind, what, detail)
        if after:
            line += "   <- %s, observed %d ms earlier" % (after, after_ms)
        print(line, flush=True)
        if out:
            out.writerow(["%.3f" % (observed - t0), kind, what, a1, a2, detail, after, after_ms])
            fh.flush()

    try:
        while True:
            data = led.read()
            sw = swb.read()
            observed = time.monotonic()
            led_ready = coilmap.has_magic(data) and len(data) >= coilmap.PADLED_READ
            session = led.generation, swb.generation
            if session != last_session or not led_ready:
                last_cnt = last_mrg = last_until = last_rplane = last_glob3 = None
                last_closure = None
                rule_by_input = {}
                last_session = session

            edges = []
            if (sw and len(sw) >= padsw.OFF_MRG + padsw.MAX_ID
                    and struct.unpack_from("<I", sw, padsw.OFF_MAGIC)[0] == padsw.MAGIC):
                mrg = sw[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
                if last_mrg is not None and mrg != last_mrg:
                    edges = [(sid, bool(new)) for sid, (old, new) in enumerate(zip(last_mrg, mrg))
                             if bool(old) != bool(new)]
                last_mrg = mrg
            else:
                last_mrg = last_closure = None
            closures = ", ".join("%d %s" % (sid, sw_name(sid)) for sid, on in edges if on)

            if led_ready:
                cnt = data[coilmap.COIL_OFF:coilmap.COIL_OFF + coil_count]
                version = struct.unpack_from("<I", data, 4)[0]
                full = version >= 5 and len(data) >= coilmap.DRIVE_READ
                until = (struct.unpack_from("<%dI" % coil_count, data,
                                            coilmap.DRIVE_UNTIL_OFF) if full else None)
                glob3 = struct.unpack_from("<3I", data, coilmap.DRIVE_FIRES_OFF) if full else None
                rplane = (data[coilmap.RULE_PWR_OFF:coilmap.RULE_IN_OFF + coil_count]
                          if version >= 7 and len(data) >= coilmap.RULE_READ else None)
                if rplane != last_rplane:
                    rule_by_input = rules(data) if rplane is not None else {}
                if last_cnt is not None:
                    counted = False
                    for i in range(coil_count):
                        key = divmod(i, coilmap.COIL_N)
                        n = (cnt[i] - last_cnt[i]) & 0xFF
                        counted = counted or n > 0
                        drive_changed = (until is not None and last_until is not None
                                         and until[i] != last_until[i])
                        cleared = drive_changed and not until[i]
                        # The shim publishes the counter before the drive state.
                        # On these nodes the counter also excludes startup config.
                        drive_only = drive_changed and key[0] not in (8, 9)
                        if not (n or drive_only or cleared) or not coil_wanted(key):
                            continue
                        mark = "COIL*" if key == shaker else "COIL"
                        if cleared:
                            mark += " off"
                            detail = "drive cleared (off or zero-power command)"
                        elif drive_changed:
                            pp, pms, hp, hms = drive(data, *key)
                            detail = "latest drive pulse %d/255 %d ms" % (pp, pms)
                            if hp:
                                detail += ", hold %d/255 %d ms" % (hp, hms)
                        else:
                            detail = "fire counter advanced"
                        if n > 1:
                            detail += " (x%d)" % n
                        emit(mark, coil_name(key), key[0], key[1], detail, correlate=True)
                    # a coil's RULE changing (cmd 41): how motors, held coils
                    # and the short "fire by rule" are set up
                    if rplane is not None and last_rplane is not None and rplane != last_rplane:
                        nn = coil_count
                        for i in range(nn):
                            if rplane[i] == last_rplane[i] and rplane[nn + i] == last_rplane[nn + i]:
                                continue
                            key = divmod(i, coilmap.COIL_N)
                            if not coil_wanted(key):
                                continue
                            raw = rplane[nn + i]
                            inp = ("input %d" % (raw & 0x3F)) if raw & 0x40 else "no input"
                            emit("RULE", coil_name(key), key[0], key[1],
                                 "rule set: power %d, %s" % (rplane[i], inp))
                    # the SHORT cmd 40 (fire a coil by its rule) is counted per
                    # coil only on nodes 8/9; elsewhere only this global total moves
                    if not wanted and not counted and glob3 is not None and last_glob3 is not None:
                        short_fires = (glob3[2] - last_glob3[2]) & 0xFFFFFFFF
                        if short_fires:
                            emit("COIL ?", "short fire-by-rule, address unknown", "", "",
                                 "%d observed" % short_fires, correlate=True)
                last_cnt, last_until, last_rplane, last_glob3 = cnt, until, rplane, glob3
            for sid, on in edges:
                name = sw_name(sid)
                if not a.no_switches:
                    emit("SW on" if on else "SW off", name, sid, "", "")
                row = switches.get(sid)
                if on and row:
                    for key in rule_by_input.get((row["node"], row["bit"]), ()):
                        if coil_wanted(key):
                            emit("COIL rule", coil_name(key), key[0], key[1],
                                 "inferred from switch %d %s" % (sid, name))
            if closures:
                last_closure = observed, closures
            time.sleep(a.poll / 1000.0)
    except KeyboardInterrupt:
        print("\ncoilspy: stopped")
    finally:
        led.close()
        swb.close()
        if fh is not None:
            fh.close()


if __name__ == "__main__":
    main()
