"""Offline machine metadata. Platform capabilities and script requirements."""

from functools import lru_cache
import json
from pathlib import Path
import re

CATALOGS = Path(__file__).resolve().parents[1] / "catalogs"
ALL = "All platforms"
SPIKE2 = "Stern SPIKE 2"


@lru_cache(maxsize=4)
def data(folder=CATALOGS):
    def read(name):
        path = folder / name
        return json.loads(path.read_bytes()) if path.is_file() else {}

    pad, vpmu = read("pad.json"), read("vpmu.json")
    names = {key: value.replace("Spike ", "SPIKE ") for key, value in pad.get("platforms", {}).items()}
    names.update(spike1="Stern SPIKE 1", spike2=SPIKE2, cgc="Chicago Gaming", pedretti="Pedretti Gaming")
    return names, pad, vpmu


def options():
    names, _, _ = data()
    return (ALL, *sorted(names.values()))


def machine(key):
    return data()[2].get("sets", {}).get(key, {}) if key else {}


def external(key):
    return machine(key).get("platform") in ("cgc", "pedretti")


def loader(key):
    if key == "pulpf_102":
        return "cgc.vbs"
    return "WPC.vbs" if external(key) else "spike2.vbs"


def identify_zip(members):
    # Only the ZIP directory is inspected. Import checks remain independent.
    _, _, vpmu = data()
    matches = []
    for key, row in vpmu.get("sets", {}).items():
        files = row["files"]
        if files and all(members.get(name) == tuple(spec) for name, spec in files.items()):
            matches.append(key)
    return matches[0] if len(matches) == 1 else ""


def identify_script(script):
    if not re.search(r'(?im)^[ \t]*LoadVPM(?:ALT)?\s+[^\'\r\n]*"(?:wpc|cgc|spike1)\.vbs"', script):
        return ""
    ids = re.findall(r'(?im)^[ \t]*(?:(?:public|private)\s+)?const\s+cgamename\s*=\s*"(\w+)"', script)
    if len(ids) != 1:
        return ""
    key = ids[0].lower()
    _, _, vpmu = data()
    row = vpmu.get("sets", {}).get(key)
    return key if row and row["platform"] != "spike2" else ""


@lru_cache(maxsize=1)
def drivers():
    snapshot = json.loads((CATALOGS / "vpmu-drivers.json").read_bytes())
    if snapshot["commit"] != data()[2]["commit"]:
        raise ValueError("VPMU driver and set catalog revisions differ.")
    return snapshot["games"]
