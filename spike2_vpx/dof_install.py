"""Apply cabinet-specific SPIKE2 rules to a user's Native DOF configuration."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re
from tempfile import TemporaryDirectory, mkdtemp

from . import dof_config, native_dof_overlay, stern_dof_matrix, support
from spike2_metallica_awards import PROFILES

ALIASES = {}
for profile in PROFILES.values():
    title = profile["title"]
    for alias in (*profile["dof_profiles"], title):
        ALIASES.setdefault(alias, title)
SORTED_ALIASES = sorted(ALIASES, key=len, reverse=True)


@dataclass(frozen=True)
class InstallResult:
    directory: Path
    files: tuple[str, ...]
    profiles: int
    matrix_profiles: int
    backup: Path | None


def _title_for(name, library):
    key = name.casefold()
    if key in library:
        return library[key]
    for alias in SORTED_ALIASES:
        if key == alias or key.startswith(alias + "_"):
            return ALIASES[alias]
    return ""


def _profiles(docs, roms, library):
    targets = {}
    all_names = {name.casefold(): name for doc in docs.values() for _, name, _ in doc.rows
                 if dof_config._ROM_NAME_RE.fullmatch(name)}
    invalid = set()
    for doc in docs.values():
        counts = Counter(name.casefold() for _, name, _ in doc.rows)
        invalid.update(key for key, count in counts.items() if count > 1)
    for key, name in all_names.items():
        title = _title_for(key, library)
        if title and key not in invalid:
            targets[key] = (name, title)
    for rom in roms:
        if not dof_config._ROM_NAME_RE.fullmatch(rom):
            continue
        for _, name, _ in native_dof_overlay._active_rows(docs, rom).values():
            key = name.casefold()
            if key not in invalid:
                targets[key] = name, _title_for(rom, library) or _title_for(key, library)
    # Existing INI rows that cannot be safely split are kept intact.
    return {key: pair for key, pair in targets.items() if not any(
        re.search(r"\([^)]*,", docs[path].lines[row[0]])
        for path, row in native_dof_overlay._active_rows(docs, pair[0]).items())}


def _commit(originals, payloads):
    changes = [path for path in originals if payloads[path] != originals[path]]
    if any(path.read_bytes() != originals[path] for path in originals):
        raise OSError("The Native DOF configuration changed during setup. Run Replace again.")
    if not changes:
        return (), None
    folder = changes[0].parent
    backup = Path(mkdtemp(prefix="SPIKE2-DOF-backup-", dir=folder))
    for path in changes:
        (backup / path.name).write_bytes(originals[path])
    applied = []
    try:
        for path in changes:
            if path.read_bytes() != originals[path]:
                raise OSError(f"{path.name} changed during setup. Run Replace again.")
            support.atomic_write(path, payloads[path])
            applied.append(path)
    except OSError as error:
        incomplete = []
        for path in reversed(applied):
            try:
                if path.read_bytes() == payloads[path]:
                    support.atomic_write(path, originals[path])
                else:
                    incomplete.append(path.name)
            except OSError:
                incomplete.append(path.name)
        note = f" Automatic restore could not finish for {', '.join(incomplete)}." if incomplete else ""
        raise OSError(f"{error}{note} Backup: {backup}") from error
    return tuple(path.name for path in changes), backup


def apply(base, kit, *, table_file="", roms=(), library=None):
    """Prepare and commit the same Native DOF rules that SPIKE2 uses at launch."""
    base = Path(base).resolve()
    config_dir = base / "directoutputconfig"
    cwd = config_dir if config_dir.is_dir() and not (config_dir / "GlobalConfig_B2SServer.xml").is_file() else base
    resolved = native_dof_overlay.resolve_configuration(base, cwd, table_file, roms[0] if roms else "")
    if resolved is None:
        raise ValueError("Could not resolve the active Native DOF configuration.")
    _, _, _, sources, cabinet_path, shapes = resolved
    if cabinet_path is None:
        raise ValueError("Could not find the Cabinet.xml used by Native DOF.")
    cabinet = dof_config.read_cabinet_info(cabinet_path)
    originals = {path: path.read_bytes() for path in sources.values()}
    directory = next(iter(originals)).parent
    if any(path.is_symlink() or path.parent != directory for path in originals):
        raise ValueError("Native DOF outputs must be standard INI files in one configuration folder.")
    library = library or {}
    donor_exists = (directory / "SternMatrixRecovery.json").is_file()

    with TemporaryDirectory(prefix="spike2-dof-install-") as scratch:
        stage = Path(scratch)
        files = {}
        for number, path in sources.items():
            files[number] = stage / path.name
            files[number].write_bytes(originals[path])
            backup = path.with_name(path.name + ".spike2vpx.bak")
            if backup.is_file():
                (stage / backup.name).write_bytes(backup.read_bytes())

        docs = {path: dof_config.parse_ini(path) for path in files.values()}
        profiles = _profiles(docs, roms, library)
        panels, _ = stern_dof_matrix.panel_targets(files, docs, cabinet)
        if panels:
            dof_config._restore_rgb_rules(panels, stage)
        if panels and donor_exists:
            for name, _ in profiles.values():
                rows = native_dof_overlay._active_rows(docs, name)
                # Read changes back before using the optional donor, including
                # matrix rows recovered from the normal SPIKE2 backup.
                active_docs = {path: dof_config.parse_ini(path) for path in rows}
                active_rows = native_dof_overlay._active_rows(active_docs, name)
                native_dof_overlay._recover_matrix(files, active_rows, active_docs, sources, cabinet)
        cabinet_columns = dof_config.resolve_strip_targets(cabinet, files, parsed_inis=docs)
        expression = any(col.role in ("left", "right", "speaker") for col in cabinet_columns)
        mechanics = native_dof_overlay._column_targets(
            docs, files, cabinet, native_dof_overlay.MECHANICAL_ROLES)
        if not panels and not expression and not mechanics:
            raise ValueError("No compatible cabinet outputs could be matched to the active INIs.")

        if expression and profiles:
            plan = dof_config.auto_configure(
                [stage], kit, roms=[name for name, _ in profiles.values()],
                cabinet_path=cabinet_path, allowed_write_root=stage,
                replace_existing=True, speaker_source=True,
                preserve_speaker_rules=bool(kit.get(native_dof_overlay.PRESERVE_SPEAKERS_SETTING)))
            if plan.columns and not plan.active:
                raise OSError(plan.status)

        matrix_profiles = 0
        for name, title in profiles.values():
            if title:
                _, captions, progress, _ = native_dof_overlay._staged_rules(
                    files, name, title, cabinet, shapes, kit, record_matrix=True, matrix_only=True)
                matrix_profiles += bool(captions or progress)

        payloads = {source: files[number].read_bytes() for number, source in sources.items()}
    changed, backup = _commit(originals, payloads)
    return InstallResult(directory, changed, len(profiles), matrix_profiles, backup)
