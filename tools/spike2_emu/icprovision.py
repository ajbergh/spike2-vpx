#!/usr/bin/env python3
"""Provision an emulated cabinet against this rig's local Insider server."""

import json
import os
from pathlib import Path
import re
import struct
import sys
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
from uuid import UUID


# The game reads the board UUID when the newer registration cache is absent.
BOARD_UUID = 0x1800
UUID_CACHE = 0x1D20
EEPROM_SIZE = 65536

# The ARM readers use slave 0x50, read 18 bytes at 0x1800 and 196 at
# 0x1d20, and check the inverted sums before using the records. Branch
# displacements move between builds. Require both readers to call the same
# EEPROM and checksum functions as each other.
def arm_signature(*words):
    return re.compile(b"".join(
        b"(...\xeb)" if word is None else re.escape(struct.pack("<I", word))
        for word in words
    ), re.DOTALL)


BOARD_READER = arm_signature(
    0xe3a00050, 0xe3a01b06, 0xe3a03012, 0xe28d2008, None, 0xe3500000,
)
BOARD_CHECK = arm_signature(
    0xe28d0008, 0xe3a01010, 0xe1dd41b8, None, 0xe1e00000, 0xe6ff0070, 0xe1540000,
)
CACHE_READER = arm_signature(
    0xe92d4010, 0xe1a02000, 0xe1a04000, 0xe3011d20, 0xe3a00050, 0xe3a030c4,
    None, 0xe3500000, 0x08bd8010, 0xe1a00004, 0xe3a010c2, 0xe1d44cb2,
    None, 0xe1e00000, 0xe6ff3070, 0xe0630004,
)


def uses_board_uuid(image):
    if len(image) < 52 or image[:6] != b"\x7fELF\x01\x01" or image[18:20] != b"\x28\x00":
        return False
    phoff, = struct.unpack_from("<I", image, 28)
    phsize, phcount = struct.unpack_from("<HH", image, 42)
    if phsize < 32 or phoff + phsize * phcount > len(image):
        return False

    def target(match, group):
        relative = int.from_bytes(match[group][:3], "little", signed=True)
        return match.start(group) + 8 + 4 * relative

    for index in range(phcount):
        kind, offset, _, _, length, _, flags, _ = struct.unpack_from(
            "<8I", image, phoff + phsize * index
        )
        if kind != 1 or not flags & 1 or offset + length > len(image):
            continue
        for board in BOARD_READER.finditer(image, offset, offset + length):
            check = BOARD_CHECK.search(image, board.end(), min(board.end() + 64, offset + length))
            if board.start() % 4 or not check or check.start() % 4:
                continue
            for cache in CACHE_READER.finditer(image, offset, offset + length):
                if (cache.start() % 4 == 0 and target(board, 1) == target(cache, 1)
                        and target(check, 1) == target(cache, 2)):
                    return True
    return False


def checksum(data):
    return (~sum(data) & 0xFFFF).to_bytes(2, "little")


def cabinet_serial(chip, title):
    if any(chip[:52]):
        seed = int.from_bytes(chip[:4], "little")
        identity = bytearray()
        for offset in range(4, 52, 4):
            seed = (seed * 0x19660D + 1) & 0xFFFFFFFF
            word = int.from_bytes(chip[offset:offset + 4], "little")
            value = word // max(seed >> 8, 1)
            if value > 255:
                raise ValueError("invalid emulated cabinet identity")
            identity.append(value)
        if identity[10:] != checksum(identity[:10]):
            raise ValueError("unsupported emulated cabinet identity")
        if serial := int.from_bytes(identity[:4], "little"):
            return serial

    # Match the serial the hardware shim supplies for an unconfigured board.
    serial = 0
    for byte in chip[0x100:0x120].split(b"\0")[0]:
        serial = serial * 10 + byte - ord("0") if ord("0") <= byte <= ord("9") else 0
    if serial:
        return serial
    digest = 2166136261
    for byte in title.encode("ascii"):
        digest = ((digest ^ byte) * 16777619) & 0xFFFFFFFF
    return 100000 + digest % 899999


def provision(game, data, local_url, title):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", title):
        raise ValueError("invalid cabinet title")
    if not uses_board_uuid(game.read_bytes()):
        return False

    target = data / f"nvram-{title}.bin"
    source = target if target.is_file() else data / "nvram.bin"
    saved = source.stat() if source.is_file() else None
    chip = bytearray(source.read_bytes() if saved else bytes(EEPROM_SIZE))
    if len(chip) != EEPROM_SIZE:
        raise ValueError("unexpected EEPROM file size")

    cache = chip[UUID_CACHE:UUID_CACHE + 196]
    if cache[-2:] == checksum(cache[:-2]):
        raise ValueError("the cabinet uses the native registration cache")
    record = chip[BOARD_UUID:BOARD_UUID + 18]
    if record[:16] != bytes(16):
        if record[-2:] != checksum(record[:16]):
            raise ValueError("invalid existing machine UUID record")
        uid = UUID(bytes=bytes(record[:16]))
        with urlopen(f"{local_url}/api/v3/game/game_auth/?machine_uuid={uid}", timeout=3) as response:
            return json.load(response)["machine_uuid"] == str(uid)
    if any(record) and record[-2:] != checksum(record[:16]):
        raise ValueError("unrecognized machine UUID record")

    serial = cabinet_serial(chip, title)
    payload = {
        "serial_number": f"SPI-VPX-{serial:06d}",
        "cabinet_title": title,
    }
    req = Request(
        f"{local_url}/api/v3/game/game_register/",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=3) as response:
        uid = UUID(json.load(response)["machine"]["uid"]).bytes
    chip[BOARD_UUID:BOARD_UUID + 18] = uid + checksum(uid)

    # run_game.sh holds the title's save lock while provisioning and booting.
    temp = NamedTemporaryFile(dir=data, prefix=".ic-nvram-", delete=False)
    pending = Path(temp.name)
    try:
        with temp:
            temp.write(chip)
            temp.flush()
            if saved:
                os.chmod(pending, saved.st_mode & 0o777)
            if os.name == "posix" and os.geteuid() == 0:
                owner = saved or data.stat()
                os.fchown(temp.fileno(), owner.st_uid, owner.st_gid)
            os.fsync(temp.fileno())
        os.replace(pending, target)
    finally:
        pending.unlink(missing_ok=True)
    return True


if __name__ == "__main__":
    try:
        title = sys.argv[4]
        if provision(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], title):
            print(f"[ic] {title} has a local machine registration")
    except (OSError, ValueError, KeyError) as error:
        print(f"[ic] local provisioning skipped: {error}", file=sys.stderr)
