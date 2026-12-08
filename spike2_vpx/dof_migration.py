"""Automated VPX 10.9 native DOF discovery, compatibility analysis, migration, and rollback."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from glob import glob
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from xml.parsers import expat

_VPX_DIR = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
if str(_VPX_DIR) not in sys.path:
    sys.path.insert(0, str(_VPX_DIR))

import padcabinet  # noqa: E402
import padlaunch  # noqa: E402
import padvpx  # noqa: E402
import vpxsetup  # noqa: E402
from spike2_vpx import dof_config, support  # noqa: E402

# Verified upstream revisions for VPX 10.9 BGFX x64 build 7092+
UPSTREAM_VPX_BUILD = "10.9.0.7092"
UPSTREAM_VPX_COMMIT = "0001745d2f3338b8fd14be5b464b79e17d4edbce"
UPSTREAM_LIBDOF_COMMIT = "f2a80bf4570ee4476eab36dff46607d92c1c1aa9"
UPSTREAM_LIBDOF_HEAD_VERIFIED = "087c636eb8d3c97596757f3c2f3df56514263507"

DOF_BACKENDS = ("auto", "native", "legacy", "disabled")
DOF_BACKEND_LABELS = {
    "auto": "Automatic (recommended)",
    "native": "Native libdof (VPX 10.9)",
    "legacy": "Legacy DirectOutput",
    "disabled": "Disabled",
}

NATIVE_PLUGIN_DLL = "plugin-dof64.dll"
NATIVE_PLUGIN_CFG = "plugin.cfg"
LIBDOF_DLL = "dof64.dll"
LIBDOF_DEPENDENCY_DLLS = (
    "hidapi64.dll",
    "libftdi164.dll",
    "libserialport64-0.dll",
    "libusb64-1.0.dll",
)
LEGACY_COM_DLL = "DirectOutputComObject.dll"
LEGACY_COM_CLSID = "{A23BFDBC-9A8A-46C0-8672-60F23D54FFB6}"

MANIFEST_NAME = ".spike2vpx-dof-migration.json"
BACKUP_ROOT_NAME = ".spike2vpx-dof-backup"

CONTROLLER_DOF_KEYS = (
    "DOFContactors",
    "DOFKnocker",
    "DOFChimes",
    "DOFBell",
    "DOFGear",
    "DOFShaker",
    "DOFFlippers",
    "DOFTargets",
    "DOFDropTargets",
)

# Verified against vpinball/libdof src/cab/out/OutputControllerList.cpp and README.md
LIBDOF_SUPPORTED_CONTROLLERS = {
    "pinscape": "Pinscape (KL25Z)",
    "pinscapepico": "Pinscape Pico",
    "teensystripcontroller": "Teensy Strip Controller",
    "wemosd1mpstripcontroller": "Wemos D1 Mini Pro Strip Controller",
    "pacled64": "PacLED64",
    "ledwiz": "LED-Wiz",
    "pinone": "PinOne / PinOne Ultra",
    "ft245rbitbangcontroller": "FTDI FT245R Bitbang",
    "nulloutputcontroller": "Null Output Controller (virtual)",
}

LIBDOF_QUALIFICATION_CONTROLLERS = {
    "dudescab": "DudesCab",
    "umxcontroller": "UMXController (DudesCab MX)",
    "artnet": "ArtNet / DMX",
    "pincontrol": "PinControl",
    "pacdrive": "PacDrive",
    "pacuio": "PacUIO",
}

LIBDOF_UNSUPPORTED_CONTROLLERS = {
    "philipshuecontroller": "Philips Hue",
    "philipshue": "Philips Hue",
    "ssfcontroller": "DOF-controlled SSF device",
    "ssf": "DOF-controlled SSF device",
    "directoutputssf": "DOF-controlled SSF device",
    "audiocontroller": "DOF-controlled SSF/Audio device",
    "sainsmart": "SainSmart relay controller",
    "opendmx": "OpenDMX (non-ArtNet)",
    "dmx": "Legacy DMX controller (non-ArtNet)",
}

_DISALLOWED_MIGRATION_SUFFIXES = {
    ".dll", ".exe", ".msi", ".cab", ".log", ".tmp", ".bak", ".pdb",
    ".zip", ".7z", ".rar", ".lnk", ".ocx", ".com", ".bat", ".cmd",
    ".ps1", ".vbs", ".reg", ".sys", ".drv", ".scr",
}
_IMAGE_ASSET_SUFFIXES = {".png", ".bmp", ".gif", ".jpg", ".jpeg"}
_INI_FILE_RE = re.compile(r"^(directoutputconfig|ledcontrol)(\d*)\.ini$", re.I)
_TABLE_MAPPINGS_RE = re.compile(r"^tablemappings\.[a-z0-9]+$", re.I)
_MAX_XML_BYTES = 4_000_000
_MAX_ASSET_BYTES = 32_000_000


@dataclass(frozen=True)
class ControllerCompatEntry:
    name: str
    xml_type: str
    family: str
    status: str  # "upstream_supported" | "needs_qualification" | "unsupported" | "unknown"
    note: str = ""


@dataclass(frozen=True)
class CabinetCompatibility:
    cabinet_path: Path | None
    entries: tuple[ControllerCompatEntry, ...] = ()
    toy_count: int = 0
    warnings: tuple[str, ...] = ()
    parse_error: str = ""

    @property
    def has_unsupported(self) -> bool:
        return any(e.status == "unsupported" for e in self.entries)

    @property
    def has_unknown(self) -> bool:
        return any(e.status == "unknown" for e in self.entries)

    @property
    def has_needs_qualification(self) -> bool:
        return any(e.status == "needs_qualification" for e in self.entries)

    @property
    def native_compatible(self) -> bool:
        return not self.parse_error and not self.has_unsupported


@dataclass(frozen=True)
class Vpx109Context:
    vpx_exe: Path | None
    vpx_dir: Path | None
    vpx_version: tuple[int, ...] | None
    pref_dir: Path
    ini_path: Path
    ini_exists: bool
    ini_source: str  # "cli_override" | "appdata" | "portable" | "default_missing"
    plugin_dof_dir: Path | None
    plugin_dof_dll: Path | None
    libdof_dll: Path | None
    missing_libdof_deps: tuple[str, ...]
    plugin_b2s_dll: Path | None
    plugin_dof_enable: str
    plugin_dof_path_raw: str
    plugin_b2s_enable: str
    plugin_b2s_legacy_enable: str
    plugin_pinmame_enable: str
    controller_dof_prefs: dict[str, str | None]
    effective_base_dir: Path
    effective_config_dir: Path
    native_config_state: str  # "missing" | "valid" | "incomplete" | "conflict"
    native_config_issues: tuple[str, ...]
    previously_migrated: bool
    manifest_path: Path | None
    warnings: tuple[str, ...] = ()

    @property
    def native_plugin_available(self) -> bool:
        return self.plugin_dof_dll is not None and self.plugin_dof_dll.is_file()

    @property
    def libdof_available(self) -> bool:
        return (
            self.libdof_dll is not None
            and self.libdof_dll.is_file()
            and not self.missing_libdof_deps
        )


@dataclass(frozen=True)
class LegacyDofSource:
    root_dir: Path
    config_dir: Path
    origin: str
    global_config_path: Path | None
    cabinet_path: Path | None
    ini_files: dict[int, Path]
    table_mappings_path: Path | None
    shapes_xml_path: Path | None
    shape_assets: tuple[Path, ...]
    table_config_xmls: tuple[Path, ...]
    com_dlls: tuple[Path, ...]
    com_registered: bool
    compatibility: CabinetCompatibility
    issues: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        return bool(self.ini_files or self.cabinet_path or self.global_config_path)

    @property
    def label(self) -> str:
        return f"{self.config_dir} ({self.origin})"


@dataclass(frozen=True)
class DofRuntimeDecision:
    configured_backend: str
    effective_backend: str  # "native_libdof" | "legacy_directoutput" | "disabled" | "unavailable"
    hardware_owner: str
    vpx_plugin_override: bool
    active_config_dirs: tuple[Path, ...]
    is_shared_legacy: bool
    direct_vpx_conflict: bool
    warnings: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class PlannedFileOp:
    action: str  # "create" | "update" | "keep" | "repair" | "rewrite"
    source: Path | None
    destination: Path
    relative_name: str
    note: str = ""
    preserved_spike2_roms: tuple[str, ...] = ()


@dataclass(frozen=True)
class MigrationPlan:
    mode: str  # "import" | "repair" | "refresh"
    source: LegacyDofSource
    vpx_context: Vpx109Context
    dest_base_dir: Path
    dest_config_dir: Path
    operations: tuple[PlannedFileOp, ...]
    ini_changes: dict[str, dict[str, str]]
    configure_vpx_ini: bool
    destination_has_custom_files: bool
    compatibility: CabinetCompatibility
    warnings: tuple[str, ...]
    blocking_errors: tuple[str, ...]

    @property
    def can_apply(self) -> bool:
        return not self.blocking_errors


@dataclass(frozen=True)
class MigrationResult:
    success: bool
    dest_base_dir: Path
    dest_config_dir: Path
    created_files: tuple[Path, ...]
    updated_files: tuple[Path, ...]
    kept_files: tuple[Path, ...]
    preserved_spike2_roms: tuple[str, ...]
    backup_dir: Path | None
    manifest_path: Path | None
    already_up_to_date: bool = False
    warnings: tuple[str, ...] = ()
    validation_errors: tuple[str, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class RollbackResult:
    success: bool
    restored_files: tuple[Path, ...]
    removed_files: tuple[Path, ...]
    ini_restored: bool
    message: str


@dataclass(frozen=True)
class DofSetupAssessment:
    state: str
    detail: str
    action: str
    action_label: str
    vpx_context: Vpx109Context
    legacy_sources: tuple[LegacyDofSource, ...]
    runtime: DofRuntimeDecision
    native_compatibility: CabinetCompatibility | None
    warnings: tuple[str, ...] = ()
    legacy_player: Path | None = None


# ------------------------------------------------------------------ safety --


def _norm_key(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        if callable(is_junction) and is_junction():
            return True
    except OSError:
        return True
    return False


def _has_unsafe_reparse_ancestor(path: Path, *, stop_at: Path | None = None) -> bool:
    current = path
    stop_key = _norm_key(stop_at) if stop_at is not None else ""
    visited = set()
    while True:
        key = _norm_key(current)
        if key in visited:
            break
        visited.add(key)
        if current.exists() and _is_reparse_or_symlink(current):
            return True
        if stop_key and key == stop_key:
            break
        parent = current.parent
        if parent == current:
            break
        current = parent
    return False


def _paths_overlap(first: Path, second: Path) -> bool:
    a = _norm_key(first)
    b = _norm_key(second)
    if a == b:
        return True
    try:
        common = os.path.commonpath([a, b])
    except ValueError:
        return False
    return common == a or common == b


def _is_reserved_name(name: str) -> bool:
    is_reserved = getattr(ntpath, "isreserved", None)
    if is_reserved is not None:
        return bool(is_reserved(name))
    return PureWindowsPath(name).is_reserved()


def _safe_destination_child(dest_root: Path, relative: str) -> Path:
    clean = relative.replace("\\", "/").strip("/")
    if not clean or ":" in clean:
        raise ValueError(f"Unsafe destination filename: {relative!r}")
    parts = clean.split("/")
    for part in parts:
        if part in ("", ".", "..") or _is_reserved_name(part) or any(c in part for c in '<>:"|?*\x00'):
            raise ValueError(f"Unsafe destination path segment: {relative!r}")
    candidate = (dest_root / Path(*parts)).resolve()
    root_resolved = dest_root.resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"Destination path escapes target directory: {relative!r}")
    return candidate


def _is_disallowed_file(path: Path) -> bool:
    return path.suffix.casefold() in _DISALLOWED_MIGRATION_SUFFIXES


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _read_text_preserving_format(path: Path) -> tuple[str, str, str]:
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig", newline
    try:
        return raw.decode("utf-8"), "utf-8", newline
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "cp1252", newline


def safe_xml_parse(path: Path) -> ElementTree.Element:
    """Parse an XML file while rejecting DTD/ENTITY declarations and oversized payloads."""
    if _is_reparse_or_symlink(path):
        raise ValueError(f"Refusing to read XML through a symlink or junction: {path}")
    with path.open("rb") as stream:
        data = stream.read(_MAX_XML_BYTES + 1)
    if len(data) > _MAX_XML_BYTES:
        raise ValueError(f"XML file exceeds maximum supported size ({_MAX_XML_BYTES} bytes): {path.name}")

    def _reject_doctype(*_args):
        raise ValueError(f"XML DOCTYPE/entity declarations are not permitted: {path.name}")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _reject_doctype
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ElementTree.ParseError(str(exc)) from exc

    root = ElementTree.fromstring(data)
    for node in root.iter():
        if "}" in node.tag:
            node.tag = node.tag.rsplit("}", 1)[-1]
    return root


def _expand_dof_pattern(raw: str, base_folder: Path, variables: dict[str, str]) -> Path:
    def replace_var(match: re.Match) -> str:
        key = match.group(1).casefold()
        return variables.get(key, match.group(0))

    expanded = re.sub(r"\{([^{}]+)\}", replace_var, raw.strip())
    expanded = os.path.expandvars(expanded)
    normalized = expanded.replace("\\", os.sep).replace("/", os.sep)
    candidate = Path(normalized)
    if candidate.is_absolute():
        return candidate
    return base_folder / candidate


def _case_insensitive_file(directory: Path, filename: str) -> Path | None:
    direct = directory / filename
    if direct.is_file():
        return direct
    if not directory.is_dir():
        return None
    wanted = filename.casefold()
    try:
        for entry in directory.iterdir():
            if entry.is_file() and entry.name.casefold() == wanted:
                return entry
    except OSError:
        return None
    return None


# ----------------------------------------------------------- compatibility --


def analyze_cabinet_compatibility(cabinet_path: Path | None) -> CabinetCompatibility:
    """Statically parse Cabinet.xml and classify output controllers against libdof."""
    if cabinet_path is None or not Path(cabinet_path).is_file():
        return CabinetCompatibility(cabinet_path=cabinet_path)
    path = Path(cabinet_path)
    try:
        root = safe_xml_parse(path)
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        return CabinetCompatibility(cabinet_path=path, parse_error=str(exc))
    if root.tag != "Cabinet":
        return CabinetCompatibility(cabinet_path=path, parse_error="Root XML element is not <Cabinet>.")

    entries: list[ControllerCompatEntry] = []
    warnings: list[str] = []
    for node in root.findall("./OutputControllers/*"):
        xml_type = node.tag
        key = xml_type.casefold()
        name = (node.findtext("Name") or "").strip() or xml_type
        note = ""
        if key in LIBDOF_SUPPORTED_CONTROLLERS:
            family = LIBDOF_SUPPORTED_CONTROLLERS[key]
            status = "upstream_supported"
            if key == "pinone":
                com_port = (node.findtext("ComPort") or node.findtext("ComPortName") or "").strip()
                if com_port and com_port.upper() != "HID":
                    note = (
                        f"Configured with ComPort={com_port}. PinOne Ultra / current firmware uses "
                        "ComPort=HID in libdof; opening the Ultra's USB serial port can trigger bootloader mode."
                    )
                    warnings.append(f"{name} (PinOne): {note}")
        elif key in LIBDOF_QUALIFICATION_CONTROLLERS:
            family = LIBDOF_QUALIFICATION_CONTROLLERS[key]
            status = "needs_qualification"
            note = "Implemented in upstream libdof, but requires physical cabinet qualification."
            warnings.append(f"{name} ({family}): {note}")
        elif key in LIBDOF_UNSUPPORTED_CONTROLLERS:
            family = LIBDOF_UNSUPPORTED_CONTROLLERS[key]
            status = "unsupported"
            note = (
                f"{family} is not implemented in VPX 10.9's bundled libdof. "
                "Use the Legacy DirectOutput backend if you rely on this controller."
            )
            warnings.append(f"{name} ({family}): {note}")
        else:
            family = xml_type
            status = "unknown"
            note = (
                f"Unrecognized controller type '{xml_type}'. libdof skips unknown controller types; "
                "verify on your cabinet or use Legacy DirectOutput if required."
            )
            warnings.append(f"{name} ({xml_type}): {note}")
        entries.append(ControllerCompatEntry(name=name, xml_type=xml_type, family=family, status=status, note=note))

    toy_count = sum(
        1 for node in root.findall("./Toys/*")
        if node.tag.casefold() != "ledwizequivalent" and (node.findtext("Name") or "").strip()
    )
    return CabinetCompatibility(
        cabinet_path=path,
        entries=tuple(entries),
        toy_count=toy_count,
        warnings=tuple(warnings),
    )


# ------------------------------------------------------- VPX 10.9 discovery --


def extract_cli_ini_override(vpx_arguments: str) -> Path | None:
    """Return explicit -Ini <path> from custom VPX launch arguments, if present."""
    text = (vpx_arguments or "").strip()
    if not text:
        return None
    # Lightweight Windows-compatible argument tokenizer that also works on non-Windows tests.
    tokens = _tokenize_vpx_args(text)
    for idx, token in enumerate(tokens):
        if token.casefold() in ("-ini", "/ini") and idx + 1 < len(tokens):
            raw = tokens[idx + 1].strip()
            if raw:
                return Path(raw)
    return None


def _tokenize_vpx_args(text: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    in_quotes = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            in_quotes = not in_quotes
        elif ch.isspace() and not in_quotes:
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(ch)
        i += 1
    if current:
        tokens.append("".join(current))
    return tokens


def _selected_vpx_executable(vpx_exe=None, *, setup_settings=None, kit=None) -> Path | None:
    if vpx_exe:
        return Path(vpx_exe)
    settings = setup_settings
    if settings is None:
        setup_path = Path(padlaunch.DATA_ROOT) / "setup.json"
        try:
            loaded = json.loads(setup_path.read_text(encoding="utf-8"))
            settings = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            settings = {}
    if isinstance(settings, dict):
        saved_exe = settings.get("vpx_exe")
        if isinstance(saved_exe, str) and saved_exe.strip():
            return Path(saved_exe)
        saved_dir = settings.get("vpx_dir")
        if isinstance(saved_dir, str) and saved_dir.strip():
            return Path(saved_dir) / vpxsetup.VPX_BGFX
    if kit is None:
        try:
            kit = padlaunch.kit_load()
        except Exception:  # noqa: BLE001
            kit = {}
    if isinstance(kit, dict):
        vpx_dir = kit.get("vpx")
        if isinstance(vpx_dir, str) and vpx_dir.strip():
            return Path(vpx_dir) / vpxsetup.VPX_BGFX
    return None


def _find_plugin_file(search_roots: list[Path], rel_parts: tuple[str, ...]) -> Path | None:
    for root in search_roots:
        candidate = root.joinpath(*rel_parts)
        if candidate.is_file():
            return candidate
    return None


def _inspect_native_config_dir(config_dir: Path) -> tuple[str, tuple[str, ...], bool, Path | None]:
    """Inspect a native directoutputconfig directory without modifying it."""
    manifest = config_dir / MANIFEST_NAME
    previously_migrated = manifest.is_file()
    if not config_dir.is_dir():
        return "missing", (), False, None

    issues: list[str] = []
    global_xml = _case_insensitive_file(config_dir, "GlobalConfig_B2SServer.xml")
    ini_files = dof_config.find_ini_files([config_dir])
    cabinet_path = None

    if global_xml is None:
        issues.append("GlobalConfig_B2SServer.xml is missing.")
    else:
        try:
            root = safe_xml_parse(global_xml)
            if root.tag != "GlobalConfig":
                issues.append("GlobalConfig_B2SServer.xml does not have a <GlobalConfig> root element.")
            else:
                variables = {
                    "globalconfigdir": str(config_dir),
                    "globalconfigdirectory": str(config_dir),
                    "dlldir": str(config_dir.parent),
                    "dlldirectory": str(config_dir.parent),
                    "bindir": str(config_dir.parent),
                }
                pattern = (root.findtext("CabinetConfigFilePattern") or "").strip()
                if pattern:
                    candidate = _expand_dof_pattern(pattern, config_dir, variables)
                    if candidate.is_file():
                        cabinet_path = candidate
                    else:
                        matches = sorted(Path(p) for p in glob(str(candidate)) if Path(p).is_file())
                        if matches:
                            cabinet_path = matches[0]
                        else:
                            issues.append(f"Referenced cabinet file not found: {pattern}")
                elif root.findall("./CabinetConfigFilePatterns/FilePattern"):
                    issues.append(
                        "GlobalConfig_B2SServer.xml uses <CabinetConfigFilePatterns> instead of "
                        "<CabinetConfigFilePattern>; libdof only reads singular <CabinetConfigFilePattern>."
                    )
                ini_path_raw = (root.findtext("IniFilesPath") or "").strip()
                if ini_path_raw:
                    ini_target = _expand_dof_pattern(ini_path_raw, config_dir, variables)
                    if not ini_target.is_dir():
                        issues.append(f"Configured IniFilesPath does not exist: {ini_path_raw}")
                    elif not _paths_overlap(ini_target, config_dir):
                        issues.append(
                            f"GlobalConfig_B2SServer.xml IniFilesPath points outside VPX 10.9 ({ini_path_raw})."
                        )
        except (OSError, ValueError, ElementTree.ParseError) as exc:
            issues.append(f"GlobalConfig_B2SServer.xml is invalid: {exc}")

    if cabinet_path is None:
        default_cab = _case_insensitive_file(config_dir, "Cabinet.xml")
        if default_cab is not None:
            cabinet_path = default_cab

    if cabinet_path is not None:
        compat = analyze_cabinet_compatibility(cabinet_path)
        if compat.parse_error:
            issues.append(f"{cabinet_path.name} is invalid: {compat.parse_error}")

    if not ini_files:
        issues.append("No directoutputconfig*.ini or ledcontrol*.ini files found.")

    if not ini_files and global_xml is None and cabinet_path is None:
        return "missing", (), previously_migrated, manifest if previously_migrated else None
    if issues:
        return "incomplete", tuple(issues), previously_migrated, manifest if previously_migrated else None
    return "valid", (), previously_migrated, manifest if previously_migrated else None


def resolve_vpx_10_9_context(
    vpx_exe: Path | str | None = None,
    *,
    vpx_arguments: str = "",
    appdata: Path | str | None = None,
    setup_settings: dict | None = None,
    kit: dict | None = None,
) -> Vpx109Context:
    """Deterministically resolve VPX 10.9 paths, INI settings, plugins, and native DOF state."""
    selected = _selected_vpx_executable(vpx_exe, setup_settings=setup_settings, kit=kit)
    exe, vpx_arguments = vpxsetup.dof_bgfx_selection(selected, setup_settings or {}, vpx_arguments)
    vpx_dir = exe.parent if exe is not None else None
    version = vpxsetup.vpx_file_version(str(exe)) if exe is not None and exe.is_file() else None

    appdata_base = Path(appdata) if appdata is not None else Path(
        os.environ.get("APPDATA") or os.path.expanduser("~")
    )
    pref_dir = appdata_base / "VPinballX" / "10.9"
    default_ini = pref_dir / "VPinballX.ini"
    portable_ini = (vpx_dir / "VPinballX.ini") if vpx_dir is not None else None
    cli_ini = extract_cli_ini_override(vpx_arguments)

    warnings: list[str] = []
    if cli_ini is not None:
        ini_path = cli_ini
        ini_source = "cli_override"
    elif default_ini.is_file():
        ini_path = default_ini
        ini_source = "appdata"
        if portable_ini is not None and portable_ini.is_file() and _norm_key(portable_ini) != _norm_key(default_ini):
            warnings.append(
                f"Both {default_ini} and portable {portable_ini} exist; VPX 10.9 uses {default_ini} by default."
            )
    elif portable_ini is not None and portable_ini.is_file():
        ini_path = portable_ini
        ini_source = "portable"
    else:
        ini_path = default_ini
        ini_source = "default_missing"

    ini_exists = ini_path.is_file()

    def read_ini(section: str, keys: tuple[str, ...]) -> dict[str, str | None]:
        if not ini_exists:
            return {k: None for k in keys}
        return padvpx.vpx_ini_get(keys, section=section, path=str(ini_path))

    dof_vals = read_ini("Plugin.DOF", ("Enable", "DOFPath"))
    b2s_vals = read_ini("Plugin.B2S", ("Enable",))
    b2s_legacy_vals = read_ini("Plugin.B2SLegacy", ("Enable",))
    pinmame_vals = read_ini("Plugin.PinMAME", ("Enable",))
    controller_prefs = read_ini("Controller", CONTROLLER_DOF_KEYS)

    dof_enable = (dof_vals.get("Enable") or "").strip()
    dof_path_raw = (dof_vals.get("DOFPath") or "").strip()
    b2s_enable = (b2s_vals.get("Enable") or "").strip()
    b2s_legacy_enable = (b2s_legacy_vals.get("Enable") or "").strip()
    pinmame_enable = (pinmame_vals.get("Enable") or "").strip()

    # Plugin discovery matches VPX 10.9 FileLocator::GetPluginFolders():
    # <exe_dir>\plugins first, then <prefPath>\plugins.
    plugin_roots: list[Path] = []
    if vpx_dir is not None and (vpx_dir / "plugins").is_dir():
        plugin_roots.append(vpx_dir / "plugins")
    if (pref_dir / "plugins").is_dir():
        plugin_roots.append(pref_dir / "plugins")

    plugin_dof_dll = _find_plugin_file(plugin_roots, ("dof", NATIVE_PLUGIN_DLL))
    libdof_dll = _find_plugin_file(plugin_roots, ("dof", LIBDOF_DLL))
    plugin_dof_dir = (libdof_dll or plugin_dof_dll).parent if (libdof_dll or plugin_dof_dll) else None
    missing_deps: tuple[str, ...] = ()
    if libdof_dll is not None:
        missing_deps = tuple(
            dep for dep in LIBDOF_DEPENDENCY_DLLS
            if not (libdof_dll.parent / dep).is_file()
        )
        if missing_deps:
            warnings.append(
                f"VPX 10.9 libdof is missing dependency DLL(s) in {libdof_dll.parent}: "
                + ", ".join(missing_deps)
            )
    plugin_b2s_dll = _find_plugin_file(plugin_roots, ("b2s", "plugin-b2s64.dll"))

    # Resolve effective base directory for libdof (parent of directoutputconfig\).
    conflict_issues: list[str] = []
    if dof_path_raw:
        raw_path = Path(os.path.expandvars(dof_path_raw.replace("\\", os.sep)))
        if raw_path.name.casefold() == "directoutputconfig":
            effective_base_dir = raw_path.parent
            conflict_issues.append(
                f"[Plugin.DOF] DOFPath points directly to '{raw_path.name}' ({dof_path_raw}). "
                f"VPX 10.9 expects the parent folder ({effective_base_dir}) so libdof does not look for "
                "directoutputconfig\\directoutputconfig."
            )
        else:
            effective_base_dir = raw_path
    else:
        effective_base_dir = pref_dir
        if ini_source == "portable" and vpx_dir is not None and (vpx_dir / "directoutputconfig").is_dir():
            if not (pref_dir / "directoutputconfig").is_dir():
                warnings.append(
                    f"Portable directoutputconfig exists at {vpx_dir / 'directoutputconfig'}, "
                    "but [Plugin.DOF] DOFPath is empty; VPX 10.9 defaults to %APPDATA%\\VPinballX\\10.9 unless DOFPath is set."
                )

    effective_config_dir = effective_base_dir / "directoutputconfig"

    if b2s_enable == "1" and b2s_legacy_enable == "1":
        conflict_issues.append(
            "Both [Plugin.B2S] and [Plugin.B2SLegacy] are enabled in VPinballX.ini. Disable B2SLegacy."
        )

    cfg_state, cfg_issues, previously_migrated, manifest_path = _inspect_native_config_dir(effective_config_dir)
    if conflict_issues:
        native_state = "conflict"
        all_issues = tuple([*conflict_issues, *cfg_issues])
    else:
        native_state = cfg_state
        all_issues = cfg_issues

    return Vpx109Context(
        vpx_exe=exe,
        vpx_dir=vpx_dir,
        vpx_version=version,
        pref_dir=pref_dir,
        ini_path=ini_path,
        ini_exists=ini_exists,
        ini_source=ini_source,
        plugin_dof_dir=plugin_dof_dir,
        plugin_dof_dll=plugin_dof_dll,
        libdof_dll=libdof_dll,
        missing_libdof_deps=missing_deps,
        plugin_b2s_dll=plugin_b2s_dll,
        plugin_dof_enable=dof_enable,
        plugin_dof_path_raw=dof_path_raw,
        plugin_b2s_enable=b2s_enable,
        plugin_b2s_legacy_enable=b2s_legacy_enable,
        plugin_pinmame_enable=pinmame_enable,
        controller_dof_prefs=controller_prefs,
        effective_base_dir=effective_base_dir,
        effective_config_dir=effective_config_dir,
        native_config_state=native_state,
        native_config_issues=all_issues,
        previously_migrated=previously_migrated,
        manifest_path=manifest_path,
        warnings=tuple(warnings),
    )


# ------------------------------------------------------- legacy discovery ---


def _resolve_windows_shortcut(lnk_path: Path) -> Path | None:
    if sys.platform != "win32" or not lnk_path.is_file():
        return None
    try:
        import win32com.client
        target = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(lnk_path)).TargetPath
        if target and os.path.isdir(target):
            return Path(target)
    except Exception:  # noqa: BLE001
        pass
    return None


def _registry_legacy_candidates() -> tuple[list[tuple[Path, str]], bool]:
    """Query Windows registry (read-only) for legacy DirectOutput and B2S paths."""
    found: list[tuple[Path, str]] = []
    com_registered = False
    if sys.platform != "win32":
        return found, com_registered
    try:
        import winreg
    except ImportError:
        return found, com_registered

    views = (
        ("64-bit", winreg.KEY_WOW64_64KEY),
        ("32-bit", winreg.KEY_WOW64_32KEY),
    )

    for hive_name, hive in (("HKCU", winreg.HKEY_CURRENT_USER), ("HKLM", winreg.HKEY_LOCAL_MACHINE)):
        for view_name, view in views:
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\DirectOutput\DirectOutput", 0, winreg.KEY_READ | view) as key:
                    val = winreg.QueryValueEx(key, "InstallPath")[0]
                if isinstance(val, str) and val.strip():
                    found.append((Path(val.strip()), f"DirectOutput registry ({hive_name} {view_name})"))
            except OSError:
                continue

    # Check registered DirectOutput.ComObject CLSID
    for view_name, view in views:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT,
                rf"CLSID\{LEGACY_COM_CLSID}\InprocServer32",
                0,
                winreg.KEY_READ | view,
            ) as key:
                com_registered = True
                for val_name in ("CodeBase", ""):
                    try:
                        raw = winreg.QueryValueEx(key, val_name)[0]
                    except OSError:
                        continue
                    if isinstance(raw, str) and raw.strip():
                        clean = raw.strip().removeprefix("file:///").replace("/", "\\")
                        p = Path(clean)
                        if p.suffix.casefold() == ".dll":
                            found.append((p.parent, f"DirectOutput COM ({view_name})"))
        except OSError:
            continue

    # Check registered B2S.Server Plugins / Plugins64 directories and shortcuts
    b2s_clsid = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"B2S.Server\CLSID", 0, winreg.KEY_READ) as key:
            b2s_clsid = winreg.QueryValueEx(key, "")[0]
    except OSError:
        b2s_clsid = ""

    if b2s_clsid:
        for view_name, view in views:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CLASSES_ROOT,
                    rf"CLSID\{b2s_clsid}\InprocServer32",
                    0,
                    winreg.KEY_READ | view,
                ) as key:
                    code = winreg.QueryValueEx(key, "CodeBase")[0]
            except OSError:
                continue
            b2s_dir = Path(str(code).removeprefix("file:///").replace("/", "\\")).parent
            for sub in ("Plugins64", "Plugins"):
                plugin_dof = b2s_dir / sub / "DirectOutput"
                if plugin_dof.is_dir():
                    found.append((plugin_dof, f"B2S {sub} ({view_name})"))
                elif (b2s_dir / sub / "DirectOutput.lnk").is_file():
                    target = _resolve_windows_shortcut(b2s_dir / sub / "DirectOutput.lnk")
                    if target is not None:
                        found.append((target, f"B2S {sub} shortcut ({view_name})"))

    return found, com_registered


def _conventional_legacy_candidates() -> list[tuple[Path, str]]:
    drives = ["C:", "D:"]
    sys_drive = os.environ.get("SystemDrive", "C:")
    if sys_drive and sys_drive.upper() not in drives:
        drives.insert(0, sys_drive.upper())
    candidates: list[tuple[Path, str]] = []
    for drive in drives:
        root = Path(drive + "\\")
        candidates.extend([
            (root / "DirectOutput", "Standard DirectOutput folder"),
            (root / "vPinball" / "DirectOutput", "vPinball DirectOutput folder"),
            (root / "Visual Pinball" / "Tables" / "plugins" / "DirectOutput", "VPX Tables plugins folder"),
            (root / "Visual Pinball" / "DirectOutput", "Visual Pinball DirectOutput folder"),
        ])
    return candidates


def _legacy_com_dlls_in(root_dir: Path) -> tuple[Path, ...]:
    dlls: list[Path] = []
    seen = set()
    base = root_dir.parent if root_dir.name.casefold() in ("x64", "x86", "config", "directoutputconfig") else root_dir
    for folder in (base / "x64", base / "x86", base, root_dir):
        candidate = folder / LEGACY_COM_DLL
        key = _norm_key(candidate)
        if key not in seen and candidate.is_file():
            seen.add(key)
            dlls.append(candidate)
    return tuple(dlls)


def _extract_shape_assets(shapes_xml: Path, variables: dict[str, str]) -> tuple[Path, ...]:
    assets: list[Path] = []
    seen = set()

    def add_asset(p: Path):
        if not p.is_file() or _is_disallowed_file(p) or _is_reparse_or_symlink(p):
            return
        if p.suffix.casefold() not in _IMAGE_ASSET_SUFFIXES:
            return
        try:
            if p.stat().st_size > _MAX_ASSET_BYTES:
                return
        except OSError:
            return
        key = _norm_key(p)
        if key not in seen:
            seen.add(key)
            assets.append(p)

    try:
        root = safe_xml_parse(shapes_xml)
    except (OSError, ValueError, ElementTree.ParseError):
        root = None

    if root is not None:
        for tag in ("BitmapFilePattern", "FileName", "Bitmap", "BitmapFile"):
            for node in root.iter(tag):
                text = (node.text or "").strip()
                if not text:
                    continue
                candidate = _expand_dof_pattern(text, shapes_xml.parent, variables)
                if candidate.is_file():
                    add_asset(candidate)
                else:
                    for matched in sorted(glob(str(candidate))):
                        add_asset(Path(matched))

    # Default DirectOutputShapes.png beside DirectOutputShapes.xml
    default_png = _case_insensitive_file(shapes_xml.parent, "DirectOutputShapes.png")
    if default_png is not None:
        add_asset(default_png)
    return tuple(assets)


def inspect_legacy_source(candidate_dir: Path, origin: str, *, com_registered: bool = False) -> LegacyDofSource | None:
    """Inspect a candidate legacy DOF directory (read-only) and resolve all referenced config assets."""
    candidate = Path(candidate_dir)
    if not candidate.is_dir() or _is_reparse_or_symlink(candidate):
        return None

    name_low = candidate.name.casefold()
    root_dir = candidate.parent if name_low in ("x64", "x86", "config", "directoutputconfig") else candidate

    # Search for GlobalConfig_B2SServer.xml in conventional order
    search_folders: list[Path] = []
    for folder in (
        candidate,
        candidate / "Config",
        candidate / "directoutputconfig",
        root_dir / "Config",
        root_dir / "directoutputconfig",
        root_dir,
    ):
        if folder.is_dir() and all(_norm_key(folder) != _norm_key(existing) for existing in search_folders):
            search_folders.append(folder)

    global_config_path: Path | None = None
    config_dir: Path | None = None
    for folder in search_folders:
        found = _case_insensitive_file(folder, "GlobalConfig_B2SServer.xml")
        if found is not None:
            global_config_path = found
            config_dir = folder
            break

    if config_dir is None:
        # Fall back to first folder containing Cabinet.xml or directoutputconfig*.ini / ledcontrol*.ini
        for folder in search_folders:
            if _case_insensitive_file(folder, "Cabinet.xml") or dof_config.find_ini_files([folder]):
                config_dir = folder
                break

    if config_dir is None:
        return None

    issues: list[str] = []
    cabinet_path: Path | None = None
    ini_search_dirs: list[Path] = []
    shapes_xml_path: Path | None = None
    table_config_xmls: list[Path] = []

    variables = {
        "globalconfigdir": str(config_dir),
        "globalconfigdirectory": str(config_dir),
        "bindir": str(candidate),
        "dlldir": str(root_dir),
        "dlldirectory": str(root_dir),
        "assemblydir": str(root_dir),
        "assemblydirectory": str(root_dir),
        "installdir": str(root_dir),
    }

    if global_config_path is not None:
        try:
            groot = safe_xml_parse(global_config_path)
            if groot.tag != "GlobalConfig":
                issues.append(f"{global_config_path.name} does not have a <GlobalConfig> root element.")
            else:
                cab_patterns = [
                    (node.text or "").strip()
                    for node in groot.findall("./CabinetConfigFilePatterns/FilePattern")
                    if (node.text or "").strip()
                ]
                single_cab = (groot.findtext("CabinetConfigFilePattern") or "").strip()
                if single_cab:
                    cab_patterns.insert(0, single_cab)
                for pat in cab_patterns:
                    cand = _expand_dof_pattern(pat, config_dir, variables)
                    if cand.is_file():
                        cabinet_path = cand
                        break
                    matches = sorted(Path(p) for p in glob(str(cand)) if Path(p).is_file())
                    if len(matches) == 1:
                        cabinet_path = matches[0]
                        break
                    if len(matches) > 1:
                        issues.append(f"Cabinet pattern '{pat}' matches multiple files ({len(matches)}).")
                        cabinet_path = matches[0]
                        break
                if cab_patterns and cabinet_path is None:
                    issues.append(f"Configured cabinet file could not be found: {cab_patterns[0]}")

                ini_raw = (groot.findtext("IniFilesPath") or "").strip()
                if ini_raw:
                    ini_dir = _expand_dof_pattern(ini_raw, config_dir, variables)
                    if ini_dir.is_dir():
                        ini_search_dirs.append(ini_dir)
                    else:
                        issues.append(f"Configured IniFilesPath directory not found: {ini_raw}")
                for node in groot.findall("./IniFilesPathPatterns/FilePattern"):
                    text = (node.text or "").strip()
                    if text:
                        p = _expand_dof_pattern(text, config_dir, variables)
                        ini_search_dirs.append(p if p.is_dir() else p.parent)

                shape_pat = (groot.findtext("ShapeDefinitionFilePattern") or "").strip()
                if shape_pat:
                    cand = _expand_dof_pattern(shape_pat, config_dir, variables)
                    if cand.is_file():
                        shapes_xml_path = cand
                    else:
                        matches = sorted(Path(p) for p in glob(str(cand)) if Path(p).is_file())
                        if matches:
                            shapes_xml_path = matches[0]

                # Explicit non-table-dir table config XMLs referenced in GlobalConfig
                for node in groot.findall("./TableConfigFilePatterns/FilePattern"):
                    pat = (node.text or "").strip()
                    if not pat or "{table" in pat.casefold():
                        continue
                    cand = _expand_dof_pattern(pat, config_dir, variables)
                    if cand.is_file() and cand.suffix.casefold() == ".xml" and not _is_reparse_or_symlink(cand):
                        table_config_xmls.append(cand)
                    elif "*" in str(cand) or "?" in str(cand):
                        parent = cand.parent
                        if parent.is_dir() and _paths_overlap(parent, root_dir):
                            for matched in sorted(glob(str(cand))):
                                mp = Path(matched)
                                if (
                                    mp.is_file()
                                    and mp.suffix.casefold() == ".xml"
                                    and not _is_reparse_or_symlink(mp)
                                    and mp.name.casefold()
                                    not in ("globalconfig_b2sserver.xml", "cabinet.xml", "directoutputshapes.xml", "tablemappings.xml")
                                ):
                                    table_config_xmls.append(mp)
        except (OSError, ValueError, ElementTree.ParseError) as exc:
            issues.append(f"Could not parse {global_config_path.name}: {exc}")

    if cabinet_path is None:
        cabinet_path = _case_insensitive_file(config_dir, "Cabinet.xml")

    ini_search_dirs.append(config_dir)
    if _norm_key(root_dir) != _norm_key(config_dir):
        ini_search_dirs.append(root_dir)
    ini_files = dof_config.find_ini_files(ini_search_dirs)

    # Locate tablemappings.* in the first INI directory or config_dir
    table_mappings_path: Path | None = None
    mapping_dirs = [next(iter(ini_files.values())).parent] if ini_files else []
    mapping_dirs.append(config_dir)
    for mdir in mapping_dirs:
        if not mdir.is_dir():
            continue
        try:
            for entry in sorted(mdir.iterdir(), key=lambda p: p.name.casefold()):
                if entry.is_file() and _TABLE_MAPPINGS_RE.match(entry.name):
                    table_mappings_path = entry
                    break
        except OSError:
            continue
        if table_mappings_path is not None:
            break

    if shapes_xml_path is None:
        for sdir in (*mapping_dirs, root_dir):
            found_shapes = _case_insensitive_file(sdir, "DirectOutputShapes.xml")
            if found_shapes is not None:
                shapes_xml_path = found_shapes
                break

    shape_assets = _extract_shape_assets(shapes_xml_path, variables) if shapes_xml_path is not None else ()
    if not shape_assets:
        for sdir in (*mapping_dirs, root_dir):
            png = _case_insensitive_file(sdir, "DirectOutputShapes.png")
            if png is not None and not _is_reparse_or_symlink(png):
                shape_assets = (png,)
                break

    compat = analyze_cabinet_compatibility(cabinet_path)
    if compat.parse_error:
        issues.append(f"Cabinet XML error: {compat.parse_error}")

    dedup_table_xmls: list[Path] = []
    seen_tx = set()
    for tx in table_config_xmls:
        key = _norm_key(tx)
        if key not in seen_tx:
            seen_tx.add(key)
            dedup_table_xmls.append(tx)

    source = LegacyDofSource(
        root_dir=root_dir,
        config_dir=config_dir,
        origin=origin,
        global_config_path=global_config_path,
        cabinet_path=cabinet_path,
        ini_files=ini_files,
        table_mappings_path=table_mappings_path,
        shapes_xml_path=shapes_xml_path,
        shape_assets=shape_assets,
        table_config_xmls=tuple(dedup_table_xmls),
        com_dlls=_legacy_com_dlls_in(root_dir),
        com_registered=com_registered,
        compatibility=compat,
        issues=tuple(issues),
    )
    return source if source.is_valid else None


def discover_legacy_dof(
    *,
    extra_dirs: tuple[Path | str, ...] | list[Path | str] = (),
    exclude_dirs: tuple[Path | str, ...] | list[Path | str] = (),
    setup_settings: dict | None = None,
    include_system_probes: bool = True,
) -> tuple[LegacyDofSource, ...]:
    """Discover existing working legacy DirectOutput installations (read-only)."""
    raw_candidates: list[tuple[Path, str]] = []
    com_registered = False

    if isinstance(setup_settings, dict):
        saved_legacy = setup_settings.get("dof_legacy_source")
        if isinstance(saved_legacy, str) and saved_legacy.strip():
            raw_candidates.append((Path(saved_legacy.strip()), "Saved user preference"))

    for extra in extra_dirs:
        if extra:
            raw_candidates.append((Path(extra), "Selected folder"))

    if include_system_probes:
        reg_candidates, com_registered = _registry_legacy_candidates()
        raw_candidates.extend(reg_candidates)
        raw_candidates.extend(_conventional_legacy_candidates())

    exclude_paths = [Path(p) for p in exclude_dirs if p]
    discovered: list[LegacyDofSource] = []
    seen_configs: set[str] = set()

    for path, origin in raw_candidates:
        if any(_paths_overlap(path, ex) for ex in exclude_paths):
            continue
        source = inspect_legacy_source(path, origin, com_registered=com_registered)
        if source is None:
            continue
        if any(_paths_overlap(source.config_dir, ex) for ex in exclude_paths):
            continue
        key = _norm_key(source.config_dir)
        if key in seen_configs:
            continue
        seen_configs.add(key)
        discovered.append(source)

    # Prefer complete sources (GlobalConfig + Cabinet + INIs) while preserving discovery order on ties.
    def _rank(src: LegacyDofSource) -> tuple[int, int, int]:
        complete = int(bool(src.global_config_path)) + int(bool(src.cabinet_path)) + int(bool(src.ini_files))
        clean = 0 if src.issues else 1
        return (complete, clean, len(src.ini_files))

    discovered.sort(key=_rank, reverse=True)
    return tuple(discovered)


# ------------------------------------------------ XML & INI transformation --


def _upsert_xml_child(parent: ElementTree.Element, tag: str, text: str) -> None:
    child = parent.find(tag)
    if child is None:
        child = ElementTree.SubElement(parent, tag)
    child.text = text


def _detect_xml_format(raw: bytes) -> tuple[str, str]:
    """Return (output_encoding, newline) for rewritten UTF-8 XML preserving BOM and CRLF."""
    out_encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        newline = "\r\n" if (b"\r\x00\n\x00" in raw or b"\x00\r\x00\n" in raw) else "\n"
    else:
        newline = "\r\n" if b"\r\n" in raw else "\n"
    return out_encoding, newline


def _build_native_global_config_xml(
    source_global: Path | None,
    *,
    cabinet_filename: str | None,
    shapes_filename: str | None,
    table_xml_names: tuple[str, ...] = (),
) -> tuple[bytes, list[str]]:
    """Build or rewrite GlobalConfig_B2SServer.xml for an isolated VPX 10.9 directoutputconfig dir."""
    notes: list[str] = []
    encoding = "utf-8"
    newline = "\r\n"

    if source_global is not None and source_global.is_file():
        # Enforce DTD/entity and size checks first, then let Expat decode native XML encoding (UTF-8/UTF-16/cp1252).
        safe_xml_parse(source_global)
        raw_bytes = source_global.read_bytes()
        encoding, newline = _detect_xml_format(raw_bytes)
        raw_root = ElementTree.fromstring(raw_bytes)
        # Preserve default namespace if present
        ns_prefix = ""
        if raw_root.tag.startswith("{") and "}" in raw_root.tag:
            ns_uri = raw_root.tag[1:].split("}", 1)[0]
            ElementTree.register_namespace("", ns_uri)
            ns_prefix = "{" + ns_uri + "}"
    else:
        raw_root = ElementTree.Element("GlobalConfig")
        ns_prefix = ""
        _upsert_xml_child(raw_root, "LedWizDefaultMinCommandIntervalMs", "10")
        _upsert_xml_child(raw_root, "LedControlMinimumEffectDurationMs", "60")
        _upsert_xml_child(raw_root, "LedControlMinimumRGBEffectDurationMs", "120")
        _upsert_xml_child(raw_root, "PacLedDefaultMinCommandIntervalMs", "10")
        _upsert_xml_child(raw_root, "EnableLogging", "true")
        _upsert_xml_child(raw_root, "ClearLogOnSessionStart", "true")
        notes.append("Generated default GlobalConfig_B2SServer.xml for VPX 10.9 native DOF.")

    def tag(name: str) -> str:
        return f"{ns_prefix}{name}"

    def set_text(name: str, value: str):
        node = raw_root.find(tag(name))
        if node is None:
            node = ElementTree.SubElement(raw_root, tag(name))
        node.text = value

    # 1. Clear IniFilesPath so libdof resolves INIs from GetGlobalConfigDirectory() (this directoutputconfig folder).
    old_ini_node = raw_root.find(tag("IniFilesPath"))
    if old_ini_node is not None and (old_ini_node.text or "").strip():
        notes.append(f"Cleared IniFilesPath (was '{old_ini_node.text.strip()}') to use isolated directoutputconfig\\.")
        old_ini_node.text = ""
    else:
        set_text("IniFilesPath", "")

    ini_patterns_node = raw_root.find(tag("IniFilesPathPatterns"))
    if ini_patterns_node is not None:
        raw_root.remove(ini_patterns_node)
        notes.append("Removed legacy IniFilesPathPatterns so VPX 10.9 only reads local INIs.")

    # 2. Set singular <CabinetConfigFilePattern> (required by libdof) and keep plural in sync if present.
    if cabinet_filename:
        cab_pattern = f"{{GlobalConfigDir}}\\{cabinet_filename}"
        old_cab = (raw_root.findtext(tag("CabinetConfigFilePattern")) or "").strip()
        if old_cab != cab_pattern:
            notes.append(f"Set CabinetConfigFilePattern to {cab_pattern}.")
        set_text("CabinetConfigFilePattern", cab_pattern)
        plural_cab = raw_root.find(tag("CabinetConfigFilePatterns"))
        if plural_cab is not None:
            raw_root.remove(plural_cab)
            notes.append("Normalized CabinetConfigFilePatterns to singular CabinetConfigFilePattern for libdof.")

    # 3. Rewrite ShapeDefinitionFilePattern if shapes XML is present or legacy pattern was set.
    if shapes_filename:
        shape_pattern = f"{{GlobalConfigDir}}\\{shapes_filename}"
        old_shape = (raw_root.findtext(tag("ShapeDefinitionFilePattern")) or "").strip()
        if old_shape and old_shape != shape_pattern:
            notes.append(f"Rewrote ShapeDefinitionFilePattern to {shape_pattern}.")
        set_text("ShapeDefinitionFilePattern", shape_pattern)

    # 4. Rewrite LogFilePattern so VPX 10.9 never writes logs into the legacy VPX 10.8 folder.
    log_pattern = (raw_root.findtext(tag("LogFilePattern")) or "").strip()
    if not log_pattern or Path(log_pattern).is_absolute() or "{installdir}" in log_pattern.casefold():
        set_text("LogFilePattern", "{GlobalConfigDir}\\DirectOutput.log")
        if log_pattern:
            notes.append(f"Rewrote LogFilePattern (was '{log_pattern}') to {{GlobalConfigDir}}\\DirectOutput.log.")

    # 5. Rewrite TableConfigFilePatterns that pointed to absolute legacy paths.
    tc_node = raw_root.find(tag("TableConfigFilePatterns"))
    if tc_node is not None:
        kept_patterns: list[str] = []
        for fp in list(tc_node.findall(tag("FilePattern"))):
            pat = (fp.text or "").strip()
            if not pat:
                continue
            if "{table" in pat.casefold():
                kept_patterns.append(pat)
        for name in table_xml_names:
            rel_pat = f"{{GlobalConfigDir}}\\{name}"
            if rel_pat not in kept_patterns:
                kept_patterns.append(rel_pat)
        tc_node.clear()
        for pat in kept_patterns:
            el = ElementTree.SubElement(tc_node, tag("FilePattern"))
            el.text = pat

    try:
        ElementTree.indent(raw_root, space="  ")
    except AttributeError:
        pass
    xml_body = ElementTree.tostring(raw_root, encoding="unicode")
    declaration = '<?xml version="1.0" encoding="utf-8"?>'
    full_text = f"{declaration}\n{xml_body}\n"
    if newline == "\r\n":
        full_text = full_text.replace("\r\n", "\n").replace("\n", "\r\n")
    return full_text.encode(encoding), notes


def _rewrite_shapes_xml_bytes(shapes_xml: Path, copied_asset_names: dict[str, str]) -> tuple[bytes, list[str]]:
    """Rewrite external or subdirectory asset paths inside DirectOutputShapes.xml to destination paths."""
    safe_xml_parse(shapes_xml)
    raw_bytes = shapes_xml.read_bytes()
    if not copied_asset_names:
        return raw_bytes, []
    encoding, newline = _detect_xml_format(raw_bytes)
    root = ElementTree.fromstring(raw_bytes)
    if root.tag.startswith("{") and "}" in root.tag:
        ElementTree.register_namespace("", root.tag[1:].split("}", 1)[0])
    changed = False
    notes: list[str] = []
    for node in root.iter():
        local_tag = node.tag.rsplit("}", 1)[-1]
        if local_tag not in ("BitmapFilePattern", "FileName", "Bitmap", "BitmapFile"):
            continue
        raw = (node.text or "").strip()
        if not raw:
            continue
        base = os.path.basename(raw.replace("\\", "/"))
        mapped = copied_asset_names.get(base.casefold())
        needs_rewrite = (
            Path(raw.replace("\\", os.sep)).is_absolute()
            or "{" in raw
            or "\\" in raw
            or "/" in raw
        )
        if mapped and needs_rewrite:
            new_val = f"{{GlobalConfigDir}}\\{mapped}"
            if raw != new_val:
                node.text = new_val
                changed = True
                notes.append(f"Rewrote shape asset path '{raw}' to '{new_val}'.")
    if not changed:
        return raw_bytes, []
    xml_body = ElementTree.tostring(root, encoding="unicode")
    full_text = f'<?xml version="1.0" encoding="utf-8"?>\n{xml_body}\n'
    if newline == "\r\n":
        full_text = full_text.replace("\r\n", "\n").replace("\n", "\r\n")
    return full_text.encode(encoding), notes


def _merge_spike2_strip_rows(source_ini: Path, existing_dest_ini: Path,
                            cabinet_path: Path | None) -> tuple[bytes, tuple[str, ...]]:
    """Preserve Expression Lighting only on side-strip columns during a DOF refresh."""
    controller = _INI_FILE_RE.fullmatch(source_ini.name)
    if cabinet_path is None or controller is None:
        return source_ini.read_bytes(), ()
    try:
        cabinet_info = dof_config.read_cabinet_info(cabinet_path)
    except (OSError, ValueError, ElementTree.ParseError):
        return source_ini.read_bytes(), ()
    dest_doc = dof_config.parse_ini(existing_dest_ini)
    src_doc = dof_config.parse_ini(source_ini)
    if dest_doc.section_start is None or src_doc.section_start is None:
        return source_ini.read_bytes(), ()

    number = int(controller.group(2) or "1")
    source_columns = dof_config.resolve_strip_targets(cabinet_info, {number: source_ini},
                                                     parsed_inis={source_ini: src_doc})
    dest_columns = dof_config.resolve_strip_targets(cabinet_info, {number: existing_dest_ini},
                                                   parsed_inis={existing_dest_ini: dest_doc})
    source_sides = {(col.role, col.col) for col in source_columns if col.role in ("left", "right")}
    side_indexes = {col.col - 1 for col in dest_columns if (col.role, col.col) in source_sides}
    # Collect (rom_casefold -> (orig_rom, {col_idx: strip_cell_text})) from existing destination
    preserved_cells: dict[str, tuple[str, dict[int, str]]] = {}
    for _idx, rom, cells in dest_doc.rows:
        strip_map = {
            col_idx: cell for col_idx, cell in enumerate(cells)
            if col_idx in side_indexes and padcabinet.parse_strip_dof_cell(cell) is not None
        }
        if strip_map:
            preserved_cells[rom.casefold()] = (rom, strip_map)

    if not preserved_cells:
        return source_ini.read_bytes(), ()

    lines = list(src_doc.lines)
    col_count = max(src_doc.col_count, dest_doc.col_count)
    src_rows = {rom.casefold(): (line_idx, rom, cells) for line_idx, rom, cells in src_doc.rows}
    section_end = src_doc.section_end
    preserved_roms: list[str] = []

    for rom_key, (dest_rom, strip_map) in preserved_cells.items():
        existing = src_rows.get(rom_key)
        if existing is not None:
            line_idx, src_rom, orig_cells = existing
            cells = list(orig_cells)
            if len(cells) < col_count:
                cells.extend([""] * (col_count - len(cells)))
            applied = False
            for col_idx, strip_text in strip_map.items():
                if col_idx >= len(cells):
                    cells.extend([""] * (col_idx - len(cells) + 1))
                current = cells[col_idx]
                if current in ("", "0") or padcabinet.parse_strip_dof_cell(current) is not None:
                    if current != strip_text:
                        cells[col_idx] = strip_text
                    applied = True
            if applied:
                lines[line_idx] = f"{src_rom},{','.join(cells)}"
                preserved_roms.append(src_rom)
        else:
            cells = [""] * col_count
            for col_idx, strip_text in strip_map.items():
                if col_idx >= len(cells):
                    cells.extend([""] * (col_idx - len(cells) + 1))
                cells[col_idx] = strip_text
            insert_at = section_end
            while insert_at > src_doc.section_start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, f"{dest_rom},{','.join(cells)}")
            section_end += 1
            preserved_roms.append(dest_rom)

    if not preserved_roms:
        return source_ini.read_bytes(), ()
    payload = (src_doc.newline.join(lines) + src_doc.newline).encode(src_doc.encoding, errors="replace")
    return payload, tuple(preserved_roms)


# -------------------------------------------------------- migration engine --


def _manifest_for(config_dir: Path) -> dict | None:
    manifest_path = config_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _destination_has_unmanaged_files(dest_config_dir: Path) -> bool:
    if not dest_config_dir.is_dir():
        return False
    if _manifest_for(dest_config_dir) is not None:
        return False
    try:
        for entry in dest_config_dir.iterdir():
            if entry.name in (MANIFEST_NAME, BACKUP_ROOT_NAME):
                continue
            if entry.is_file() and (
                entry.name.casefold() in ("globalconfig_b2sserver.xml", "cabinet.xml")
                or _INI_FILE_RE.match(entry.name)
            ):
                return True
    except OSError:
        return False
    return False


def build_migration_plan(
    source: LegacyDofSource,
    vpx_context: Vpx109Context,
    *,
    mode: str = "import",
    custom_dest_base: Path | str | None = None,
    configure_vpx_ini: bool = True,
    preserve_spike2_rules: bool = True,
) -> MigrationPlan:
    """Build a validated migration/repair/refresh plan without writing any files."""
    if mode not in ("import", "repair", "refresh"):
        raise ValueError(f"Unsupported migration mode: {mode!r}")

    dest_base = Path(custom_dest_base) if custom_dest_base else vpx_context.effective_base_dir
    if dest_base.name.casefold() == "directoutputconfig":
        dest_base = dest_base.parent
    dest_config = dest_base / "directoutputconfig"

    warnings: list[str] = list(source.compatibility.warnings)
    blocking: list[str] = []

    if not source.is_valid:
        blocking.append("Selected legacy DOF source contains no usable configuration files.")
    if source.compatibility.parse_error:
        blocking.append(f"Source Cabinet XML cannot be parsed: {source.compatibility.parse_error}")
    if _paths_overlap(source.config_dir, dest_config) or _paths_overlap(source.root_dir, dest_config):
        blocking.append(
            f"Source ({source.config_dir}) and destination ({dest_config}) overlap. "
            "Choose an isolated destination outside your legacy DirectOutput installation."
        )
    if _has_unsafe_reparse_ancestor(dest_config, stop_at=dest_base.parent):
        blocking.append(f"Destination path contains a symlink or junction: {dest_config}")
    if _is_reparse_or_symlink(source.config_dir):
        blocking.append(f"Source configuration directory is a symlink or junction: {source.config_dir}")

    operations: list[PlannedFileOp] = []
    seen_dest_names: set[str] = set()

    def plan_file(src: Path | None, rel_name: str, *, note: str = "", force_rewrite: bool = False):
        key = rel_name.casefold()
        if key in seen_dest_names:
            return
        seen_dest_names.add(key)
        try:
            dest_path = _safe_destination_child(dest_config, rel_name)
        except ValueError as exc:
            blocking.append(str(exc))
            return
        if src is not None:
            if _is_disallowed_file(src):
                warnings.append(f"Skipped disallowed binary/log file: {src.name}")
                return
            if _is_reparse_or_symlink(src):
                blocking.append(f"Refusing to copy symlink or junction source file: {src}")
                return
        exists = dest_path.is_file()
        preserved_roms: tuple[str, ...] = ()
        if mode == "repair" and exists:
            # In repair mode, only overwrite if existing file is broken/invalid.
            if _is_valid_dest_file(dest_path):
                operations.append(PlannedFileOp("keep", src, dest_path, rel_name, "Valid file already present."))
                return
            action = "repair"
        elif force_rewrite:
            action = "rewrite" if exists else "create"
        elif not exists:
            action = "create"
        else:
            if src is not None and _INI_FILE_RE.match(rel_name) and preserve_spike2_rules:
                merged_bytes, preserved_roms = _merge_spike2_strip_rows(src, dest_path, source.cabinet_path)
                if dest_path.read_bytes() == merged_bytes:
                    operations.append(
                        PlannedFileOp("keep", src, dest_path, rel_name, "Up to date.", preserved_roms)
                    )
                    return
                action = "update"
            elif src is not None and dest_path.read_bytes() == src.read_bytes():
                operations.append(PlannedFileOp("keep", src, dest_path, rel_name, "Identical file already present."))
                return
            else:
                action = "update"
        operations.append(PlannedFileOp(action, src, dest_path, rel_name, note, preserved_roms))

    # 1. Cabinet XML
    cabinet_name: str | None = None
    if source.cabinet_path is not None and source.cabinet_path.is_file():
        cabinet_name = source.cabinet_path.name
        plan_file(source.cabinet_path, cabinet_name, note="Cabinet hardware and toy definitions.")

    # 2. Controller INI files (directoutputconfig*.ini, ledcontrol*.ini)
    for _num, ini_path in sorted(source.ini_files.items()):
        plan_file(ini_path, ini_path.name, note="DOF controller table mappings.")

    # 3. tablemappings.*
    if source.table_mappings_path is not None and source.table_mappings_path.is_file():
        plan_file(source.table_mappings_path, source.table_mappings_path.name, note="Table name to ROM mappings.")

    # 4. DirectOutputShapes.xml and shape bitmap assets
    shapes_name: str | None = None
    if source.shapes_xml_path is not None and source.shapes_xml_path.is_file():
        shapes_name = source.shapes_xml_path.name
        plan_file(source.shapes_xml_path, shapes_name, note="Shape definitions.", force_rewrite=bool(source.shape_assets))
    for asset in source.shape_assets:
        plan_file(asset, asset.name, note="Shape bitmap asset.")

    # 5. Custom table XML configs referenced explicitly
    table_xml_names: list[str] = []
    for txml in source.table_config_xmls:
        if txml.is_file():
            table_xml_names.append(txml.name)
            plan_file(txml, txml.name, note="Custom DOF table configuration XML.")

    # 6. GlobalConfig_B2SServer.xml (always normalized for isolated native libdof)
    plan_file(
        source.global_config_path,
        "GlobalConfig_B2SServer.xml",
        note="Normalized for VPX 10.9 libdof (isolated paths).",
        force_rewrite=True,
    )

    # 7. VPX 10.9 INI updates (only Plugin.DOF; never modify 10.8 INI, PinMAME, or Controller DOF* prefs)
    ini_changes: dict[str, dict[str, str]] = {}
    if configure_vpx_ini:
        # Empty DOFPath uses VPX 10.9's default prefPath (%APPDATA%\VPinballX\10.9) cleanly.
        use_empty_dof_path = _norm_key(dest_base) == _norm_key(vpx_context.pref_dir)
        desired_dof_path = "" if use_empty_dof_path else str(dest_base)
        plugin_dof_updates: dict[str, str] = {}
        if vpx_context.plugin_dof_enable != "1":
            plugin_dof_updates["Enable"] = "1"
            plugin_dof_updates["DOFPath"] = desired_dof_path
        elif vpx_context.plugin_dof_path_raw != desired_dof_path:
            plugin_dof_updates["DOFPath"] = desired_dof_path
        if plugin_dof_updates:
            ini_changes["Plugin.DOF"] = plugin_dof_updates

    if vpx_context.plugin_b2s_enable == "1" and vpx_context.plugin_b2s_legacy_enable == "1":
        warnings.append(
            "Both [Plugin.B2S] and [Plugin.B2SLegacy] are enabled in VPinballX.ini. "
            "Disable [Plugin.B2SLegacy] so only one B2S plugin is active."
        )

    return MigrationPlan(
        mode=mode,
        source=source,
        vpx_context=vpx_context,
        dest_base_dir=dest_base,
        dest_config_dir=dest_config,
        operations=tuple(operations),
        ini_changes=ini_changes,
        configure_vpx_ini=configure_vpx_ini,
        destination_has_custom_files=_destination_has_unmanaged_files(dest_config),
        compatibility=source.compatibility,
        warnings=tuple(dict.fromkeys(warnings)),
        blocking_errors=tuple(dict.fromkeys(blocking)),
    )


def _is_valid_dest_file(path: Path) -> bool:
    if not path.is_file():
        return False
    suffix = path.suffix.casefold()
    if suffix == ".xml":
        try:
            root = safe_xml_parse(path)
            if path.name.casefold() == "globalconfig_b2sserver.xml":
                if root.tag != "GlobalConfig":
                    return False
                if (root.findtext("IniFilesPath") or "").strip():
                    return False
                cab_pattern = (root.findtext("CabinetConfigFilePattern") or "").strip()
                if root.findall("./CabinetConfigFilePatterns/FilePattern") and not cab_pattern:
                    return False
                if cab_pattern:
                    variables = {
                        "globalconfigdir": str(path.parent),
                        "globalconfigdirectory": str(path.parent),
                        "dlldir": str(path.parent.parent),
                        "dlldirectory": str(path.parent.parent),
                        "bindir": str(path.parent.parent),
                    }
                    candidate = _expand_dof_pattern(cab_pattern, path.parent, variables)
                    if not candidate.is_file() and not [p for p in glob(str(candidate)) if Path(p).is_file()]:
                        return False
            elif path.name.casefold().startswith("cabinet"):
                return root.tag == "Cabinet"
            return True
        except (OSError, ValueError, ElementTree.ParseError):
            return False
    if suffix == ".ini":
        try:
            doc = dof_config.parse_ini(path)
            return doc.section_start is not None
        except OSError:
            return False
    return path.stat().st_size > 0


def execute_migration(
    plan: MigrationPlan,
    *,
    overwrite_custom: bool = False,
) -> MigrationResult:
    """Execute a MigrationPlan using staged writes, backups, validation, and rollback on failure."""
    if not plan.can_apply:
        raise ValueError("Cannot apply migration: " + "; ".join(plan.blocking_errors))
    if plan.destination_has_custom_files and not overwrite_custom and plan.mode != "repair":
        raise ValueError(
            f"An existing custom native DOF configuration was found at {plan.dest_config_dir}. "
            "Confirm overwrite explicitly before replacing it."
        )

    dest_config = plan.dest_config_dir
    dest_config.parent.mkdir(parents=True, exist_ok=True)
    if _has_unsafe_reparse_ancestor(dest_config, stop_at=plan.dest_base_dir.parent):
        raise ValueError(f"Unsafe symlink or junction in destination path: {dest_config}")

    # Compute exact bytes for every file operation in memory / staging first.
    copied_asset_names = {
        op.relative_name.casefold(): op.relative_name
        for op in plan.operations
        if Path(op.relative_name).suffix.casefold() in _IMAGE_ASSET_SUFFIXES
    }
    cabinet_name = next(
        (op.relative_name for op in plan.operations if op.source is not None and op.source == plan.source.cabinet_path),
        None,
    )
    shapes_name = next(
        (op.relative_name for op in plan.operations if op.source is not None and op.source == plan.source.shapes_xml_path),
        None,
    )
    table_xml_names = tuple(
        op.relative_name for op in plan.operations
        if op.source is not None and op.source in plan.source.table_config_xmls
    )

    staged_payloads: dict[str, tuple[PlannedFileOp, bytes, tuple[str, ...]]] = {}
    rewrite_notes: list[str] = []

    for op in plan.operations:
        if op.action == "keep":
            continue
        if op.relative_name.casefold() == "globalconfig_b2sserver.xml":
            payload, notes = _build_native_global_config_xml(
                op.source,
                cabinet_filename=cabinet_name,
                shapes_filename=shapes_name,
                table_xml_names=table_xml_names,
            )
            rewrite_notes.extend(notes)
            staged_payloads[op.relative_name] = (op, payload, ())
        elif op.source is not None and op.source == plan.source.shapes_xml_path:
            payload, notes = _rewrite_shapes_xml_bytes(op.source, copied_asset_names)
            rewrite_notes.extend(notes)
            staged_payloads[op.relative_name] = (op, payload, ())
        elif op.source is not None and _INI_FILE_RE.match(op.relative_name) and op.destination.is_file():
            payload, preserved = _merge_spike2_strip_rows(op.source, op.destination, plan.source.cabinet_path)
            staged_payloads[op.relative_name] = (op, payload, preserved)
        elif op.source is not None:
            staged_payloads[op.relative_name] = (op, op.source.read_bytes(), ())

    # Idempotency check: skip file writes if every payload already matches destination bytes and no INI changes needed.
    effective_writes: dict[str, tuple[PlannedFileOp, bytes, tuple[str, ...]]] = {}
    kept: list[Path] = [op.destination for op in plan.operations if op.action == "keep"]
    for rel_name, (op, payload, preserved) in staged_payloads.items():
        if op.destination.is_file() and op.destination.read_bytes() == payload:
            kept.append(op.destination)
        else:
            effective_writes[rel_name] = (op, payload, preserved)

    existing_manifest = _manifest_for(dest_config)
    if not effective_writes and not plan.ini_changes and existing_manifest is not None:
        return MigrationResult(
            success=True,
            dest_base_dir=plan.dest_base_dir,
            dest_config_dir=dest_config,
            created_files=(),
            updated_files=(),
            kept_files=tuple(kept),
            preserved_spike2_roms=(),
            backup_dir=None,
            manifest_path=dest_config / MANIFEST_NAME,
            already_up_to_date=True,
            warnings=plan.warnings,
            message="Native VPX 10.9 DOF configuration is already up to date.",
        )

    dest_config.mkdir(parents=True, exist_ok=True)
    backup_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    backup_dir = dest_config / BACKUP_ROOT_NAME / backup_id
    suffix_n = 1
    while backup_dir.exists():
        backup_dir = dest_config / BACKUP_ROOT_NAME / f"{backup_id}_{suffix_n}"
        suffix_n += 1

    created_files: list[Path] = []
    updated_files: list[Path] = []
    preserved_all: list[str] = []
    backed_up_files: dict[str, str] = {}
    ini_path = plan.vpx_context.ini_path
    ini_existed_before = ini_path.is_file()
    ini_before_bytes = ini_path.read_bytes() if ini_existed_before else None
    ini_backup_rel = ""
    ini_mutated = False

    try:
        # Stage and validate all payloads in a temp folder on the same volume before touching live files.
        with TemporaryDirectory(prefix=".spike2vpx-dof-stage-", dir=dest_config.parent) as stage_raw:
            stage_dir = Path(stage_raw)
            staged_paths: dict[str, Path] = {}
            for rel_name, (op, payload, _preserved) in effective_writes.items():
                staged_file = _safe_destination_child(stage_dir, rel_name)
                staged_file.parent.mkdir(parents=True, exist_ok=True)
                staged_file.write_bytes(payload)
                if staged_file.suffix.casefold() == ".xml":
                    safe_xml_parse(staged_file)
                elif staged_file.suffix.casefold() == ".ini":
                    doc = dof_config.parse_ini(staged_file)
                    if doc.section_start is None:
                        raise ValueError(f"Staged INI file has no [Config DOF]/[Config outs] section: {rel_name}")
                staged_paths[rel_name] = staged_file

            # Create backups for any existing files about to be modified.
            needs_backup = any(op.destination.is_file() for op, _, _ in effective_writes.values()) or bool(plan.ini_changes)
            if needs_backup:
                backup_dir.mkdir(parents=True, exist_ok=True)
                if plan.ini_changes and ini_before_bytes is not None:
                    ini_backup_file = backup_dir / "VPinballX.ini.bak"
                    ini_backup_file.write_bytes(ini_before_bytes)
                    ini_backup_rel = str(ini_backup_file.relative_to(dest_config))

            for rel_name, (op, _payload, preserved) in effective_writes.items():
                dest_file = op.destination
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                if dest_file.is_file():
                    bak_target = _safe_destination_child(backup_dir, rel_name)
                    bak_target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest_file, bak_target)
                    backed_up_files[rel_name] = str(bak_target.relative_to(dest_config))
                    staged_paths[rel_name].replace(dest_file)
                    updated_files.append(dest_file)
                else:
                    staged_paths[rel_name].replace(dest_file)
                    created_files.append(dest_file)
                preserved_all.extend(preserved)

        # Apply VPX 10.9 VPinballX.ini updates (preserving unrelated sections/comments/encoding/line endings).
        if plan.configure_vpx_ini and plan.ini_changes:
            ini_path.parent.mkdir(parents=True, exist_ok=True)
            ini_mutated = True
            for section, values in plan.ini_changes.items():
                padvpx.vpx_ini_set(values, section=section, path=str(ini_path))

        # Post-migration validation
        state, issues, _, _ = _inspect_native_config_dir(dest_config)
        if state != "valid":
            raise RuntimeError("Post-migration validation failed: " + "; ".join(issues or ("Unknown validation error",)))

        # Write manifest recording created/modified files and rollback state.
        # If an earlier manifest exists, merge created/backup records so rollback remains accurate.
        prior_created = set(existing_manifest.get("created_files", ())) if existing_manifest else set()
        prior_backups = dict(existing_manifest.get("modified_backups", {})) if existing_manifest else {}
        for f in created_files:
            rel = str(f.relative_to(dest_config))
            if rel not in prior_backups:
                prior_created.add(rel)
        for rel, bak in backed_up_files.items():
            # Keep the oldest pre-migration backup for a previously modified file.
            if rel not in prior_created and rel not in prior_backups:
                prior_backups[rel] = bak

        prior_vpx_ini = (
            existing_manifest["vpx_ini"]
            if existing_manifest and isinstance(existing_manifest.get("vpx_ini"), dict)
            else {}
        )
        merged_ini_changes = plan.ini_changes or prior_vpx_ini.get("applied_changes") or {}
        manifest_data = {
            "version": 1,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": plan.mode,
            "source_root": str(plan.source.root_dir),
            "source_config_dir": str(plan.source.config_dir),
            "dest_base_dir": str(plan.dest_base_dir),
            "dest_config_dir": str(dest_config),
            "created_files": sorted(prior_created),
            "modified_backups": prior_backups,
            "backup_dir": str(backup_dir.relative_to(dest_config)) if backup_dir.exists() else "",
            "vpx_ini": {
                "path": str(ini_path),
                "existed_before": (
                    prior_vpx_ini["existed_before"]
                    if "existed_before" in prior_vpx_ini
                    else ini_existed_before
                ),
                "backup_rel": prior_vpx_ini.get("backup_rel") or ini_backup_rel,
                "applied_changes": merged_ini_changes,
            },
            "file_hashes": {
                op.relative_name: _file_sha256(op.destination)
                for op in plan.operations
                if op.destination.is_file()
            },
            "notes": rewrite_notes,
        }
        manifest_path = dest_config / MANIFEST_NAME
        support.atomic_write(manifest_path, (json.dumps(manifest_data, indent=2) + "\n").encode("utf-8"))

    except Exception:
        # Automatic atomic rollback of every mutation from this failed attempt.
        for created in created_files:
            try:
                created.unlink(missing_ok=True)
            except OSError:
                pass
        for rel, bak_rel in backed_up_files.items():
            try:
                src_bak = dest_config / bak_rel
                target = _safe_destination_child(dest_config, rel)
                if src_bak.is_file():
                    shutil.copy2(src_bak, target)
            except (OSError, ValueError):
                pass
        if ini_mutated:
            try:
                if ini_before_bytes is not None:
                    support.atomic_write(ini_path, ini_before_bytes)
                elif not ini_existed_before:
                    ini_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    return MigrationResult(
        success=True,
        dest_base_dir=plan.dest_base_dir,
        dest_config_dir=dest_config,
        created_files=tuple(created_files),
        updated_files=tuple(updated_files),
        kept_files=tuple(kept),
        preserved_spike2_roms=tuple(dict.fromkeys(preserved_all)),
        backup_dir=backup_dir if backup_dir.exists() else None,
        manifest_path=manifest_path,
        already_up_to_date=False,
        warnings=plan.warnings,
        message=(
            f"Migrated {len(created_files) + len(updated_files)} file(s) into {dest_config}."
        ),
    )


def rollback_migration(dest_config_dir: Path | str) -> RollbackResult:
    """Restore only the files and VPX INI state affected by a previous SPIKE 2 VPX DOF migration."""
    config_dir = Path(dest_config_dir)
    manifest = _manifest_for(config_dir)
    if manifest is None:
        raise ValueError(f"No SPIKE 2 VPX DOF migration manifest found in {config_dir}.")

    restored: list[Path] = []
    removed: list[Path] = []
    ini_restored = False

    # Restore previously existing files from backup
    for rel, bak_rel in (manifest.get("modified_backups") or {}).items():
        target = _safe_destination_child(config_dir, rel)
        backup_file = _safe_destination_child(config_dir, bak_rel)
        if backup_file.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, target)
            restored.append(target)

    # Remove only files newly created by migration
    for rel in manifest.get("created_files") or ():
        target = _safe_destination_child(config_dir, rel)
        if target.is_file():
            target.unlink()
            removed.append(target)

    # Restore VPinballX.ini if we modified it
    vpx_ini = manifest.get("vpx_ini") or {}
    if isinstance(vpx_ini, dict) and vpx_ini.get("path"):
        ini_path = Path(vpx_ini["path"])
        bak_rel = vpx_ini.get("backup_rel") or ""
        if bak_rel:
            bak_file = _safe_destination_child(config_dir, bak_rel)
            if bak_file.is_file():
                support.atomic_write(ini_path, bak_file.read_bytes())
                ini_restored = True
        elif vpx_ini.get("existed_before") is False and vpx_ini.get("applied_changes"):
            if ini_path.is_file():
                ini_path.unlink(missing_ok=True)
                ini_restored = True

    manifest_path = config_dir / MANIFEST_NAME
    manifest_path.unlink(missing_ok=True)

    return RollbackResult(
        success=True,
        restored_files=tuple(restored),
        removed_files=tuple(removed),
        ini_restored=ini_restored,
        message=(
            f"Rolled back DOF migration: restored {len(restored)} file(s), "
            f"removed {len(removed)} migrated file(s)"
            + (", and restored VPinballX.ini." if ini_restored else ".")
        ),
    )


# ---------------------------------------------- ownership & setup readiness --


def normalize_backend(value: str | None) -> str:
    clean = (value or "").strip().casefold()
    return clean if clean in DOF_BACKENDS else "auto"


def resolve_dof_runtime(
    vpx_context: Vpx109Context,
    *,
    backend_pref: str = "auto",
    legacy_sources: tuple[LegacyDofSource, ...] = (),
    native_compat: CabinetCompatibility | None = None,
) -> DofRuntimeDecision:
    """Determine the single DOF hardware owner and isolated config directories for SPIKE 2 sessions."""
    backend = normalize_backend(backend_pref)
    warnings: list[str] = list(vpx_context.warnings)

    if native_compat is None and vpx_context.native_config_state == "valid":
        cab = dof_config.find_cabinet([vpx_context.effective_base_dir])
        native_compat = analyze_cabinet_compatibility(cab) if cab is not None else None

    direct_vpx_conflict = (
        vpx_context.plugin_dof_enable == "1" and vpx_context.plugin_b2s_enable == "1"
    )
    vpx_plugin_override = vpx_context.plugin_dof_enable == "1" or backend == "disabled"

    legacy_runtime_available = any(src.com_registered or src.com_dlls for src in legacy_sources)
    legacy_dirs = tuple(dict.fromkeys(src.root_dir for src in legacy_sources))

    if backend == "disabled":
        return DofRuntimeDecision(
            configured_backend="disabled",
            effective_backend="disabled",
            hardware_owner="None (DOF disabled for SPIKE 2 VPX)",
            vpx_plugin_override=True,
            active_config_dirs=(),
            is_shared_legacy=False,
            direct_vpx_conflict=False,
            warnings=tuple(warnings),
            reason="DOF is disabled in SPIKE 2 VPX settings.",
        )

    native_ready = vpx_context.libdof_available and vpx_context.native_config_state == "valid"

    if backend == "native":
        if native_compat is not None:
            warnings.extend(native_compat.warnings)
        if native_ready:
            return DofRuntimeDecision(
                configured_backend="native",
                effective_backend="native_libdof",
                hardware_owner="SPIKE 2 VPX (libdof helper)",
                vpx_plugin_override=vpx_plugin_override,
                active_config_dirs=(vpx_context.effective_base_dir,),
                is_shared_legacy=False,
                direct_vpx_conflict=direct_vpx_conflict,
                warnings=tuple(dict.fromkeys(warnings)),
                reason="Native libdof selected explicitly.",
            )
        reason = (
            "VPX 10.9 dof64.dll or its dependencies are missing."
            if not vpx_context.libdof_available
            else "VPX 10.9 native directoutputconfig is missing or incomplete."
        )
        return DofRuntimeDecision(
            configured_backend="native",
            effective_backend="unavailable",
            hardware_owner="None (native DOF unavailable)",
            vpx_plugin_override=vpx_plugin_override,
            active_config_dirs=(vpx_context.effective_base_dir,),
            is_shared_legacy=False,
            direct_vpx_conflict=direct_vpx_conflict,
            warnings=tuple(dict.fromkeys([*warnings, reason])),
            reason=reason,
        )

    if backend == "legacy":
        if legacy_runtime_available or legacy_dirs:
            return DofRuntimeDecision(
                configured_backend="legacy",
                effective_backend="legacy_directoutput",
                hardware_owner="SPIKE 2 VPX (legacy DirectOutput)",
                vpx_plugin_override=vpx_plugin_override,
                active_config_dirs=legacy_dirs,
                is_shared_legacy=True,
                direct_vpx_conflict=direct_vpx_conflict,
                warnings=tuple(dict.fromkeys(warnings)),
                reason="Legacy DirectOutput selected explicitly.",
            )
        return DofRuntimeDecision(
            configured_backend="legacy",
            effective_backend="unavailable",
            hardware_owner="None (legacy DirectOutput not found)",
            vpx_plugin_override=vpx_plugin_override,
            active_config_dirs=(),
            is_shared_legacy=True,
            direct_vpx_conflict=direct_vpx_conflict,
            warnings=tuple(dict.fromkeys([*warnings, "No legacy DirectOutput installation was detected."])),
            reason="Legacy DirectOutput selected, but none was found.",
        )

    # Automatic mode
    if native_ready:
        if native_compat is not None:
            warnings.extend(native_compat.warnings)
        if native_compat is not None and native_compat.has_unsupported:
            if legacy_runtime_available:
                warnings.append(
                    "Cabinet.xml contains a controller unsupported by libdof; selecting Legacy DirectOutput."
                )
                return DofRuntimeDecision(
                    configured_backend="auto",
                    effective_backend="legacy_directoutput",
                    hardware_owner="SPIKE 2 VPX (legacy DirectOutput)",
                    vpx_plugin_override=vpx_plugin_override,
                    active_config_dirs=legacy_dirs,
                    is_shared_legacy=True,
                    direct_vpx_conflict=direct_vpx_conflict,
                    warnings=tuple(dict.fromkeys(warnings)),
                    reason="Fallback to legacy DirectOutput due to controller unsupported by libdof.",
                )
        return DofRuntimeDecision(
            configured_backend="auto",
            effective_backend="native_libdof",
            hardware_owner="SPIKE 2 VPX (libdof helper)",
            vpx_plugin_override=vpx_plugin_override,
            active_config_dirs=(vpx_context.effective_base_dir,),
            is_shared_legacy=False,
            direct_vpx_conflict=direct_vpx_conflict,
            warnings=tuple(dict.fromkeys(warnings)),
            reason="Isolated VPX 10.9 native DOF configuration and libdof runtime are ready.",
        )

    if legacy_runtime_available:
        return DofRuntimeDecision(
            configured_backend="auto",
            effective_backend="legacy_directoutput",
            hardware_owner="SPIKE 2 VPX (legacy DirectOutput)",
            vpx_plugin_override=vpx_plugin_override,
            active_config_dirs=legacy_dirs,
            is_shared_legacy=True,
            direct_vpx_conflict=direct_vpx_conflict,
            warnings=tuple(dict.fromkeys(warnings)),
            reason="Using legacy DirectOutput until native VPX 10.9 configuration is imported.",
        )

    return DofRuntimeDecision(
        configured_backend="auto",
        effective_backend="unavailable",
        hardware_owner="None (DOF not configured)",
        vpx_plugin_override=vpx_plugin_override,
        active_config_dirs=(),
        is_shared_legacy=False,
        direct_vpx_conflict=direct_vpx_conflict,
        warnings=tuple(dict.fromkeys(warnings)),
        reason="No configured DOF runtime was detected.",
    )


def assess_dof_setup(
    setup_settings: dict | None = None,
    *,
    vpx_exe: Path | str | None = None,
    vpx_arguments: str = "",
    appdata: Path | str | None = None,
    extra_legacy_dirs: tuple[Path | str, ...] = (),
    include_system_probes: bool = True,
) -> DofSetupAssessment:
    """Perform a read-only DOF readiness assessment for Setup and the DOF tab."""
    settings = setup_settings if isinstance(setup_settings, dict) else {}
    backend_pref = normalize_backend(settings.get("dof_backend"))
    selected = _selected_vpx_executable(vpx_exe, setup_settings=settings)
    ctx = resolve_vpx_10_9_context(
        vpx_exe=vpx_exe,
        vpx_arguments=vpx_arguments,
        appdata=appdata,
        setup_settings=settings,
    )
    legacy_sources = discover_legacy_dof(
        extra_dirs=extra_legacy_dirs,
        exclude_dirs=(ctx.effective_config_dir,),
        setup_settings=settings,
        include_system_probes=include_system_probes,
    )

    native_compat: CabinetCompatibility | None = None
    if ctx.native_config_state in ("valid", "incomplete", "conflict") and ctx.effective_config_dir.is_dir():
        try:
            cab = dof_config.find_cabinet([ctx.effective_base_dir])
        except (OSError, ValueError, ElementTree.ParseError):
            cab = _case_insensitive_file(ctx.effective_config_dir, "Cabinet.xml")
        if cab is not None:
            native_compat = analyze_cabinet_compatibility(cab)

    runtime = resolve_dof_runtime(
        ctx,
        backend_pref=backend_pref,
        legacy_sources=legacy_sources,
        native_compat=native_compat,
    )

    if vpxsetup.vpx_player(selected) and not vpxsetup.vpx_is_bgfx(selected):
        runtime = replace(runtime, vpx_plugin_override=False, direct_vpx_conflict=False)
        status = {
            "native_libdof": ("Ready — native DOF",
                              "VPX 10.8 uses standalone libdof with the same cabinet configuration as VPX 10.9."),
            "legacy_directoutput": ("Ready — legacy DOF", "VPX 10.8 uses the legacy DirectOutput installation."),
            "disabled": ("Disabled / not required", "DOF is disabled for SPIKE 2 VPX."),
            "unavailable": ("Not configured", runtime.reason),
        }
        state, detail = status[runtime.effective_backend]
        return DofSetupAssessment(state, detail, "configure_dof", "Configure DOF…", ctx,
                                  legacy_sources, runtime, native_compat, runtime.warnings,
                                  legacy_player=selected)

    if backend_pref == "disabled":
        return DofSetupAssessment(
            state="Disabled / not required",
            detail="DOF is disabled for SPIKE 2 VPX. Optional for desktop play.",
            action="configure_dof",
            action_label="Configure DOF…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    if ctx.native_config_state == "conflict":
        return DofSetupAssessment(
            state="Configuration conflict",
            detail=" ".join(ctx.native_config_issues) or "Conflicting VPX 10.9 DOF configuration detected.",
            action="configure_dof",
            action_label="Configure DOF…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    if ctx.native_config_state == "incomplete":
        return DofSetupAssessment(
            state="Repair required",
            detail=f"VPX 10.9 DOF config at {ctx.effective_config_dir} is incomplete: "
            + " ".join(ctx.native_config_issues),
            action="repair_dof",
            action_label="Repair configuration…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    if ctx.native_config_state == "valid" and ctx.libdof_available:
        if native_compat is not None and native_compat.has_unsupported:
            return DofSetupAssessment(
                state="Hardware compatibility warning",
                detail=" ".join(native_compat.warnings)
                + (" Legacy DirectOutput is available." if legacy_sources else ""),
                action="configure_dof",
                action_label="Configure DOF…",
                vpx_context=ctx,
                legacy_sources=legacy_sources,
                runtime=runtime,
                native_compatibility=native_compat,
                warnings=runtime.warnings,
            )
        if backend_pref == "legacy" and runtime.effective_backend == "legacy_directoutput":
            return DofSetupAssessment(
                state="Ready — legacy DOF",
                detail=f"Using legacy DirectOutput ({legacy_sources[0].config_dir if legacy_sources else 'COM'}). "
                "Native VPX 10.9 config is also present.",
                action="configure_dof",
                action_label="Configure DOF…",
                vpx_context=ctx,
                legacy_sources=legacy_sources,
                runtime=runtime,
                native_compatibility=native_compat,
                warnings=runtime.warnings,
            )
        qual_note = ""
        if native_compat is not None and native_compat.has_needs_qualification:
            qual_note = " Some configured controllers require cabinet qualification."
        return DofSetupAssessment(
            state="Ready — native DOF",
            detail=(
                f"VPX 10.9 native DOF config ready at {ctx.effective_config_dir} "
                f"(owner: {runtime.hardware_owner}).{qual_note} "
                "Note: configuration validated; physical hardware is tested on launch."
            ),
            action="configure_dof",
            action_label="Configure DOF…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    if ctx.native_config_state == "valid" and not ctx.libdof_available:
        if backend_pref == "legacy" and runtime.effective_backend == "legacy_directoutput":
            return DofSetupAssessment(
                state="Ready — legacy DOF",
                detail=(
                    f"Using legacy DirectOutput ({legacy_sources[0].config_dir if legacy_sources else 'COM'}). "
                    "Native VPX 10.9 config exists, but VPX 10.9 libdof DLLs are incomplete."
                ),
                action="configure_dof",
                action_label="Configure DOF…",
                vpx_context=ctx,
                legacy_sources=legacy_sources,
                runtime=runtime,
                native_compatibility=native_compat,
                warnings=runtime.warnings,
            )
        missing_msg = (
            f"Missing libdof dependency DLL(s): {', '.join(ctx.missing_libdof_deps)}."
            if ctx.missing_libdof_deps
            else "VPX 10.9 plugins\\dof\\dof64.dll was not found beside the selected VPX executable."
        )
        return DofSetupAssessment(
            state="Repair required",
            detail=(
                f"VPX 10.9 native DOF config is valid at {ctx.effective_config_dir}, "
                f"but the native libdof runtime is unavailable. {missing_msg}"
            ),
            action="configure_dof",
            action_label="Configure DOF…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    # Native configuration is missing
    if legacy_sources:
        if backend_pref == "legacy":
            return DofSetupAssessment(
                state="Ready — legacy DOF",
                detail=(
                    f"Using legacy DirectOutput at {legacy_sources[0].config_dir}. "
                    "You can also import an isolated copy for VPX 10.9."
                ),
                action="import_dof",
                action_label="Import existing configuration…",
                vpx_context=ctx,
                legacy_sources=legacy_sources,
                runtime=runtime,
                native_compatibility=native_compat,
                warnings=runtime.warnings,
            )
        return DofSetupAssessment(
            state="Legacy DOF detected",
            detail=(
                "An existing DirectOutput cabinet configuration was detected. "
                "Import it into VPX 10.9 without modifying your current VPX 10.8 installation."
            ),
            action="import_dof",
            action_label="Import existing configuration…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    if ctx.native_plugin_available or ctx.libdof_available:
        if ctx.plugin_dof_enable == "1":
            return DofSetupAssessment(
                state="Native configuration missing",
                detail=(
                    f"VPX 10.9 DOF plugin is enabled, but no directoutputconfig was found at "
                    f"{ctx.effective_config_dir}. Import a cabinet config or browse for one."
                ),
                action="configure_dof",
                action_label="Configure DOF…",
                vpx_context=ctx,
                legacy_sources=legacy_sources,
                runtime=runtime,
                native_compatibility=native_compat,
                warnings=runtime.warnings,
            )
        return DofSetupAssessment(
            state="Native DOF plugin detected",
            detail=(
                "VPX 10.9 includes the native DOF plugin (optional for desktop play). "
                "Import an existing cabinet config or browse if you have cabinet feedback hardware."
            ),
            action="configure_dof",
            action_label="Configure DOF…",
            vpx_context=ctx,
            legacy_sources=legacy_sources,
            runtime=runtime,
            native_compatibility=native_compat,
            warnings=runtime.warnings,
        )

    return DofSetupAssessment(
        state="Not configured",
        detail="Optional for desktop play. Select VPX 10.9 BGFX x64 or configure DOF if you have cabinet hardware.",
        action="configure_dof",
        action_label="Configure DOF…",
        vpx_context=ctx,
        legacy_sources=legacy_sources,
        runtime=runtime,
        native_compatibility=native_compat,
        warnings=runtime.warnings,
    )


# -------------------------------------------------------------- diagnostics --


def last_dof_init_from_log(controller_log_path: Path | None = None) -> str:
    """Read the last DOF initialization outcome line from controller.log (read-only)."""
    path = Path(controller_log_path or padlaunch.LOG)
    if not path.is_file():
        return "No SPIKE 2 runtime session recorded yet."
    try:
        with path.open("rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 65536))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return "Could not read controller.log."
    for line in reversed(tail.splitlines()):
        if " DOF for " in line or " DOF disabled" in line:
            return line.strip()
    return "No DOF runtime initialization recorded in recent controller.log."


def build_dof_diagnostics(
    assessment: DofSetupAssessment,
    *,
    last_init_result: str | None = None,
    redact_paths: bool = False,
) -> str:
    """Build a structured, copyable diagnostic summary for DOF troubleshooting and support reports."""
    ctx = assessment.vpx_context
    rt = assessment.runtime
    fmt = support.redact_log_paths if redact_paths else (lambda s: s)
    version = vpxsetup.dotted(ctx.vpx_version) if ctx.vpx_version else "unknown"

    lines = [
        "== DOF Diagnostics",
        f"Configuration readiness: {assessment.state}",
        "Runtime readiness note: Static configuration checks do not verify physical USB/HID/serial communication; hardware is initialized during table play.",
        f"Upstream baseline: VPX {UPSTREAM_VPX_BUILD} ({UPSTREAM_VPX_COMMIT[:9]}), libdof ({UPSTREAM_LIBDOF_COMMIT[:9]})",
        f"{'VPX source for standalone libdof' if assessment.legacy_player else 'Selected VPX executable'}: "
        f"{fmt(str(ctx.vpx_exe)) if ctx.vpx_exe else 'none'} (version {version})",
        f"Effective VPX INI: {fmt(str(ctx.ini_path))} ({ctx.ini_source}, {'present' if ctx.ini_exists else 'not yet created'})",
        f"Native DOF plugin: {fmt(str(ctx.plugin_dof_dll)) if ctx.plugin_dof_dll else 'not found'}",
        f"Native libdof DLL: {fmt(str(ctx.libdof_dll)) if ctx.libdof_dll else 'not found'}",
        f"Missing libdof dependencies: {', '.join(ctx.missing_libdof_deps) if ctx.missing_libdof_deps else 'none'}",
        f"VPX INI [Plugin.DOF]: Enable={ctx.plugin_dof_enable or '(unset)'}, DOFPath={fmt(ctx.plugin_dof_path_raw) if ctx.plugin_dof_path_raw else '(empty -> prefPath)'}",
        f"VPX INI B2S plugins: [Plugin.B2S] Enable={ctx.plugin_b2s_enable or '(unset)'}, [Plugin.B2SLegacy] Enable={ctx.plugin_b2s_legacy_enable or '(unset)'}",
        f"VPX INI [Plugin.PinMAME]: Enable={ctx.plugin_pinmame_enable or '(unset)'}",
        f"Effective native base dir: {fmt(str(ctx.effective_base_dir))}",
        f"Effective native config dir: {fmt(str(ctx.effective_config_dir))} (state: {ctx.native_config_state}, migrated: {'yes' if ctx.previously_migrated else 'no'})",
        f"Selected backend preference: {rt.configured_backend}",
        f"Effective SPIKE 2 backend: {rt.effective_backend}",
        f"Expected SPIKE 2 hardware owner: {rt.hardware_owner}",
        f"Session VPX Plugin.DOF override: {'Enable=0 in session INI' if rt.vpx_plugin_override else 'not required'}",
        f"Direct VPX launch conflict risk: {'YES (both Plugin.DOF and Plugin.B2S enabled globally; launch via SPIKE 2 VPX or exported script)' if rt.direct_vpx_conflict else 'no'}",
        f"Last runtime initialization: {fmt(last_init_result if last_init_result is not None else last_dof_init_from_log())}",
    ]
    if assessment.legacy_player:
        lines.insert(3, f"Selected 10.8 player: {fmt(str(assessment.legacy_player))}")

    if ctx.native_config_issues:
        lines.append("Native config validation issues:")
        for issue in ctx.native_config_issues:
            lines.append(f"  - {fmt(issue)}")

    if assessment.legacy_sources:
        lines.append(f"Discovered legacy DirectOutput sources ({len(assessment.legacy_sources)}):")
        for src in assessment.legacy_sources:
            lines.append(
                f"  - {fmt(str(src.config_dir))} [{src.origin}] "
                f"(GlobalConfig={'yes' if src.global_config_path else 'no'}, "
                f"Cabinet={'yes' if src.cabinet_path else 'no'}, "
                f"INIs={len(src.ini_files)}, "
                f"COM={'registered' if src.com_registered else 'dll' if src.com_dlls else 'none'})"
            )
    else:
        lines.append("Discovered legacy DirectOutput sources: none")

    compat = assessment.native_compatibility or (
        assessment.legacy_sources[0].compatibility if assessment.legacy_sources else None
    )
    if compat and compat.entries:
        lines.append(f"Configured controllers in {fmt(str(compat.cabinet_path))} (static XML parse):")
        for entry in compat.entries:
            suffix = f" — {entry.note}" if entry.note else ""
            lines.append(f"  - {entry.name} ({entry.xml_type} / {entry.family}): {entry.status}{suffix}")

    if assessment.warnings:
        lines.append("Warnings:")
        for warn in assessment.warnings:
            lines.append(f"  - {fmt(warn)}")

    return "\n".join(lines)
