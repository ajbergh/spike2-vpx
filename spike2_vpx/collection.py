"""Read-only discovery and table pairing for the game library."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile

from spike2_vpx import platforms, support, vpmu
from spike2_vpx.player import Game, game_from_row, image_version
import play_spike2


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
    names, _, snapshot = platforms.data()
    entry = snapshot["sets"][key]
    return Asset("ROM" if path.suffix.lower() == ".zip" else "VPX", str(path), entry["title"],
                 evidence, rom=key, platform=names[entry["platform"]])


def identify(path, catalog, titles):
    suffix = path.suffix.lower()
    title = guess(path, titles)
    hint = "Suggested by name" if title else "Unmatched"
    if suffix == ".dif":
        return Asset("DIF", str(path), title, hint)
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
              else play_spike2.embedded_script(path))
    # Converted scripts can retain comments mentioning the old PAD controller.
    if name := vpmu.script_set(script):
        rom = catalog.get(name)
        if rom:
            return Asset("VPMU", str(path), rom.title, "VBS override" if override.is_file() else "VPX script",
                         rom.version, rom.name)
        return Asset("VPMU", str(path), title, "Unknown set")
    if key := platforms.identify_script(script):
        return external_asset(path, key, "VBS override" if override.is_file() else "VPX script")
    from spike2_vpx import vpmu_patch
    if shadow := vpmu_patch.shadow_title(script):
        return Asset("UnSpike", str(path), shadow.lower(), "VBS override" if override.is_file() else "PAD / UnSpike bridge")
    if play_spike2.patched_script(script):
        try:
            return Asset("UnSpike", str(path), play_spike2.read_title(path, script).lower(), "PAD script")
        except ValueError:
            return Asset("UnSpike", str(path), title, hint)
    return Asset("VPX", str(path), title, hint)


def scan(roots, titles, progress, *, exclude=None):
    """Never extract archives, execute scripts, follow junctions, or write inside a scan root."""
    catalog = vpmu.catalog() if vpmu.BUILDER.is_file() else {}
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
                if path.suffix.lower() not in (".raw", ".zip", ".vpx", ".dif") or skip(path):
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


def add_table(report, path, titles):
    """Index a single VPX, without walking its folder or changing a pairing."""
    table = Path(path).resolve(strict=True)
    if table.suffix.lower() != ".vpx" or not table.is_file():
        raise ValueError("Choose a Visual Pinball X table (.vpx).")
    catalog = vpmu.catalog() if vpmu.BUILDER.is_file() else {}
    item = identify(table, catalog, titles)
    rows = [row for row in report["files"] if Path(row["path"]) != table]
    pinned = list(dict.fromkeys([*report.get("tables", []), str(table)]))
    return dict(report, tables=pinned, files=[*rows, asdict(item)]), item


def rescan(roots, titles, progress, inventory, exclude=None):
    report = scan(roots, titles, progress, exclude=exclude)
    known = {Path(row["path"]) for row in report["files"]}
    report["tables"] = list(inventory.get("tables", []))
    for name in report["tables"]:
        path = Path(name)
        if path in known or (exclude and exclude(path)):
            continue
        try:
            report, _ = add_table(report, path, titles)
        except (OSError, ValueError, KeyError, IndexError, RuntimeError) as exc:
            report["errors"].append(f"{path} - {exc}")
    return report


def save_scan(data, report):
    support.atomic_write(data / "discovery.json", json.dumps(report, indent=2).encode())


def load_scan(data):
    path = data / "discovery.json"
    if path.is_file():
        try:
            report = json.loads(path.read_bytes())
            if isinstance(report, dict) and all(isinstance(report.get(key), list) for key in ("roots", "files", "errors")):
                if not isinstance(report.get("tables", []), list) or not all(
                        isinstance(path, str) for path in report.get("tables", [])):
                    return dict(roots=[], files=[], errors=[], scanned="")
                for entry in report["files"]:
                    Asset(**entry)
                report.setdefault("scanned", "")
                return report
        except (OSError, ValueError, TypeError):
            pass
    return dict(roots=[], files=[], errors=[], scanned="")


def cache_path(game, settings):
    for filename, record in settings.get("vpmu_cache", {}).items():
        if not isinstance(record, list) or len(record) != 3 or not record[0]:
            continue
        path = Path(filename)
        try:
            if Path(record[0][0]) != Path(game.image):
                continue
            if record == [vpmu.signature(Path(game.image)), vpmu.signature(path), vpmu.signature(vpmu.BUILDER)]:
                return path
        except (OSError, TypeError, IndexError, KeyError):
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
    for kind, path in (("UnSpike", game.table), ("VPMU", game.vpmu_table),
                       ("Original", game.original_table), ("Original", game.vpmu_original)):
        if path:
            yield Asset(kind, path, game.title, "Paired" if kind != "Original" else "Source")


def history(game, settings):
    for entry in settings.get("pairing_history", []):
        old = game_from_row(entry)
        if old and old.title == game.title and Path(old.image) == Path(game.image):
            yield old


def restore(player, game, old, progress):
    if old.title != game.title or Path(old.image) != Path(game.image) or game.imported_set != old.imported_set:
        raise ValueError("Choose a previous pairing of this same image.")
    if old.vpmu_table:
        vpmu.table_set(Path(old.vpmu_table), game.title, cached(game, player.setup.settings))
    for engine, table in (("unspike", old.table), ("vpmu", old.vpmu_table)):
        if table:
            if engine == "unspike" and not play_spike2.patched_script(play_spike2.embedded_script(Path(table))):
                raise ValueError("The saved UnSpike table changed. Choose a prepared table.")
            player.prepare_table(replace(game, preferred_engine=engine), table, progress)
    restored = replace(game, table=old.table, table_release=old.table_release, vpmu_table=old.vpmu_table,
                       original_table=old.original_table, vpmu_original=old.vpmu_original,
                       preferred_engine=old.preferred_engine)
    player.save(restored)
    return restored


def prepare_copy(player, game, source, progress, choose_map):
    """Keep native patch output and its controller helper out of the scanned installation."""
    if game.imported_set:
        raise ValueError("Select a raw card for UnSpike.")
    source = Path(source)
    root = player.setup.data / "prepared"
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as stage:
        folder = Path(stage) / "copy"
        folder.mkdir()
        for suffix in (".vpx", ".ini", ".res", ".pov", ".directb2s", ".vbs", ".nix"):
            file = source if suffix == ".vpx" else source.with_suffix(suffix)
            if file.is_file():
                shutil.copy2(file, folder / file.name)
        helper = source.parent / "PADSPIKE2.vbs"
        if helper.is_file():
            shutil.copy2(helper, folder / helper.name)
        if vpmu.script_set(play_spike2.embedded_script(folder / source.name)):
            raise ValueError("Choose an original or UnSpike table for this engine.")
        prepared = player.prepare_table(replace(game, preferred_engine="unspike"), folder / source.name,
                                        progress, choose_map=choose_map)
        target = root / ("unspike-" + Path(stage).name)
        folder.rename(target)
        return replace(prepared, table=str(target / Path(prepared.table).name),
                       original_table=str(source) if prepared.original_table else "")
