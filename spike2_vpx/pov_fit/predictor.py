"""VPX 10.9 cabinet 'window' view projection, ported from src/renderer/ViewSetup.cpp
(vpinball commit 8f9d404ec: SetViewPosFromPlayerPosition, GetRealToVirtualScale, ComputeMVP, VLM_WINDOW).

Matrices follow VPX: row vectors, v' = v * M, and A*B applies A first.
project() returns screen pixels in the *portrait* cabinet frame: u = 0..short (left->right),
v = 0..long (top->bottom), as a player standing at the cabinet sees it.
"""
from dataclasses import dataclass, replace
import math
import numpy as np

CM2VPU = 50.0 / (2.54 * 1.0625)
VPU2CM = 1.0 / CM2VPU


def T(x, y, z):
    m = np.eye(4); m[3, :3] = (x, y, z); return m


def S(x, y, z):
    return np.diag([x, y, z, 1.0])


def RX(a):
    m = np.eye(4); c, s = math.cos(a), math.sin(a)
    m[1, 1] = m[2, 2] = c; m[1, 2] = s; m[2, 1] = -s; return m


def RZ(a):
    m = np.eye(4); c, s = math.cos(a), math.sin(a)
    m[0, 0] = m[1, 1] = c; m[0, 1] = s; m[1, 0] = -s; return m


def persp_lh(l, r, b, t, zn=1.0, zf=100000.0):
    m = np.zeros((4, 4))
    m[0, 0] = 2 * zn / (r - l); m[1, 1] = 2 * zn / (t - b)
    m[2, 0] = -(r + l) / (r - l); m[2, 1] = -(t + b) / (t - b)
    m[2, 2] = -zf / (zn - zf); m[2, 3] = 1.0; m[3, 2] = zn * zf / (zn - zf)
    return m


def xform(M, pts):
    p = np.c_[np.atleast_2d(pts), np.ones(len(np.atleast_2d(pts)))] @ M
    return p[:, :3] / p[:, 3:4]


@dataclass
class Cabinet:
    screen_w_cm: float          # long edge (Player.ScreenWidth)
    screen_h_cm: float
    inclination: float          # degrees
    eye: tuple                  # cm (ScreenPlayerX/Y/Z)
    res_long: int = 1920
    res_short: int = 1080


@dataclass
class View:
    scale_x: float = 1.0
    scale_y: float = 1.0
    vofs: float = 0.0
    hofs: float = 0.0
    window_top: float = 0.0     # VPU
    window_bot: float = 0.0     # VPU
    rotation: float = 0.0

    def ini(self):
        return {"ViewCabMode": "2", "ViewCabScaleX": f"{self.scale_x:.6f}", "ViewCabScaleY": f"{self.scale_y:.6f}",
                "ViewCabScaleZ": "1.000000", "ViewCabRotation": f"{self.rotation:.6f}",
                "ViewCabHOfs": f"{self.hofs:.6f}", "ViewCabVOfs": f"{self.vofs:.6f}",
                "ViewCabWindowTop": f"{self.window_top:.6f}", "ViewCabWindowBot": f"{self.window_bot:.6f}"}


@dataclass
class Table:
    left: float
    top: float
    right: float
    bottom: float


def matrices(tab: Table, cab: Cabinet, v: View):
    """Full model->clip matrix as VPX builds it (non-stereo)."""
    aspect = cab.res_long / cab.res_short          # render target is landscape to Windows
    bot, top = v.window_bot, v.window_top
    # GetRealToVirtualScale
    inc2 = math.atan2(top - bot, tab.bottom - tab.top)
    rtv = 1.0 if cab.screen_w_cm <= 1.0 else (VPU2CM * (tab.bottom - tab.top) / math.cos(inc2)) / cab.screen_w_cm
    # SetViewPosFromPlayerPosition
    rot = RX(math.atan2(top - bot, tab.bottom) - math.radians(cab.inclination))
    pos = np.array([*np.array(cab.eye) * CM2VPU, 1.0]) @ rot
    view_x, view_y = pos[0], pos[1]
    view_z = pos[2] + bot * v.scale_y / rtv
    # ComputeMVP, VLM_WINDOW
    q = int(v.rotation) - (int(v.rotation) // 360) * 360
    quadrant = (0 if aspect < 1 else 3) + (q + 360 if q < 0 else q) // 90
    rotation = math.radians(quadrant * 90)
    inc = math.atan2(top - bot, tab.bottom)
    scale = (T(-0.5 * tab.right, -0.5 * tab.bottom, -bot) @ S(v.scale_x / rtv, v.scale_y / rtv, v.scale_y / rtv)
             @ T(0.5 * tab.right, 0.5 * tab.bottom, bot))
    trans = T(-view_x - 0.5 * tab.right, -view_y - tab.bottom, -view_z)
    lookat = trans @ RX(inc)
    rotz = RZ(rotation)
    coords = S(1.0, -1.0, -1.0)
    fit = (T(-0.5 * tab.right, -0.5 * tab.bottom, -bot) @ S(1 / rtv, 1 / rtv, 1 / rtv)
           @ T(0.5 * tab.right, 0.5 * tab.bottom, bot) @ lookat @ rotz @ coords @ persp_lh(-1, 1, -1, 1))
    ca = 0.5 * (tab.left + tab.right)
    pt = xform(fit, [ca, tab.top, top])[0]
    pb = xform(fit, [ca, tab.bottom, bot])[0]
    xmin, xmax = min(pb[0], pt[0]), max(pb[0], pt[0])
    ymin, ymax = min(pb[1], pt[1]), max(pb[1], pt[1])
    sh = cab.screen_w_cm
    if quadrant % 2 == 0:
        off = 1.0 if sh <= 1 else (ymax - ymin) / (sh * rtv / v.scale_y)
        yspan = 0.5 * (ymax - ymin); xspan = yspan * aspect
    else:
        off = 1.0 if sh <= 1 else (xmax - xmin) / (sh * rtv / v.scale_y)
        xspan = 0.5 * (xmax - xmin); yspan = xspan / aspect
    xc = 0.5 * (xmin + xmax) + off * (v.vofs * math.sin(rotation) - v.hofs * math.cos(rotation))
    yc = 0.5 * (ymin + ymax) + off * (v.vofs * math.cos(rotation) + v.hofs * math.sin(rotation))
    proj = persp_lh(xc - xspan, xc + xspan, yc - yspan, yc + yspan)
    return scale @ lookat @ rotz @ coords @ proj


def project(tab, cab, v, pts):
    """Table points (x, y, z VPU) -> portrait screen pixels (u across, v down)."""
    ndc = xform(matrices(tab, cab, v), np.asarray(pts, dtype=float))
    # landscape render target pixel
    px = (ndc[:, 0] + 1) * 0.5 * cab.res_long
    py = (1 - ndc[:, 1]) * 0.5 * cab.res_short
    # rotated to the cabinet's portrait frame (orientation checked against a real screenshot)
    u = cab.res_short - py
    vv = px
    return np.c_[u, vv]
