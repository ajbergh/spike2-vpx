"""Load a table's visible geometry from a vpxtool glTF export (units: VPU).

Returns per-part point clouds in VPX table coordinates: x (right), y (down the table, towards
the player), z (up from the playfield). The glTF export is Y-up: gltf (x, y, z) = vpx (x, z, y).
"""
import json, re, struct
from pathlib import Path

import numpy as np

# Parts never part of the playfield view (VR rooms, cabinets, backglass, ball shadows...)
SKIP_NAME = re.compile(
    r"(?i)pincab|(^|[_\-\s.])(vr|room|cab(inet)?|backbox|backglass|bg_|b2s|floor|ceiling|wall_?room|"
    r"shadow|ballshadow|lightblock|blocker|bulb_?glow|reflect)")

# Not loaded at all: VPW-style lightmaps (LM_*) duplicate the baked BM_* geometry, and the
# desktop backglass/backbox meshes sit far behind the table.
SKIP_LOAD = re.compile(r"(?i)^(LM_|BG(dark|bright|bright_?fluo)?$|BG(Dark|Bright))")


def _reduce(p, cell=8.0):
    """Keep only the highest and lowest point in each cell."""
    if len(p) == 0:
        return p
    key = np.floor(p[:, 0] / cell).astype(np.int64) * 1_000_003 + np.floor(p[:, 1] / cell).astype(np.int64)
    o = np.lexsort((p[:, 2], key))
    k = key[o]
    first = np.r_[True, k[1:] != k[:-1]]
    last = np.r_[k[1:] != k[:-1], True]
    return np.vstack([p[o[first]], p[o[last]]])


_CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _trs(node):
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    t = node.get("translation", [0, 0, 0])
    r = node.get("rotation", [0, 0, 0, 1])
    s = node.get("scale", [1, 1, 1])
    x, y, z, w = r
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * np.array(s)
    M[:3, 3] = t
    return M


def _sample_triangles(tris, step=8.0):
    """Points inside large triangles for the 8 VPU surface grid.

    Samples triangle edges in 3D and a coarse grid in table X/Y (vpx x/y) instead of
    recursively subdividing triangles. Recursive subdivision exploded on long, skinny
    cabinet walls (a single 42x2255 VPU rail produced >500k redundant points), which made
    large tables exceed the Auto POV worker timeout. tris: (n, 3, 3) world vpx coords.
    """
    if len(tris) == 0:
        return np.zeros((0, 3))
    out = []
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    for u, v in ((a, b), (b, c), (c, a)):
        d = v - u
        length = np.linalg.norm(d, axis=1)
        counts = np.ceil(length / step).astype(np.int64) - 1
        for n in np.unique(counts[counts > 0]):
            m = counts == n
            t = np.arange(1, int(n) + 1, dtype=float) / (int(n) + 1)
            pts = u[m][:, None, :] + d[m][:, None, :] * t[None, :, None]
            out.append(pts.reshape(-1, 3))

    xy_area = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                           - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    max_edge_xy = np.maximum.reduce([
        np.linalg.norm((b - a)[:, :2], axis=1),
        np.linalg.norm((c - b)[:, :2], axis=1),
        np.linalg.norm((a - c)[:, :2], axis=1)])
    altitude = np.divide(2 * xy_area, max_edge_xy, out=np.zeros_like(xy_area), where=max_edge_xy > 0)
    for i in np.flatnonzero((altitude >= step * 0.49) & (xy_area > step * step * 0.25)):
        A, B, C = a[i], b[i], c[i]
        xmin, xmax = min(A[0], B[0], C[0]), max(A[0], B[0], C[0])
        ymin, ymax = min(A[1], B[1], C[1]), max(A[1], B[1], C[1])
        den = (B[0] - A[0]) * (C[1] - A[1]) - (B[1] - A[1]) * (C[0] - A[0])
        if abs(den) < 1e-9:
            continue
        xs = np.arange(np.ceil(xmin / step) * step, xmax + 1e-9, step)
        ys = np.arange(np.ceil(ymin / step) * step, ymax + 1e-9, step)
        if len(xs) == 0 or len(ys) == 0:
            continue
        count = len(xs) * len(ys)
        if count > 100_000:
            stride = max(1, int(np.sqrt(count / 100_000)) + 1)
            xs, ys = xs[::stride], ys[::stride]
        X, Y = np.meshgrid(xs, ys, indexing="ij")
        w1 = ((X - A[0]) * (C[1] - A[1]) - (Y - A[1]) * (C[0] - A[0])) / den
        w2 = ((B[0] - A[0]) * (Y - A[1]) - (B[1] - A[1]) * (X - A[0])) / den
        w0 = 1 - w1 - w2
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            continue
        z = w0[inside] * A[2] + w1[inside] * B[2] + w2[inside] * C[2]
        out.append(np.c_[X[inside], Y[inside], z])
    return np.vstack(out) if out else np.zeros((0, 3))


