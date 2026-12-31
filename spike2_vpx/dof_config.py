"""Locate DirectOutput cabinet and table configuration files."""

from dataclasses import dataclass
from glob import glob
import os
from pathlib import Path
import re
from xml.etree import ElementTree
from xml.parsers import expat

_INI_NAME_RE = re.compile(r"^(directoutputconfig|ledcontrol)(\d*)\.ini$", re.I)
_INI_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_ADDRESSABLE_TOY_KINDS = {"ledstrip", "ws2811strip"}
_RGB_TOY_KINDS = _ADDRESSABLE_TOY_KINDS | {"rgbatoy", "rgbled"}
_EXCLUDED_RGB_WORDS = {
    "button", "buttons", "flipper", "flippers", "sling", "slings", "slingshot",
    "bumper", "bumpers", "flasher", "flashers", "strobe", "beacon", "shaker",
    "knocker", "chime", "chimes",
}
_SIDE_CUE_WORDS = {"blade", "blades", "strip", "strips", "playfield", "pf", "side",
                   "sides", "cab", "cabinet", "rail", "rails", "mx"}


@dataclass(frozen=True)
class Toy:
    name: str
    kind: str
    controller: str
    pixels: int | None

    @property
    def is_addressable(self):
        return self.kind.casefold() in _ADDRESSABLE_TOY_KINDS

    @property
    def is_rgb(self):
        return self.kind.casefold() in _RGB_TOY_KINDS

    @property
    def position(self):
        words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", self.name).lower()))
        if words & _EXCLUDED_RGB_WORDS:
            return ""
        if words & {"speaker", "speakers", "ring", "rings"}:
            return "speaker"
        if "topper" in words:
            return "topper"
        if words & {"undercab", "underglow", "underbody"} or (
                "under" in words and words & {"cab", "cabinet", "strip", "led", "rgb"}):
            return "undercab"
        if self.is_rgb:
            sides = words & {"left", "right"}
            if len(sides) == 1 and (self.is_addressable or (words & _SIDE_CUE_WORDS)):
                return next(iter(sides))
            if self.is_addressable and not (words & {"back", "backboard", "backstrip", "matrix", "rear"}):
                short = words & {"l", "r"}
                if len(short) == 1:
                    return "left" if "l" in short else "right"
            if (words & {"backboard", "backstrip", "rear"}
                    or ("back" in words and (self.is_addressable or (words & {"pf", "playfield", "strip", "mx", "matrix"})))
                    or ("matrix" in words and self.is_addressable)):
                return "back"
        elif words & {"blade", "strip", "playfield", "pf"}:
            sides = words & {"left", "right"}
            if len(sides) == 1:
                return next(iter(sides))
        return ""


@dataclass(frozen=True)
class CabinetInfo:
    path: Path
    controllers: set[str]
    toys: tuple[Toy, ...]


def xml_root(path):
    with path.open("rb") as stream:
        data = stream.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError("The DOF XML file is too large.")

    def _reject_doctype(*_args):
        raise ValueError("DOF XML files do not allow DOCTYPE declarations.")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _reject_doctype
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ElementTree.ParseError(str(exc)) from exc

    root = ElementTree.fromstring(data)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def parse_cabinet_info(root, path):
    """Read controller names and lighting toys from a parsed Cabinet.xml root."""
    if root.tag != "Cabinet":
        raise ValueError("Choose a DOF Cabinet.xml file.")
    controllers = {(entry.findtext("Name") or "").strip() for entry in root.findall("./OutputControllers/*")}
    controllers.discard("")
    toys = []
    for node in root.findall("./Toys/*"):
        if node.tag.casefold() == "ledwizequivalent":
            continue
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
        toys.append(Toy(name, node.tag, (node.findtext("OutputControllerName") or "").strip(), pixels))
    return CabinetInfo(Path(path), controllers, tuple(toys))


def _expand_dof_path(raw, folder, variables):
    expanded = re.sub(r"\{([^{}]+)\}", lambda m: variables.get(m[1].casefold(), m[0]), raw.strip())
    expanded = os.path.expandvars(expanded.replace("\\", os.sep))
    candidate = Path(expanded)
    return candidate if candidate.is_absolute() else folder / candidate


def config_folder(base, *, fallbacks=True):
    """The folder libdof reads under DOFPath, in libdof's own search order.

    libdof takes the first of these holding GlobalConfig_B2SServer.xml and otherwise
    defaults to directoutputconfig. Its last resort, relative to VPX's working
    directory, is not followed here. Without *fallbacks* (an older libdof), only
    directoutputconfig is read.
    """
    base = Path(base)
    if not fallbacks:
        return base / "directoutputconfig"
    for folder in (base / "directoutputconfig", base / "Config", base):
        if (folder / "GlobalConfig_B2SServer.xml").is_file():
            return folder
    return base / "directoutputconfig"


def find_cabinet(dof_dirs):
    """Look for DOF's configured cabinet, then for a conventional Cabinet.xml."""
    default_files = []
    for directory in dict.fromkeys(Path(folder) for folder in dof_dirs if folder):
        root = directory.parent if directory.name.casefold() in ("x86", "x64") else directory
        folders = [
            directory / "directoutputconfig", root / "directoutputconfig",
            directory / "Config", root / "Config",
        ]
        folders.extend((directory, root))
        for folder in dict.fromkeys(folders):
            default_files.append(folder / "Cabinet.xml")
            global_file = folder / "GlobalConfig_B2SServer.xml"
            if not global_file.is_file():
                continue
            config = xml_root(global_file)
            variables = {"globalconfigdir": str(folder), "bindir": str(directory), "dlldir": str(root)}
            patterns = [node.text for node in config.findall("./CabinetConfigFilePatterns/FilePattern")]
            patterns.append(config.findtext("CabinetConfigFilePattern"))
            for pattern in patterns:
                if not pattern or not pattern.strip():
                    continue
                candidate = _expand_dof_path(pattern, folder, variables)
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
    return next((path for path in default_files if path.is_file()), None)


def find_ini_files(ini_dirs):
    """Map DOF controller number -> best matching INI path in *ini_dirs*."""
    found = {}
    for folder in ini_dirs:
        if not folder.is_dir():
            continue
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file():
                continue
            match = _INI_NAME_RE.match(entry.name)
            if not match:
                continue
            kind = match.group(1).casefold()
            number = int(match.group(2)) if match.group(2) else 1
            priority = 0 if kind == "directoutputconfig" else 1
            existing = found.get(number)
            if existing is None or priority < existing[0]:
                found[number] = (priority, entry)
    return {number: entry for number, (_prio, entry) in sorted(found.items())}


def has_config_section(path):
    """Whether a controller INI has the [Config DOF] or [Config outs] section."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    return any(
        match and match.group(1).strip().casefold() in ("config dof", "config outs")
        for match in map(_INI_SECTION_RE.match, text.splitlines())
    )
