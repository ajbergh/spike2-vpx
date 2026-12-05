#!/usr/bin/env python3
"""coilspy.py - watch what the running SPIKE 2 game does, live: every switch
edge, every coil it fires, every lamp it lights, and which switch came just
before.

    python3 coilspy.py                    # switches + coils, while a game runs
    python3 coilspy.py --shaker           # only the shaker (+ the switches before it)
    python3 coilspy.py --coil SHAKER --coil "AUTO PLUNGER"
    python3 coilspy.py --leds             # also every lamp going on / off
    python3 coilspy.py --led SEATTLE --led "START BUTTON" --no-coils
    python3 coilspy.py --led Light007 --led-levels   # every colour / level change
    python3 coilspy.py --csv events.csv   # also write every event to a CSV

Run it INSIDE the WSL distribution the game runs in, while a game is up
(started by the app or by Play-Spike2Vpx.ps1):

    wsl -d SPIKE2-VPX -e python3 /mnt/c/<rig>/coilspy.py

It only READS the run's shared blocks (dump/padled and dump/padsw), so it is
safe beside a running table and changes nothing the game, VPX or DOF see.

WHAT IT CAN SEE
  * coil fire counters on nodes 8 and 9, and changes in the drive state on
    other nodes. Pulse and hold settings are shown when the drive update is
    observed with the fire. Multiple changes between polls can be combined or
    missed.
  * coils the BOARD fires by itself from a rule (flippers, slingshots, pop
    bumpers: the game sends nothing per hit, only the rule once). These are
    shown as "rule" when the switch the rule names closes; a rule being set or
    cleared is shown as RULE.
  * the SHORT "fire by rule" on a node other than 8/9: the shim keeps only a
    global total for it, so it shows as "COIL ?  node unknown".
  * switch edges as the GAME sees them (padsw mrg[]), with their names from
    the title's switch_list.txt.
  * LAMPS (with --leds / --led): the base level of every LED channel (padled
    val[]), grouped into lamps by the device table's names (an RGB insert's
    -R/-G/-B channels are one lamp), shown as on/off with its colour, or with
    --led-levels as every colour/level change. The game's one-shot PULSES
    (cmd a2, the fade layer: a flash over a range of LEDs that is laid OVER the
    base picture) are shown as "LED pulse". When the title has a VPX map
    (vpx/<title>.shadow.json or .vpxmap.json, or --map), each lamp also names
    the table light(s) it drives, e.g. "-> Light007".

Each coil and lamp line names the last switch that closed before it and how
long before (up to 5 s), which is usually the shot that caused it.

Options
  --dump DIR        the run's dump/ directory (default: the freshest padled found)
  --game TITLE      the title (default: dump/title, else the only one in tables/)
  --poll MS         poll interval in ms (default 2)
  --coil TEXT       only coils whose name contains TEXT (repeatable, any case)
  --shaker          same as --coil "SHAKER MOTOR" (or the unnamed cabinet shaker)
  --no-coils        do not print coils
  --no-switches     do not print switch edges (they still feed "after ...")
  --leds            print lamps (all of them - a lot during attract mode)
  --led TEXT        only lamps whose name, VPX light or map name contains TEXT
                    (repeatable, any case; turns lamps on by itself)
  --led-levels      print every colour / level change, not just on / off
  --led-min-ms MS   with --led-levels: at most one line per lamp per MS (default 100)
  --led-threshold N a channel above N counts as lit (default 16 of 255)
  --map FILE        the VPX map whose light names to show (default: by title)
  --csv FILE        append every printed event to FILE as CSV
"""
import argparse
import csv
import glob
import json
import mmap
import os
import re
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

# padled.h: val[PADLED_NODES][PADLED_IDX] at 20, the fade ring at 2076/2080
LED_VAL_OFF = 20
LED_IDX = 96
LED_N = coilmap.NODES * LED_IDX
FADE_HEAD_OFF = 2076
FADE_OFF = 2080
FADE_STRIDE = 12
FADE_RING = 96

