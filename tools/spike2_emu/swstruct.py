#!/usr/bin/env python3
"""swstruct.py <game-elf> - print the live switch struct and count globals, or nothing.

WHY THIS EXISTS. hwshim.so's by-shape memory scan skips writable regions of
64 MiB or more (`hi - lo < 0x4000000UL`), so titles whose `.data+.bss` segment
exceeds 64 MiB (such as rush_le 1.19.0 and metallica_spike 1.05.0) never get a
by-shape switch table on the native Windows engine unless `PAD_SW_STRUCT` and
`PAD_SW_COUNT` are supplied.

HOW. Every SPIKE 2 game's switch accessors load the entry array pointer from
`SW_STRUCT` and index 32-byte records via `add Rd, Rn, Rm, lsl #5`, preceded by
a bounds check `cmp sw, *SW_COUNT` against `SW_COUNT` in `.bss`. Scanning the
executable segment for those two ARM idioms recovers both `.bss` addresses
without hardcoding per-build constants.
"""
import struct
import sys

import nbobjs


def find_globals_in_bytes(data):
    """Return ``(sw_struct, sw_count)`` from 32-bit ARM ELF bytes, or None."""
    segs = nbobjs.load_segments(data)
    exec_segs = [s for s in segs if s[3] & 1]
    if not exec_segs:
        exec_segs = segs

    data_lo = data_hi = None
    e_phoff = struct.unpack_from("<I", data, 0x1C)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x2A)[0]
    e_phnum = struct.unpack_from("<H", data, 0x2C)[0]
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, _o, p_vaddr, _pa, _fs, p_memsz, p_flags = struct.unpack_from("<IIIIIII", data, off)
        if p_type == 1 and not (p_flags & 1):
            lo, hi = p_vaddr, p_vaddr + p_memsz
            data_lo = lo if data_lo is None else min(data_lo, lo)
            data_hi = hi if data_hi is None else max(data_hi, hi)
    if data_lo is None:
        return None

    tally_struct = {}
    pairs_by_seg = []
    for _base_v, off, sz, _fl in exec_segs:
        n = sz & ~3
        movw = {}
        movt = {}
        pairs = []
        for wi in range(0, n, 4):
            w = struct.unpack_from("<I", data, off + wi)[0]
            top = w & 0x0FF00000
            if top == 0x03000000:  # movw Rd, #imm16
                rd = (w >> 12) & 0xF
                imm = ((w >> 4) & 0xF000) | (w & 0xFFF)
                movw[rd] = (imm, wi)
                if rd in movt and abs(wi - movt[rd][1]) <= 16:
                    addr = (movt[rd][0] << 16) | imm
                    if data_lo <= addr < data_hi:
                        pairs.append((wi, rd, addr))
            elif top == 0x03400000:  # movt Rd, #imm16
                rd = (w >> 12) & 0xF
                imm = ((w >> 4) & 0xF000) | (w & 0xFFF)
                movt[rd] = (imm, wi)
                if rd in movw and abs(wi - movw[rd][1]) <= 16:
                    addr = (imm << 16) | movw[rd][0]
                    if data_lo <= addr < data_hi:
                        pairs.append((wi, rd, addr))
            elif (w & 0xFFF00FF0) == 0xE0800280:  # add Rd, Rn, Rm, lsl #5
                rn = (w >> 16) & 0xF
                for k in range(wi - 4, max(-4, wi - 44), -4):
                    wk = struct.unpack_from("<I", data, off + k)[0]
                    if (wk & 0x0FF00FFF) == 0x05900000 and ((wk >> 12) & 0xF) == rn:  # ldr Rn, [Rb]
                        rb = (wk >> 16) & 0xF
                        lo = movw.get(rb)
                        hi = movt.get(rb)
                        if lo and hi and k - lo[1] <= 32 and k - hi[1] <= 32:
                            addr = (hi[0] << 16) | lo[0]
                            if data_lo <= addr < data_hi:
                                tally_struct[addr] = tally_struct.get(addr, 0) + 1
                        break
        pairs_by_seg.append((off, n, pairs))

    if not tally_struct:
        return None
    sw_struct, struct_hits = max(tally_struct.items(), key=lambda kv: (kv[1], -kv[0]))
    if struct_hits < 3:
        return None

    tally_count = {}
    for off, n, pairs in pairs_by_seg:
        for wi, _rd, addr in pairs:
            if addr != sw_struct:
                continue
            for wi2, _rd2, addr2 in pairs:
                if not (0 < wi - wi2 <= 128) or addr2 == sw_struct:
                    continue
                for kk in range(wi2, min(n, wi2 + 24), 4):
                    wk = struct.unpack_from("<I", data, off + kk)[0]
                    if (wk & 0x0FF00000) == 0x01500000:  # cmp Rn, Rm
                        tally_count[addr2] = tally_count.get(addr2, 0) + 1
                        break
    if not tally_count:
        return None
    sw_count, count_hits = max(tally_count.items(), key=lambda kv: (kv[1], -kv[0]))
    if count_hits < 3:
        return None
    return sw_struct, sw_count


def find_globals(path):
    with open(path, "rb") as stream:
        return find_globals_in_bytes(stream.read())


def main():
    if len(sys.argv) < 2:
        print("usage: swstruct.py <game-elf>", file=sys.stderr)
        return 2
    try:
        found = find_globals(sys.argv[1])
    except (OSError, AssertionError, struct.error) as exc:
        print(f"swstruct: {exc}", file=sys.stderr)
        return 1
    if found is None:
        return 1
    print(f"0x{found[0]:08x} 0x{found[1]:08x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
