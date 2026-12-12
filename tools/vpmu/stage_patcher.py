"""Stage the pinned upstream Python package, maps and notices for offline use."""

import hashlib
from io import BytesIO
from pathlib import Path
import shutil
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
    target.mkdir(parents=True)
    with ZipFile(BytesIO(data)) as archive:
        for entry in archive.infolist():
            name = entry.filename.removeprefix(f"vpmu-patcher-{REVISION}/")
            if entry.is_dir() or not (name in ("LICENSE", "README.md", "MAPS.md") or
                                      name.startswith(("maps/", "vpmu_patcher/"))):
                continue
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, path.open("xb") as dest:
                shutil.copyfileobj(source, dest)
    for required in ("LICENSE", "vpmu_patcher/upstream/LICENSE", "vpmu_patcher/cli.py",
                     "maps/godzilla_pro.shadow.json"):
        if not (target / required).is_file():
            raise ValueError(f"Missing patcher file {required}")


ROM_PIN = "a053722da34404102f7bb5ef0b5d3d92863d2d16"
ROM_DIGEST = "7f443f7ac253a6fe79f91f763d7432d5de9ac63441bcae8a8e7dacdfcf952ee8"
ROM_URL = f"https://codeload.github.com/VPMUnleashed/vpmu-rom-builder/zip/{ROM_PIN}"


def stage_rom_builder(parent, archive_path=None):
    if archive_path:
        data = archive_path.read_bytes()
    else:
        with urlopen(ROM_URL, timeout=90) as response:
            data = response.read(2 * 1024**2)
    if hashlib.sha256(data).hexdigest() != ROM_DIGEST:
        raise ValueError("Unexpected VPMU ROM Builder SHA-256")
    target = parent / "vpmu-rom-builder"
    target.mkdir(parents=True)
    with ZipFile(BytesIO(data)) as archive:
        for name in ("LICENSE", "README.md", "Build ROM set.cmd", "Build-RomSet.ps1", "Make-Spike1RomDef.ps1"):
            (target / name).write_bytes(archive.read(f"vpmu-rom-builder-{ROM_PIN}/{name}"))


if __name__ == "__main__":
    parent = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
    if "--rom-builder-only" not in sys.argv:
        stage(parent)
    stage_rom_builder(parent)
