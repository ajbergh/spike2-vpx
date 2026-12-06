"""Give a table the Stern LCD in its VR backbox: a flasher of our own.

Every table gets the same LCD, ADDED_NAME, a 16:9 DMD flasher this module
builds whole, saved hidden and shown by a line added to the script when
RenderingMode is 2 (VR), so desktop play never sees it. The table's own DMD
flashers are hidden (opacity 0, as scoredisplay hides a score display: scripts
set a DMD's visibility, never its opacity). None of their look carries over,
since they are never drawn.

The table's own backbox DMD only says where the LCD goes: the LCD stands in
its plane, as wide as it, on its bottom edge, growing upwards. A table with no
DMD there (no VR room) gets the LCD where a backbox would stand. A map's
`vr_backbox` places it instead:
    "vr_backbox": {"<flasher name>": {"width": w, "x": x, "bottom": z, "depth": y}}
keyed by the table's DMD flasher it stands in for, or by ADDED_NAME for a
table without one, in table units: picture width (height = width * 9/16),
centre x, bottom edge height above the playfield, and that edge's depth (world
y, larger nearer the player). Each is optional. Without depth, moves stay in
the plane; depth moves the plane, keeping its tilt. The values are absolute,
so a placed LCD is left alone.

A DMD flasher stands at its drag points' bounding box (top at the smallest
y), rotated by RotX about the box's centre and placed at that centre and the
flasher's Height (flasher.cpp).

GameItems are not in the table's MAC, so the streams are replaced in place;
the script is, so adding the line re-signs the table.
"""

import math
import os
import struct

import scoredisplay
import vpxfile

ASPECT = 16 / 9
#: Within this of 16:9 a flasher's shape is left as it is.
TOLERANCE = 0.01
#: Table units within which a placed flasher is where its map says.
NEAR = 0.05

#: The LCD, and where it stands on a table without a backbox DMD: a share of
#: the table's width, centred, its bottom edge this high and this far in front
#: of the table's top edge, tilted back as a backbox is.
ADDED_NAME = "PadVrLcd"
ADDED = {"share": 0.85, "bottom": 470.0, "depth": 40.0, "rot_x": -84.0}
SHOW_IN_VR = "If RenderingMode = 2 Then %s.Visible = True" % ADDED_NAME
NATIVE_LCD_URI = b"ctrl://spike2lcd/display"
#: A 10.9 display's render style: 0 pixelated, 1 smoothed, 2 a CRT's scanlines.
SMOOTHED = 1


def _floats(fields, *tags):
    return [struct.unpack_from("<f", fields[t], 0)[0] if t in fields else 0.0 for t in tags]


def dmd_flasher(data):
    """(name, top-level fields, drag points) of a DMD flasher GameItem, else None."""
    if vpxfile.ITEM_TYPES.get(struct.unpack_from("<i", data, 0)[0]) != "Flasher":
        return None
    fields, points, depth = {}, [], 0
    for tag, payload, _ in vpxfile.item_records(data):
        if tag == "DPNT":
            depth += 1
        elif tag == "ENDB" and depth:
            depth -= 1
        elif depth and tag == "VCEN":
            points.append(struct.unpack_from("<ff", payload, 0))
        elif not depth:
            fields.setdefault(tag, payload)
    if "RDMD" in fields:
        dmd = int.from_bytes(fields["RDMD"], "little") in (1, 2)
    else:
        dmd = bool(int.from_bytes(fields.get("IDMD", b""), "little"))
    if not dmd:
        return None
    return vpxfile.unwide(fields.get("NAME", b"")).replace("\x00", ""), fields, points