#: a switch longer ago than this is not named as "before" a coil or lamp
AFTER_S = 5.0

_CHAN = re.compile(r"^(.*)-([RGB])$")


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


def _lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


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
    return coils, shaker, switches, dev


def load_leds(dev):
    """{(node, index): (lamp name, channel)} from the device table's LED rows.

    An RGB insert is three rows, NAME-R / NAME-G / NAME-B; a single-colour
    lamp is one row and gets channel "W"."""
    rows = coilmap.parse_rows(_lines(dev))
    leds = [r for r in rows if r.get("kind") == "led"]
    if not leds:
        return {}
    try:
        gn = coilmap.group_node_for(dev, dev_rows=rows)
    except Exception:                                   # noqa: BLE001
        gn = dict(coilmap.GROUP_NODE)
    out = {}
    for r in leds:
        node = gn.get(r["group"])
        if node is None or not 0 <= node < coilmap.NODES or not 0 <= r["index"] < LED_IDX:
            continue
        name = r["name"].strip()
        mo = _CHAN.match(name)
        out[(node, r["index"])] = (mo.group(1).strip(), mo.group(2)) if mo else (name, "W")
    return out


def find_map(title, given):
    """The VPX map for this title: the one given, else vpx/<title>.*.json."""
    if given:
        return given
    if not title:
        return None
    for suffix in (".shadow.json", ".vpxmap.json"):
        p = os.path.join(HERE, "vpx", title + suffix)
        if os.path.exists(p):
            return p
    return None


def load_map_lamps(path):
    """{(node, index): ["Light007 SEATTLE", ...]} from a VPX map's lamps."""
    out = {}
    if not path:
        return out
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
        base = m.get("base_map")
        if isinstance(base, str):
            with open(os.path.join(os.path.dirname(path), base), encoding="utf-8") as f:
                m = {**json.load(f), **m}
    except (OSError, ValueError):
        return out
    for light, v in (m.get("lamps") or {}).items():
        if light == "_" or not isinstance(v, dict):
            continue
        label = light + (" " + v["name"] if v.get("name") else "")
        for a in v.get("leds") or []:
            try:
                out.setdefault((int(a[0]), int(a[1])), []).append(label)
            except (TypeError, ValueError, IndexError):
                pass
    return out


# ---------------------------------------------------------------- reading --

class Block:
    """A shared file, mapped read-only, remapped when the run replaces it."""

    def __init__(self, path, size):
        self.path, self.size = path, size
        self.m = None
        self.ino = None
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
                self.m = None
                return None
        return self.m[:]

    def close(self):
        if self.m is not None:
            try:
                self.m.close()
            except Exception:                           # noqa: BLE001
                pass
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


def colour_name(r, g, b):
    """A rough name for an LED colour, to read a log without a colour chart."""
    hi, lo = max(r, g, b), min(r, g, b)
    if hi == 0:
        return "off"
    if hi - lo < hi * 0.25:
        return "white"
    if r >= g and r >= b:
        if g > 0.75 * r:
            return "yellow"
        if g > 0.3 * r:
            return "orange"
        return "magenta" if b > 0.5 * r else "red"
    if g >= r and g >= b:
        if r > 0.6 * g:
            return "yellow"
        return "cyan" if b > 0.6 * g else "green"
    if r > 0.6 * b:
        return "purple" if r < 0.9 * b else "magenta"
    return "cyan" if g > 0.6 * b else "blue"


