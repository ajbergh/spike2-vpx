"""Read-only library discovery and resumable, per-game UnSpike to VPMU preparation."""

from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from spike2_vpx import collection, map_port, migration_sources as sources, support, vpmu, vpmu_patch
from spike2_vpx.player import Game, game_from_row, image_version, read_map_for_import
import native_card
import native_session
import padvpx


@dataclass(frozen=True)
class Plan:
    game: Game
    action: str
    detail: str
    source: Path | None = None
    mapping: Path | None = None
    rom: str = ""

    @property
    def can_build(self):
        return self.action not in ("No set", "Locate image", "Paired", "Prepared", "ROM ready") and not self.game.imported_set

    @property
    def eligible(self):
        return self.action in ("Convert original", "Convert shadow", "Verify pairing", "Pair VPMU")


def defaults(data):
    """Portable launchers override LOCALAPPDATA. Also offer the original Windows profile."""
    roots = [data, Path(os.environ.get("S2V_INSTALLED_DATA") or Path.home() / "AppData/Local/Spike2Vpx")]
    for base in (Path.home(), Path.home() / "Documents", Path.home() / "Downloads", Path.home() / "Desktop"):
        roots.extend(p for p in base.glob("UnSpike*") if (p / "roms").is_dir())
    if os.name == "nt":
        for drive in ("C:/", "D:/"):
            roots.extend(Path(drive) / name for name in ("UnSpike", "SPIKE2-VPX"))
    return [p for p in dict.fromkeys(roots) if p == data or p.is_dir()]


def profiles(root):
    return sources.discover(root).profiles


def read_library(path, layout=None):
    for row in sources.library_rows(path):
        game = game_from_row(row)
        if not game or not re.fullmatch(r"[a-zA-Z0-9_-]+", game.title):
            continue
        paths = {}
        for key in ("image", "table", "original_table", "vpmu_table", "vpmu_original", "artwork"):
            value = getattr(game, key)
            if value:
                saved = (path.parent / value).absolute()
                if layout and key != "artwork":
                    saved = layout.relocate(saved, key == "image")
                paths[key] = str(saved)
        yield replace(game, **paths)


def mapped_sources(root, data):
    result = {}
    for folder in dict.fromkeys((data / "maps", root / "compat/vpx", root / "maps")):
        for path in sorted(folder.glob("*.json")):
            try:
                m = read_map_for_import(path)
                title = m["title"]
                if isinstance(title, str):
                    result[title] = (m.get("game") or m.get("_source_title") or title, path)
            except (OSError, KeyError, TypeError, ValueError):
                continue
    return result


def originals(game):
    for value in (game.original_table, game.vpmu_original):
        if value:
            yield Path(value)
    if game.table:
        table = Path(game.table)
        record = table.with_suffix(".patch.json")
        if record.is_file() and record.stat().st_size < 16 * 1024**2:
            try:
                source = json.loads(record.read_bytes())["source"]
                if isinstance(source, str):
                    yield record.parent / source
            except (ValueError, KeyError, TypeError):
                pass
        stem = re.sub(r"(?i) \((PAD|UnSpike)\)$", "", table.stem)
        if stem != table.stem:
            yield table.with_name(stem + ".vpx")


