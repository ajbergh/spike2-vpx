"""Solve a table's cabinet view so that:
  1. nothing below the apron shows (lockdown bar inner edge, or apron front, just off the bottom),
  2. the highest toy at the back sits TOP_MARGIN_PX inside the top edge,
  3. the cabinet walls meet the left/right screen edges,
  4. the glass slopes (higher at the back), aiming for ~12-14% sideways stretch.

usage: python fit.py "<table folder or .vpx or name>" [--write] [--json out.json]
Per-table corrections live in corrections.json (see the doc).
"""
import argparse, json, math, re, subprocess, sys
from pathlib import Path

import numpy as np

import config as C
import geometry as G
import predictor as P

HERE = Path(__file__).parent
RAILS = re.compile(r"(?i)(side_?rails?|siderail|lockdown|cabinet_?wall|cab_?rail)")
LOCKDOWN = re.compile(r"(?i)lockdown")
EDGE_PX = 40            # the edge report lists parts landing this close to the top/bottom


def find_vpx(arg):
    p = Path(arg)
    if p.suffix.lower() == ".vpx" and p.exists():
        return p
    if not p.is_absolute():
        hits = [d for d in Path(C.TABLES).iterdir() if d.is_dir() and arg.lower() in d.name.lower()]
        if len(hits) != 1:
            raise SystemExit(f"'{arg}' matches {len(hits)} table folders: " + ", ".join(h.name for h in hits[:10]))
        p = hits[0]
    vpxs = sorted(p.glob("*.vpx"))
    if len(vpxs) != 1:
        raise SystemExit(f"expected one .vpx in {p}, found {len(vpxs)}")
    return vpxs[0]


def slug(vpx):
    return re.sub(r"[^A-Za-z0-9]+", "", vpx.parent.name.split("(")[0]) or "table"


