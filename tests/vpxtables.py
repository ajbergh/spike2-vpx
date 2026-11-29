"""A VpxTable built from records in memory, for the in-place patchers' tests:
vpxfile's own readers (script, gamedata_field, item_info) run on it, only
the file isn't opened."""

from pathlib import Path
import struct
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"))
import vpxfile  # noqa: E402

#: Kept here: the tests replace vpxfile.VpxTable with what returns these.
VpxTable = vpxfile.VpxTable


def table(items=(), script=None, **floats):
    """A VpxTable whose GameItems are *items*, whose script is *script* and
    whose GameData has each of *floats* ({tag: value}) as a float field."""
    rec = vpxfile.biff_record
    gamedata = b"".join(rec(tag, struct.pack("<f", value)) for tag, value in floats.items())
    if script is not None:
        code = script.encode("utf-8")
        gamedata += rec("CODE", struct.pack("<i", len(code)) + code)
    out = VpxTable.__new__(VpxTable)
    out.gamedata, out.items = gamedata + rec("ENDB", b""), list(items)
    out.ole = SimpleNamespace(close=lambda: None)
    return out


def item(kind, name, *records):
    """A GameItem stream: its type number, NAME and any more (tag, payload) records."""
    rec = vpxfile.biff_record
    body = b"".join(rec(tag, payload) for tag, payload in records)
    return struct.pack("<i", kind) + body + rec("NAME", vpxfile.wide(name)) + rec("ENDB", b"")