def placement(points, rot_x, height):
    """{width, x, bottom, depth} of a flasher as it stands in the room: depth
    is the world y of its bottom edge.

    VPX moves a vertex v to centre + R(v - centre), z += height, where R is
    RotateX with VPX's row vectors: y' = y cos a, z' = y sin a. The bottom
    edge (largest y) is centre + (0, h/2)."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    h = max(ys) - min(ys)
    a = math.radians(rot_x)
    cy = (min(ys) + max(ys)) / 2
    return {"width": max(xs) - min(xs), "x": (min(xs) + max(xs)) / 2,
            "bottom": height + math.sin(a) * h / 2, "depth": cy + math.cos(a) * h / 2}


def reshaped(points, rot_x, height, want=None, aspect=ASPECT):
    """(new points, new height) for a flasher whose drag points are *points*,
    stood up by *rot_x* degrees at *height*: *aspect* wide, placed as *want*
    says ({width, x, bottom, depth}, each optional; else as it is now), in
    the plane it stands in now unless *want* gives depth."""
    now = placement(points, rot_x, height)
    place = dict(now, **(want or {}))
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    new_w = float(place["width"])
    new_h = new_w / aspect
    a = math.radians(rot_x)
    depth = float(place["depth"])
    # up the plane is (0, -cos a, -sin a): a bottom dz higher is cos a / sin a * dz nearer in y
    if "depth" not in (want or {}) and math.sin(a):
        depth += math.cos(a) / math.sin(a) * (place["bottom"] - now["bottom"])
    cy = depth - math.cos(a) * new_h / 2
    left, top = place["x"] - new_w / 2, cy - new_h / 2
    return ([(left + (x - min(xs)) * new_w / w, top + (y - min(ys)) * new_h / h) for x, y in points],
            place["bottom"] - math.sin(a) * new_h / 2)


def _standing(found):
    """(drag points, RotX, Height) of a DMD flasher this can place the LCD
    by; raises ValueError for one it can't (turned about Y or Z, or flat)."""
    name, fields, points = found
    rot_x, rot_y, rot_z = _floats(fields, "FROX", "FROY", "FROZ")
    height, = _floats(fields, "FHEI")
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    if len(points) < 3 or max(xs) == min(xs) or max(ys) == min(ys):
        raise ValueError("its backbox DMD %s has no area" % name)
    if rot_y or rot_z:
        raise ValueError("its backbox DMD %s is turned about Y or Z" % name)
    return points, rot_x, height


def _placed(item, points, rot_x, height):
    """*item* standing at the bounding box of *points*, by *rot_x* at *height*."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    corners = [(min(xs), min(ys)), (min(xs), max(ys)), (max(xs), max(ys)), (max(xs), min(ys))]
    item = vpxfile.reshape_item(item, corners)
    return vpxfile.set_fields(item, {"FHEI": struct.pack("<f", height),
                                     "FLAX": struct.pack("<f", (min(xs) + max(xs)) / 2),
                                     "FLAY": struct.pack("<f", (min(ys) + max(ys)) / 2),
                                     "FROX": struct.pack("<f", rot_x)})


def fit(data, want=None):
    """(new GameItem stream, report line) for the LCD when it isn't 16:9 or
    isn't where *want* ({width, x, bottom, depth}) puts it; else None."""
    found = dmd_flasher(data)
    if not found:
        return None
    points, rot_x, height = _standing(found)
    now = placement(points, rot_x, height)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    moved = any(abs(float(v) - now[k]) > NEAR for k, v in (want or {}).items())
    if not moved and abs((max(xs) - min(xs)) / (max(ys) - min(ys)) / ASPECT - 1) <= TOLERANCE:
        return None
    new_points, new_height = reshaped(points, rot_x, height, want)
    item = _placed(data, new_points, rot_x, new_height)
    how = ", ".join("%s %g" % kv for kv in sorted((want or {}).items())) or "16:9"
    return item, "VR backbox: %s placed (%s)" % (found[0], how)


