"""Prepare link-only ARM libraries for the native guest build."""

import argparse
import hashlib
import io
from pathlib import Path
import tarfile
from urllib.request import urlopen


PACKAGES = (
    ("https://archive.debian.org/debian/pool/main/g/glibc/libc6_2.19-18+deb8u10_armhf.deb",
     "ccfc4a10a1654454ad07ac381d55dc1bfe0787ebbcd87b42ac05402777ce41b5",
     {"libc-2.19.so": "libc.so.6", "libdl-2.19.so": "libdl.so.2"}),
    ("https://archive.debian.org/debian/pool/main/g/gcc-4.9/libgcc1_4.9.2-10+deb8u1_armhf.deb",
     "a456c21c4805a3003586a492af1ddd68083de81f75f3da0807732ad44306541c",
     {"libgcc_s.so.1": "libgcc_s.so.1"}),
)


def deb_data(package):
    if not package.startswith(b"!<arch>\n"):
        raise ValueError("Invalid Debian archive header")
    offset = 8
    while offset + 60 <= len(package):
        header = package[offset:offset + 60]
        if header[58:60] != b"`\n":
            raise ValueError("Invalid Debian archive member")
        name = header[:16].decode("ascii").strip().rstrip("/")
        size = int(header[48:58].decode("ascii").strip())
        start = offset + 60
        end = start + size
        if size < 0 or end > len(package):
            raise ValueError("Truncated Debian archive member")
        if name.startswith("data.tar."):
            return package[start:end]
        offset = end + size % 2
    raise ValueError("Debian archive has no data archive")


def extract_libraries(package, digest, names, destination):
    if hashlib.sha256(package).hexdigest() != digest:
        raise ValueError("ARM sysroot package failed SHA-256 verification")
    found = set()
    with tarfile.open(fileobj=io.BytesIO(deb_data(package)), mode="r:*") as archive:
        for member in archive:
            name = Path(member.name).name
            if name in names and member.isfile():
                if name in found:
                    raise ValueError(f"Duplicate ARM library: {name}")
                stream = archive.extractfile(member)
                if stream is None:
                    raise ValueError(f"Cannot read ARM library: {name}")
                (destination / names[name]).write_bytes(stream.read())
                found.add(name)
    if found != names.keys():
        raise ValueError(f"Missing ARM libraries: {', '.join(sorted(names.keys() - found))}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    lib = args.directory / "lib"
    lib.mkdir(parents=True, exist_ok=False)
    for url, digest, names in PACKAGES:
        with urlopen(url, timeout=120) as response:
            package = response.read()
        extract_libraries(package, digest, names, lib)


if __name__ == "__main__":
    main()
