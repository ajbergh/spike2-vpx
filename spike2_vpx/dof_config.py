"""Read the DirectOutput cabinet configuration for the setup preview."""

from dataclasses import dataclass
from glob import glob
import os
from pathlib import Path
import re
from xml.etree import ElementTree


@dataclass(frozen=True)
class Toy:
    name: str
    kind: str
    controller: str
    pixels: int | None

    @property
    def position(self):
        words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", self.name).lower()))
        if words & {"speaker", "speakers", "ring", "rings"}:
            return "speaker"
        if "topper" in words:
            return "topper"
        if self.kind.casefold() == "ledstrip" or words & {"blade", "strip", "playfield", "pf"}:
            sides = words & {"left", "right"}
            if len(sides) == 1:
                return next(iter(sides))
        return ""


def xml_root(path):
    with path.open("rb") as stream:
        data = stream.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError("The DOF XML file is too large.")
    root = ElementTree.fromstring(data)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def read_cabinet(path):
    root = xml_root(Path(path))
    if root.tag != "Cabinet":
        raise ValueError("Choose a DOF Cabinet.xml file.")
    controllers = {(entry.findtext("Name") or "").strip() for entry in root.findall("./OutputControllers/*")}
    controllers.discard("")
    toys = []
    for node in root.findall("./Toys/*"):
        name = (node.findtext("Name") or "").strip()
        if not name:
            continue
        pixels = None
        if node.tag.casefold() == "ledstrip":
            try:
                width, height = int(node.findtext("Width", "1")), int(node.findtext("Height", "1"))
                if width > 0 and height > 0:
                    pixels = width * height
            except ValueError:
                pass
        toys.append(Toy(name, node.tag, node.findtext("OutputControllerName", "").strip(), pixels))
    return controllers, toys


def find_cabinet(dof_dirs, table_file=""):
    """Look for DOF's configured cabinet, then for a conventional Cabinet.xml."""
    table = Path(table_file) if table_file else None
    default_files = []
    for directory in dict.fromkeys(Path(folder) for folder in dof_dirs if folder):
        root = directory.parent if directory.name.casefold() in ("x86", "x64") else directory
        folders = [directory / "Config", root / "Config"]
        if table:
            folders.append(table.parent)
        folders.extend((directory, root))
        for folder in dict.fromkeys(folders):
            default_files.append(folder / "Cabinet.xml")
            global_file = folder / "GlobalConfig_B2SServer.xml"
            if not global_file.is_file():
                continue
            config = xml_root(global_file)
            variables = {"globalconfigdir": str(folder), "bindir": str(directory), "dlldir": str(root)}
            if table:
                variables.update(tablename=table.stem, tabledir=str(table.parent))
            patterns = [node.text for node in config.findall("./CabinetConfigFilePatterns/FilePattern")]
            patterns.append(config.findtext("CabinetConfigFilePattern"))
            for pattern in patterns:
                if not pattern or not pattern.strip():
                    continue
                expanded = re.sub(r"\{([^{}]+)\}", lambda m: variables.get(m[1].casefold(), m[0]), pattern.strip())
                expanded = os.path.expandvars(expanded.replace("\\", os.sep))
                candidate = folder / expanded
                if candidate.is_file():
                    return candidate
                matches = sorted(Path(item) for item in glob(str(candidate)) if Path(item).is_file())
                if len(matches) > 1:
                    raise ValueError("The DOF cabinet pattern matches several files. Choose one with Browse…")
                if matches:
                    return matches[0]
            if any(pattern and pattern.strip() for pattern in patterns):
                raise ValueError(f"DOF's cabinet path in {global_file.name} could not be resolved.")
            break
    if table:
        default_files.append(table.parent / "Cabinet.xml")
    return next((path for path in default_files if path.is_file()), None)