def inspect(game, data, maps, catalog, settings, choices=(), override=None, script_for=vpmu_patch.source_script):
    """Never use a file-name guess as the basis for a conversion."""
    cached = collection.cached(game, settings)

    def row(action, detail, source=None, mapping=None):
        return Plan(game, action, detail, source, mapping, cached)

    if not Path(game.image).is_file():
        return row("Locate image", "The saved card or ROM archive was not found.")
    if not any(r.title == game.title for r in catalog.values()):
        return row("No set", "No SPIKE 2 set in this version of VPMU matches this game.")
    paired = Path(game.vpmu_table) if game.vpmu_table else None
    if not override and paired and paired.is_file():
        rom = vpmu.table_set(paired, game.title, cached)
        if cached and game.uses_vpmu and any(g.get("vpmu_table") == str(paired) and
                g.get("image") == game.image and g.get("preferred_engine") == "vpmu"
                for g in settings.get("games", []) if isinstance(g, dict)):
            return row("Paired", f"{rom.name} already selected. Test gameplay in Games.", paired)
        return row("Verify pairing", f"Check {rom.name} and retain both table paths.", paired)

    available = {name: (info["game"], Path(info["map"])) for name, info in padvpx.maps().items()}
    available.update(maps)
    found = []
    preferred = [*originals(game)]
    if game.table:
        preferred.append(Path(game.table))
    paths = [Path(override)] if override else [*preferred, *choices]
    blocked = ""
    for path in dict.fromkeys(paths):
        if path.suffix.lower() != ".vpx" or not path.is_file():
            continue
        try:
            script = script_for(path)
        except (ValueError, OSError, IndexError, TypeError):
            if override:
                raise
            continue
        if not script:
            continue
        key = vpmu.script_set(script)
        if key:
            if key in catalog and catalog[key].title == game.title and (not cached or key == cached):
                found.append(row("Pair VPMU", f"Table requests {key}. Verify against the card.", path))
            continue
        title = vpmu_patch.shadow_title(script)
        if title:
            if title in available and available[title][0] == game.title:
                mapping = available[title][1]
            else:
                try:
                    mapping = vpmu_patch.prepared_map(data, game.title, title)
                except ValueError as exc:
                    if override:
                        blocked = str(exc)
                    continue
            _, kind = map_port.resolve(mapping, game.title)
            if kind == "shadow":
                found.append(row("Convert shadow", f"Reuse the prepared bridge for {title}.", path, mapping))
            continue
        if vpmu_patch.has_bridge(script):
            if path not in preferred and not override:
                continue
            blocked = "This controller script needs the original VPX or a VPMU-ready table."
            continue
        fits = []
        for name, (machine, mapping) in available.items():
            if machine != game.title:
                continue
            try:
                m, kind = map_port.resolve(mapping, game.title, script)
            except (ValueError, KeyError, TypeError, OSError):
                continue
            if not m.get("detect"):
                continue
            if kind == "wiring":
                blocked = f"{name} has wiring only. Select a VPMU-ready table."
            else:
                fits.append(mapping)
        if len(fits) == 1:
            found.append(row("Convert original", "The script and map match this edition.", path, fits[0]))
        elif len(fits) > 1:
            return row("Choose map", "Multiple maps match. Select a specific map in Games > Patch for VPMU.")
    paired_matches = [p for p in found if p.source in preferred]
    if paired_matches:
        found = paired_matches
    for action in ("Pair VPMU", "Convert original", "Convert shadow"):
        matches = [p for p in found if p.action == action]
        if len(matches) > 1:
            return row("Choose table", "Multiple tables match. Select the one to use.")
        if matches:
            return matches[0]
    return row("Adapter needed" if blocked else "Choose table", blocked or "Locate a matching VPX table or original.")


def scan(player, root, progress, inventory=()):
    root = Path(root)
    if root.is_file() and root.suffix.lower() == ".vpx":
        progress("Matching the selected VPX against saved images")
        data = player.setup.data
        maps = mapped_sources(data, data)
        script = vpmu_patch.source_script(root)
        catalog = vpmu.catalog()
        plans = []
        for game in player.library():
            if game.imported_set:
                continue
            plan = inspect(game, data, maps, catalog, player.setup.settings,
                           override=root, script_for=lambda _: script)
            if plan.eligible:
                plans.append(plan)
        if not plans:
            return [], ["No matching saved card and map. Use Library > Add table to index the VPX, "
                        "then select its game and Prepare VPMU to choose a trusted map."], maps
        return plans, [], maps
    progress("Detecting library and card layouts")
    layout = sources.discover(Path(root))
    data = player.setup.data
    catalog = vpmu.catalog()
    maps = mapped_sources(data, data)
    for folder in layout.roots:
        maps.update(mapped_sources(folder, folder))
    current = {(g.title, Path(g.image)): g for g in player.library()}
    games, errors, tables = {}, layout.errors, layout.tables
    for profile in layout.profiles:
        try:
            for game in read_library(profile, layout):
                if not game.imported_set:
                    games.setdefault((game.title, Path(game.image)), game)
        except (ValueError, OSError) as exc:
            errors.append(f"{profile}: {exc}")
    explicit_library = Path(root).is_file() and Path(root).suffix.lower() == ".json"
    for card in ([] if explicit_library else layout.cards):
        if any(p == card for _, p in games):
            continue
        progress("Identifying " + card.name)
        try:
            native = native_session.configured_runtime()
            if not native:
                raise ValueError("The native card reader is unavailable.")
            title = native_card.identify_game(native, card)
            games[title, card] = Game(title, str(card), image_version=image_version(card.name))
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"{card.name}: {exc}")
    if not games and not errors:
        errors.append("No SPIKE 2 cards found. Choose the folder containing roms, cards, images or setup.json.")

    @lru_cache(maxsize=64)
    def read_script(path):
        try:
            return vpmu_patch.source_script(path)
        except Exception as exc:
            errors.append(f"{path.name}: {exc}")
            return ""

    plans = []
    for key, previous in games.items():
        if Path(previous.image).suffix.lower() != ".raw" and Path(previous.image).is_file():
            key = previous.title, card_copy(data, Path(previous.image))
        game = current.get(key, previous)
        if game != previous:
            game = replace(game, table=game.table or previous.table,
                           original_table=game.original_table or previous.original_table)
        progress("Inspecting " + game.name)
        try:
            choices = tables + [Path(item["path"]) for item in inventory
                                if item.get("kind") in ("VPX", "VPMU", "Original", "UnSpike")
                                and item.get("title") == game.title]
            plans.append(inspect(game, data, maps, catalog, player.setup.settings, choices, script_for=read_script))
        except (OSError, ValueError, RuntimeError, KeyError, IndexError) as exc:
            plans.append(Plan(game, "Check files", str(exc)))
    read_script.cache_clear()
    return plans, errors, maps


