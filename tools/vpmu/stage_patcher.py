"""Stage the pinned upstream package, maps and notices for offline runtime use."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys
from urllib.request import urlopen
from zipfile import ZipFile

REVISION = "d3565f577362c0928415173d6b3c98998e706176"  # 0.2.11
DIGEST = "64375db8dce1dfed055a1122ca5bba21a4a448411e6a0437c39c3117370b2830"
URL = f"https://codeload.github.com/stenou/vpmu-patcher/zip/{REVISION}"


def stage(parent, archive_path=None):
    if archive_path:
        data = archive_path.read_bytes()
    else:
        with urlopen(URL, timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unexpected vpmu-patcher archive SHA-256")
    target = parent / "vpmu-patcher"
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(BytesIO(data)) as archive:
        for entry in archive.infolist():
            name = entry.filename.removeprefix(f"vpmu-patcher-{REVISION}/")
            if entry.is_dir() or not (name in ("LICENSE", "README.md", "MAPS.md") or
                                      name.startswith(("maps/", "vpmu_patcher/"))):
                continue
            if any(part in ("", ".", "..") or ":" in part or "\\" in part for part in name.split("/")):
                raise ValueError(f"Unsafe path in the vpmu-patcher archive: {entry.filename}")
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            content = archive.read(entry)
            if path.exists():
                if path.read_bytes() != content:
                    raise ValueError(f"Existing staged file differs: {path}")
                continue
            with path.open("xb") as dest:
                dest.write(content)
    for required in ("LICENSE", "vpmu_patcher/upstream/LICENSE", "vpmu_patcher/cli.py",
                     "maps/godzilla_pro.shadow.json"):
        if not (target / required).is_file():
            raise ValueError(f"Missing patcher file {required}")


if __name__ == "__main__":
    stage(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2])