def load_gltf(gltf_path, skip=None):
    """Load visible geometry. *skip(name)* marks parts that need no interior sampling
    (hidden VR collections, skipped names); their vertices are still loaded so counts
    and bounds stay available."""
    gltf_path = Path(gltf_path)
    g = json.loads(gltf_path.read_text(encoding="utf-8"))
    bufs = [np.fromfile(gltf_path.parent / b["uri"], dtype=np.uint8) for b in g["buffers"]]

    def accessor(i):
        a = g["accessors"][i]
        bv = g["bufferViews"][a["bufferView"]]
        dt = np.dtype(_CT[a["componentType"]])
        n = _NC[a["type"]]
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        stride = bv.get("byteStride", 0) or dt.itemsize * n
        raw = bufs[bv["buffer"]][off: off + stride * (a["count"] - 1) + dt.itemsize * n]
        arr = np.lib.stride_tricks.as_strided(raw.view(np.uint8), shape=(a["count"], dt.itemsize * n),
                                              strides=(stride, 1)).copy().view(dt).reshape(a["count"], n)
        return arr.astype(np.float64)

    parts = []

    def walk(ni, parent):
        node = g["nodes"][ni]
        M = parent @ _trs(node)
        vis = node.get("extensions", {}).get("KHR_node_visibility", {}).get("visible", True)
        if not vis:
            return
        name = node.get("name", f"node{ni}")
        if "mesh" in node and not SKIP_LOAD.search(name):
            pts = []
            sample = not (skip is not None and skip(name))
            for prim in g["meshes"][node["mesh"]]["primitives"]:
                p = accessor(prim["attributes"]["POSITION"])
                world = (np.c_[p, np.ones(len(p))] @ M.T)[:, :3]
                # gltf (x, up, tableY) -> vpx (x, tableY, up)
                vpx = np.c_[world[:, 0], world[:, 2], world[:, 1]]
                pts.append(vpx)
                if sample and "indices" in prim and prim.get("mode", 4) == 4:
                    z = vpx[:, 2]
                    # Flat playfield inserts add no surface extrema; skip their huge grids.
                    if not (z.max() <= 5.0 and z.max() - z.min() <= 2.0):
                        tri = accessor(prim["indices"]).astype(np.int64).reshape(-1, 3)
                        tv = vpx[tri]
                        edges = np.maximum.reduce([
                            np.linalg.norm(tv[:, 1] - tv[:, 0], axis=1),
                            np.linalg.norm(tv[:, 2] - tv[:, 1], axis=1),
                            np.linalg.norm(tv[:, 0] - tv[:, 2], axis=1)])
                        big = tv[edges > 8.0]
                        if len(big):
                            pts.append(_sample_triangles(big))
            parts.append((name, _reduce(np.vstack(pts))))
        for c in node.get("children", []):
            walk(c, M)

    for root in g["scenes"][g.get("scene", 0)]["nodes"]:
        walk(root, np.eye(4))
    return parts


def skipped(name, include=()):
    """Skipped by name, unless the table's corrections say the part is really shown ("include")."""
    return bool(SKIP_NAME.search(name)) and not any(re.search(p, name, re.I) for p in include)


def surface(parts, cell=8.0, ignore=(), include=()):
    """Reduce to the top surface: highest point per cell (and lowest, for front faces).

    Returns structured array rows: x, y, ztop, zlow, part_index; plus list of part names kept.
    """
    ign = [re.compile(p, re.I) for p in ignore]
    keep = [(n, p) for n, p in parts if not skipped(n, include) and not any(r.search(n) for r in ign)]
    names = [n for n, _ in keep]
    allp = np.vstack([p for _, p in keep])
    idx = np.concatenate([np.full(len(p), i) for i, (_, p) in enumerate(keep)])
    cx = np.floor(allp[:, 0] / cell).astype(np.int64)
    cy = np.floor(allp[:, 1] / cell).astype(np.int64)
    key = cx * 1_000_003 + cy
    order = np.lexsort((-allp[:, 2], key))
    k = key[order]
    first = np.r_[True, k[1:] != k[:-1]]
    top = order[first]
    order2 = np.lexsort((allp[:, 2], key))
    k2 = key[order2]
    low = order2[np.r_[True, k2[1:] != k2[:-1]]]
    # top and low are aligned because both are sorted by key first
    out = np.c_[allp[top, 0], allp[top, 1], allp[top, 2], allp[low, 2], idx[top]]
    return out, names
