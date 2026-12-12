"""VP Universe DIF Patcher 2.0 compatibility (JojoDiff binary commands)."""

import os
from mmap import mmap, ACCESS_READ
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from spike2_vpx import vpmu_patch

BACK, COPY, DELETE, INSERT, MODIFY = range(0xA2, 0xA7)
MARK = re.compile(rb"\xa7[\xa2-\xa7]")
CHUNK = 1024 * 1024


def operations(data):
    """Yield opcode and a byte count or literal. Length bytes can contain command markers."""
    pos = 0
    while pos < len(data):
        if pos + 2 > len(data) or data[pos] != 0xA7 or not BACK <= data[pos + 1] <= MODIFY:
            raise ValueError("Invalid VP Universe DIF instruction.")
        op = data[pos + 1]
        pos += 2
        if op <= DELETE:
            if pos == len(data):
                raise ValueError("Missing DIF length.")
            first = data[pos]
            pos += 1
            length = first + 1
            if first >= 252:
                width = 1 << (first - 252)
                if pos + width > len(data):
                    raise ValueError("Truncated DIF length.")
                length = int.from_bytes(data[pos:pos + width], "big") + (253 if first == 252 else 0)
                pos += width
            if not length:
                raise ValueError("Invalid zero DIF length.")
            yield op, length
        else:
            start = pos
            while pos < len(data):
                end = min(len(data), pos + CHUNK)
                # Look one byte ahead so an escape at the boundary stays intact.
                for marker in MARK.finditer(data, pos, min(len(data), end + 1)):
                    if marker[0][1] != 0xA7:
                        end = marker.start()
                        break
                    end = max(end, marker.end())
                if end == pos:
                    break
                yield op, data[pos:end].replace(b"\xa7\xa7", b"\xa7")
                pos = end
            if pos == start:
                raise ValueError("Empty literal in DIF.")


def apply(source, data, output, *, limit=4 * 1024**3):
    size = source.seek(0, 2)
    cursor = written = 0
    for op, arg in operations(data):
        if op in (DELETE, BACK):
            cursor += arg if op == DELETE else -arg
            if cursor < 0:
                raise ValueError("DIF seeks before the beginning of the source.")
            continue
        written += arg if op == COPY else len(arg)
        if written > limit:
            raise ValueError("DIF output exceeds the table size limit.")
        if op == COPY:
            if cursor + arg > size:
                raise ValueError("DIF needs a different base table or revision.")
            source.seek(cursor)
            cursor += arg
            while arg:
                block = source.read(min(CHUNK, arg))
                if not block:
                    raise ValueError("The base table changed during patching.")
                output.write(block)
                arg -= len(block)
        else:
            output.write(arg)
            if op == MODIFY:
                cursor += len(arg)
    if not written:
        raise ValueError("Empty DIF output.")


def patch(base, delta, destination):
    """Publish only a new, internally consistent VPX file. Never launch it."""
    base, delta, destination = map(Path, (base, delta, destination))
    if (base.suffix.lower(), delta.suffix.lower(), destination.suffix.lower()) != (".vpx", ".dif", ".vpx"):
        raise ValueError("Choose a .vpx base, a .dif patch and a new .vpx destination.")
    if destination.exists() or destination.with_suffix(".vbs").exists():
        raise ValueError("Choose an unused name with no external .vbs override.")
    vpmu_patch.verify(base)
    with TemporaryDirectory(dir=destination.parent, prefix=".vpu-") as folder:
        pending = Path(folder) / "patched.vpx"
        with base.open("rb") as source, delta.open("rb") as file, pending.open("xb") as output:
            with mmap(file.fileno(), 0, access=ACCESS_READ) as data:
                apply(source, data, output)
        try:
            vpmu_patch.verify(pending)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            raise ValueError("Patched VPX failed verification. Check the exact base table and DIF.") from exc
        _publish(pending, destination)
    return destination


def _publish(pending, destination):
    if os.name == "nt":
        pending.rename(destination)  # Atomic and fails on collision, including on exFAT.
    else:
        destination.hardlink_to(pending)


