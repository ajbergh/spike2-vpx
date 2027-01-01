"""Offline machine metadata. Platform capabilities and script requirements."""

from functools import lru_cache
import json
from pathlib import Path
import re

CATALOGS = Path(__file__).resolve().parents[1] / "catalogs"
ALL_MAKERS = "All manufacturers"
SPIKE2 = "Stern SPIKE 2"


SPOOKY = "Spooky, American, Dutch, Barrels of Fun, Pinball Brothers, Haggis Pinball, Heighway Pinball & HEXA Pinball"
NAMES = {"spike1": "Stern SPIKE 1", "spike2": SPIKE2, "cgc": "Chicago Gaming", "pedretti": "Pedretti Gaming",
         "totan": "Pedretti Gaming", "spooky": SPOOKY, "proc": SPOOKY, "fast": SPOOKY, "mpf": SPOOKY,
         "pb": SPOOKY}


@lru_cache(maxsize=4)
def _bundled(folder):
    path = Path(folder) / "vpmu.json"
    return NAMES, json.loads(path.read_bytes()) if path.is_file() else {}


_LIBRARY = {"platforms": {}, "roms": {}, "source": None, "merged": None}


def bundled_sets():
    """The sets shipped in catalogs/vpmu.json, without any runtime VPMU library additions."""
    return _bundled(CATALOGS)[1].get("sets", {})


def set_library_catalog(platform_sets, rom_sets, source):
    """Add sets discovered from the installed VPMU library; bundled entries stay authoritative."""
    platform_sets = dict(platform_sets) if isinstance(platform_sets, dict) else {}
    rom_sets = dict(rom_sets) if isinstance(rom_sets, dict) else {}
    names, snapshot = _bundled(CATALOGS)
    merged = None
    if platform_sets:
        merged = {**snapshot, "sets": {**platform_sets, **snapshot.get("sets", {})}}
    _LIBRARY.update(platforms=platform_sets, roms=rom_sets, source=source, merged=merged)


def library_roms():
    """ROM catalog additions from the installed VPMU library, keyed by set name."""
    return dict(_LIBRARY["roms"])


def library_source():
    return _LIBRARY["source"]


def library_active():
    """Whether the runtime overlay currently adds any sets or ROM rows."""
    return bool(_LIBRARY["source"] and (_LIBRARY["platforms"] or _LIBRARY["roms"]))


def data(folder=None):
    """Return the platform display names and the VPMU set catalog."""
    folder = CATALOGS if folder is None else Path(folder)
    names, snapshot = _bundled(folder)
    if folder == CATALOGS and _LIBRARY["merged"] is not None:
        return names, _LIBRARY["merged"]
    return names, snapshot


def manufacturer(key):
    """Who made the machine. The catalog's platforms group several makers together."""
    row = machine(key)
    if isinstance(row.get("manufacturer"), str) and row["manufacturer"]:
        return row["manufacturer"]
    platform = row.get("platform", "")
    prefix = key.split("_")[0]
    if platform in ("spooky", "proc"):
        if prefix in ("houdini", "hotwheels", "tank", "okto", "lov", "bbq"):
            return "American Pinball"
        if prefix in ("tbl", "bop2"):
            return "Dutch Pinball"
        return "Spooky Pinball"
    if platform == "pb" and key.startswith("alienh_"):
        return "Heighway Pinball"
    if platform == "mpf":
        return "HEXA Pinball" if prefix in ("t3m", "spacehunt") else "Haggis Pinball"
    return {"fast": "Barrels of Fun", "pb": "Pinball Brothers",
            "spike1": "Stern", "spike2": "Stern", "cgc": "Chicago Gaming",
            "pedretti": "Pedretti Gaming", "totan": "Pedretti Gaming"}.get(platform, "Other")


def manufacturers():
    return (ALL_MAKERS, *sorted({manufacturer(key) for key in data()[1].get("sets", {})}))


def machine(key):
    return data()[1].get("sets", {}).get(key, {}) if key else {}


def external(key):
    """A machine outside Stern SPIKE that VPX plays through VPMU."""
    return machine(key).get("platform") in ("cgc", "pedretti", "totan", "spooky", "proc", "fast", "mpf", "pb")