def added_flasher(left, right, top):
    """The GameItem stream of ADDED_NAME for a table spanning *left*..*right*
    with its top edge at *top*: a hidden, opaque 16:9 DMD flasher, its records
    as VPX writes a flasher (Flasher::SaveData, SavePointData)."""
    rec = vpxfile.biff_record
    i32 = lambda v: struct.pack("<i", v)
    f32 = lambda v: struct.pack("<f", v)
    text = lambda s: i32(len(s)) + s.encode("latin1")
    layer = rec("LOCK", i32(0)) + rec("LAYR", i32(0)) + rec("LANR", text("")) + rec("LVIS", i32(1))
    w = (right - left) * ADDED["share"]
    h = w / ASPECT
    a = math.radians(ADDED["rot_x"])
    cx = (left + right) / 2
    cy = top + ADDED["depth"] - math.cos(a) * h / 2         # the bottom edge at that depth
    height = ADDED["bottom"] - math.sin(a) * h / 2
    corners = [(cx - w / 2, cy - h / 2), (cx - w / 2, cy + h / 2),
               (cx + w / 2, cy + h / 2), (cx + w / 2, cy - h / 2)]
    out = i32(20)                                            # Flasher
    out += rec("FHEI", f32(height)) + rec("FLAX", f32(cx)) + rec("FLAY", f32(cy)) \
        + rec("FROX", f32(ADDED["rot_x"])) + rec("FROY", f32(0)) + rec("FROZ", f32(0)) \
        + rec("COLR", i32(0xFFFFFF)) + rec("TMON", i32(0)) + rec("TMIN", i32(100)) \
        + rec("NAME", vpxfile.wide(ADDED_NAME)) + rec("IMAG", text("")) + rec("IMAB", text("")) \
        + rec("FALP", i32(100)) + rec("MOVA", f32(1.0)) + rec("FVIS", i32(0)) + rec("DSPT", i32(0)) \
        + rec("ADDB", i32(0)) + rec("IDMD", i32(1)) + rec("FLDB", f32(0)) + rec("ALGN", i32(1)) \
        + rec("FILT", i32(0)) + rec("FIAM", i32(100)) + rec("LMAP", text("")) + layer
    for x, y in corners:
        out += rec("DPNT", b"") + rec("VCEN", struct.pack("<ff", x, y)) + rec("POSZ", f32(0)) \
            + rec("SMTH", i32(0)) + rec("SLNG", i32(0)) + rec("ATEX", i32(1)) + rec("TEXC", f32(0)) \
            + layer + rec("ENDB", b"")
    return out + rec("ENDB", b"")


def lcd_for(table, hint, want):
    """(ADDED_NAME's GameItem stream, report line) for *table*: on *hint*'s
    spot (a found DMD flasher) when there is one this can place it by, else
    where a backbox would stand; then placed as *want* says."""
    edge = lambda tag, default: (struct.unpack("<f", table.gamedata_field(tag))[0]
                                 if table.gamedata_field(tag) else default)
    item = added_flasher(edge("LEFT", 0.0), edge("RGHT", 952.0), edge("TOPX", 0.0))
    if hint is not None:
        try:
            points, rot_x, height = _standing(hint)
        except ValueError as exc:
            where = "where a backbox would stand, as %s" % exc
        else:
            new_points, new_height = reshaped(points, rot_x, height)
            item = _placed(item, new_points, rot_x, new_height)
            where = "on %s's spot" % hint[0]
    else:
        where = "where a backbox would stand: the table has no DMD there"
    done = fit(item, want)
    return (done[0] if done else item), "VR backbox: the LCD (%s) added %s, shown in VR only" % (ADDED_NAME, where)


def with_show_in_vr(script):
    """*script* with SHOW_IN_VR as its last line, in its own line endings."""
    nl = "\r\n" if "\r\n" in script else "\n"
    return script.rstrip("\r\n") + nl + nl + "' SPIKE 2 VPX: the LCD in VR (vrfit.py)" + nl + SHOW_IN_VR + nl


def placements(mapping):
    """A map's `vr_backbox`: {flasher name, lower case: {width, x, bottom, depth}}."""
    out = {}
    for name, want in (mapping or {}).get("vr_backbox", {}).items():
        if name == "_":
            continue
        bad = set(want) - {"width", "x", "bottom", "depth"}
        if bad or not all(isinstance(v, (int, float)) for v in want.values()) \
                or want.get("width", 1) <= 0:
            raise ValueError("vr_backbox %s takes numbers: width (over 0), x, bottom, depth" % name)
        out[name.lower()] = {k: float(v) for k, v in want.items()}
    return out


def native_flasher(data, desktop=False):
    """Configure the 10.9 display mode on a copy of one of our LCD flashers."""
    i32 = lambda value: struct.pack("<i", value)
    out = bytearray(data[:4])
    depth = 0
    for tag, payload, _ in vpxfile.item_records(data):
        if not depth and tag == "ENDB":
            out += vpxfile.biff_record("RDMD", i32(2))
            out += vpxfile.biff_record("RSTL", i32(SMOOTHED))
            out += vpxfile.biff_record("LINK", i32(len(NATIVE_LCD_URI)) + NATIVE_LCD_URI)
            out += vpxfile.biff_record("BGLS", i32(desktop))
        if depth or tag not in ("IDMD", "RDMD", "RSTL", "LINK", "BGLS"):
            out += vpxfile.biff_record(tag, payload)
        if tag == "DPNT":
            depth += 1
        elif tag == "ENDB" and depth:
            depth -= 1
    return bytes(out)


