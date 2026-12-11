"""cfbwrite.py - write a compound file (the OLE container a .vpx is) without
Windows.

vpxfile.write_patched uses the Windows structured-storage API where pywin32 is
installed. Everywhere else it rebuilds the whole file with `write()` below:
every stream of the source, read with olefile, plus the replaced and added
ones. The layout is the plain version 3 one (512-byte sectors, streams under
4096 bytes in the mini stream) that Windows, olefile and POLE (VPX's reader
on Linux and macOS) all read.

    write(path, {("GameStg", "GameData"): b"...", ...}, storages=[("GameStg",)])

Storages named by a stream's path are created implicitly; `storages` adds
empty ones. Names are compared the compound-file way (length, then upper
case) to build each storage's sibling tree, balanced and all black.
"""
import struct

SECTOR = 512
MINI = 64
CUTOFF = 4096
FREE, END, FATSECT, DIFSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
NOSTREAM = 0xFFFFFFFF


def _key(name):
    return (len(name), name.upper())


class _Node:
    def __init__(self, name, kind, data=b""):
        self.name, self.kind, self.data = name, kind, data   # kind: 1 storage, 2 stream, 5 root
        self.children = {}
        self.sid = None
        self.left = self.right = self.child = NOSTREAM
        self.start, self.size = END, 0


def _tree(streams, storages):
    root = _Node("Root Entry", 5)

    def storage(path):
        node = root
        for part in path:
            node = node.children.setdefault(part, _Node(part, 1))
            if node.kind != 1:
                raise ValueError("%s is both a stream and a storage" % "/".join(path))
        return node

    for path in storages:
        storage(tuple(path))
    for path, data in streams.items():
        path = tuple(path)
        parent = storage(path[:-1])
        if path[-1] in parent.children:
            raise ValueError("duplicate entry %s" % "/".join(path))
        parent.children[path[-1]] = _Node(path[-1], 2, bytes(data))
    return root


def _number(root):
    order = [root]
    i = 0
    while i < len(order):
        order.extend(sorted(order[i].children.values(), key=lambda n: _key(n.name)))
        i += 1
    for sid, node in enumerate(order):
        node.sid = sid
    for node in order:
        kids = sorted(node.children.values(), key=lambda n: _key(n.name))
        node.child = _balance(kids)
    return order


def _balance(kids):
    if not kids:
        return NOSTREAM
    mid = len(kids) // 2
    node = kids[mid]
    node.left = _balance(kids[:mid])
    node.right = _balance(kids[mid + 1:])
    return node.sid


def _chain(fat, first, count):
    for i in range(count):
        fat[first + i] = first + i + 1 if i < count - 1 else END


