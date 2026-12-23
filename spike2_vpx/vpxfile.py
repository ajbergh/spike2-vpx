"""Read a Visual Pinball X table (.vpx) and check its signature.

A .vpx is an OLE compound document. ``GameStg/GameData`` holds BIFF records,
with the script under tag CODE, and ``GameStg/MAC`` holds an MD2 digest that
VPX recomputes on load. It refuses a table whose digest does not match.
"""

import struct

from spike2_vpx.vpxole import VpxOleFile

TABLE_KEY = b"Visual Pinball"


INFO_HASHED = ("TableName", "AuthorName", "TableVersion", "ReleaseDate", "AuthorEmail",
               "AuthorWebSite", "TableBlurb", "TableDescription", "TableRules")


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


def biff_hash_update(md2, data, start=0):
    """Feed a BIFF object to the digest exactly as BiffReader does."""
    for tag, payload, _ in biff_records(data, start):
        md2.update(tag.encode("latin1"))
        if tag == "ENDB":
            return
        if tag == "CODE":
            md2.update(payload[4:])          # the script text, not its length
        else:
            md2.update(payload)


class VpxTable:
    """Everything the digest needs, plus the items, read once with olefile."""

    def __init__(self, path):
        self.path = path
        ole = VpxOleFile(path)
        self.ole = ole
        self.version = struct.unpack("<i", ole.openstream("GameStg/Version").read())[0]
        self.gamedata = ole.openstream("GameStg/GameData").read()
        self.mac = ole.openstream("GameStg/MAC").read() if ole.exists("GameStg/MAC") else None
        self.info = {}
        for e in ole.listdir():
            if e[0] == "TableInfo":
                self.info[e[1]] = ole.openstream("/".join(e)).read()
        self.custom_tags = (ole.openstream("GameStg/CustomInfoTags").read()
                            if ole.exists("GameStg/CustomInfoTags") else None)
        self.collections = []
        i = 0
        while ole.exists("GameStg/Collection%d" % i):
            self.collections.append(ole.openstream("GameStg/Collection%d" % i).read())
            i += 1

    # -- fields of GameData
    def gamedata_field(self, tag):
        for t, payload, _ in biff_records(self.gamedata):
            if t == tag:
                return payload
        return None

    def script(self):
        payload = self.gamedata_field("CODE")
        return payload[4:].decode("utf-8", "replace") if payload else ""

    # -- digest
    def digest(self, gamedata=None):
        """The MAC VPX computes for this table (with `gamedata` in place of
        the file's own, when a patched one is being signed)."""
        try:
            from Crypto.Hash import MD2
        except ImportError:     # the same library as Fedora packages it (pycryptodomex)
            from Cryptodome.Hash import MD2
        md2 = MD2.new()
        md2.update(TABLE_KEY)
        md2.update(struct.pack("<i", self.version))
        for name in INFO_HASHED:
            if name in self.info:
                md2.update(self.info[name])
        if "Screenshot" in self.info:
            md2.update(self.info["Screenshot"])
        if self.custom_tags is not None:
            biff_hash_update(md2, self.custom_tags)
            for tag, payload, _ in biff_records(self.custom_tags):
                if tag == "CUST":
                    n = struct.unpack_from("<I", payload, 0)[0]
                    cname = payload[4:4 + n].decode("utf-8", "replace")
                    if cname in self.info:
                        md2.update(self.info[cname])
        biff_hash_update(md2, self.gamedata if gamedata is None else gamedata)
        for col in self.collections:
            biff_hash_update(md2, col)
        return md2.digest()

    def verify(self):
        return self.mac is not None and self.digest() == self.mac
