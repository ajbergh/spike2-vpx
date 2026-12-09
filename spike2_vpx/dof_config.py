"""Read and auto-configure DirectOutput cabinet and table INI settings."""

from collections import Counter
from dataclasses import dataclass
from glob import glob
import os
from pathlib import Path
import re
import sys
from xml.etree import ElementTree
from xml.parsers import expat

_VPX_DIR = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
if str(_VPX_DIR) not in sys.path:
    sys.path.insert(0, str(_VPX_DIR))

import padcabinet  # noqa: E402
from spike2_vpx import support  # noqa: E402

_INI_NAME_RE = re.compile(r"^(directoutputconfig|ledcontrol)(\d*)\.ini$", re.I)
_INI_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_E_EVENT_RE = re.compile(r"\bE(\d+)\b", re.I)
_ROM_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_ADDRESSABLE_TOY_KINDS = {"ledstrip", "ws2811strip"}
_RGB_TOY_KINDS = _ADDRESSABLE_TOY_KINDS | {"rgbatoy", "rgbled"}
_EXCLUDED_RGB_WORDS = {
    "button", "buttons", "flipper", "flippers", "sling", "slings", "slingshot",
    "bumper", "bumpers", "flasher", "flashers", "strobe", "beacon", "shaker",
    "knocker", "chime", "chimes",
}
_SIDE_CUE_WORDS = {"blade", "blades", "strip", "strips", "playfield", "pf", "side", "sides", "cab", "cabinet", "rail", "rails", "mx"}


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
        if words & {"undercab", "underglow", "underbody"} or ("under" in words and words & {"cab", "cabinet", "strip", "led", "rgb"}):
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
class LedWizEquivalent:
    number: int
    outputs: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class CabinetInfo:
    path: Path
    controllers: set[str]
    toys: tuple[Toy, ...]
    ledwiz_equivalents: tuple[LedWizEquivalent, ...]


@dataclass(frozen=True)
class IniDocument:
    path: Path
    lines: list[str]
    newline: str
    encoding: str
    section_name: str
    section_start: int | None
    section_end: int | None
    rows: tuple[tuple[int, str, list[str]], ...]
    col_count: int


@dataclass(frozen=True)
class StripColumn:
    ini_path: Path
    controller_number: int
    col: int
    role: str
    toy: Toy
    col_count: int


@dataclass(frozen=True)
class StripTarget:
    ini_path: Path
    controller_number: int
    left_col: int
    right_col: int
    left_toy: Toy
    right_toy: Toy
    col_count: int


@dataclass(frozen=True)
class SyncResult:
    ini_path: Path
    updated_roms: tuple[str, ...]
    already_ok_roms: tuple[str, ...]
    skipped_custom_roms: tuple[str, ...]
    backup_created: bool = False


@dataclass(frozen=True)
class AutoDofPlan:
    mode: str
    active: bool
    base: int
    parts: int
    suggested_base: int
    cabinet_path: Path | None
    cabinet_info: CabinetInfo | None
    ini_files: dict[int, Path]
    target: StripTarget | None
    sync: SyncResult | None
    status: str
    needs_replace: bool = False
    summary_base: int = 0
    columns: tuple[StripColumn, ...] = ()
    sync_results: tuple[SyncResult, ...] = ()


def prepared_expression_plan(plan):
    """Record speaker-scoped events so the bridge can reject old cabinet-wide plans."""
    if not plan.active:
        return (0, 1)
    if plan.summary_base:
        return (plan.base, plan.parts, plan.summary_base, "speakers")
    return (plan.base, plan.parts)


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


def read_cabinet_info(path):
    cabinet_path = Path(path)
    root = xml_root(cabinet_path)
    if root.tag != "Cabinet":
        raise ValueError("Choose a DOF Cabinet.xml file.")
    controllers = {(entry.findtext("Name") or "").strip() for entry in root.findall("./OutputControllers/*")}
    controllers.discard("")
    toys = []
    equivalents = []
    for node in root.findall("./Toys/*"):
        if node.tag.casefold() == "ledwizequivalent":
            try:
                number = int((node.findtext("LedWizNumber") or "").strip())
            except ValueError:
                continue
            outputs = []
            for entry in node.findall("./Outputs/LedWizEquivalentOutput"):
                out_name = (entry.findtext("OutputName") or "").strip()
                try:
                    out_num = int((entry.findtext("LedWizEquivalentOutputNumber") or "").strip())
                except ValueError:
                    continue
                if out_name and out_num > 0:
                    outputs.append((out_num, out_name))
            outputs.sort(key=lambda item: item[0])
            equivalents.append(LedWizEquivalent(number, tuple(outputs)))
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
        toys.append(Toy(name, node.tag, node.findtext("OutputControllerName", "").strip(), pixels))
    return CabinetInfo(cabinet_path, controllers, tuple(toys), tuple(equivalents))


