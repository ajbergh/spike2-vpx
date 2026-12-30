"""Read a SPIKE 2 game program's device tables: each light and coil with its number and name.

VPMU presents these numbers to VPX (a lamp is a light's Light Reference number), so DOF rules
have to use them. The table layouts follow VPMU's src/spike2/spike2_devices.cpp (BSD-3-Clause,
https://github.com/VPMUnleashed/vpmu). The program is only read, never run or changed.
"""

from dataclasses import astuple, dataclass
import json
from pathlib import Path
import re
import struct
from zipfile import BadZipFile, ZipFile
import zlib

from spike2_vpx import support

COIL, LED = "coil", "led"
CACHE_FORMAT = 2
# Device record layouts by SDK: entry size, name word, board/position word, type word, type numbers.
_LAYOUTS = (
    (24, 3, 4, 5, {2: COIL, 4: LED, 7: "switch"}),
    (48, 4, 7, 8, {1: "switch", 2: COIL, 3: LED}),  # Deadpool
)
# A count word of at most 4096, then the low byte of a size word: 8 to 252 in steps of 4, or 256.
_SIZE_WORD = re.compile(rb"(?<=[\x00-\xff][\x00-\x10]\0\0)(?:[" + re.escape(bytes(range(8, 256, 4)))
                        + rb"](?=\0\0\0)|\0(?=\x01\0\0))")


@dataclass(frozen=True)
class Device:
    kind: str
    number: int  # Light Reference or Driver Reference number; 0 where the game gives none
    name: str
    node: int
    order: int  # position in the game's own coil or light table
    position: int = 0  # channel/position on the board (node/index), for matrix/board layout


class _Memory:
    def __init__(self, data):
        if data[:6] != b"\x7fELF\x01\x01":
            raise ValueError("Not a SPIKE 2 game program.")
        start, = struct.unpack_from("<I", data, 28)
        size, count = struct.unpack_from("<HH", data, 42)
        self.segments = []
        self.writable = None
        for index in range(count):
            kind, offset, address, _, filesz, _, flags, _ = struct.unpack_from("<8I", data, start + index * size)
            if kind == 1:
                self.segments.append((address, address + filesz, offset))
                if flags & 2 and self.writable is None:
                    self.writable = (address, address + filesz, offset)
        if self.writable is None:
            raise ValueError("Not a SPIKE 2 game program.")
        self.data = data

    def offset(self, address, length):
        for low, high, offset in self.segments:
            if low <= address and address + length <= high:
                return offset + address - low
        return None

    def words(self, address, count):
        at = self.offset(address, count * 4)
        return None if at is None else struct.unpack_from(f"<{count}I", self.data, at)

    def name(self, list_address):
        """A name list holds one string pointer per language; the first is English."""
        pointer = self.words(list_address, 1) if list_address else None
        at = self.offset(pointer[0], 1) if pointer and pointer[0] else None
        if at is None:
            return ""
        raw = self.data[at:at + 64].split(b"\0", 1)[0]
        return raw.decode("ascii").rstrip() if all(32 <= byte < 127 for byte in raw) else ""


def _descriptors(memory):
    """Every {entries, count, entry size} triple in the program's writable data."""
    low, high, offset = memory.writable
    data = memory.data
    # Find candidate size words first. Unpacking every word of the segment takes seconds.
    for match in _SIZE_WORD.finditer(data, offset + 8, offset + high - low):
        at = match.start() - 8
        if not (at - offset) % 4:
            entries, count, size = struct.unpack_from("<III", data, at)
            if (low <= entries < high and 1 <= count <= 4096 and 8 <= size <= 256 and not size % 4
                    and entries + count * size <= high):
                yield entries, count, size


def parse(data):
    """Return the game's coils and lights. A program that cannot be read raises ValueError."""
    try:
        return _parse(data)
    except (struct.error, IndexError) as exc:
        raise ValueError(f"This game program is damaged or unsupported. {exc}") from exc