def desktop_lcd():
    item = added_flasher(0, 952, 0)
    item = vpxfile.reshape_item(item, [(32, 790), (32, 970), (352, 970), (352, 790)])
    item = vpxfile.set_fields(item, {"NAME": vpxfile.wide("PadNativeLcd"),
                                    "FROX": struct.pack("<f", 0), "FHEI": struct.pack("<f", 0),
                                    "FVIS": struct.pack("<i", 1)})
    return native_flasher(item, desktop=True)


def _has_native_lcd(items, *, vr=True):
    """True when *items* already has a visible native LCD flasher in the requested mode (3D VR or 2D desktop)."""
    want_bgls = 0 if vr else 1
    for item in items:
        if vpxfile.ITEM_TYPES.get(int.from_bytes(item[:4], "little")) != "Flasher":
            continue
        fields = {tag: data for tag, data, _ in vpxfile.item_records(item)}
        link = fields.get("LINK", b"")[4:].lower()
        rdmd = int.from_bytes(fields.get("RDMD", b""), "little")
        bgls = int.from_bytes(fields.get("BGLS", b""), "little")
        fvis = int.from_bytes(fields.get("FVIS", b"\x01\x00\x00\x00"), "little")
        if rdmd == 2 and link in (NATIVE_LCD_URI, NATIVE_LCD_URI + b"?id=0") and bgls == want_bgls and fvis:
            return True
    return False


def backbox_in_place(path, mapping=None, *, native=False, vr=True):
    """Give the table at *path*, where it is, the LCD: for VR, ADDED_NAME,
    with the table's own DMD flashers hidden; for 10.9's desktop (*native*,
    not *vr*), PadNativeLcd on the backglass. *native* makes them 10.9
    displays. A map entry for a flasher this table hasn't is skipped: one map
    can cover several downloads of a title. Returns report lines, [] when
    there was nothing to do. Raises OSError when it can't be written."""
    wants = placements(mapping)
    table = vpxfile.VpxTable(path)
    try:
        if native and _has_native_lcd(table.items, vr=vr):
            return []
        streams, rep, new_items, script = {}, [], [], None
        if native and not vr:
            new_items.append(desktop_lcd())
        own, hints = None, []
        # A score display's tiles can carry the DMD flag; scoredisplay hides them.
        tiles = scoredisplay.tiles(table.script()) if vr else set()
        for i, data in enumerate(table.items if vr else ()):
            found = dmd_flasher(data)
            if not found:
                continue
            name, fields, _points = found
            if name.lower() == ADDED_NAME.lower():
                own = i, data
                continue
            bgls = int.from_bytes(fields.get("BGLS", b""), "little")
            link = fields.get("LINK", b"")[4:].lower()
            if bgls and link in (NATIVE_LCD_URI, NATIVE_LCD_URI + b"?id=0"):
                continue
            if name.lower() not in tiles and not bgls:
                hints.append(found)
            hidden = scoredisplay.faded(data)
            if hidden:
                streams["GameItem%d" % i] = hidden
                rep.append("VR backbox: %s hidden, the LCD replaces it" % name)
        # The DMD the map places the LCD by, else the table's first.
        hint = next((h for h in hints if h[0].lower() in wants), hints[0] if hints else None)
        want = wants.get((hint[0] if hint else ADDED_NAME).lower())
        if own is not None:
            i, item = own
            done = fit(item, want)
            if done:
                item, line = done
                rep.append(line)
            if native:
                item = native_flasher(vpxfile.set_fields(item, {"FVIS": struct.pack("<i", 1)}))
            if item != own[1]:
                streams["GameItem%d" % i] = item
        elif vr:
            item, line = lcd_for(table, hint, want)
            if native:
                item = native_flasher(vpxfile.set_fields(item, {"FVIS": struct.pack("<i", 1)}))
            else:
                script = with_show_in_vr(table.script())
            new_items.append(item)
            rep.append(line)
    finally:
        table.ole.close()
    if not streams and not new_items:
        return rep
    if not vpxfile.patch_in_place(path, new_items=new_items, script=script, streams=streams):
        raise OSError("%s does not verify with its VR backbox LCD; it was left as it was."
                      % os.path.basename(path))
    return rep
