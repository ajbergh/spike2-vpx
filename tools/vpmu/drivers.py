"""Extract cabinet switch assignments and LCD geometry directly from the pinned VPMU drivers."""

from pathlib import Path
import re
import subprocess
from urllib.request import urlopen


def extract(pin, checkout=None):
    def read(path):
        if checkout:
            return subprocess.check_output(["git", "-C", checkout, "show", f"{pin}:{path}"]).decode()
        with urlopen(f"https://raw.githubusercontent.com/VPMUnleashed/vpmu/{pin}/{path}", timeout=45) as response:
            return response.read().decode()

    public = read("src/spike2/spike2_public.h")
    default = [int(re.search(rf"#define SPIKE2_LCD_{key}\s+(\d+)", public)[1]) for key in ("WIDTH", "HEIGHT")]
    source = read("src/wpc/spike2.c")
    names = re.search(r"#define SPIKE2_SWITCHES\(([^)]+)\)", source)[1].split(", ")
    records = {}
    for line in source.splitlines():
        if not line.startswith("SPIKE2_INIT"):
            continue
        title, values = re.search(r'"(\w+)".*?SPIKE2_SWITCHES\(([^)]+)\)', line).groups()
        lcd = re.search(r"spike2_lcd\w*,\s*(\d+),\s*(\d+)\)$", line)
        info = dict(lcd=list(map(int, lcd.groups())) if lcd else default,
                    switches=dict(zip(names, map(int, values.split(",")), strict=True)))
        if records.setdefault(title, info) != info:
            raise ValueError(f"Multiple cabinet configurations for {title}")
    if not records or "deadpool_pro" not in records:
        raise ValueError("Missing VPMU driver data")
    return dict(commit=pin, games=records)
