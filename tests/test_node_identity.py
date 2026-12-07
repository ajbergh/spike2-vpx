from pathlib import Path
import re
import struct
import sys

RIG = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu"
sys.path.insert(0, str(RIG))
import nbdir  # noqa: E402
from nbdir import mag_sensor_variant  # noqa: E402


def test_node_directory_can_follow_a_match_overlapping_its_aligned_word():
    data_start = 64
    rw_base = 0x006E0000
    records = [(node, node + 2) for node in (2, 4, 14, 0, 1, 12)]
    data = b"".join(struct.pack("<4I", 0, 0x1004, rw_base, 0x04000000 | (node << 16) | code)
                    for node, code in records)
    # The name pointer ends in 6e 00. A match starting there consumes
    # two bytes of the real directory word in every record.
    assert data[10:14] == b"\x6e\x00\x04\x00"
    actual = nbdir.find_node_directory(bytes(data_start) + data, (0, 32, 0x1000),
                                       (data_start, len(data), rw_base))
    assert actual == sorted(records)


def test_catalog_pointer_search_keeps_overlapping_aligned_hits():
    pattern = re.compile(b"\x05\x00\x05\x00")
    assert list(nbdir._aligned_matches(pattern, memoryview(b"\0\0\x05\0\x05\0\x05\0"))) == [4]


def test_reuse_rejects_a_node_table_from_the_previous_reader(tmp_path):
    elf = tmp_path / "game"
    elf.touch()
    existing = tmp_path / "nodes.txt"
    out = tmp_path / "new.txt"
    src = nbdir.source_id(elf, tmp_path)
    previous = f"# nbdir v3 elf=game nodes=1 src={src}\nnode=12 type=coil4node\n"
    existing.write_text(previous, encoding="ascii")
    assert not nbdir.reuse(existing, out, elf, tmp_path)
    assert not out.exists()
    current = previous.replace("# nbdir v3", nbdir.HEADER, 1)
    existing.write_text(current, encoding="ascii")
    assert nbdir.reuse(existing, out, elf, tmp_path)
    assert out.read_text(encoding="ascii") == current


def test_mag_sensor_firmware_variant_uses_validated_header(tmp_path):
    header = bytearray([16, 0, 0, 6] + [0] * 16)
    header[4 + 14] = 0x0F
    header.append(-sum(header) & 0xFF)
    firmware = tmp_path / "magsensornode-LPC812-1_42_0.hex"
    firmware.write_text(":" + header.hex() + "\n", encoding="ascii")
    assert mag_sensor_variant(firmware) == 0x0F

    header[-1] ^= 1
    firmware.write_text(":" + header.hex() + "\n", encoding="ascii")
    assert mag_sensor_variant(firmware) is None