# ------------------------------------------------------------------- main --

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dump")
    ap.add_argument("--game")
    ap.add_argument("--poll", type=float, default=2.0)
    ap.add_argument("--coil", action="append", default=[])
    ap.add_argument("--shaker", action="store_true")
    ap.add_argument("--no-coils", action="store_true")
    ap.add_argument("--no-switches", action="store_true")
    ap.add_argument("--leds", action="store_true")
    ap.add_argument("--led", action="append", default=[])
    ap.add_argument("--led-levels", action="store_true")
    ap.add_argument("--led-min-ms", type=float, default=100.0)
    ap.add_argument("--led-threshold", type=int, default=16)
    ap.add_argument("--map")
    ap.add_argument("--csv")
    a = ap.parse_args()

    dump = find_dump(a.dump)
    if not dump or not os.path.exists(os.path.join(dump, "padled")):
        sys.exit("coilspy: no running game found (no dump/padled). Start a game first, or pass --dump.")
    title = find_title(dump, a.game)
    coils, shaker, switches, dev = load_tables(dump, title)

    # ---- lamps: channels -> lamps, and the VPX lights each one drives
    show_leds = a.leds or bool(a.led)
    led_chan = load_leds(dev) if show_leds else {}
    map_path = find_map(title, a.map) if show_leds else None
    map_lamps = load_map_lamps(map_path)
    lamp_of = {}                        # (node, idx) -> lamp key
    lamp_ch = {}                        # lamp key -> {channel: (node, idx)}
    lamp_label = {}                     # lamp key -> printed name
    lamp_find = {}                      # lamp key -> lower-case text to filter on

    def add_lamp(addr, lname, ch):
        key = (addr[0], lname)
        lamp_of[addr] = key
        lamp_ch.setdefault(key, {})[ch] = addr

    for addr, (lname, ch) in led_chan.items():
        add_lamp(addr, lname, ch)

    def finish_lamp(key):
        addrs = sorted(lamp_ch[key].values())
        vpx = []
        for ad in addrs:
            for lb in map_lamps.get(ad, []):
                if lb not in vpx:
                    vpx.append(lb)
        where = "/".join("%d.%d" % ad for ad in addrs)
        label = "%s [%s]" % (key[1], where)
        if vpx:
            label += " -> " + ", ".join(vpx)
        lamp_label[key] = label
        lamp_find[key] = label.lower()

    for key in list(lamp_ch):
        finish_lamp(key)

    led_wanted_txt = [w.lower() for w in a.led]

    def lamp_wanted(key):
        if not led_wanted_txt:
            return True
        return any(w in lamp_find[key] for w in led_wanted_txt)

    def lamp_for(addr):
        """The lamp an LED channel belongs to; one of its own if the device
        table does not name it (it still lights, it just has no name)."""
        key = lamp_of.get(addr)
        if key is None:
            add_lamp(addr, "node %d led %d" % addr, "W")
            key = lamp_of[addr]
            finish_lamp(key)
        return key

    # ---- coils
    def coil_name(key):
        return coils.get(key, "node %d coil %d" % key)

    wanted = [w.lower() for w in a.coil]
    if a.shaker:
        wanted.append(coilmap.SHAKER.lower())

    def coil_wanted(key):
        if a.no_coils:
            return False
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
    if show_leds:
        print("coilspy: %d named lamps (%d LED channels); VPX light names: %s"
              % (len(lamp_ch), len(led_chan), map_path or "none (no map for this title, see --map)"))
        if led_wanted_txt:
            hits = [lamp_label[k] for k in lamp_ch if lamp_wanted(k)]
            print("coilspy: --led matches %d lamp(s)%s" % (len(hits), ":" if hits else
                  " - none by name yet; unnamed LEDs still match by 'node N led I'"))
            for h in hits[:20]:
                print("           " + h)
            if len(hits) > 20:
                print("           ... and %d more" % (len(hits) - 20))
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
    last_val = None
    last_fade = None
    last_sw = None                      # (t, id, name) of the last switch that CLOSED
    last_closure = None                 # (time observed, switches closed in that poll)
    rule_by_input = {}                  # (node, input) -> [coil key] fired by board rule
    lamp_lit = {}                       # lamp key -> lit?
    lamp_shown = {}                     # lamp key -> (r, g, b) last printed
    lamp_printed_at = {}                # lamp key -> monotonic time of the last line
    lamp_pending = set()                # --led-levels: changed, line still due

    def emit(kind, what, a1, a2, detail, *, correlate=False):
        observed = time.monotonic()
        now = observed - t0
        after, after_ms = "", ""
        if correlate and closures:
            detail += "; same poll as %s (order unknown)" % closures
        elif correlate and last_closure:
            prior_time, after = last_closure
            after_ms = int((observed - prior_time) * 1000)
        if (not correlate and (kind.startswith("COIL") or kind.startswith("LED")) and last_sw
                and observed - last_sw[0] <= AFTER_S and not after):
            after, after_ms = "%d %s" % (last_sw[1], last_sw[2]), int((observed - last_sw[0]) * 1000)
        line = "%9.3f  %-11s %-34s %s" % (now, kind, what, detail)
        if after:
            line += "   <- %s, %d ms before" % (after, after_ms)
        print(line, flush=True)
        if out:
            out.writerow(["%.3f" % now, kind, what, a1, a2, detail, after, after_ms])
            fh.flush()

    def lamp_rgb(key, val):
        ch = lamp_ch[key]
        if "W" in ch and len(ch) == 1:
            v = val[ch["W"][0] * LED_IDX + ch["W"][1]]
            return (v, v, v), True
        get = lambda c: val[ch[c][0] * LED_IDX + ch[c][1]] if c in ch else 0  # noqa: E731
        return (get("R"), get("G"), get("B")), False

    def lamp_text(rgb, mono):
        if mono:
            return "level %d" % rgb[0]
        return "#%02X%02X%02X %s" % (rgb[0], rgb[1], rgb[2], colour_name(*rgb))

    def lamp_line(key, val, force=False):
        rgb, mono = lamp_rgb(key, val)
        lit = max(rgb) > a.led_threshold
        was = lamp_lit.get(key, False)
        lamp_lit[key] = lit
        node, _ = key
        if lit != was:
            emit("LED on" if lit else "LED off", lamp_label[key], node, "",
                 lamp_text(rgb, mono) if lit else "")
        elif a.led_levels and lit and (force or rgb != lamp_shown.get(key)):
            emit("LED level", lamp_label[key], node, "", lamp_text(rgb, mono))
        else:
            return
        lamp_shown[key] = rgb
        lamp_printed_at[key] = time.monotonic()

    try:
        while True:
            data = led.read()
            sw = swb.read()
            observed = time.monotonic()
            led_ready = coilmap.has_magic(data) and len(data) >= coilmap.PADLED_READ
            session = led.generation, swb.generation
            if session != last_session or not led_ready:
                last_cnt = last_mrg = last_until = last_rplane = last_glob3 = None
                last_val = last_fade = last_closure = None
                rule_by_input = {}
                last_session = session

            edges = []
            closures = ""
            if sw and len(sw) >= padsw.OFF_MRG + padsw.MAX_ID:
                mrg = sw[padsw.OFF_MRG:padsw.OFF_MRG + padsw.MAX_ID]
                if last_mrg is not None and mrg != last_mrg:
                    edges = [(sid, bool(new)) for sid, (old, new) in enumerate(zip(last_mrg, mrg))
                             if bool(old) != bool(new)]
                    closures = ", ".join("%d %s" % (sid, sw_name(sid)) for sid, on in edges if on)
                last_mrg = mrg
            else:
                last_mrg = None
            if data and coilmap.has_magic(data) and len(data) >= coilmap.PADLED_READ:
                cnt = data[coilmap.COIL_OFF:coilmap.COIL_OFF + coilmap.NODES * coilmap.COIL_N]
                full = len(data) >= coilmap.DRIVE_READ
                until = (struct.unpack_from("<%dI" % (coilmap.NODES * coilmap.COIL_N), data,
                                            coilmap.DRIVE_UNTIL_OFF) if full else None)
                glob3 = struct.unpack_from("<3I", data, coilmap.DRIVE_FIRES_OFF) if full else None
                rplane = (data[coilmap.RULE_PWR_OFF:coilmap.RULE_IN_OFF + coilmap.NODES * coilmap.COIL_N]
                          if len(data) >= coilmap.RULE_READ else None)
                # the board's own rules (v7): which switch input fires which
                # coil.
                if rplane is not None and rplane != last_rplane:
                    rule_by_input = rules(data)
                if last_cnt is not None:
                    counted = False
                    for i in range(coilmap.NODES * coilmap.COIL_N):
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
                        nn = coilmap.NODES * coilmap.COIL_N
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
                    if (glob3 is not None and last_glob3 is not None and glob3[2] != last_glob3[2]
                            and not counted and not a.no_coils and not wanted):
                        short_fires = (glob3[2] - last_glob3[2]) & 0xFFFFFFFF
                        if short_fires:
                            emit("COIL ?", "short fire-by-rule, address unknown", "", "",
                                 "%d observed" % short_fires, correlate=True)
                last_cnt, last_until, last_rplane, last_glob3 = cnt, until, rplane, glob3

                # ---- lamps
                if show_leds:
                    val = data[LED_VAL_OFF:LED_VAL_OFF + LED_N]
                    if last_val is None:
                        # seed: what is lit right now, without a line each
                        for i in range(LED_N):
                            if val[i]:
                                lamp_for(divmod(i, LED_IDX))
                        for key in lamp_ch:
                            rgb, _ = lamp_rgb(key, val)
                            lamp_lit[key] = max(rgb) > a.led_threshold
                            lamp_shown[key] = rgb
                    elif val != last_val:
                        changed = set()
                        for i in range(LED_N):
                            if val[i] != last_val[i]:
                                changed.add(lamp_for(divmod(i, LED_IDX)))
                        nowm = time.monotonic()
                        for key in changed:
                            if not lamp_wanted(key):
                                continue
                            if (a.led_levels and nowm - lamp_printed_at.get(key, 0) < a.led_min_ms / 1000.0):
                                # too soon for another line: on/off still goes out
                                rgb, _ = lamp_rgb(key, val)
                                if (max(rgb) > a.led_threshold) == lamp_lit.get(key, False):
                                    lamp_pending.add(key)
                                    continue
                            lamp_pending.discard(key)
                            lamp_line(key, val)
                    if lamp_pending:
                        nowm = time.monotonic()
                        for key in [k for k in lamp_pending
                                    if nowm - lamp_printed_at.get(k, 0) >= a.led_min_ms / 1000.0]:
                            lamp_pending.discard(key)
                            lamp_line(key, val)
                    last_val = val

                    # the fade layer: one-shot pulses laid over a range of LEDs
                    if len(data) >= FADE_OFF + FADE_STRIDE * FADE_RING:
                        head = struct.unpack_from("<I", data, FADE_HEAD_OFF)[0]
                        if last_fade is not None and head != last_fade:
                            first = max(last_fade, head - FADE_RING) if head > last_fade else head
                            for k in range(first, head):
                                ms, node, start, end, frm, to, rise, fall = struct.unpack_from(
                                    "<I7B", data, FADE_OFF + FADE_STRIDE * (k % FADE_RING))
                                if node >= coilmap.NODES:
                                    continue
                                hit = [lamp_for((node, i)) for i in range(start, min(end, LED_IDX - 1) + 1)]
                                hit = list(dict.fromkeys(h for h in hit if lamp_wanted(h)))
                                if not hit:
                                    continue
                                names = ", ".join(lamp_label[h].split(" [")[0] for h in hit[:4])
                                if len(hit) > 4:
                                    names += " +%d" % (len(hit) - 4)
                                emit("LED pulse", "node %d led %d-%d" % (node, start, end), node, start,
                                     "%d -> %d (rise %d, fall %d): %s" % (frm, to, rise, fall, names))
                        last_fade = head
            for sid, on in edges:
                if on:
                    last_sw = (observed, sid, sw_name(sid))
                if not a.no_switches:
                    emit("SW on" if on else "SW off", sw_name(sid), sid, "", "")
                r = switches.get(sid)
                if on and r:
                    for key in rule_by_input.get((r["node"], r["bit"]), ()):
                        if coil_wanted(key):
                            emit("COIL rule", coil_name(key), key[0], key[1],
                                 "inferred from switch %d %s" % (sid, sw_name(sid)))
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