def read_cabinet(path):
    info = read_cabinet_info(path)
    return set(info.controllers), list(info.toys)


def _expand_dof_path(raw, folder, variables):
    expanded = re.sub(r"\{([^{}]+)\}", lambda m: variables.get(m[1].casefold(), m[0]), raw.strip())
    expanded = os.path.expandvars(expanded.replace("\\", os.sep))
    candidate = Path(expanded)
    return candidate if candidate.is_absolute() else folder / candidate


def find_cabinet(dof_dirs, table_file=""):
    """Look for DOF's configured cabinet, then for a conventional Cabinet.xml."""
    table = Path(table_file) if table_file else None
    default_files = []
    for directory in dict.fromkeys(Path(folder) for folder in dof_dirs if folder):
        root = directory.parent if directory.name.casefold() in ("x86", "x64") else directory
        folders = [
            directory / "directoutputconfig", root / "directoutputconfig",
            directory / "Config", root / "Config",
        ]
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
    if table:
        default_files.append(table.parent / "Cabinet.xml")
    return next((path for path in default_files if path.is_file()), None)


def find_ini_dirs(dof_dirs, table_file=""):
    """Return candidate directories for directoutputconfig*.ini / ledcontrol*.ini."""
    table = Path(table_file) if table_file else None
    dirs = []
    for directory in dict.fromkeys(Path(folder) for folder in dof_dirs if folder):
        root = directory.parent if directory.name.casefold() in ("x86", "x64") else directory
        folders = [
            directory / "directoutputconfig", root / "directoutputconfig",
            directory / "Config", root / "Config", directory, root,
        ]
        for folder in dict.fromkeys(folders):
            global_file = folder / "GlobalConfig_B2SServer.xml"
            if not global_file.is_file():
                continue
            try:
                config = xml_root(global_file)
            except (OSError, ElementTree.ParseError):
                config = None
            if config is not None:
                variables = {"globalconfigdir": str(folder), "bindir": str(directory), "dlldir": str(root)}
                if table:
                    variables.update(tablename=table.stem, tabledir=str(table.parent))
                ini_path = (config.findtext("IniFilesPath") or "").strip()
                if ini_path:
                    dirs.append(_expand_dof_path(ini_path, folder, variables))
                for node in config.findall("./IniFilesPathPatterns/FilePattern"):
                    if node.text and node.text.strip():
                        dirs.append(_expand_dof_path(node.text, folder, variables).parent)
            break
        if table:
            dirs.append(table.parent)
        dirs.extend((
            directory / "directoutputconfig", root / "directoutputconfig",
            directory / "Config", root / "Config", directory, root,
        ))
    if table:
        dirs.append(table.parent)
    seen = set()
    ordered = []
    for folder in dirs:
        key = os.path.normcase(os.path.abspath(str(folder)))
        if key not in seen:
            seen.add(key)
            ordered.append(folder)
    return ordered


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


def parse_ini(path):
    """Parse a directoutputconfig/ledcontrol INI file preserving lines, encoding, and newline style."""
    ini_path = Path(path)
    raw = ini_path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    if raw.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
        text = raw.decode("utf-8-sig")
    else:
        try:
            text = raw.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
            encoding = "cp1252"
    lines = text.splitlines()

    sections = {}
    current = None
    start_idx = None
    for idx, line in enumerate(lines):
        header = _INI_SECTION_RE.match(line)
        if header:
            if current is not None:
                sections[current.casefold()] = (current, start_idx, idx)
            current = header.group(1).strip()
            start_idx = idx
    if current is not None:
        sections[current.casefold()] = (current, start_idx, len(lines))

    chosen = sections.get("config dof") or sections.get("config outs")
    if chosen is None:
        return IniDocument(ini_path, lines, newline, encoding, "", None, None, (), 0)

    section_name, s_start, s_end = chosen
    rows = []
    counts = Counter()
    for idx in range(s_start + 1, s_end):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith((";", "#")) or "," not in stripped:
            continue
        parts = stripped.split(",")
        rom = parts[0].strip()
        if not rom:
            continue
        cells = [cell.strip() for cell in parts[1:]]
        rows.append((idx, rom, cells))
        counts[len(cells)] += 1
    col_count = max(counts, key=lambda n: (counts[n], n)) if counts else 0
    return IniDocument(ini_path, lines, newline, encoding, section_name, s_start, s_end, tuple(rows), col_count)


def _load_ini_cache(ini_files):
    docs = {}
    for ini_path in ini_files.values():
        try:
            docs[ini_path] = parse_ini(ini_path)
        except OSError:
            continue
    return docs