def _parse(data):
    memory = _Memory(data)
    tables = list(_descriptors(memory))

    device_table = layout = None
    for candidate in _LAYOUTS:
        size, name, where, kind, _ = candidate
        for table in tables:
            entries, count, entry = table
            if entry != size or count < 16 or (device_table and count <= device_table[1]):
                continue
            fit = 0
            for index in range(1, count):
                row = memory.words(entries + index * size, size // 4)
                if row and 1 <= row[kind] & 0xffff < 16 and row[where] & 0xffff < 64 and memory.name(row[name]):
                    fit += 1
            if fit * 10 >= (count - 1) * 9:
                device_table, layout = table, candidate
    if not device_table:
        raise ValueError("This game program's device table was not found.")

    size, name, where, kind, types = layout
    devices, highest_board = [], 0
    for index in range(device_table[1]):
        row = memory.words(device_table[0] + index * size, size // 4) or [0] * (size // 4)
        board = row[where] & 0xffff
        position = (row[where] >> 16) & 0xffff
        highest_board = max(highest_board, board)
        devices.append((types.get(row[kind] & 0xffff), memory.name(row[name]), board, position))

    boards = []
    for entries, count, entry in tables:
        if entry != 16 or not 2 <= count <= 32 or count <= highest_board:
            continue
        rows = [memory.words(entries + index * 16, 4) for index in range(count)]
        if (all(rows) and memory.name(rows[0][2]) == "INVALID"
                and all(memory.name(row[2]) and (row[3] >> 16 & 0xff) < 64 and row[3] & 0xffff < 256
                        for row in rows[1:])):
            boards = [row[3] >> 16 & 0xff for row in rows]
            break
    if not boards:
        raise ValueError("This game program's board table was not found.")

    def numbers(sizes, wanted, read):
        """The {device index: (number, order)} table naming the most different devices of one kind."""
        best, found = 0, {}
        for entries, count, entry in tables:
            if entry not in sizes or count < 2 or entries == device_table[0]:
                continue
            rows, fit = {}, 0
            for order in range(1, count):
                index, number = read(entries + order * entry)
                if index < len(devices) and devices[index][0] == wanted:
                    fit += 1
                    rows.setdefault(index, (number, order))
            if len(rows) > best and fit * 10 >= (count - 1) * 8:
                best, found = len(rows), rows
        return found

    def word(address):
        row = memory.words(address, 1)
        return row[0] if row else 0xffffffff

    lights = numbers({24}, LED, lambda at: (word(at + 12) >> 16, word(at + 12) & 0xffff))
    # Coils keep the index and number apart, or (Deadpool) together in one word.
    apart = numbers(range(52, 65, 4), COIL, lambda at: (word(at + 32), word(at + 48) >> 16 & 0xff))
    packed = numbers(range(52, 65, 4), COIL, lambda at: (word(at + 28) >> 16, word(at + 28) & 0xff))
    coils = packed if len(packed) > len(apart) else apart

    result = []
    for index, (which, label, board, position) in enumerate(devices):
        table = lights if which == LED else coils if which == COIL else None
        if table is None or index not in table:
            continue
        number, order = table[index]
        result.append(Device(which, number, label, boards[board] if board < len(boards) else 0,
                             order, position))
    return result


def read(path, cache=None):
    """The coils and lights of a VPMU ROM set ZIP.

    Reading a game program takes several seconds, so *cache* keeps the result for this exact file.
    """
    info = Path(path).stat()
    stamp = [str(Path(path).resolve()), info.st_size, info.st_mtime_ns]
    if cache is not None:
        try:
            saved = json.loads(Path(cache).read_bytes())
            if (saved["format"] == CACHE_FORMAT and saved["source"] == stamp
                    and all(isinstance(row, list) and len(row) == 6 for row in saved["devices"])):
                return [Device(*row) for row in saved["devices"]]
        except (OSError, ValueError, TypeError, KeyError):
            pass  # missing, damaged or older format: read the program again
    try:
        with ZipFile(path) as archive:
            data = archive.read("game")
    except (BadZipFile, KeyError, EOFError, zlib.error) as exc:
        raise ValueError(f"Cannot read the game program in {path}. {exc}") from exc
    devices = parse(data)
    if cache is not None:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        support.atomic_write(Path(cache), json.dumps(
            {"format": CACHE_FORMAT, "source": stamp, "devices": [astuple(device) for device in devices]}).encode())
    return devices
