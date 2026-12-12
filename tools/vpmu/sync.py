"""Compare upstream heads, prepare reviewable source updates, refresh optional metadata."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

import community_snapshot
import drivers
import pad_catalog
import platform_catalog
import stage_patcher

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools/vpmu"
SOURCES = {"rom_builder": "VPMUnleashed/vpmu-rom-builder", "vpmu": "VPMUnleashed/vpmu", "patcher": "stenou/vpmu-patcher",
           "pad": "davidvanderburgh/pinball-asset-decryptor"}
CMAKE = (TOOLS / "CMakeLists.txt").read_text()
PINS = {"rom_builder": stage_patcher.ROM_PIN, "vpmu": re.search(r"GIT_TAG\s+([a-f0-9]{40})", CMAKE)[1],
        "patcher": stage_patcher.REVISION, "pad": pad_catalog.PIN}


def upstream():
    heads = {}
    for key, repo in SOURCES.items():
        head = subprocess.check_output(["git", "ls-remote", "--exit-code", f"https://github.com/{repo}.git",
                                        "HEAD"], timeout=45, text=True).split()[0]
        if not re.fullmatch("[0-9a-f]{40}", head):
            raise ValueError(f"Invalid upstream revision for {repo}")
        heads[key] = head
        print(repo, PINS[key], "current" if head == PINS[key] else "available " + head)
    return heads


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(data if isinstance(data, str) else json.dumps(data, indent=2) + "\n")


def candidates(out, heads, args):
    # Never run downloaded patcher code or alter the active checkout.
    dest = out / "tools/vpmu"
    write(dest / "CMakeLists.txt", CMAKE.replace(PINS["vpmu"], heads["vpmu"]))
    write(out / "catalogs/vpmu-drivers.json", drivers.extract(heads["vpmu"]))
    write(dest / "main.cpp", (TOOLS / "main.cpp").read_text(encoding="utf-8"))
    if args.builder:
        if heads["vpmu"] != PINS["vpmu"]:
            raise ValueError("Rebuild the new VPMU revision first. Omit --builder to stage the new CMake pin.")
        snapshot = platform_catalog.export(args.builder.resolve())
        if snapshot != json.loads(platform_catalog.OUTPUT.read_bytes()):
            raise ValueError("The linked helper differs from the pinned metadata.")
        write(out / "catalogs/vpmu.json", snapshot)
    else:
        print("Build staged tools/vpmu and regenerate catalogs/vpmu.json after reviewing the CMake pin.")
    with TemporaryDirectory() as temp:
        repo = args.pad_repo
        if not repo:
            repo = Path(temp) / "pad"
            subprocess.run(["git", "clone", "--no-checkout", "--depth=1",
                            f"https://github.com/{SOURCES['pad']}.git", repo], check=True, timeout=180)
        pad = pad_catalog.export(repo, heads["pad"])
    write(out / "catalogs/pad.json", pad)
    write(dest / "pad_catalog.py", (TOOLS / "pad_catalog.py").read_text().replace(PINS["pad"], heads["pad"]))
    pin = heads["patcher"]
    if pin == stage_patcher.REVISION:
        digest = stage_patcher.DIGEST
    else:
        with urlopen(stage_patcher.URL.replace(stage_patcher.REVISION, pin), timeout=90) as response:
            content = response.read(64 * 1024 * 1024 + 1)
        if len(content) > 64 * 1024 * 1024:
            raise ValueError("Review unexpected patcher archive size")
        with ZipFile(BytesIO(content)) as archive:
            for name in ("LICENSE", "vpmu_patcher/upstream/LICENSE", "vpmu_patcher/cli.py"):
                archive.getinfo(f"vpmu-patcher-{pin}/{name}")
        digest = sha256(content).hexdigest()
    patcher = (TOOLS / "stage_patcher.py").read_text().replace(stage_patcher.REVISION, pin)
    rom_pin = heads["rom_builder"]
    if rom_pin != stage_patcher.ROM_PIN:
        with urlopen(stage_patcher.ROM_URL.replace(stage_patcher.ROM_PIN, rom_pin), timeout=90) as response:
            content = response.read(2 * 1024**2)
        with ZipFile(BytesIO(content)) as archive:
            archive.getinfo(f"vpmu-rom-builder-{rom_pin}/Build-RomSet.ps1")
        patcher = patcher.replace(stage_patcher.ROM_PIN, rom_pin).replace(stage_patcher.ROM_DIGEST,
                                                                        sha256(content).hexdigest())
    write(dest / "stage_patcher.py", patcher.replace(stage_patcher.DIGEST, digest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, help="New review directory, separate from the checkout files")
    parser.add_argument("--builder", type=Path, help="Validate the current pin against this built helper")
    parser.add_argument("--pad-repo", type=Path)
    parser.add_argument("--workbook", type=Path)
    parser.add_argument("--vps", action="store_true")
    parser.add_argument("--rooms", type=Path, help="Complete VRRooms listing snapshot")
    parser.add_argument("--check", action="store_true", help="Exit nonzero on upstream drift")
    args = parser.parse_args()
    if not args.stage and any((args.workbook, args.vps, args.rooms, args.builder, args.pad_repo)):
        parser.error("Refresh options need --stage DIR")
    heads = upstream()
    for name, field in (("CommunityPatches", "captured_utc"), ("VRRooms", "finished_utc")):
        snapshot = max((ROOT / "catalogs").glob(name + "-*.json"))
        print(name, json.loads(snapshot.read_bytes())[field])
    if args.stage:
        out = args.stage.resolve()
        out.mkdir(parents=True, exist_ok=False)
        candidates(out, heads, args)
        if args.workbook:
            community_snapshot.capture(args.workbook, out / "catalogs")
        if args.rooms:
            doc = json.loads(args.rooms.read_bytes())
            if not doc.get("complete") or doc.get("errors") or not doc.get("entries"):
                raise ValueError("Incomplete rooms snapshot")
            stamp = datetime.fromisoformat(doc["finished_utc"]).astimezone(timezone.utc)
            fields = ("path", "name", "kind", "size_bytes", "modified_utc")
            entries = [{k: item[k] for k in fields} for item in doc["entries"]]
            clean = {k: doc[k] for k in ("source", "root", "started_utc", "finished_utc", "files", "folders")}
            write(out / "catalogs" / f"VRRooms-{stamp:%Y%m%dT%H%M%SZ}.json",
                  dict(clean, entries=entries, errors=[], complete=True))
        if args.vps:
            sys.path.insert(0, str(ROOT))
            from spike2_vpx import community
            cache = out / "cache"
            cache.mkdir()
            community.refresh(cache)
        report = dict(checked_utc=datetime.now(timezone.utc).isoformat(), pins=PINS, upstream=heads,
                      files={file.relative_to(out).as_posix(): sha256(file.read_bytes()).hexdigest()
                             for file in out.rglob("*") if file.is_file()})
        write(out / "review.json", report)
        print("Staged review", out)
    if args.check and heads != PINS:
        raise SystemExit("Review changed upstream revisions")


if __name__ == "__main__":
    main()