def _without_speaker_expression(cell, addressable):
    rules = cell.split("/")
    length = len(padcabinet.STRIP_COLOURS)
    kept = []
    index = 0
    while index < len(rules):
        first = re.match(r"^E(\d+) ", rules[index], re.I)
        if first:
            generated = padcabinet.single_strip_dof_line(
                int(first[1]), addressable=addressable).split("/")
            if rules[index:index + length] == generated:
                index += length
                continue
        kept.append(rules[index])
        index += 1
    return "/".join(kept)


def used_e_events(ini_files, *, exclude_strip_cells=True, parsed_inis=None, side_columns=None, speaker_columns=None):
    """Return all E-event numbers referenced across *ini_files*."""
    docs = parsed_inis if parsed_inis is not None else _load_ini_cache(ini_files)
    used = set()
    for ini_path in ini_files.values():
        doc = docs.get(ini_path)
        if doc is None:
            continue
        for _idx, _rom, cells in doc.rows:
            for index, cell in enumerate(cells):
                column = (ini_path, index)
                if speaker_columns and column in speaker_columns:
                    cell = _without_speaker_expression(cell, speaker_columns[column])
                is_side = side_columns is None or column in side_columns
                if exclude_strip_cells and is_side and padcabinet.parse_strip_dof_cell(cell) is not None:
                    continue
                for token in _E_EVENT_RE.findall(cell):
                    used.add(int(token))
    return used


def _detect_strips_detail(ini_files, roms=(), *, parsed_inis=None, side_columns=None):
    """Return (base, parts, rom, ini_path, has_pair) if any INI has Spike 2 strip rules."""
    docs = parsed_inis if parsed_inis is not None else _load_ini_cache(ini_files)
    wanted = {rom.casefold() for rom in roms if rom}
    fallback = None
    for ini_path in ini_files.values():
        doc = docs.get(ini_path)
        if doc is None:
            continue
        for _idx, rom, cells in doc.rows:
            parsed = [(col_idx, hit) for col_idx, cell in enumerate(cells)
                      if (side_columns is None or (ini_path, col_idx) in side_columns)
                      and (hit := padcabinet.parse_strip_dof_cell(cell)) is not None]
            if not parsed:
                continue
            pair = None
            for idx_a, (base_a, parts_a) in parsed:
                for idx_b, (base_b, parts_b) in parsed:
                    if idx_a != idx_b and parts_a == parts_b and base_b == base_a + parts_a * len(padcabinet.STRIP_COLOURS):
                        pair = (base_a, parts_a, rom, ini_path, True)
                        break
                if pair:
                    break
            candidate = pair or (parsed[0][1][0], parsed[0][1][1], rom, ini_path, False)
            if wanted and rom.casefold() in wanted:
                return candidate
            if fallback is None:
                fallback = candidate
    return fallback


def detect_configured_strips(ini_files, roms=()):
    """Return (base, parts, rom, ini_path) if any INI already has Spike 2 strip rules."""
    detail = _detect_strips_detail(ini_files, roms)
    return detail[:4] if detail is not None else None


def recommended_parts(cabinet_info=None):
    """Choose the best segment count (up to 24) for the cabinet's strip toys."""
    if cabinet_info is None:
        return padcabinet.STRIP_PARTS_MAX
    left_toys = sorted((t for t in cabinet_info.toys if t.position == "left" and t.is_rgb),
                       key=_strip_priority, reverse=True)
    right_toys = sorted((t for t in cabinet_info.toys if t.position == "right" and t.is_rgb),
                        key=_strip_priority, reverse=True)
    if left_toys and right_toys:
        left_top, right_top = left_toys[0], right_toys[0]
        if not left_top.is_addressable and not right_top.is_addressable:
            return 1
        if left_top.pixels and right_top.pixels:
            return max(1, min(padcabinet.STRIP_PARTS_MAX, left_top.pixels, right_top.pixels))
        return padcabinet.STRIP_PARTS_MAX
    if any(t.is_rgb and t.position in ("undercab", "back", "speaker", "topper") for t in cabinet_info.toys):
        return 1
    return padcabinet.STRIP_PARTS_MAX


