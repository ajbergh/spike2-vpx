"""Normalize source layouts by evidence. No source application or version is required."""

from configparser import ConfigParser, Error
from dataclasses import dataclass, field
import json
import os
from pathlib import Path

from spike2_vpx import support


def regular(path):
    return not path.is_symlink() and not path.is_junction() and path.is_file()


def folder(path):
    return not path.is_symlink() and not path.is_junction() and path.is_dir()


def walk(root, depth, errors):
    for directory, dirs, files in os.walk(root, onerror=lambda exc: errors.append(str(exc))):
        path = Path(directory)
        if not folder(path):
            dirs.clear()
            continue
        if len(path.relative_to(root).parts) >= depth:
            dirs.clear()
        else:
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and folder(path / d))
        yield path, files


def library_rows(path):
    """Project only game records, independently of the version of the preferences schema."""
    if path.stat().st_size > 32 * 1024**2:
        raise ValueError("Library JSON exceeds 32 MB.")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(doc, dict) and doc.get("format") == support.BACKUP_FORMAT:
        doc = doc.get("preferences")
    if not isinstance(doc, dict) or not isinstance(doc.get("games"), list):
        raise ValueError("No supported game records in this library. Select its containing folder to scan files.")
    return doc["games"]


def table_records(path):
    """Standalone UnSpike optionally records original downloads in vpx/tables.ini."""
    if path.stat().st_size > 4 * 1024**2:
        raise ValueError("Table index exceeds 4 MB.")
    raw = path.read_bytes()
    text = raw.decode("utf-16" if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else "utf-8-sig")
    parser = ConfigParser(interpolation=None, strict=False)
    parser.read_string(text)
    for name in parser.sections():
        if Path(name).name != name or not name.lower().endswith(".vpx"):
            continue
        entry = parser[name]
        original = entry.get("source", "").strip('"')
        if original.lower().endswith(".vpx"):
            yield path.parent / name, path.parent / original


@dataclass
class Sources:
    roots: list = field(default_factory=list)
    profiles: list = field(default_factory=list)
    cards: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def relocate(self, saved, image=False):
        """Recover a moved path only when a single local candidate has its basename."""
        if saved.is_file():
            return saved
        candidates = self.cards if image else self.tables
        matches = [p for p in candidates if p.name.casefold() == saved.name.casefold()]
        return matches[0] if len(matches) == 1 else saved


def discover(selected):
    source = Sources()
    root = selected.absolute()
    if root.is_file() and not regular(root):
        raise ValueError("Select the original file instead of a link.")
    explicit = regular(root) and root.suffix.lower() == ".json"
    if explicit:
        source.profiles.append(root)
        root = root.parent
    elif regular(root):
        root = root.parent
    if not folder(root):
        raise ValueError("Select an existing local folder, library JSON or launcher.")
    if root.name.lower() in ("roms", "vpx", "images", "tables", "maps") and any(
            (root.parent / item).exists() for item in ("roms", "setup.json", "cards", "images", "UnSpike.exe")):
        root = root.parent
    if root.name.lower() == "raw" and root.parent.name.lower() == "cards":
        root = root.parent.parent
    if root.name.lower() == "app" and any((root.parent / item).is_dir() for item in ("cards", "tables", "maps")):
        root = root.parent
    if not explicit and regular(root / "Spike2Vpx.pyw") and not any((root / d).exists() for d in
            ("Profile", "setup.json", "roms", "cards", "images", "tables")):
        installed = Path(os.environ.get("S2V_INSTALLED_DATA") or Path.home() / "AppData/Local/Spike2Vpx")
        if regular(installed / "setup.json"):
            root = installed
    source.roots.append(root)
    # Search through wrappers such as Profile/Spike2Vpx or backup-*/data.
    # Stop at a recognized source, so a nested VPX player is never a second library.
    queue = [] if explicit else [(root, 0)]
    backups = []
    while queue:
        directory, depth = queue.pop(0)
        known = any((directory / d).is_dir() for d in ("roms", "cards/raw", "images", "vpx", "tables"))
        if regular(directory / "setup.json"):
            source.profiles.append(directory / "setup.json")
            known = True
        if known and directory not in source.roots:
            source.roots.append(directory)
        if depth >= 4 or (known and depth and directory.name.lower() not in ("app", "profile")):
            continue
        try:
            for child in sorted(directory.iterdir()):
                if child.name.startswith(".") or not folder(child):
                    continue
                key = child.name.lower()
                if key.startswith("backup-") and regular(child / "data/setup.json"):
                    backups.append(child / "data/setup.json")
                elif key in ("profile", "spike2vpx", "data", "app") or (
                        not known and (depth < 1 or any(word in key for word in ("unspike", "spike2", "s2v")))):
                    queue.append((child, depth + 1))
        except OSError as exc:
            source.errors.append(str(exc))
    if not source.profiles and backups:
        source.profiles.append(max(backups, key=lambda p: p.stat().st_mtime))
    if not source.profiles and root.name.lower() == "backups":
        for path in sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                if regular(path) and library_rows(path):
                    source.profiles.append(path)
                    break
            except (ValueError, OSError):
                continue
    for profile in source.profiles:
        if profile.parent not in source.roots:
            source.roots.append(profile.parent)

    for directory in source.roots:
        for sub in ("roms", "cards", "images", "vpx", "tables", "Tables"):
            start = directory / sub
            if not folder(start) or (os.name == "nt" and sub == "Tables"):
                continue
            for parent, names in walk(start, 5, source.errors):
                for name in sorted(names):
                    file = parent / name
                    if not regular(file):
                        continue
                    suffix = file.suffix.lower()
                    if suffix == ".vpx":
                        source.tables.append(file)
                    elif name.lower() == "tables.ini":
                        try:
                            for _, original in table_records(file):
                                if regular(original):
                                    source.tables.append(original)
                        except (ValueError, OSError, Error) as exc:
                            source.errors.append(f"{file}: {exc}")
                    elif sub in ("roms", "cards", "images") and (
                            suffix in (".raw", ".img") or (sub == "roms" and file.stat().st_size >= 1024**3)):
                        source.cards.append(file)
        for file in directory.glob("*.*"):
            if file.suffix.lower() in (".raw", ".img", ".vpx") and regular(file):
                (source.tables if file.suffix.lower() == ".vpx" else source.cards).append(file)
    source.tables = list(dict.fromkeys(source.tables))
    source.cards = list(dict.fromkeys(source.cards))
    return source
