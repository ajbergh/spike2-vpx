"""Export release metadata from committed PAD maps without executing upstream code."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

PIN = "1e24506defc12143936fe81df596ea4a91b594c1"
OUTPUT = Path(__file__).resolve().parents[2] / "catalogs" / "pad.json"


def export(repo, revision):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

    commit = git("rev-parse", "--verify", revision + "^{commit}").decode().strip()
    rows, other_maps = [], []
    with ZipFile(BytesIO(git("archive", "--format=zip", commit, "tools/spike2_emu/vpx/*.json", "LICENSE"))) as archive:
        license_text = archive.read("LICENSE").decode()
        if "MIT License" not in license_text:
            raise ValueError("Review PAD licensing before updating")
        index = json.loads(archive.read("tools/spike2_emu/vpx/catalog.json"))
        platforms = {key: item["name"] for key, item in index["platforms"].items()}
        listings = index["tables"]
        references = [{k: row.get(k, "") for k in ("platform", "game", "name", "version", "by", "url")}
                      for row in listings if row.get("game")]
        for path in sorted(archive.namelist()):
            if not path.endswith((".shadow.json", ".vpxmap.json")):
                continue
            mapping = json.loads(archive.read(path))
            platform = mapping.get("platform", "spike2")
            table = mapping.get("table") or {}
            if table.get("name"):
                if platform != "spike2":
                    other_maps.append(dict(platform=platform, name=table["name"], game=mapping["title"],
                                           by=table.get("by", ""), url=table.get("url", ""),
                                           file=Path(path).name))
                    continue
                rows.append(dict(title=mapping.get("game") or mapping["title"], name=table["name"],
                                 map_id=mapping["title"], author=table.get("by", ""),
                                 versions=(table.get("script_version") or {}).get("values", []),
                                 url=table.get("url", ""), file=Path(path).name))
    if not rows or not any(row["title"] == "deadpool_pro" for row in rows):
        raise ValueError("PAD map metadata contract changed")
    return dict(commit=commit, license=license_text, tables=rows, references=references,
                other_maps=other_maps, platforms=platforms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo")
    parser.add_argument("--revision", default=PIN)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--package", type=Path, help="Write data and license only to a new ZIP")
    args = parser.parse_args()
    data = export(args.repo, args.revision)
    print(data["commit"], len(data["tables"]), "SPIKE 2 releases")
    if args.check:
        if args.revision == PIN and data != json.loads(OUTPUT.read_bytes()):
            raise ValueError("Regenerate the pinned PAD catalog")
    elif args.revision != PIN:
        raise ValueError("Review the metadata and update PIN before publishing a snapshot")
    else:
        OUTPUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if args.package:
        if data["commit"] != PIN:
            raise ValueError("Only package the pinned revision")
        args.package.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(args.package, "x") as package:
            package.writestr("catalogs/pad.json", json.dumps(data, indent=2) + "\n")
            package.writestr("LICENSE-PAD.txt", data["license"])
