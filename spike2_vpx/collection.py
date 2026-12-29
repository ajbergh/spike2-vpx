"""Local asset discovery, pairing history, and preparation helpers."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, BadZipFile

from spike2_vpx import platforms, support, vpmu, vpx
from spike2_vpx.player import game_from_row, image_version


@dataclass(frozen=True)
class Asset:
    kind: str
    path: str
    title: str = ""
    evidence: str = "Unmatched"
    version: str = ""
    rom: str = ""
    platform: str = ""


def words(value):
    return re.sub("[^a-z0-9]+", " ", value.casefold()).strip()


def family(title):
    return re.sub(r" (pro|le|premium|se)$", "", words(title))


def guess(path, titles):
    name = " " + words(path.stem) + " "
    exact = [t for t in titles if f" {words(t)} " in name]
    options = exact or sorted({family(t) for t in titles if f" {family(t)} " in name})
    return max(options, key=len).replace(" ", "_") if options else ""


def external_asset(path, key, evidence):
    names, snapshot = platforms.data()
    entry = snapshot["sets"][key]
    return Asset("ROM" if path.suffix.lower() == ".zip" else "VPX", str(path), entry["title"],
                 evidence, rom=key, platform=names[entry["platform"]])


def identify(path, catalog, titles):
    suffix = path.suffix.lower()
    title = guess(path, titles)
    hint = "Suggested by name" if title else "Unmatched"
    if suffix == ".raw":
        return Asset("Card", str(path), title, hint, image_version(path.name))
    if suffix == ".zip":
        with ZipFile(path) as archive:
            members = {i.filename: (i.file_size, i.CRC) for i in archive.infolist()}
        raw = next((key for key in members if key.lower().endswith(".raw")), None)
        if raw:
            return Asset("Card ZIP", str(path), title, hint, image_version(Path(raw).name))
        if key := platforms.identify_zip(members):
            return external_asset(path, key, "ZIP metadata")
        if any(name.startswith("games/") for name in members):
            try:
                rom = vpmu.inspect_set(path, allow_card=True, check_data=False)
            except (OSError, ValueError):
                rom = None
            if rom:
                return external_asset(path, rom.name, "ZIP metadata")
            return Asset("ROM", str(path), title, "Unknown set")
        if "game" not in members or "image.bin" not in members:
            return None
        matches = [rom for rom in catalog.values() if all(members.get(k) == v for k, v in rom.files.items())]
        if len(matches) == 1:
            rom = matches[0]
            return Asset("ROM", str(path), rom.title, "ZIP metadata", rom.version, rom.name)
        return Asset("ROM", str(path), title, "Unknown set")
    if suffix != ".vpx":
        return None
    override = path.with_suffix(".vbs")
    script = (override.read_text(encoding="utf-8-sig", errors="replace") if override.is_file()
              else vpx.embedded_script(path))
    if key := platforms.identify_script(script):
        return external_asset(path, key, "VBS override" if override.is_file() else "VPX script")
    if name := vpmu.script_set(script):
        rom = catalog.get(name)
        if rom:
            return Asset("VPMU", str(path), rom.title, "VBS override" if override.is_file() else "VPX script",
                         rom.version, rom.name)
        return Asset("VPMU", str(path), title, "Unknown set")
    return Asset("VPX", str(path), title, hint)


def scan(roots, titles, progress, *, exclude=None):
    """Never extract archives, execute scripts, follow junctions, or write inside a scan root."""
    try:
        catalog = vpmu.catalog()
    except (OSError, ValueError):
        catalog = {}
    titles = sorted({words(t).replace(" ", "_") for t in titles} | {rom.title for rom in catalog.values()})
    found, errors, visited = [], [], set()

    def skip(path):
        return path.is_symlink() or path.is_junction() or (exclude and exclude(path))

    for root in roots:
        for folder, dirs, names in os.walk(root, onerror=lambda exc: errors.append(str(exc))):
            parent = Path(folder)
            if parent in visited or skip(parent):
                dirs.clear()
                continue
            visited.add(parent)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not skip(parent / d))
            for name in sorted(names):
                path = parent / name
                if path.suffix.lower() not in (".raw", ".zip", ".vpx") or skip(path):
                    continue
                try:
                    item = identify(path, catalog, titles)
                    if item:
                        found.append(item)
                        if len(found) % 25 == 0:
                            progress(f"Found {len(found)} files")
                except (OSError, ValueError, BadZipFile, KeyError, IndexError, RuntimeError) as exc:
                    errors.append(f"{path} - {exc}")
    return dict(roots=[str(p) for p in roots], files=[asdict(item) for item in found], errors=errors,
                scanned=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def save_scan(data, report):
    support.atomic_write(data / "discovery.json", json.dumps(report, indent=2).encode())


def load_scan(data):
    path = data / "discovery.json"
    if path.is_file():
        try:
            report = json.loads(path.read_bytes())
            if isinstance(report, dict) and all(isinstance(report.get(key), list) for key in ("roots", "files", "errors")):
                # Earlier releases also listed DIF patches, which the app no longer handles.
                report["files"] = [entry for entry in report["files"] if Asset(**entry).kind != "DIF"]
                report.setdefault("scanned", "")
                return report
        except (OSError, ValueError, TypeError):
            pass
    return dict(roots=[], files=[], errors=[], scanned="")


def cache_path(game, settings):
    cache = settings.get("vpmu_cache")
    if not isinstance(cache, dict):
        return None
    for filename, record in cache.items():
        if not isinstance(record, list) or len(record) != 3 or not record[0]:
            continue
        try:
            path = Path(filename)
            if Path(record[0][0]) != Path(game.image).resolve():
                continue
            if record == [vpmu.signature(Path(game.image)), vpmu.signature(path), vpmu.cache_builder()]:
                return path
        except (OSError, TypeError, IndexError, KeyError, ValueError):
            continue
    return None


def cached(game, settings):
    if game.imported_set:
        return game.imported_set
    path = cache_path(game, settings)
    return path.stem if path else ""


def assets(game, settings):
    path = None if game.imported_set else cache_path(game, settings)
    rom = path.stem if path else game.imported_set
    yield Asset("ROM" if game.imported_set else "Card", game.image, game.title, "Saved image", game.image_version, rom)
    if path:
        yield Asset("ROM", str(path), game.title, "Verified cache", game.image_version, rom)
    for kind, path in (("VPMU", game.vpmu_table), ("Original", game.vpmu_original)):
        if path:
            yield Asset(kind, path, game.title, "Paired" if kind != "Original" else "Source")


def history(game, settings):
    for entry in settings.get("pairing_history", []):
        old = game_from_row(entry)
        if old and old.vpmu_table and old.title == game.title and Path(old.image) == Path(game.image):
            yield old


def restore(player, game, old):
    if old.title != game.title or Path(old.image) != Path(game.image) or game.imported_set != old.imported_set:
        raise ValueError("Choose a previous pairing of this same image.")
    vpmu.table_set(Path(old.vpmu_table), game.title, cached(game, player.setup.settings))
    restored = replace(game, vpmu_table=old.vpmu_table, vpmu_original=old.vpmu_original)
    player.save(restored)
    return restored
