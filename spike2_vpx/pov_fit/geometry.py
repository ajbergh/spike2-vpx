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


def _fill(tris, R, step=8.0, max_rounds=12):
    """Extra sample points inside large triangles, so big flat panels (a back wall cap, an apron)
    are seen everywhere, not just at their few corner vertices. tris: (n, 3, 3) local coords."""
    out = []
    scale = max(np.linalg.norm(R, axis=0).max(), 1e-9)
    for _ in range(max_rounds):
        if len(tris) == 0:
            break
        e = np.max(np.linalg.norm(tris - np.roll(tris, 1, axis=1), axis=2), axis=1) * scale
        big = tris[e > step]
        if len(big) == 0:
            break
        a, b, c = big[:, 0], big[:, 1], big[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        out += [ab, bc, ca]
        tris = np.concatenate([np.stack(s, 1) for s in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])
        if len(tris) > 4_000_000:   # safety valve
            break
    return np.vstack(out) if out else np.zeros((0, 3))


def load_gltf(gltf_path):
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
            for prim in g["meshes"][node["mesh"]]["primitives"]:
                p = accessor(prim["attributes"]["POSITION"])
                pts.append(p)
                if "indices" in prim and prim.get("mode", 4) == 4:
                    tri = accessor(prim["indices"]).astype(np.int64).reshape(-1, 3)
                    pts.append(_fill(p[tri], M[:3, :3]))
            p = np.vstack(pts)
            p = (np.c_[p, np.ones(len(p))] @ M.T)[:, :3]
            # gltf (x, up, tableY) -> vpx (x, tableY, up), reduced to the highest/lowest point per cell
            parts.append((name, _reduce(np.c_[p[:, 0], p[:, 2], p[:, 1]])))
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
