"""swelf reads the 2025-generation device array (name pointer straight at the string).

The device records are the 48-byte shape, but the name field holds the string
pointer itself rather than a cell that holds it, and the same names also fill a
coil/lamp table that must not win the anchor search. The ELF here is
synthetic, so no card is needed.
"""
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"))
import nbdir  # noqa: E402
import swelf  # noqa: E402

BASE = 0x8000
NODES = {4, 7, 8, 9}
SWITCHES = [  # (name, slot, bit)
    ("LEFT SLINGSHOT", 2, 0), ("RIGHT SLINGSHOT", 2, 1), ("SHOOTER LANE", 2, 2),
    ("TROUGH 1", 3, 0), ("LEFT FLIPPER BUTTON", 3, 1),
] + [("SWITCH %02d" % i, 5 if i < 18 else 6, i % 18) for i in range(36)]
SLOT_NODE = {2: 8, 3: 9, 5: 4, 6: 7}


def build_elf(tmp_path, with_switch_table=True):
    """One PT_LOAD at BASE holding: strings, a decoy coil table, the switch
    table (48-byte records, direct name pointers), a board table and the one
    pointer that references the board table."""
    img = bytearray(0x34 + 32)
    img[0:4] = b"\x7fELF"
    struct.pack_into("<I", img, 0x1c, 0x34)            # e_phoff
    struct.pack_into("<HH", img, 0x2a, 32, 1)          # phentsize, phnum

    def add(raw, align=4):
        while len(img) % align:
            img.append(0)
        off = len(img)
        img.extend(raw)
        return BASE + off

    names = {n: add(n.encode() + b"\0") for n in
             {s[0] for s in SWITCHES} | {"COIL %02d" % i for i in range(40)}}

    def rec(name, slot, bit, kind):
        r = bytearray(48)
        struct.pack_into("<I", r, 4, names[name])      # direct name pointer
        struct.pack_into("<HH", r, 20, slot, bit)
        struct.pack_into("<H", r, 24, kind)
        return bytes(r)

    # Decoy first: >= 32 named records, none of them a switch, carrying an anchor.
    decoy = [rec("LEFT SLINGSHOT", 7, 0, 2)] + [rec("COIL %02d" % i, 7, i + 1, 2) for i in range(39)]
    add(b"\0" * 48)
    add(b"".join(decoy))
    add(b"\0" * 48)
    if with_switch_table:
        add(b"".join(rec(n, s, b, 1) for n, s, b in SWITCHES))
    add(b"\0" * 48)
    board = bytearray(16 * 16)
    for s, node in SLOT_NODE.items():
        struct.pack_into("<H", board, 16 * s + 14, node)
    for s in range(16):
        if s not in SLOT_NODE:
            struct.pack_into("<H", board, 16 * s + 14, 14)
    bva = add(bytes(board))
    add(struct.pack("<I", bva) + b"\x00" * 16)
    struct.pack_into("<IIIIIIII", img, 0x34, 1, 0, BASE, BASE, len(img), len(img), 5, 4)
    path = tmp_path / "game"
    path.write_bytes(bytes(img))
    return path


@pytest.fixture(autouse=True)
def node_directory(monkeypatch):
    monkeypatch.setattr(nbdir, "load_segments", lambda d: (None, None))
    monkeypatch.setattr(nbdir, "find_node_directory", lambda d, x, w: [(n, 0) for n in sorted(NODES)])


def test_direct_name_layout_is_read(tmp_path):
    rows = swelf.rows(build_elf(tmp_path), "some_new_2025_title")
    assert len(rows) == len(SWITCHES)
    # ids are the 1-based rank among the switch records, nodes come from the board table
    assert [r[0] for r in rows] == list(range(1, len(SWITCHES) + 1))
    assert rows[0] == (1, 0, 8, 0, "LEFT SLINGSHOT")
    assert rows[3] == (4, 0, 9, 0, "TROUGH 1")
    assert rows[-1] == (len(SWITCHES), 0, 7, 17, "SWITCH 35")
    assert {r[4] for r in rows} == {s[0] for s in SWITCHES}


def test_coil_table_alone_gives_no_rows(tmp_path):
    assert swelf.rows(build_elf(tmp_path, with_switch_table=False), "some_new_2025_title") == []


def test_cell_indirect_layouts_are_unchanged():
    direct = [lay for lay in swelf.DERIVED_LAYOUTS if lay.get("direct")]
    assert len(direct) == 1 and swelf.DERIVED_LAYOUTS[-1] is direct[0]
    assert all("direct" not in lay for lay in swelf.DERIVED_LAYOUTS[:-1])
