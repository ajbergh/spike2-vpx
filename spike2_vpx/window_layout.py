"""Window geometry for S2V-managed VPX desktop sessions."""

from fractions import Fraction
import math
import struct
import sys


def work_area(root=None):
    """Primary work area in physical pixels, excluding the taskbar."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        old = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        try:
            rect = wintypes.RECT()
            if user.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                return rect.right - rect.left, rect.bottom - rect.top, rect.left, rect.top
        finally:
            if old:
                user.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
    return (root.winfo_screenwidth(), root.winfo_screenheight()) if root else (1920, 1080)


def score_aspect(rom, title=""):
    """VPMU src/wpc/spike2.c, cgccc.c, cgcwpc.c and cgcfh2.c primary outputs."""
    from spike2_vpx import platforms
    driver = platforms.drivers().get(title)
    if driver:
        width, height = driver["lcd"]
        return width / height
    if rom.startswith("fh2_"):
        return 1280 / 390
    if rom.startswith(("ccr_", "mmr_", "afmr_", "mbr_", "pulpf_")):
        return 4.0  # 1280x320 remake LCDs and Nixie's 4:1 alpha layout
    return 1360 / 768


def playfield_aspect(table):
    """Estimate the projected playfield from the VPX desktop view, without modifying the table."""
    import olefile
    from vpxfile import biff_records

    try:
        with olefile.OleFileIO(str(table)) as ole:
            header = ole.openstream("GameStg/GameData").read(4096)
        view = {tag: struct.unpack("<f", body)[0] for tag, body, _ in biff_records(header)
                if len(body) == 4 and tag in ("LEFT", "RGHT", "TOPX", "BOTM", "INCL", "SCLX", "SCLY", "ROTA")}
        width = (view["RGHT"] - view["LEFT"]) * abs(view.get("SCLX", 1))
        height = (view["BOTM"] - view["TOPX"]) * abs(view.get("SCLY", 1))
        height *= math.cos(math.radians(view.get("INCL", 0)))
        angle = math.radians(view.get("ROTA", 0))
        c, s = abs(math.cos(angle)), abs(math.sin(angle))
        if width > 0 and height > 0:
            ratio = (width * c + height * s) / (height * c + width * s)
            if 0.3 <= ratio <= 3:
                return ratio
    except (OSError, KeyError, ValueError, IndexError, struct.error):
        pass
    return 9 / 16


def windows(width, height, left=0, top=0, *, playfield=9 / 16, score=1360 / 768):
    """Compare side-by-side and stacked layouts, maximizing usable playfield height."""
    gap, caption = 24, 48
    w, h = width - 2 * gap, height - caption - gap
    bg = 4 / 3

    # Side column shares one width. Keep both auxiliary windows large enough to read.
    side = min((h - caption) / (1 / score + 1 / bg), w / 2)
    side = min(side, max(w - gap - h * playfield, min(w / 3, h / 2)))
    beside = min(h, (w - gap - side) / playfield)
    row = (w - gap) / (score + bg)
    above = min(h - row - caption, w / playfield)
    y = top + caption
    if above > beside:
        sh = bh = int(row)
        sw, bw = round(sh * score), round(bh * bg)
        ph = int(above)
        pw = round(ph * playfield)
        px, py = left + (width - pw) // 2, y + sh + caption
        bx, by = left + gap, y
        sx, sy = bx + bw + gap, y
    else:
        ph, sw = int(beside), int(side)
        pw, bw = round(ph * playfield), sw
        sh, bh = round(sw / score), round(bw / bg)
        px, py = left + (width - pw - gap - sw) // 2, y
        sx, sy = px + pw + gap, y
        bx, by = sx, sy + sh + caption

    # Use an exact integer multiple when it fits without sacrificing much screen space.
    ratio = Fraction(score).limit_denominator(2048)
    scale = min(sw // ratio.numerator, sh // ratio.denominator)
    if scale and scale * ratio.numerator >= sw * 0.9:
        exact_w, exact_h = scale * ratio.numerator, scale * ratio.denominator
        sx += (sw - exact_w) // 2
        sy += (sh - exact_h) // 2
        sw, sh = exact_w, exact_h

    def output(name, x, y, width, height):
        values = {"FullScreen": 0, "WndX": x, "WndY": y, "Width": width, "Height": height}
        if name != "Playfield":
            values.update(Output=1, Rotation=0)
        return {name + key: value for key, value in values.items()}

    return {"Player": output("Playfield", px, py, pw, ph),
            "ScoreView": output("ScoreView", sx, sy, sw, sh),
            "Backglass": output("Backglass", bx, by, bw, bh)}
