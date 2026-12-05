"""Refresh the native card status column in the supported table document."""
from pathlib import Path
import json


ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "tools/spike2_emu/vpx/native-tested-builds.json"
TABLES = ROOT / "Docs/Supported-Tables.md"


def main():
    builds = json.loads(CATALOG.read_text(encoding="utf-8"))["builds"]
    lines = TABLES.read_text(encoding="utf-8").splitlines(keepends=True)
    within = False
    for index, line in enumerate(lines):
        if line.startswith("| Stern game |"):
            within = "Tested card builds" in line
            continue
        if not within or line.startswith("| --- "):
            continue
        if not line.startswith("| "):
            within = False
            continue
        columns = line.rstrip().split(" | ")
        table_text = columns[2].casefold()
        titles = (f"{build['edition']} {build['code_version']} on {table} (VPX {build['vpx_build']})"
                  for build in builds for table in build["tables"] if table.casefold() in table_text)
        columns[-1] = (", ".join(dict.fromkeys(titles)) or "Pending") + " |"
        lines[index] = " | ".join(columns) + "\n"
    TABLES.write_text("".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