def _choose_free_event_block_count(count, blocked_events, *, start=padcabinet.SUGGESTED_DOF["strips"]):
    base = max(1, int(start))
    count = max(1, int(count))
    while True:
        conflicts = [n for n in blocked_events if base <= n < base + count]
        if not conflicts:
            return base
        base = ((max(conflicts) // 100) + 1) * 100


def choose_free_event_block(parts, blocked_events, *, start=padcabinet.SUGGESTED_DOF["strips"]):
    """Pick the lowest clean starting E event with no collisions for 2 * parts * 8 events."""
    count = 2 * max(1, parts) * len(padcabinet.STRIP_COLOURS)
    return _choose_free_event_block_count(count, blocked_events, start=start)


def _strip_priority(toy):
    words = set(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", toy.name).lower()))
    score = 0
    if toy.is_addressable:
        score += 10
    elif toy.is_rgb:
        score += 5
    if words & {"pf", "playfield", "blade", "blades", "side", "strip", "strips", "undercab"}:
        score += 4
    if words & {"matrix", "backbox"}:
        score -= 4
    return score


def resolve_strip_targets(cabinet_info, ini_files, *, parsed_inis=None, only_toys=None):
    """Locate all unambiguous cabinet RGB lighting columns across directoutputconfig*.ini files."""
    if cabinet_info is None or not ini_files:
        return []
    docs = parsed_inis if parsed_inis is not None else _load_ini_cache(ini_files)
    toys_by_name = {toy.name.casefold(): toy for toy in cabinet_info.toys}
    from .stern_dof_matrix import panel_widths
    panels = panel_widths(cabinet_info) if only_toys is None else {}
    if only_toys is not None:
        wanted_names = {toy.name.casefold(): ("back", toy) for toy in cabinet_info.toys
                        if toy.is_addressable and toy.name.casefold() in only_toys}
    else:
        best_by_role = {}
        for role in ("left", "right", "undercab", "back", "speaker", "topper"):
            candidates = sorted((t for t in cabinet_info.toys if t.is_rgb and t.position == role
                                 and (role not in ("left", "right", "speaker") or t.name.casefold() not in panels)),
                                key=_strip_priority, reverse=True)
            if candidates:
                best_by_role[role] = candidates[0]
        if not best_by_role:
            return []
        wanted_names = {toy.name.casefold(): (role, toy) for role, toy in best_by_role.items()}

    resolved = []
    seen_cols = set()
    for equivalent in cabinet_info.ledwiz_equivalents:
        ini_path = ini_files.get(equivalent.number)
        if ini_path is None:
            continue
        doc = docs.get(ini_path)
        if doc is None or doc.section_start is None:
            continue
        slots = []
        for out_num, out_name in equivalent.outputs:
            if not slots or slots[-1][1].casefold() != out_name.casefold():
                slots.append([out_num, out_name, 1])
            else:
                slots[-1][2] += 1
        col_count = doc.col_count or len(slots)
        if col_count < 1:
            continue

        slot_to_col = {}
        if len(slots) == col_count:
            for idx in range(len(slots)):
                slot_to_col[idx] = idx + 1
        else:
            all_rgb = all((toys_by_name.get(name.casefold()) is not None and toys_by_name[name.casefold()].is_rgb)
                          for _num, name, _cnt in slots)
            if all_rgb and all((num - 1) % 3 == 0 for num, _name, _cnt in slots):
                for idx, (num, _name, _cnt) in enumerate(slots):
                    col = (num - 1) // 3 + 1
                    if 1 <= col <= col_count:
                        slot_to_col[idx] = col
            else:
                expected_num = 1
                for idx, (num, name, count) in enumerate(slots):
                    if num != expected_num or idx + 1 > col_count:
                        break
                    slot_to_col[idx] = idx + 1
                    toy = toys_by_name.get(name.casefold())
                    width = 3 if (toy is not None and toy.is_rgb) else count
                    expected_num += max(1, width)

        for idx, (_num, name, _cnt) in enumerate(slots):
            match = wanted_names.get(name.casefold())
            col = slot_to_col.get(idx)
            if match is None or col is None:
                continue
            role, toy = match
            key = (os.path.normcase(str(ini_path)), col)
            if key in seen_cols:
                continue
            seen_cols.add(key)
            resolved.append(StripColumn(ini_path, equivalent.number, col, role, toy, col_count))
    return resolved


def resolve_strip_columns(cabinet_info, ini_files, *, parsed_inis=None):
    """Locate the Left and Right strip columns in a directoutputconfig*.ini file."""
    columns = resolve_strip_targets(cabinet_info, ini_files, parsed_inis=parsed_inis)
    by_ini = {}
    for col in columns:
        if col.role in ("left", "right"):
            by_ini.setdefault(col.ini_path, {})[col.role] = col
    for ini_path, pair in by_ini.items():
        if "left" in pair and "right" in pair:
            left, right = pair["left"], pair["right"]
            return StripTarget(ini_path, left.controller_number, left.col, right.col,
                               left.toy, right.toy, left.col_count)
    return None


def _column_rule_text(col, base, parts, speaker_base):
    if col.role == "speaker":
        return padcabinet.single_strip_dof_line(speaker_base, addressable=col.toy.is_addressable)
    return padcabinet.strip_dof_lines(base, parts, addressable=col.toy.is_addressable)[col.role]


def _side_sync_targets(roms, docs, paths):
    """Use each INI's inherited ROM row before creating any exact aliases."""
    names = {path: [rom for _, rom, _ in doc.rows] for path, doc in docs.items()}
    exact = {name.casefold() for roms_in_file in names.values() for name in roms_in_file}
    targets = {path: {} for path in paths}
    for rom in roms:
        folded = rom.casefold()
        inherited = {}
        if folded not in exact:
            for path, roms_in_file in names.items():
                match = next((name for name in roms_in_file if folded.startswith(name.casefold() + "_")), None)
                if match:
                    inherited[path] = match
            if not inherited:
                for path, roms_in_file in names.items():
                    match = next((name for name in roms_in_file if rom.startswith(name)), None)
                    if match:
                        inherited[path] = match
        for path, file_targets in targets.items():
            match = inherited.get(path) if inherited else rom
            if match:
                file_targets.setdefault(match.casefold(), match)
    return targets


def sync_ini_columns(columns, roms, base, parts, *, speaker_base=0, replace_existing=False,
                     parsed_inis=None, allowed_write_root=None, preserve_speaker_rules=False):
    """Write Spike 2 lighting rules across matching columns in one or more INI files."""
    write_root = Path(allowed_write_root).resolve() if allowed_write_root else None
    unique_roms = []
    seen = set()
    for rom in roms:
        clean = (rom or "").strip()
        if clean and _ROM_NAME_RE.match(clean) and clean.casefold() not in seen:
            seen.add(clean.casefold())
            unique_roms.append(clean)

    by_ini = {}
    for col in columns:
        if col.role in ("left", "right") or (col.role == "speaker" and speaker_base and write_root is not None):
            by_ini.setdefault(col.ini_path, []).append(col)

    docs = dict(parsed_inis or {})
    for ini_path in by_ini:
        if ini_path not in docs:
            docs[ini_path] = parse_ini(ini_path)
    targets = _side_sync_targets(unique_roms, docs, by_ini)
    results = []
    for ini_path, ini_cols in by_ini.items():
        if write_root is not None:
            resolved_ini = Path(ini_path).resolve()
            if not resolved_ini.is_relative_to(write_root):
                raise PermissionError(
                    f"Refusing to modify {ini_path.name} outside isolated DOF folder {write_root}."
                )
        doc = docs[ini_path]
        if doc.section_start is None:
            raise ValueError(f"{ini_path.name} has no [Config DOF] section.")
        lines = list(doc.lines)
        col_count = max([doc.col_count, *(col.col_count for col in ini_cols), *(col.col for col in ini_cols)])
        row_by_rom = {rom.casefold(): (line_idx, rom, cells) for line_idx, rom, cells in doc.rows}
        section_end = doc.section_end

        updated = []
        already_ok = []
        skipped_custom = []
        changed = False

        def can_write(cell):
            # DOF Config Tool exports an unassigned output as a literal 0.
            return cell in ("", "0") or padcabinet.parse_strip_dof_cell(cell) is not None or replace_existing

        for rom in targets[ini_path].values():
            existing = row_by_rom.get(rom.casefold())
            if existing is not None:
                line_idx, orig_rom, orig_cells = existing
                cells = list(orig_cells)
                if len(cells) < col_count:
                    cells.extend([""] * (col_count - len(cells)))
                row_changed = False
                row_skipped = False
                row_matched_any = False
                for col in ini_cols:
                    want = _column_rule_text(col, base, parts, speaker_base)
                    if not want:
                        continue
                    cell_idx = col.col - 1
                    current = cells[cell_idx]
                    if col.role != "speaker" and not can_write(current):
                        row_skipped = True
                        continue
                    row_matched_any = True
                    preserve = preserve_speaker_rules and col.role == "speaker"
                    previous = _without_speaker_expression(current, col.toy.is_addressable) if preserve else current
                    if preserve and previous not in ("", "0"):
                        existing_rules = previous.split("/")
                        want = "/".join([*existing_rules, *(rule for rule in want.split("/")
                                                          if rule not in existing_rules)])
                    if current != want:
                        cells[cell_idx] = want
                        row_changed = True
                if row_changed:
                    lines[line_idx] = f"{orig_rom},{','.join(cells)}"
                    updated.append(orig_rom)
                    changed = True
                elif row_matched_any:
                    already_ok.append(orig_rom)
                if row_skipped:
                    skipped_custom.append(orig_rom)
            else:
                cells = [""] * col_count
                for col in ini_cols:
                    want = _column_rule_text(col, base, parts, speaker_base)
                    if want:
                        cells[col.col - 1] = want
                insert_at = section_end
                while insert_at > doc.section_start + 1 and not lines[insert_at - 1].strip():
                    insert_at -= 1
                lines.insert(insert_at, f"{rom},{','.join(cells)}")
                section_end += 1
                updated.append(rom)
                changed = True

        backup_created = False
        if changed:
            backup = ini_path.with_name(ini_path.name + ".spike2vpx.bak")
            if not backup.exists():
                backup.write_bytes(ini_path.read_bytes())
                backup_created = True
            if any(col.role == "speaker" for col in ini_cols):
                speaker_backup = ini_path.with_name(ini_path.name + ".before-speakers.bak")
                if not speaker_backup.exists():
                    with speaker_backup.open("xb") as stream:
                        stream.write(ini_path.read_bytes())
            payload = (doc.newline.join(lines) + doc.newline).encode(doc.encoding, errors="replace")
            support.atomic_write(ini_path, payload)

        results.append(SyncResult(ini_path, tuple(updated), tuple(already_ok), tuple(skipped_custom), backup_created))
    return results


def sync_ini_strips(target, roms, base, parts, *, replace_existing=False):
    """Write Spike 2 strip lines into *target.ini_path* for *roms*, keeping other rows untouched."""
    cols = [
        StripColumn(target.ini_path, target.controller_number, target.left_col, "left", target.left_toy, target.col_count),
        StripColumn(target.ini_path, target.controller_number, target.right_col, "right", target.right_toy, target.col_count),
    ]
    return sync_ini_columns(cols, roms, base, parts, replace_existing=replace_existing)[0]


def table_roms(tables, *, resolve_parent=None):
    """Extract unique B2S/DOF ROM names from a sequence of VPX table paths."""
    roms = []
    seen = set()

    def add(name):
        clean = (name or "").strip()
        if clean and clean.casefold() not in seen:
            seen.add(clean.casefold())
            roms.append(clean)

    for table in tables or ():
        if not table or not Path(table).is_file():
            continue
        rom = padcabinet.rom_name(str(table))
        add(rom)
        if rom and resolve_parent is not None:
            add(resolve_parent(rom, str(table)))
    return roms


def _restore_rgb_rules(columns, write_root):
    """Restore recognized old single-zone cells from the original per-INI backup."""
    root = Path(write_root).resolve()
    by_file = {}
    for col in columns:
        if col.role not in ("left", "right"):
            by_file.setdefault(col.ini_path, []).append(col.col)

    restored = unresolved = 0
    for ini_path, indexes in by_file.items():
        if not ini_path.resolve().is_relative_to(root):
            continue
        current_bytes = ini_path.read_bytes()
        current = parse_ini(ini_path)
        affected = [
            (line_index, rom, cells, col)
            for line_index, rom, cells in current.rows
            for col in indexes
            if col <= len(cells) and (match := padcabinet.parse_strip_dof_cell(cells[col - 1])) and match[1] == 1
        ]
        if not affected:
            continue
        backup = ini_path.with_name(ini_path.name + ".spike2vpx.bak")
        backup_rows = {}
        if backup.is_file() and backup.resolve().is_relative_to(root):
            original = parse_ini(backup)
            columns_match = (current.section_name.casefold() == original.section_name.casefold()
                             and current.col_count == original.col_count)
            current_header = next((line for line in current.lines if line.startswith('# "Rom",')), None)
            original_header = next((line for line in original.lines if line.startswith('# "Rom",')), None)
            if columns_match and current_header == original_header:
                counts = Counter(rom.casefold() for _, rom, _ in original.rows)
                backup_rows = {rom.casefold(): cells for _, rom, cells in original.rows if counts[rom.casefold()] == 1}
        current_counts = Counter(rom.casefold() for _, rom, _ in current.rows)
        lines = list(current.lines)
        changed = 0
        for line_index, rom, cells, col in affected:
            rom_key = rom.casefold()
            prior = backup_rows.get(rom_key)
            if (current_counts[rom_key] != 1 or prior is None or len(cells) != len(prior)
                    or padcabinet.parse_strip_dof_cell(prior[col - 1]) is not None):
                unresolved += 1
                continue
            fields = lines[line_index].split(",")
            fields[col] = prior[col - 1]
            lines[line_index] = ",".join(fields)
            changed += 1
        if changed:
            if ini_path.read_bytes() != current_bytes:
                raise OSError(f"{ini_path.name} changed while restoring RGB rules. Run the scan again.")
            undo = ini_path.with_name(ini_path.name + ".before-side-only.bak")
            try:
                with undo.open("xb") as stream:
                    stream.write(current_bytes)
            except FileExistsError:
                pass
            payload = (current.newline.join(lines) + current.newline).encode(current.encoding)
            support.atomic_write(ini_path, payload)
            restored += changed
    status = f" Restored {restored} regular RGB rules from backup." if restored else ""
    if unresolved:
        status += f" {unresolved} previous RGB rules need a matching backup or a DOF config refresh."
    return status


def auto_configure(dof_dirs, kit, *, table_file="", roms=(), cabinet_path="",
                   replace_existing=False, sync=True, allowed_write_root=None, speaker_source=False,
                   preserve_speaker_rules=False):
    """Inspect DOF cabinet/INI config, pick safe strip settings, and sync INI rows when unambiguous."""
    mode = padcabinet.strip_mode(kit)
    cab_settings = padcabinet.settings(kit)
    cabinet = Path(cabinet_path) if cabinet_path else find_cabinet(dof_dirs, table_file)
    cabinet_info = read_cabinet_info(cabinet) if cabinet and Path(cabinet).is_file() else None
    ini_dirs = find_ini_dirs(dof_dirs, table_file)
    ini_files = find_ini_files(ini_dirs)
    parsed_inis = _load_ini_cache(ini_files)
    all_columns = resolve_strip_targets(cabinet_info, ini_files, parsed_inis=parsed_inis)
    speakers_enabled = speaker_source and mode == "auto" and sync and allowed_write_root is not None
    restore_note = ""
    if sync and allowed_write_root is not None:
        try:
            # Automatic previews have no running game. Leave speaker plans written at launch intact.
            restore_columns = [col for col in all_columns if mode != "auto" or col.role != "speaker"]
            restore_note = _restore_rgb_rules(restore_columns, allowed_write_root)
        except (OSError, ValueError) as exc:
            restore_note = f" Could not restore regular RGB rules: {exc}."
        if restore_note:
            parsed_inis = _load_ini_cache(ini_files)
    # A wide panel can have "left" or "right" in its name. Its physical
    # geometry still excludes it from Expression Lighting side outputs.
    from .stern_dof_matrix import panel_widths
    panels = panel_widths(cabinet_info)
    columns = [col for col in all_columns if col.role in ("left", "right")
               and col.toy.name.casefold() not in panels]
    target = resolve_strip_columns(cabinet_info, ini_files, parsed_inis=parsed_inis) if columns else None
    side_columns = {(col.ini_path, col.col - 1) for col in columns}

    speaker_columns = [col for col in all_columns if speakers_enabled and col.role == "speaker"
                       and col.toy.name.casefold() not in panels]
    speaker_slots = {(col.ini_path, col.col - 1): col.toy.is_addressable for col in speaker_columns}
    blocked = used_e_events(ini_files, parsed_inis=parsed_inis, side_columns=side_columns,
                            speaker_columns=speaker_slots)
    for key in ("dof_start", "dof_lockdown", "dof_shaker"):
        if cab_settings[key]:
            blocked.add(cab_settings[key])

    rec_parts = recommended_parts(cabinet_info)
    detected = _detect_strips_detail(ini_files, roms, parsed_inis=parsed_inis, side_columns=side_columns)
    suggested_base = choose_free_event_block(rec_parts, blocked)

    if mode == "off":
        return AutoDofPlan(mode, False, 0, cab_settings["strip_parts"], suggested_base,
                           cabinet, cabinet_info, ini_files, target, None,
                           "Expression lighting is turned off." + restore_note, columns=tuple(columns))

    if mode == "manual":
        base = cab_settings["dof_strips"]
        parts = cab_settings["strip_parts"]
        sync_results = []
        write_error = None
        if base and sync and target and roms:
            try:
                sync_results = sync_ini_columns(
                    [c for c in columns if c.ini_path == target.ini_path],
                    roms, base, parts, replace_existing=replace_existing, parsed_inis=parsed_inis,
                    allowed_write_root=allowed_write_root,
                )
            except OSError as exc:
                write_error = exc
        first_sync = sync_results[0] if sync_results else None
        if not base:
            status = "Manual mode is selected, but no starting E event is set."
        elif write_error is not None:
            status = f"Manual: E{base}–E{base + 2 * parts * len(padcabinet.STRIP_COLOURS) - 1} ({parts} parts/side), could not write {target.ini_path.name}: {write_error}"
        elif first_sync:
            status = _format_sync_status("Manual", base, parts, columns, sync_results)
        else:
            status = f"Manual: E{base}–E{base + 2 * parts * len(padcabinet.STRIP_COLOURS) - 1} ({parts} parts/side)."
        return AutoDofPlan(mode, bool(base), base, parts, base or suggested_base,
                           cabinet, cabinet_info, ini_files, target, first_sync,
                           status + restore_note, needs_replace=any(r.skipped_custom_roms for r in sync_results),
                           columns=tuple(columns), sync_results=tuple(sync_results))

    # Speaker events have their own range so stale summary rules on the matrix stay idle.
    if columns or speaker_columns:
        parts = rec_parts
        side_count = 2 * parts * len(padcabinet.STRIP_COLOURS)
        base = suggested_base if columns else 0
        if detected and detected[4] and detected[1] == parts:
            existing_base = detected[0]
            if not any(existing_base <= event < existing_base + side_count for event in blocked):
                base = existing_base
        speaker_base = 0
        if speaker_columns:
            speaker_base = _choose_free_event_block_count(
                len(padcabinet.STRIP_COLOURS), blocked,
                start=base + side_count if base else padcabinet.SUGGESTED_DOF["strips"],
            )
        columns += speaker_columns
        sync_results = []
        if sync and roms:
            try:
                sync_results = sync_ini_columns(
                    columns, roms, base, parts, speaker_base=speaker_base,
                    replace_existing=replace_existing, parsed_inis=parsed_inis,
                    allowed_write_root=allowed_write_root,
                    preserve_speaker_rules=preserve_speaker_rules,
                )
            except OSError as exc:
                status = (f"Auto ready: {_event_span_words(base, parts, speaker_base)}, "
                          f"but could not write DOF INI ({exc}). Use Manual to copy DOF lines.")
                return AutoDofPlan(mode, False, 0, parts, base, cabinet, cabinet_info,
                                   ini_files, target, None, status + restore_note, columns=tuple(columns))
        if sync_results:
            status = _format_sync_status("Auto", base, parts, columns, sync_results, speaker_base=speaker_base)
        else:
            status = _format_ready_status(base, parts, columns, speaker_base=speaker_base)
        first_sync = sync_results[0] if sync_results else None
        needs_replace = any(r.skipped_custom_roms for r in sync_results)
        any_live = (not sync_results) or any(r.updated_roms or r.already_ok_roms for r in sync_results)
        return AutoDofPlan(mode, any_live, base if any_live else 0, parts, base or speaker_base,
                           cabinet, cabinet_info, ini_files, target, first_sync,
                           status + restore_note, needs_replace=needs_replace,
                           summary_base=speaker_base if any_live else 0,
                           columns=tuple(columns), sync_results=tuple(sync_results))

    if not cabinet_info:
        why = "No Cabinet.xml detected. Connect DOF or use Browse… below to inspect your cabinet."
    elif not any(t.is_rgb and t.position in ("left", "right")
                 for t in cabinet_info.toys):
        why = "No left or right RGB strip was found in Cabinet.xml."
    elif not ini_files:
        why = "No directoutputconfig*.ini file was found in your DOF Config folder."
    else:
        why = "Could not match your cabinet lighting toys to columns in directoutputconfig*.ini automatically. Switch to Manual to copy DOF lines."
    return AutoDofPlan(mode, False, 0, rec_parts, suggested_base,
                       cabinet, cabinet_info, ini_files, None, None, why)


def _event_span_words(base, parts, speaker_base=0):
    colours = len(padcabinet.STRIP_COLOURS)
    spans = []
    if base:
        spans.append(f"E{base}–E{base + 2 * parts * colours - 1} ({parts} parts/side)")
    if speaker_base:
        spans.append(f"E{speaker_base}–E{speaker_base + colours - 1} (speakers)")
    return " + ".join(spans)


def _format_ready_status(base, parts, columns, *, speaker_base=0):
    inis = ", ".join(dict.fromkeys(col.ini_path.name for col in columns))
    toys = ", ".join(dict.fromkeys(col.toy.name for col in columns))
    return (f"Auto ready: {_event_span_words(base, parts, speaker_base)} "
            f"for {toys} in {inis}. Prepare a game table to add its DOF row.")


def _format_sync_status(prefix, base, parts, columns, sync_results, *, speaker_base=0):
    inis = ", ".join(dict.fromkeys(r.ini_path.name for r in sync_results))
    toys = ", ".join(dict.fromkeys(col.toy.name for col in columns))
    updated = tuple(dict.fromkeys(rom for r in sync_results for rom in r.updated_roms))
    already = tuple(dict.fromkeys(rom for r in sync_results for rom in r.already_ok_roms))
    skipped = tuple(dict.fromkeys(rom for r in sync_results for rom in r.skipped_custom_roms))
    head = f"{prefix}: {_event_span_words(base, parts, speaker_base)} in {inis} ({toys})"
    details = []
    if updated:
        details.append("updated " + ", ".join(updated))
    if already:
        details.append("ready for " + ", ".join(already))
    if skipped:
        details.append("kept existing rules for " + ", ".join(skipped))
    return head + (" · " + "; ".join(details) if details else "") + "."