def _command(output, op, count):
    output.write(bytes((0xA7, op)))
    if count <= 252:
        output.write(bytes((count - 1,)))
    elif count <= 508:
        output.write(bytes((252, count - 253)))
    else:
        width = 2 if count < 2**16 else 4 if count < 2**32 else 8
        output.write(bytes((251 + width.bit_length(),)) + count.to_bytes(width, "big"))


def _literal(output, data, begin, end):
    if begin < end:
        output.write(b"\xa7\xa5")
        for offset in range(begin, end, CHUNK):
            output.write(data[offset:min(offset + CHUNK, end)].replace(b"\xa7", b"\xa7\xa7"))


def encode(original, edited, output):
    """Match moved VPX sectors, comparing actual bytes before emitting any copy."""
    # OLE streams use 512-byte sectors and 64-byte mini-sectors. Limit index
    # memory on large tables by sampling fewer sectors, never by dropping data.
    stride = 512
    while len(original) // stride > 750_000:
        stride *= 2
    index = {}
    for pos in range(0, len(original) - 63, stride):
        index.setdefault(hash(original[pos:pos + 64]), pos)

    cursor = pending = scan = 0
    while scan + 64 <= len(edited):
        key = edited[scan:scan + 64]
        start = cursor + scan - pending
        if original[start:start + 64] != key:
            start = index.get(hash(key))
            if start is None or original[start:start + 64] != key:
                scan += 64
                continue
        # Recover matching bytes before the sector, then extend the run in blocks.
        while scan > pending and start and edited[scan - 1] == original[start - 1]:
            start -= 1
            scan -= 1
        _literal(output, edited, pending, scan)
        if start != cursor:
            _command(output, DELETE if start > cursor else BACK, abs(start - cursor))
        remaining = min(len(original) - start, len(edited) - scan)
        length = 64
        for step in (65536, 4096, 256, 16, 1):
            while length + step <= remaining:
                a, b = start + length, scan + length
                if original[a:a + step] != edited[b:b + step]:
                    break
                length += step
        _command(output, COPY, length)
        cursor = start + length
        pending = scan + length
        scan = (pending + 63) // 64 * 64
    _literal(output, edited, pending, len(edited))


class _Compare:
    """Stream the round trip against the edited table without a second VPX on disk."""

    def __init__(self, edited):
        self.edited = edited
        self.offset = 0

    def write(self, data):
        end = self.offset + len(data)
        if self.edited[self.offset:end] != data:
            raise ValueError("DIF verification failed. The rebuilt table differs from the edited table.")
        self.offset = end


def create(base, edited, destination, progress=lambda message: None):
    """Create a JojoDiff patch only after the decoder reproduces every edited byte."""
    base, edited, destination = map(Path, (base, edited, destination))
    if (base.suffix.lower(), edited.suffix.lower(), destination.suffix.lower()) != (".vpx", ".vpx", ".dif"):
        raise ValueError("Choose two VPX tables and a new .dif file.")
    if destination.exists():
        raise ValueError("Choose an unused DIF filename.")
    if base.samefile(edited):
        raise ValueError("Choose a different edited table.")
    for path in (base, edited):
        progress(f"Checking {path.name}")
        vpmu_patch.verify(path)
    with TemporaryDirectory(dir=destination.parent, prefix=".vpu-") as folder:
        pending = Path(folder) / "new.dif"
        with base.open("rb") as src, edited.open("rb") as target:
            with mmap(src.fileno(), 0, access=ACCESS_READ) as old, mmap(target.fileno(), 0, access=ACCESS_READ) as new:
                if len(old) == len(new) and all(old[i:i + CHUNK] == new[i:i + CHUNK]
                                                for i in range(0, len(old), CHUNK)):
                    raise ValueError("These VPX files are identical. External scripts are separate files.")
                progress("Comparing table streams")
                with pending.open("xb") as output:
                    encode(old, new, output)
                progress("Reapplying the DIF and comparing every byte")
                check = _Compare(new)
                with pending.open("rb") as file, mmap(file.fileno(), 0, access=ACCESS_READ) as data:
                    apply(src, data, check, limit=len(new))
                if check.offset != len(new):
                    raise ValueError("DIF verification failed. The rebuilt table is incomplete.")
        _publish(pending, destination)
    return destination
