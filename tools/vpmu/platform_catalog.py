"""Produce the offline inventory from the VPMU helper's linked set tables."""

import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "catalogs/vpmu.json"


def export(builder):
    cmake = (ROOT / "tools/vpmu/CMakeLists.txt").read_text()
    revision = re.search(r"GIT_TAG\s+([a-f0-9]{40})", cmake)[1]
    repository = re.search(r"GIT_REPOSITORY\s+(\S+)", cmake)[1].removesuffix(".git")
    lines = subprocess.check_output([builder, "--platforms"], encoding="utf-8").splitlines()
    sets = {}
    for line in lines:
        kind, key, first, second = line.split("\t")
        if kind == "platform":
            if first in sets or not re.fullmatch("[a-z0-9_]+", first):
                raise ValueError(f"Duplicate or invalid set {first}")
            current = sets[first] = dict(platform=key, title=second, files={})
        elif kind == "required" and sets:
            current.setdefault("required", []).append(key)
        elif kind == "file" and sets:
            current["files"][key] = [int(first), int(second)]
        elif kind == "executable" and sets:
            current["executable"] = {"path": key, "sha256": first}
        elif kind == "version" and sets:
            current["version"] = key
        elif kind == "manufacturer" and sets:
            current["manufacturer"] = key
        elif kind == "alias_of" and sets:
            current["alias_of"] = key
        else:
            raise ValueError(f"Invalid platform record {line}")
    if not {"gbust_117", "godzilla_117h", "pulpf_102", "fh2_11", "evildead_261030", "totanr_0992", "houdini_211025", "tbl_115"} <= sets.keys():
        raise ValueError("Missing platform data from VPMU")
    if not {"acdr_087h", "pokemon_087h", "tfmt_100h"} <= sets.keys():
        raise ValueError("Missing SPIKE 3 platform data from VPMU")
    if not {"bm66_114s", "alien_414", "alienh_14", "alienh_18", "predator_102"} <= sets.keys():
        raise ValueError("Missing VPMU 1.4.6 platform data from VPMU")
    for key, row in sets.items():
        if "manufacturer" in row and not isinstance(row["manufacturer"], str):
            raise ValueError(f"Invalid manufacturer for platform entry {key}")
        if "alias_of" in row and row["alias_of"] not in sets:
            raise ValueError(f"Invalid alias for platform entry {key}")
        if row["platform"] != "spike3":
            continue
        executable = row.get("executable")
        if (not isinstance(executable, dict)
                or not re.fullmatch(r"games/[a-z0-9_]+/game", str(executable.get("path", "")))
                or not re.fullmatch(r"[0-9a-f]{64}|", str(executable.get("sha256", "")))
                or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(row.get("version", "")))):
            raise ValueError(f"Invalid SPIKE 3 platform entry {key}")
    return dict(commit=revision, repository=repository, sets=sets)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("builder", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--upstream", action="store_true", help="Validate the upstream contract without publishing")
    args = parser.parse_args()
    snapshot = export(args.builder.resolve())
    print(len(snapshot["sets"]), "VPMU sets")
    if args.check or args.upstream:
        if not args.upstream and snapshot != json.loads(OUTPUT.read_bytes()):
            raise ValueError("Rebuild catalogs/vpmu.json from the pinned source")
    else:
        OUTPUT.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