def _dims_text(vpx):
    return subprocess.run([C.VPXTOOL, "gamedata", "show", str(vpx)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def readable_copy(vpx, work):
    """vpxtool refuses some files VPX loads fine (e.g. 'Malformed MiniFAT'). Then let VPX itself rewrite the
    table (vpx -> pack -> vpx) into work/clean and read geometry from that. The real .vpx is never touched."""
    if '"bottom"' in _dims_text(vpx):
        return vpx
    clean = work / "clean"
    out = clean / (vpx.stem + "_clean.vpx")
    if out.exists() and out.stat().st_mtime >= vpx.stat().st_mtime:
        return out
    clean.mkdir(parents=True, exist_ok=True)
    pack = clean / "pack.vpz"
    for src, dst in ((vpx, pack), (pack, out)):
        subprocess.run([C.VPX_EXE, "-Convert", str(src), str(dst)], cwd=str(Path(C.VPX_EXE).parent), check=True)
    pack.unlink(missing_ok=True)
    for f in clean.glob("*.ini"):
        f.unlink()
    if '"bottom"' not in _dims_text(out):
        raise SystemExit(f"vpxtool cannot read {vpx.name}, even after VPX rewrote it")
    return out


def table_dims(vpx):
    out = _dims_text(vpx)
    d = {}
    for k in ("left", "top", "right", "bottom"):
        m = re.search(rf'^\s*"{k}":\s*([-\d.]+)', out, re.M)
        d[k] = float(m.group(1))
    return P.Table(d["left"], d["top"], d["right"], d["bottom"])


def export(vpx, work):
    gdir = work / "gltf"
    gl = list(gdir.glob("*.gltf"))
    if not gl or gl[0].stat().st_mtime < vpx.stat().st_mtime:
        subprocess.run([C.VPXTOOL, "export", "gltf", "--format", "gltf", "--units", "vpu", "-o", str(gdir), str(vpx)],
                       check=True, capture_output=True)
        gl = list(gdir.glob("*.gltf"))
    return gl[0]


VR_COLLECTION = re.compile(r"(?i)(^|[^a-z])vr|^vr")
TARGET_SKIP_TYPES = {"Flasher", "Light", "TextBox", "Timer", "Trigger", "Decal"}


def table_meta(src, work):
    """Item types and the items a table hides in play, from vpxtool's JSON extract (no media, ~1 s).
    VR cabinets/rooms are hidden by the script in cabinet mode but are in the geometry export: their
    parts must not become targets (Venom's VR coin door became the 'lockdown' -> 55 px black gap)."""
    meta = work / "meta"
    stamp = meta / "collections.json"
    if not stamp.exists() or stamp.stat().st_mtime < src.stat().st_mtime:
        subprocess.run([C.VPXTOOL, "extract", "-f", "--no-media", "-o", str(meta), "--only", "collections.json",
                        "--only", "gameitems/*.json", str(src)], check=True, capture_output=True)
    types = {}
    for f in (meta / "gameitems").glob("*.json"):
        t, _, name = f.stem.partition(".")
        types[name] = t
    hidden_cols, hidden = [], set()
    if stamp.exists():
        for col in json.loads(stamp.read_text(encoding="utf-8")):
            if VR_COLLECTION.search(col.get("name", "")):
                hidden_cols.append(col["name"])
                hidden.update(col.get("items", []))
    return types, hidden, hidden_cols


def item_of(node, types):
    """glTF node name -> table item name (nodes are the item name plus a suffix: Top, Side, _insert...)."""
    if node in types:
        return node
    return max((i for i in types if node.startswith(i)), key=len, default=node)


def cabinet():
    return P.Cabinet(C.SCREEN_W_CM, C.SCREEN_H_CM, C.SCREEN_INCLINATION, C.EYE, C.RES_LONG, C.RES_SHORT)


class Targets:
    pass


def find_targets(parts, tab, corr):
    W, L = tab.right - tab.left, tab.bottom - tab.top
    cx0, cx1 = tab.left + 0.3 * W, tab.left + 0.7 * W
    ign = corr.get("ignore", [])
    surf, names = G.surface(parts, cell=8.0, ignore=ign, include=corr.get("include", []))
    x, y, zt, zl = surf[:, 0], surf[:, 1], surf[:, 2], surf[:, 3]
    pid = surf[:, 4].astype(int)
    # Side walls are found by shape, not name: a part with raised points along a side edge
    # (within 6 VPU of the playfield edge, or outside it) over more than half the table's length.
    # Names lie (Hot Wheels' 'HW37_TopRail' is a bar across the back). Of such a part only its
    # side-edge points count as wall, so a big baked mesh that also holds the apron isn't lost.
    # Parts named as side rails / lockdown count whole (the lockdown often lives in the rail mesh).
    sidezone = (x <= tab.left + 6) | (x >= tab.right - 6)
    raised_side = sidezone & (zt > 30) & (y >= tab.top) & (y <= tab.bottom)
    wall_part = np.zeros(len(names), bool)
    for i in np.unique(pid[raised_side]):
        rows = np.unique(np.floor(y[raised_side & (pid == i)] / 8))
        wall_part[i] = len(rows) * 8 > 0.5 * L
    named = np.array([bool(RAILS.search(n)) for n in names])
    rail = (wall_part[pid] & sidezone) | named[pid]
    t_wall_parts = [names[i] for i in np.flatnonzero(wall_part | named)]
    inside = (x >= tab.left - 2) & (x <= tab.right + 2) & (y >= tab.top - 60) & (y <= tab.bottom + 2) & ~rail
    t = Targets()
    t.wall_parts = t_wall_parts

    # --- bottom: anything in the centre band that is in front of the playing area and raised
    # (a lockdown bar, or a bar/cabinet front beyond the table bottom) must be off screen.
    centre = (x >= cx0) & (x <= cx1)
    front = centre & (zt > 20) & (rail | (y > tab.bottom + 2)) & (y > tab.bottom - 0.08 * L)
    # a front bar/lip in front of the real apron is a lockdown bar too (Venom: Wall093, 11 VPU in front
    # of pApron, full width, z 50: as the 'apron' it left its pink top and wood face on screen)
    named_apron = np.array([bool(re.search(r"(?i)apron", n)) for n in names])
    ap = inside & centre & named_apron[pid] & (y > tab.bottom - 0.2 * L)
    t.apron_front_y = float(y[ap].max()) if ap.any() else None
    front_y0 = tab.bottom + 2           # bar points count from here forward
    # only when no lockdown bar was found, and only a shallow lip: X-Men's 'UXApronStud' is not the
    # apron's front, and treating everything in front of it as a bar cut a quarter off the apron cards
    if ap.any() and not front.any():
        lip = centre & (zt > 20) & (y > t.apron_front_y + 2) & (y > tab.bottom - 0.08 * L)
        if (lip.any() and (x[lip].max() - x[lip].min()) > 0.5 * (cx1 - cx0)
                and y[lip].max() - y[lip].min() < 40):
            front |= lip
            front_y0 = t.apron_front_y - 4
    if "bottom_point" in corr:
        t.bottom_mode, t.bottom_pts = "explicit", np.array([corr["bottom_point"]], float)
    elif front.any():
        # every raised point of the bar: the one highest on screen must sit just below the bottom edge
        t.bottom_mode = "lockdown"
        t.bottom_pts = np.c_[x[front], y[front], zt[front]]
        t.bottom_parts = sorted({names[i] for i in pid[front]})
        # the merged surface keeps one point per 8 VPU cell, so where a bar meets a taller apron the
        # bar's back edge is lost (Venom: 3 px of it stayed). Add the bar parts' own points.
        # Only the part of the bar in front of the apron: Wall093 also runs under the apron, and pushing
        # that off took half the apron with it.
        raw = dict(parts)
        # A part lying wholly in the front 8% of the table is a bar: all of it goes off (X-Men's
        # UXLockbar runs y 2340-2495 on a table ending at 2400, and its inner 60 VPU showed as a grey
        # bar). A part reaching in from further back (the apron's bezel) only from front_y0 on.
        def bar_zone(p):
            y_from = tab.bottom - 0.08 * L if p[:, 1].min() > tab.bottom - 0.08 * L else front_y0
            return p[(p[:, 0] >= cx0) & (p[:, 0] <= cx1) & (p[:, 2] > 20) & (p[:, 1] > y_from)]
        extra = [bar_zone(raw[n]) for n in t.bottom_parts if n in raw and not RAILS.search(n)]
        if extra:
            t.bottom_pts = np.vstack([t.bottom_pts] + extra)
    else:
        # apron: two estimates of its front edge, the further forward wins
        band = inside & centre & (y > tab.bottom - 0.2 * L)
        ys = np.unique(np.round(y[band] / 8) * 8)
        rows, med = [], []
        for yy in ys:
            row = band & (np.abs(y - yy) < 4)
            if not row.any():
                continue
            rows.append((yy, float(np.max(zt[row]))))
            if np.median(zt[row]) > 15:
                med.append(yy)
        zmax = max(z for _, z in rows) if rows else 0
        tall = [yy for yy, z in rows if z > 0.6 * zmax]
        yf = max(max(tall, default=tab.bottom), max(med, default=tab.bottom))
        m = band & (y >= yf - 8)
        t.bottom_mode = "apron"
        # the lowest-on-screen point of the apron front: its front face bottom
        t.bottom_pts = np.c_[x[m], y[m], zl[m]]
        t.bottom_parts = sorted({names[i] for i in pid[m]})
    if t.bottom_mode == "explicit":
        t.bottom_parts = []
    t.bottom_mode_desc = t.bottom_mode

    # --- top: highest visible thing at the back. A row at one height across the table is a back wall.
    # nothing flush against the side walls is a toy (X-Men: Wall036, backboard side trim 6 VPU thick)
    flush = (x <= tab.left + 12) | (x >= tab.right - 12)
    back = inside & (y < tab.top + 0.5 * L) & (zt > 5) & ~flush
    keep = back.copy()
    for yy in np.unique(np.round(y[back] / 8) * 8):
        row = back & (np.abs(y - yy) < 4)
        if row.sum() < 10:
            continue
        span = x[row].max() - x[row].min()
        zr = zt[row]
        flat = np.abs(zr - zr.max()) < 6
        if span > 0.8 * W and flat.mean() > 0.6:
            keep &= ~(row & (zt > zr.max() - 6))
    # Caps and bars at the back, found per part: wide, shallow front-to-back, one height, high up.
    # The row test above misses stacked caps of different heights (Venom: Wall060 at z 348 on top of
    # Wall061 at z 338). A cap is never a toy, and it must end up off the top of the screen.
    caps, capm = [], np.zeros(len(x), bool)
    zhi = np.percentile(zt[back], 99) if back.any() else 0
    for i in np.unique(pid[back]):
        m = back & (pid == i)
        if m.sum() < 5:
            continue
        span = x[m].max() - x[m].min()
        zr = np.percentile(zt[m], 90) - np.percentile(zt[m], 10)
        yext = y[m].max() - y[m].min()
        # it must really run across: a side-walls mesh holding both sides spans the width with nothing
        # between (The Beatles' Primitive001). Stepped trims are fine (The Beatles' Primitive33: 320/342).
        cols = np.unique(np.floor(x[m] / 8))
        cover = len(cols) * 8 / max(span, 1)
        if (span > 0.6 * W and cover > 0.7 and zr < 30 and yext < 0.15 * L
                and np.median(zt[m]) > 0.5 * zhi):
            caps.append(names[i])
            # only the cap itself, at its own height: low outliers of the same mesh further forward
            # (X-Men's UXSeams runs down to z 46) would otherwise drag the whole view in
            capm |= m & (zt >= np.median(zt[m]) - 12)
            keep &= ~m
    keep &= ~capm
    t.caps = caps
    t.cap_pts = np.c_[x[capm], y[capm], zt[capm]]
    t.top_pts = np.c_[x[keep], y[keep], zt[keep]]

    # --- sides: INNER edge of the wall rim's top cap, all along the table. Rim caps often render
    # near-black, so the cap itself must be off screen or it shows as black bars; the lit wall face
    # inside it then meets the screen edge.
    edge = []
    if rail.any():
        mid = 0.5 * (tab.left + tab.right)
        for side in (x < mid, x >= mid):
            rs = rail & sidezone & side & (y >= tab.top) & (y <= tab.bottom)
            for yy in np.unique(np.floor(y[rs] / 8)):
                row = rs & (np.floor(y / 8) == yy)
                cap = row & (zt > zt[row].max() - 10)
                i = np.flatnonzero(cap)
                j = i[np.argmax(np.abs(x[i] - mid) * -1)]      # innermost cap point
                edge.append((x[j], y[j], zt[j]))
    if edge:
        t.side_pts = np.array(edge)
        t.side_mode = "rails"
    else:
        m = inside & (np.abs(x - tab.left) < 10) | inside & (np.abs(x - tab.right) < 10)
        t.side_pts = np.c_[x[m], y[m], zt[m]]
        t.side_mode = "playfield-edge"
    # wall height at the back, for the glass top
    rb = rail & (y < tab.top + 0.15 * L)
    t.wall_back_z = float(np.percentile(zt[rb], 95)) if rb.any() else float(np.percentile(zt[back], 98))
    rf = rail & (y > tab.bottom - 0.25 * L) & (y < tab.bottom)
    t.wall_front_z = float(np.percentile(zt[rf], 95)) if rf.any() else t.wall_back_z
    t.surface_n = len(surf)
    return t


def _hull_yz(pts):
    """Convex hull of (y, z) points. In the cabinet frame screen v is independent of x,
    so the extreme screen rows of a point set are hull vertices."""
    if len(pts) <= 4:
        return pts
    yz = np.unique(np.round(pts[:, 1:3], 4), axis=0)
    if len(yz) <= 3:
        return pts[:len(yz)]
    ordered = sorted(map(tuple, yz))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = np.array(lower[:-1] + upper[:-1], dtype=float)
    return np.c_[np.zeros(len(hull)), hull]


def place(tab, cab, v, bottom_pts, bottom_mode, top_pts, top_margin, bottom_px):
    """For a given zoom (scale_y) and glass, solve vofs so the bottom target sits at the bottom;
    return (view, top_v) where top_v is the screen row of the highest toy."""
    H = cab.res_long

    def bottom_v(vofs):
        vv = P.project(tab, cab, P.View(1.0, v.scale_y, vofs, 0, v.window_top, v.window_bot), bottom_pts)[:, 1]
        return vv.min() if bottom_mode == "lockdown" else vv.max()

    target = H + bottom_px
    # Screen v moves linearly with vofs, so two samples solve it directly instead of 60 bisections.
    b0, b1 = bottom_v(0.0), bottom_v(1.0)
    vofs = 0.0 if abs(b1 - b0) < 1e-12 else (target - b0) / (b1 - b0)
    vw = P.View(1.0, v.scale_y, vofs, 0, v.window_top, v.window_bot)
    top_v = P.project(tab, cab, vw, top_pts)[:, 1].min()
    return vw, top_v


def solve(tab, cab, t, corr):
    top_margin = corr.get("top_margin_px", C.TOP_MARGIN_PX)
    bottom_px = C.BOTTOM_OVERSHOOT_PX + corr.get("bottom_push_px", 0)
    wtop = corr.get("window_top", t.wall_back_z)
    target_stretch = corr.get("stretch", 0.13)
    top_pts = _hull_yz(t.top_pts)
    bottom_pts = _hull_yz(t.bottom_pts)

    def solve_zoom(wbot):
        lo, hi = 0.5, 2.5
        for _ in range(40):
            sy = 0.5 * (lo + hi)
            vw, top_v = place(tab, cab, P.View(1, sy, 0, 0, wtop, wbot), bottom_pts, t.bottom_mode,
                              top_pts, top_margin, bottom_px)
            if top_v < top_margin:      # toy off the top -> zoom out
                hi = sy
            else:
                lo = sy
        sy = 0.5 * (lo + hi)
        vw, top_v = place(tab, cab, P.View(1, sy, 0, 0, wtop, wbot), bottom_pts, t.bottom_mode,
                          top_pts, top_margin, bottom_px)
        # Leave any trim that shares the frame with the highest toy. Zooming past
        # this solution to hide a cap would also crop the playable geometry.
        return vw, top_v

    def width_scale(vw):
        # screen u is linear in scale_x. Rails: every visible point of the rim's inner edge must reach
        # the screen edge (the innermost one sets it). Playfield edge: the widest visible point sets it.
        uv = P.project(tab, cab, vw, t.side_pts)
        vis = (uv[:, 1] >= 0) & (uv[:, 1] <= cab.res_long)
        if not vis.any():
            vis[:] = True
        d = np.abs(uv[vis, 0] - cab.res_short / 2)
        half = d.min() if t.side_mode == "rails" else d.max()
        return vw.scale_x * (cab.res_short / 2) / half * (1 + 1.0 / cab.res_short)  # +~1 px overlap

    best = None
    hi_bot = min(t.wall_front_z, 0.5 * wtop)
    for wbot in np.linspace(hi_bot, 0.0, 41):
        vw, top_v = solve_zoom(wbot)
        sx = width_scale(vw)
        stretch = sx / vw.scale_y - 1
        cand = (abs(stretch - target_stretch), wbot, vw, top_v, sx, stretch)
        if best is None or cand[0] < best[0]:
            best = cand
        if stretch <= target_stretch:   # lowering the front further only adds slope; stop here
            break
    _, wbot, vw, top_v, sx, stretch = best
    if t.side_mode == "playfield-edge":
        sx = min(max(sx, vw.scale_y * 0.92), vw.scale_y * 1.13)
    sx *= corr.get("wider", 1.0)
    view = P.View(float(sx), float(vw.scale_y), float(vw.vofs), 0.0, float(wtop), float(wbot))
    return view, {"top_v": float(top_v), "stretch": float(sx / vw.scale_y - 1)}


def playfield_points(parts, tab, ignored=()):
    """Points inside the playfield, excluding the lockdown and explicitly ignored scenery."""
    ignored = [re.compile(name, re.I) for name in ignored]
    selected = [np.array([[x, y, 0.] for x in (tab.left, tab.right) for y in (tab.top, tab.bottom)])]
    for name, points in parts:
        if LOCKDOWN.search(name) or any(pattern.search(name) for pattern in ignored):
            continue
        x, y, z = points.T
        inside = (x >= tab.left) & (x <= tab.right) & (y >= tab.top) & (y <= tab.bottom) & (z >= -2)
        selected.append(points[inside])
    return np.vstack(selected)


def fit_playfield(tab, cab, original, points):
    """Fit uniformly, then enlarge the axis with more room while keeping every point in frame."""
    screen = np.array([cab.res_short, cab.res_long], dtype=float)
    margin = 2
    min_scale, max_scale = 0.5, 1.5

    def largest_fit(candidate, lo, hi, best):
        if fit := candidate(hi):
            return fit
        for _ in range(20):
            middle = (lo + hi) * 0.5
            if fit := candidate(middle):
                lo, best = middle, fit
            else:
                hi = middle
        return best

    def fit_glass(top, bottom):
        top, bottom = float(np.clip(top, 0, 926.35)), float(np.clip(bottom, 0, 926.35))

        def candidate(sx, sy):
            sx, sy = round(sx, 6), round(sy, 6)
            view = P.View(sx, sy, window_top=top, window_bot=bottom)
            matrix = P.matrices(tab, cab, view)
            if np.any(points @ matrix[:3, 3] + matrix[3, 3] <= 0):
                return None
            pixels = P.project(tab, cab, view, points)
            if not np.isfinite(pixels).all():
                return None
            low, high = pixels.min(axis=0), pixels.max(axis=0)
            if np.any(high - low > screen - 2 * margin):
                return None
            # Window offsets translate the projected image. Measure each axis in pixels
            # using a single projected point, then center the full playfield bounds.
            anchor = points[:1]
            dh = P.project(tab, cab, P.View(sx, sy, hofs=1, window_top=top, window_bot=bottom), anchor)[0]
            dv = P.project(tab, cab, P.View(sx, sy, vofs=1, window_top=top, window_bot=bottom), anchor)[0]
            axes = np.column_stack((dh - pixels[0], dv - pixels[0]))
            if abs(np.linalg.det(axes)) < 1e-8:
                return None
            hofs, vofs = np.linalg.solve(axes, (screen - low - high) * 0.5)
            # VPX stores these offsets to six decimals. Validate the same rounded values it will read.
            view = P.View(sx, sy,
                          round(float(np.clip(vofs, -20, 50)), 6),
                          round(float(np.clip(hofs, -30, 30)), 6),
                          round(top, 6), round(bottom, 6))
            framed = P.project(tab, cab, view, points)
            low, high = framed.min(axis=0), framed.max(axis=0)
            if not np.isfinite(framed).all() or np.any(low < margin - 0.5) or np.any(high > screen - margin + 0.5):
                return None
            return view, low, high

        start = candidate(min_scale, min_scale)
        if start is None:
            return None
        uniform = largest_fit(lambda scale: candidate(scale, scale), min_scale, max_scale, start)
        view, low, high = uniform
        span = high - low
        axis = int(np.argmin(span / screen))
        if screen[axis] - span[axis] <= 2 * margin + 1:
            return uniform, uniform

        def stretched(scale):
            fit = candidate(scale, view.scale_y) if axis == 0 else candidate(view.scale_x, scale)
            if fit is not None and fit[2][axis] - fit[1][axis] >= span[axis]:
                return fit
            return None

        filled = largest_fit(stretched, view.scale_x, max_scale, uniform)
        return uniform, filled

    length = tab.bottom - tab.top
    cabinet_rise = max(0.0, length * math.tan(math.radians(cab.inclination)))
    heights = ((original.window_top, original.window_bot), (original.window_top, 0.0),
               (cabinet_rise, 0.0), (0.0, 0.0))
    best, best_gap = None, math.inf
    for top, bottom in dict.fromkeys(heights):
        if fit := fit_glass(top, bottom):
            _, (_, low, high) = fit
            unused = screen - (high - low)
            if np.all(unused <= 2 * margin + 1):
                return fit
            gap = float(np.max(unused / screen))
            if gap < best_gap:
                best, best_gap = fit, gap
    return best


def playfield_only_targets(points, tab):
    """Reporting targets when rails, a lockdown bar, or a back wall could not be identified."""
    t = Targets()
    t.top_pts = points
    t.side_pts = points
    t.bottom_pts = np.array([[x, tab.bottom, 0.] for x in (tab.left, tab.right)])
    t.wall_back_z = t.wall_front_z = 0.0
    t.apron_front_y = None
    t.bottom_mode = t.side_mode = "playfield"
    t.bottom_parts, t.wall_parts, t.caps = [], [], []
    return t


def load_corrections(key):
    f = HERE / "corrections.json"
    if not f.exists():
        return {}
    allc = json.loads(f.read_text(encoding="utf-8"))
    for k, v in allc.items():
        if not k.startswith("_") and k.lower() in key.lower():
            return v
    return {}


def parts_name_at(parts, pt):
    """Name of the part with a point nearest pt (for the report)."""
    best, bd = None, 1e18
    for n, p in parts:
        if len(p):
            d = np.min(np.sum((p - pt) ** 2, axis=1))
            if d < bd:
                best, bd = n, d
    return best


def edge_report(tab, cab, view, parts, types, t):
    """Every visible part that lands within EDGE_PX of the top or bottom edge, with where and how wide.
    This is what the cabinet will show at its edges; read it next to the screenshot."""
    H, Wd = cab.res_long, cab.res_short
    by_bottom = set(t.bottom_parts)
    yfront = t.bottom_pts[:, 1].max() if len(t.bottom_pts) else tab.bottom
    rep = {"top": [], "bottom": []}
    for name, p in parts:
        if len(p) == 0 or p[:, 2].max() <= 5:        # flat on the playfield: inserts, the playfield itself
            continue
        uv = P.project(tab, cab, view, p)
        on = (uv[:, 0] >= 0) & (uv[:, 0] < Wd) & (uv[:, 1] >= 0) & (uv[:, 1] < H)
        for edge, zone in (("top", on & (uv[:, 1] < EDGE_PX)), ("bottom", on & (uv[:, 1] >= H - EDGE_PX))):
            if not zone.any():
                continue
            u = uv[zone, 0]
            rep[edge].append({
                "part": name, "type": types.get(item_of(name, types), "?"),
                "rows": [int(uv[zone, 1].min()), int(uv[zone, 1].max())],
                "width_pct": round(100 * (u.max() - u.min()) / Wd),
                "cap": name in t.caps, "bottom_target": name in by_bottom,
                "in_front_of_bottom": bool(edge == "bottom" and (p[zone][:, 1] > yfront + 2).any()),
            })
    for k in rep:
        rep[k].sort(key=lambda r: -r["width_pct"])
    return rep


def run(arg):
    vpx = find_vpx(arg)
    work = Path(C.WORK) / slug(vpx)
    work.mkdir(parents=True, exist_ok=True)
    src = readable_copy(vpx, work)          # usually the .vpx itself
    tab = table_dims(src)
    corr = load_corrections(vpx.parent.name)
    types, hidden, hidden_cols = table_meta(src, work)
    include = corr.get("include", [])
    loaded = G.load_gltf(export(src, work),
                         skip=lambda name: item_of(name, types) in hidden or G.skipped(name, include))
    # what the cabinet can show: not hidden by the script (VR collections), not skipped by name
    visible = [(n, p) for n, p in loaded if item_of(n, types) not in hidden and not G.skipped(n, include)]
    # what may set a target: no flashers (flat images, transparent when unlit), lights, triggers...
    parts = [(n, p) for n, p in visible if types.get(item_of(n, types)) not in TARGET_SKIP_TYPES]
    if not parts:
        raise ValueError("No playable geometry was found in this table.")
    cab = cabinet()
    points = playfield_points(parts, tab, corr.get("ignore", []))
    if not len(points) or not np.isfinite(points).all():
        raise ValueError("The extracted playfield contains invalid coordinates.")
    targets_ok = True
    try:
        t = find_targets(parts, tab, corr)
    except (ValueError, IndexError, ZeroDivisionError, FloatingPointError):
        t = playfield_only_targets(points, tab)
        targets_ok = False
    if not len(t.bottom_pts) or not len(t.top_pts) or not len(getattr(t, "side_pts", [])):
        t = playfield_only_targets(points, tab)
        targets_ok = False
    glass_top = corr.get("window_top", t.wall_back_z)
    glass_bottom = min(t.wall_front_z, glass_top * 0.5)
    view, target_info = None, None
    if targets_ok:
        try:
            view, target_info = solve(tab, cab, t, corr)
        except (ValueError, IndexError, ZeroDivisionError, FloatingPointError):
            view, target_info = None, None
    if view is None:
        fit = fit_playfield(tab, cab, P.View(window_top=glass_top, window_bot=glass_bottom), points)
        if fit is None:
            raise ValueError("The extracted playfield could not fit within the cabinet view limits.")
        (uniform, _, _), (view, low, high) = fit
    # where things land, for the report
    uv_b = P.project(tab, cab, view, t.bottom_pts)[:, 1]
    edges = edge_report(tab, cab, view, visible, types, t)
    warnings, notices = [], []
    for r in edges["bottom"]:
        if r["in_front_of_bottom"] and r["width_pct"] >= 30 and not r["bottom_target"]:
            notices.append(f"bottom: {r['part']} ({r['type']}, {r['width_pct']}% wide) is in front of the bottom "
                            f"target and on screen at rows {r['rows']}")
    top_uv = P.project(tab, cab, view, t.top_pts)
    top_index = np.argmin(top_uv[:, 1])
    if target_info is not None:
        top_v = target_info["top_v"]
        stretch = target_info["stretch"]
        stretch_axis = "width" if stretch >= 0 else "length"
        screen = np.array([cab.res_short, cab.res_long])
        playfield_uv = P.project(tab, cab, view, points)
        unused = np.maximum(0.0, screen - (playfield_uv.max(axis=0) - playfield_uv.min(axis=0)))
        unused_px = unused.round(1).tolist()
    else:
        top_v = float(low[1])
        stretch = float(max(view.scale_x, view.scale_y) / uniform.scale_x - 1.0)
        stretch_axis = "width" if view.scale_x > uniform.scale_x else "length" if view.scale_y > uniform.scale_y else None
        unused_px = (np.array([cab.res_short, cab.res_long]) - (high - low)).round(1).tolist()
    res = {
        "vpx": str(vpx), "table": tab.__dict__, "corrections": corr,
        "screen_cm": [C.SCREEN_W_CM, C.SCREEN_H_CM],
        "hidden_collections": hidden_cols, "hidden_parts": len(loaded) - len(visible),
        "bottom_mode": t.bottom_mode, "bottom_parts": t.bottom_parts, "side_mode": t.side_mode,
        "wall_parts": t.wall_parts, "caps": t.caps,
        "top_point": t.top_pts[top_index].round(1).tolist(),
        "top_part": parts_name_at(parts, t.top_pts[top_index]),
        "wall_back_z": t.wall_back_z, "wall_front_z": t.wall_front_z,
        "view": view.__dict__, "ini": view.ini(), "top_v": top_v,
        "stretch_axis": stretch_axis, "stretch": stretch, "unused_px": unused_px,
        "bottom_v": float(uv_b.min() if t.bottom_mode == "lockdown" else uv_b.max()),
        "warnings": warnings, "notices": notices, "edges": edges,
    }
    (work / "fit.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    a = ap.parse_args()
    print(json.dumps(run(a.table), indent=2))
