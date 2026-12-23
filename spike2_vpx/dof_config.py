"""Locate DirectOutput cabinet and table configuration files."""

from glob import glob
import os
from pathlib import Path
import re
from xml.etree import ElementTree
from xml.parsers import expat

_INI_NAME_RE = re.compile(r"^(directoutputconfig|ledcontrol)(\d*)\.ini$", re.I)
_INI_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")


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


def _expand_dof_path(raw, folder, variables):
    expanded = re.sub(r"\{([^{}]+)\}", lambda m: variables.get(m[1].casefold(), m[0]), raw.strip())
    expanded = os.path.expandvars(expanded.replace("\\", os.sep))
    candidate = Path(expanded)
    return candidate if candidate.is_absolute() else folder / candidate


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