def card_copy(data, image):
    key = sha256(json.dumps(vpmu.signature(image)).encode()).hexdigest()[:24]
    return data / "migration/cards" / (key + ".sdcard.raw")


def copy_table(source, data, rom):
    tables = data / "vpmu/tables"
    if source.resolve().is_relative_to(tables.resolve()):
        return source
    tables.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tables) as folder:
        stage = Path(folder) / "copy"
        stage.mkdir()
        for suffix in (".vpx", ".vbs", ".nix", ".directb2s", ".ini", ".pov", ".res"):
            file = source.with_suffix(suffix)
            if file.is_file():
                shutil.copyfile(file, stage / file.name)
        vpmu_patch.verify(stage / source.name)
        vpmu.table_set(stage / source.name, rom.title, rom.name)
        result = tables / (rom.name + "-" + Path(folder).name)
        stage.rename(result)
    return result / source.name


def prepare(player, plan, progress):
    if not plan.eligible and not (plan.action == "Build ROM" and plan.can_build):
        raise ValueError("Resolve this game's migration status first.")
    game = plan.game
    data = player.setup.data
    image = Path(game.image)
    if image.suffix.lower() != ".raw":
        # Standalone UnSpike identifies cards by content independent of suffix.
        target = card_copy(data, image)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=target.parent) as tmp:
                copy = Path(tmp) / target.name
                shutil.copyfile(image, copy)
                if card_copy(data, image) != target:
                    raise ValueError("The source card changed during copying.")
                vpmu.publish(copy, target)
        game = replace(game, image=str(target))
    if plan.action == "Build ROM":
        player.prepare_vpmu_rom(game, data / "vpmu/pinmame", progress)
        current = next((row for row in player.library() if row.title == game.title and
                        Path(row.image) == Path(game.image)), None)
        if current:
            return current
        game = replace(game, vpmu_table="", vpmu_original="")
    game = replace(game, preferred_engine="vpmu")
    if plan.action == "Build ROM":
        prepared = game
    elif plan.action in ("Verify pairing", "Pair VPMU"):
        rom = vpmu.table_set(plan.source, game.title, game.imported_set)
        vpmu_patch.verify(plan.source)
        player.prepare_vpmu_rom(game, data / "vpmu/pinmame", progress, rom)
        prepared = replace(game, vpmu_table=str(copy_table(plan.source, data, rom)))
    else:
        shadow = plan.action == "Convert shadow"
        output = vpmu_patch.convert(player, game, plan.source, progress, plan.mapping, prepared=shadow)
        prepared = replace(game, vpmu_table=str(output), vpmu_original="" if shadow else str(plan.source))
        if not shadow and not prepared.original_table:
            prepared = replace(prepared, original_table=str(plan.source))
    try:
        player.save(prepared)
    except Exception:
        player.setup.settings = player.setup._read_settings()
        raise
    return prepared


def run(player, plans, progress, stopped=lambda: False, *, cards_only=False):
    """Back up pairings first. Commit one successful game at a time and retain failed pairings."""
    jobs = ([replace(p, action="Build ROM", mapping=None) for p in plans if p.can_build] if cards_only
            else [plan for plan in plans if plan.eligible])
    if not jobs:
        return []
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = player.setup.data / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    support.atomic_write(folder / f"before-vpmu-{stamp}.json",
                         json.dumps(support.backup(player.setup.settings), indent=2).encode())
    log = player.setup.data / "migration" / stamp
    log.mkdir(parents=True)
    result = []
    for index, plan in enumerate(jobs, 1):
        if stopped():
            break
        def report(message, playing=False):
            progress(f"{index}/{len(jobs)}  {plan.game.name}  |  {message}")
        try:
            report("Preparing")
            if plan.mapping:
                mapping, kind = map_port.resolve(plan.mapping, plan.game.title)
                support.atomic_write(log / f"{index}.{kind}.json", json.dumps(mapping, indent=2).encode())
            game = prepare(player, plan, report)
            result.append(replace(plan, game=game, action="ROM ready" if cards_only else "Prepared",
                                  source=plan.source if cards_only else Path(game.vpmu_table),
                                  rom=collection.cached(game, player.setup.settings),
                                  detail=("ROM verified. Choose a VPMU table in Games or rescan." if cards_only
                                          else "Set and table verified. Test gameplay in Games.")))
        except Exception as exc:
            player.setup.log.exception("Migration failed for %s", plan.game.title)
            result.append(replace(plan, action="Failed", detail=str(exc)))
        item = result[-1]
        record = dict(game=plan.game.title, image=plan.game.image, source=str(plan.source),
                      status=item.action, detail=item.detail, set=item.rom, output=item.game.vpmu_table)
        try:
            support.atomic_write(log / f"{index}.result.json", json.dumps(record, indent=2).encode())
        except OSError:
            player.setup.log.exception("Could not save the migration record")
    return result