def built_in_vpmu(key):
    """Sets that VPMU's own Add a game makes: they need its players, Python or the owner's key."""
    return machine(key).get("platform") in ("spooky", "proc", "fast", "mpf", "pb")


def loader(key):
    """The system script a machine's tables use. Machines VPMU starts itself load none."""
    if built_in_vpmu(key):
        return ""
    if key.startswith("pulpf_"):
        return "cgc.vbs"
    if key.startswith("whirltc_"):
        return "S11.vbs"
    return "WPC.vbs" if external(key) else "spike2.vbs"


def zip_matches(members, expected):
    """Whether ZIP sizes/CRCs match expected files; a zero expected CRC is unknown."""
    for name, spec in expected.items():
        actual = members.get(name)
        if actual is None:
            return False
        try:
            length, checksum = actual
            want_length, want_checksum = spec
        except (TypeError, ValueError):
            return False
        if length != want_length or (want_checksum and checksum != want_checksum):
            return False
    return True


def identify_zip(members):
    # Only the ZIP directory is inspected. Import checks remain independent.
    _, vpmu = data()
    matches = []
    for key, row in vpmu.get("sets", {}).items():
        files = row["files"]
        if files and zip_matches(members, files):
            matches.append(key)
    return matches[0] if len(matches) == 1 else ""


def _statements(script):
    """The script's statements without comments. Quoted text is never split."""
    for line in script.splitlines():
        statement = ""
        for token in re.findall(r'"(?:[^"]|"")*"?|\'.*|:|[^"\':]+', line):
            if token.startswith("'"):
                break
            if token == ":":
                yield statement.strip()
                statement = ""
            else:
                statement += token
        yield statement.strip()


def controller_set(script):
    """The set that the script's own VPMU.Controller is given.

    Only that variable's GameName counts, so FlexDMD, PuP or a wrapper class may set theirs.
    Every value must be a string, or a constant holding one, and they must all agree.
    """
    controllers, assignments, constants, blocks = set(), [], {}, []
    for statement in _statements(script):
        if match := re.match(r'(?i)set\s+(\w+)\s*=\s*createobject\s*\(\s*"VPMU\.Controller"\s*\)$', statement):
            controllers.add(match[1].casefold())
        elif match := re.match(r"(?i)with\s+(.+)$", statement):
            blocks.append(match[1].strip().casefold())
        elif re.match(r"(?i)end\s+with$", statement):
            del blocks[-1:]
        elif match := re.match(r"(?i)(\w*)\s*\.\s*gamename\s*=(.*)$", statement):
            owner = match[1].casefold() or (blocks[-1] if blocks else "")
            assignments.append((owner, match[2].strip()))
        elif match := re.match(r"(?i)(?:(?:public|private)\s+)?const\s+(.*)$", statement):
            for part in re.findall(r'(?:"(?:[^"]|"")*"|[^,"])+', match[1]):
                name, _, value = part.partition("=")
                constants.setdefault(name.strip().casefold(), []).append(value.strip())
    if len(controllers) != 1:
        return ""
    names = set()
    for owner, value in assignments:
        if owner not in controllers:
            continue
        if value.casefold() == "padvpmuset":
            return ""  # PAD's wrapper is checked as a whole by pad_vpmu_set.
        if re.fullmatch(r"\w+", value):
            declared = constants.get(value.casefold(), [])
            value = declared[0] if len(declared) == 1 else ""
        literal = re.fullmatch(r'"(\w+)"', value)
        names.add(literal[1].lower() if literal else "")
    return names.pop() if len(names) == 1 else ""


def identify_script(script):
    """The non-SPIKE set a table runs, or an empty string."""
    name = controller_set(script)
    if external(name):
        return name
    # A WPC.VBS or S11.VBS table makes the controller in a function, so its set is cGameName.
    if not re.search(r'(?im)^[ \t]*LoadVPM(?:ALT)?\s+[^\'\r\n]*"(?:wpc|s11|cgc|spike1)\.vbs"', script):
        return ""
    ids = re.findall(r'(?im)^[ \t]*(?:(?:public|private)\s+)?const\s+cgamename\s*=\s*"(\w+)"', script)
    if len(ids) != 1:
        return ""
    key = ids[0].lower()
    return key if machine(key).get("platform") not in (None, "spike2") else ""