def write(path, streams, storages=()):
    root = _tree(streams, storages)
    entries = _number(root)
    files = [n for n in entries if n.kind == 2]

    # Small streams go in the mini stream, 64-byte blocks chained by the mini FAT.
    mini, minifat = bytearray(), []
    for node in files:
        node.size = len(node.data)
        if 0 < node.size < CUTOFF:
            node.start = len(minifat)
            n = -(-node.size // MINI)
            minifat.extend(range(node.start + 1, node.start + n))
            minifat.append(END)
            mini += node.data + b"\0" * (n * MINI - node.size)

    # Sectors in order: big streams, the mini stream, mini FAT, directory, FAT, DIFAT.
    nsect = 0
    big = []
    for node in files:
        if node.size >= CUTOFF:
            node.start = nsect
            n = -(-node.size // SECTOR)
            big.append((node, n))
            nsect += n
    mini_start, mini_n = (nsect, -(-len(mini) // SECTOR)) if mini else (END, 0)
    nsect += mini_n
    root.start, root.size = mini_start, len(mini)
    minifat_start, minifat_n = (nsect, -(-len(minifat) * 4 // SECTOR)) if minifat else (END, 0)
    nsect += minifat_n
    dir_start, dir_n = nsect, -(-len(entries) // (SECTOR // 128))
    nsect += dir_n

    nfat = ndif = 0
    while True:
        total = nsect + nfat + ndif
        need_fat = -(-total // (SECTOR // 4))
        need_dif = max(0, -(-(need_fat - 109) // (SECTOR // 4 - 1)))
        if (need_fat, need_dif) == (nfat, ndif):
            break
        nfat, ndif = need_fat, need_dif
    fat_start, dif_start = nsect, nsect + nfat
    total = nsect + nfat + ndif

    fat = [FREE] * (nfat * (SECTOR // 4))
    for node, n in big:
        _chain(fat, node.start, n)
    if mini_n:
        _chain(fat, mini_start, mini_n)
    if minifat_n:
        _chain(fat, minifat_start, minifat_n)
    _chain(fat, dir_start, dir_n)
    for i in range(nfat):
        fat[fat_start + i] = FATSECT
    for i in range(ndif):
        fat[dif_start + i] = DIFSECT

    fat_sectors = list(range(fat_start, fat_start + nfat))
    header = struct.pack("<8s16sHHHHH6sIIIIIIIII",
                         bytes.fromhex("D0CF11E0A1B11AE1"), b"\0" * 16,
                         0x3E, 3, 0xFFFE, 9, 6, b"\0" * 6,
                         0, nfat, dir_start, 0, CUTOFF,
                         minifat_start, minifat_n,
                         dif_start if ndif else END, ndif)
    header += struct.pack("<109I", *(fat_sectors[:109] + [FREE] * (109 - min(109, nfat))))
    assert len(header) == SECTOR

    def pad(b):
        return b + b"\0" * (-len(b) % SECTOR)

    with open(path, "wb") as f:
        f.write(header)
        for node, _ in big:
            f.write(pad(node.data))
        if mini_n:
            f.write(pad(bytes(mini)))
        if minifat_n:
            mf = minifat + [FREE] * (-len(minifat) % (SECTOR // 4))
            f.write(struct.pack("<%dI" % len(mf), *mf))
        d = bytearray()
        for node in entries:
            name = node.name.encode("utf-16-le")
            if len(name) > 62:
                raise ValueError("name too long: %s" % node.name)
            if node.kind == 1:
                start = 0
            elif node.size or node.kind == 5:
                start = node.start
            else:
                start = END
            d += struct.pack("<64sHBBIII16sIQQIQ",
                             name, len(name) + 2, node.kind, 1,
                             node.left, node.right, node.child,
                             b"\0" * 16, 0, 0, 0,
                             start, node.size)
        while len(d) % SECTOR:
            d += struct.pack("<64sHBBIII16sIQQIQ", b"", 0, 0, 0,
                             NOSTREAM, NOSTREAM, NOSTREAM, b"\0" * 16, 0, 0, 0, 0, 0)
        f.write(d)
        f.write(struct.pack("<%dI" % len(fat), *fat))
        rest = fat_sectors[109:]
        per = SECTOR // 4 - 1
        for i in range(ndif):
            part = rest[i * per:(i + 1) * per]
            part += [FREE] * (per - len(part))
            nxt = dif_start + i + 1 if i < ndif - 1 else END
            f.write(struct.pack("<%dI" % (per + 1), *(part + [nxt])))
    return total


def copy_with(src_ole, dst, replace, drop=()):
    """Write `dst` holding every stream and storage of the open olefile
    `src_ole`, with `replace` ({path tuple: bytes}) replacing or adding
    streams and `drop` removing streams."""
    streams, storages = {}, []
    for entry in src_ole.listdir(streams=True, storages=True):
        t = tuple(entry)
        if src_ole.get_type(entry) == 1:     # STGTY_STORAGE
            storages.append(t)
        else:
            streams[t] = src_ole.openstream(entry).read()
    for path in drop:
        streams.pop(tuple(path), None)
    streams.update({tuple(k): v for k, v in replace.items()})
    write(dst, streams, storages)
