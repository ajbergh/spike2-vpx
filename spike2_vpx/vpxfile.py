"""Read the BIFF records of a Visual Pinball X table (.vpx).

A .vpx is an OLE compound document. ``GameStg/GameData`` holds BIFF records,
with the script under tag CODE.
"""

import struct


def biff_records(data, start=0):
    """Yield (tag, payload, offset) for a BIFF stream; stops after ENDB.

    CODE IS THE ODD ONE. Its record is [u32 4]["CODE"] and the script follows
    OUTSIDE the record as [u32 len][text] (BiffWriter writes the size over the
    tag alone; BiffReader::AsScript reads the length and text straight off the
    stream). It is yielded here as one record whose payload is that
    [len][text], so a caller sees the script whole and biff_record() writes it
    back the same way. Read it as a plain record and the script's first four
    characters parse as the next tag - which, as it happens, hashes to the same
    bytes VPX hashes, so a digest cannot tell the two readings apart; script()
    and replace_field() can."""
    i = start
    n = len(data)
    while i + 8 <= n:
        size = struct.unpack_from("<I", data, i)[0]
        tag = data[i + 4:i + 8].decode("latin1")
        if tag == "CODE" and size == 4 and i + 12 <= n:
            clen = struct.unpack_from("<I", data, i + 8)[0]
            yield tag, data[i + 8:i + 12 + clen], i
            i += 12 + clen
            continue
        payload = data[i + 8:i + 4 + size]
        yield tag, payload, i
        i += 4 + size
        if tag == "ENDB":
            return
