"""Manage the desktop player's images, prepared tables, library, and launch sessions."""

from dataclasses import asdict, dataclass, replace
from base64 import b64encode
from contextlib import ExitStack
from datetime import datetime, timezone
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree.ElementTree import ParseError, iterparse
from zipfile import BadZipFile, ZipFile

from spike2_vpx_setup import APP, RIG

# The setup module loads the VPX kit from the same location as the console launcher.
import padisplay
import padlaunch
import padvpx
import play_spike2
import native_card
import native_session
import vpxsetup
from spike2_vpx import cabinet, platforms, standalone, storage, support, vpmu, vpmu_display, vpmu_install

LAUNCH, BEGINS = "Launch", "begins"
TABLE_TEST_LABELS = {"working": "Working", "not_working": "Not working"}
STERN_IMAGES = "https://www.sternpinball.com/support/sd-cards/"
BACKGLASS_ART = APP / "assets" / "backglasses"
ZERO_BLOCK = bytes(1024 * 1024)


@dataclass(frozen=True)
class Game:
    title: str
    image: str
    table: str = ""
    image_version: str = ""
    table_release: str = ""
    artwork: str = ""
    favorite: bool = False
    last_played: str = ""
    preferred_engine: str = "unspike"
    vpmu_table: str = ""
    imported_set: str = ""
    original_table: str = ""
    vpmu_original: str = ""
    source_card: str = ""
    native_pack: str = ""

    @property
    def vpmu_only(self):
        return bool(self.imported_set) and (not self.native_pack or platforms.external(self.imported_set))

    @property
    def uses_vpmu(self):
        return self.vpmu_only or self.preferred_engine == "vpmu" or (
            self.preferred_engine == "auto" and bool(self.vpmu_table) and not self.table)

    @property
    def active_table(self):
        return self.vpmu_table if self.uses_vpmu else self.table

    @property
    def name(self):
        if platforms.external(self.imported_set):
            return platforms.machine(self.imported_set)["title"]
        parts = self.title.replace("_", " ").split()
        acronyms = {"le", "se", "tmnt", "jp", "aiq"}
        return " ".join(word.upper() if word in acronyms else word.title() for word in parts)


@dataclass(frozen=True)
class SupportedTable:
    game: str
    table: str
    author: str
    url: str
    player_statuses: tuple[tuple[str, str, str], ...] = ()
    map_id: str = ""
    map_key: str = ""
    builds_on: str = ""

    def player_compatibility(self, player_id):
        return next(((status, note) for key, status, note in self.player_statuses if key == player_id),
                    ("untested", ""))


@dataclass(frozen=True)
class TableTestBuild:
    player_id: str
    version: str
    label: str

    def result_key(self, row):
        return f"{row.map_key}/{self.player_id}/{self.version}"


def _install_helper(helper, destination):
    """Place PADSPIKE2.vbs beside the prepared table, leaving matching copies untouched."""
    try:
        want = helper.read_bytes()
        if destination.is_file() and destination.read_bytes() == want:
            return
    except OSError:
        pass
    try:
        helper.replace(destination)
        return
    except PermissionError:
        pass
    if destination.exists():
        try:
            os.chmod(destination, stat.S_IWRITE)
            helper.replace(destination)
            return
        except OSError:
            pass
    try:
        shutil.copyfile(helper, destination)
    except PermissionError as exc:
        raise PermissionError(
            f"Could not update {destination} (access denied). "
            "Check that the file is not read-only, open in another program, or owned by Administrator."
        ) from exc


def _add_missing_helper(destination):
    if destination.is_file():
        return
    temporary = None
    try:
        content = (RIG / "vpx" / "PADSPIKE2.vbs").read_bytes()
        with NamedTemporaryFile(prefix=".spike2-helper-", dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        try:
            vpmu.publish(temporary, destination)
        except FileExistsError:
            if not destination.is_file():
                raise
    except OSError as exc:
        raise ValueError(f"Could not add {destination}. Check access to the table folder: {exc}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def artwork_paths(game):
    if game.artwork:
        yield game.artwork
    if re.fullmatch(r"[a-z0-9_-]+", game.title):
        yield BACKGLASS_ART / f"{game.title}.png"
    yield BACKGLASS_ART / "default.png"


def image_version(name):
    match = re.search(r"(?<![0-9])v?([0-9]{1,2})[._]([0-9]{1,2})[._]([0-9]{1,3})(?![0-9])", name)
    return ".".join(match.groups()) if match else ""


def is_newer_image(image, previous):
    if image.title != previous.title or Path(image.image) == Path(previous.image):
        return False
    versions = [re.fullmatch(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,3}", game.image_version)
                for game in (image, previous)]
    return all(versions) and tuple(map(int, image.image_version.split("."))) > tuple(
        map(int, previous.image_version.split(".")))


def game_from_row(row):
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k]
                                            for k in ("title", "image")):
        return None
    optional = {k: row[k] for k in ("table", "image_version", "table_release", "artwork", "last_played",
                                       "vpmu_table", "imported_set", "original_table", "vpmu_original",
                                       "native_pack", "source_card")
                if isinstance(row.get(k), str)}
    if row.get("preferred_engine") in ("auto", "vpmu"):
        optional["preferred_engine"] = row["preferred_engine"]
    return Game(row["title"], row["image"], **optional, favorite=row.get("favorite") is True)


def supported_tables(user_maps=None):
    """List bundled and imported maps with the VPX releases they describe."""
    bundled = padvpx.maps(include_revision=True)
    definitions = [(title, f"bundled:{info['map_revision']}", info) for title, info in bundled.items()]
    if user_maps is not None:
        for _, title, game, mapping in padvpx.user_table_maps(user_maps):
            metadata = mapping.get("table") or {}
            if not isinstance(metadata, dict):
                continue
            source_title = mapping.get("_source_title") or title
            defaults = bundled.get(source_title, {}).get("table", {}) if isinstance(source_title, str) else {}
            metadata = {**{key: value for key, value in defaults.items() if key != "vpx_compatibility"}, **metadata}
            if not metadata.get("name"):
                output = mapping.get("output")
                metadata["name"] = (Path(output).stem.removesuffix(" (PAD)") if isinstance(output, str)
                                    and output else Game(title, "").name)
            definitions.append((title, f"local:{padvpx.table_map_revision(title, mapping)}",
                                {"game": game, "table": metadata, "listed": True}))
    rows = set()
    for title, map_key, mapping in definitions:
        metadata = mapping["table"]
        name = metadata.get("name")
        if not mapping["listed"] or not isinstance(name, str) or not name.strip():
            continue
        source = metadata.get("url") or ""
        url = ""
        if isinstance(source, str):
            try:
                link = urlsplit(source)
                if link.scheme == "https" and link.hostname:
                    url = source
            except ValueError:
                pass
        author = metadata.get("by")
        statuses = padvpx.table_player_compatibility(mapping)
        player_statuses = tuple((key, entry["status"], entry.get("note", "")) for key, entry in sorted(statuses.items()))
        builds_on = mapping.get("builds_on")
        builds_on_note = ""
        if isinstance(builds_on, dict):
            what = builds_on.get("what") or "the author's (PAD) table"
            output = mapping.get("output")
            needed = f'"{output}"' if isinstance(output, str) and output else "the author's (PAD) table"
            base_from = (mapping.get("table") or {}).get("patched_from")
            base_name = base_from.get("name") if isinstance(base_from, dict) else ""
            builds_on_note = (f"Requires {needed} ({what}) and {base_name} in the same folder."
                              if base_name else f"Requires {needed} ({what}) plus the base download.")
        rows.add(SupportedTable(Game(mapping["game"], "").name, name.strip(),
                                author if isinstance(author, str) else "", url, player_statuses,
                                title, map_key, builds_on_note))
    return sorted(rows, key=lambda row: (row.game.casefold(), row.table.casefold(), row.url, row.map_id, row.map_key))


def file_of_type(path, suffix):
    file = Path(path).resolve()
    if not file.is_file() or file.suffix.casefold() != suffix:
        raise ValueError(f"Choose an existing {suffix} file.")
    return file


def read_map_for_import(source):
    try:
        mapping = padlaunch.read_table_map(file_of_type(source, ".json"), base_directory=padlaunch.HERE)
    except (ValueError, OSError) as exc:
        raise ValueError(f"Could not read the table map. {exc}") from exc
    if not mapping:
        raise ValueError("Choose a JSON file containing a SPIKE 2 table map.")
    platform = mapping.get("platform") or "spike2"
    if not isinstance(platform, str) or platform.casefold() != "spike2":
        raise ValueError("Choose a map for a SPIKE 2 table.")
    padvpx.table_player_compatibility(mapping)
    return mapping


def shadow_map_identity(mapping):
    """Use the map's detection and release fields to distinguish table revisions."""
    padvpx.matches_table_script("", mapping)  # Validate the detection fields.
    metadata = mapping.get("table") or {}
    release = metadata.get("script_version") or {}
    return {"detect": sorted(word.casefold() for word in mapping.get("detect") or []),
            "detect_not": sorted(word.casefold() for word in mapping.get("detect_not") or []),
            "constant": (release.get("constant") or "").casefold(),
            "versions": sorted(release.get("values") or [])}


def folder_images(folder):
    return sorted((p for p in Path(folder).iterdir() if p.suffix.casefold() == ".raw"
                   and p.is_file()), key=lambda p: p.name.casefold())


class Player:
    def __init__(self, setup, *, prune=True):
        """Pass prune=False to defer the prepared-table cache cleanup, for example off a UI thread."""
        self.setup = setup
        self.log_path = setup.log_path.with_name("player.log")
        self.audio_path = setup.data / "audio.json"
        self.last_runtime_log = None
        self.last_perf_log = None
        self.last_session_started = False
        if prune:
            self.prune_table_cache()

    def table_cache_usage(self):
        return play_spike2.table_cache_usage(play_spike2.native_table_cache(self.setup.data))

    def clear_table_cache(self):
        play_spike2.clear_table_cache(play_spike2.native_table_cache(self.setup.data))

    def prune_table_cache(self, *, extra_tables=()):
        cache_dir = play_spike2.native_table_cache(self.setup.data)
        if not cache_dir.is_dir():
            return
        active = [row.table for row in self.library() if row.table]
        active.extend(table for table in extra_tables if table)
        try:
            play_spike2.prune_table_cache(cache_dir, active_tables=active)
        except OSError:
            self.setup.log.warning("Could not prune stale prepared tables in %s", cache_dir, exc_info=True)

    def library_tables(self):
        return {row.table for row in self.library() if row.table}

    def prune_if_tables_changed(self, previous):
        """Prune only when a library change adds or drops a table.

        Favorites, artwork and image relinks keep the same tables, so they skip the
        cache walk. Launches and app startup still prune stale prepared tables.
        """
        if self.library_tables() != previous:
            self.prune_table_cache()

    def _table_player(self):
        """Check and record compatibility against the player used for Play."""
        if self.setup.vr_wanted():
            return self.setup.vpx_executable(vr=True)
        return self.setup.vpx_executable()

    def table_test_build(self):
        exe = self._table_player()
        version = vpxsetup.vpx_file_version(exe) if exe else None
        player = vpxsetup.table_player(exe, version=version) if version else None
        if player:
            build = vpxsetup.dotted(version)
            return TableTestBuild(player["id"], build, f"VPX {build} {player['build']}")
        return None

    def table_test_result(self, row, build):
        results = self.setup.settings.get("table_test_results")
        result = results.get(build.result_key(row)) if isinstance(results, dict) else None
        return result if isinstance(result, str) and result in TABLE_TEST_LABELS else None

    def save_table_test_result(self, row, build, result):
        if not row.map_key or result not in (*TABLE_TEST_LABELS, None):
            raise ValueError("Choose a mapped table and a valid local test result.")
        if result is not None and row.player_compatibility(build.player_id)[0] != "untested":
            raise ValueError("This map already has a published result for the selected VPX player.")
        key = build.result_key(row)

        def change(settings):
            saved = settings.get("table_test_results")
            results = dict(saved) if isinstance(saved, dict) else {}
            if result is None:
                if key not in results:
                    return False
                results.pop(key)
            else:
                results[key] = result
            if results:
                settings["table_test_results"] = results
            else:
                settings.pop("table_test_results", None)
            return True

        self.setup.update_settings(change)

    def library(self):
        rows = self.setup.settings.get("games")
        if not isinstance(rows, list):
            return []
        return [game for row in rows if (game := game_from_row(row))]

    def save(self, game):
        previous = self.library_tables()
        games = []
        for row in self.library():
            if (row.title, Path(row.image)) != (game.title, Path(game.image)):
                games.append(row)
            elif (row.table, row.vpmu_table) != (game.table, game.vpmu_table):
                history = self.setup.settings.setdefault("pairing_history", [])
                history.insert(0, asdict(row))
                del history[100:]
        self.setup.settings["games"] = [asdict(game), *(asdict(row) for row in games)]
        self.setup.save()
        self.prune_if_tables_changed(previous)

    def update_game(self, game, **changes):
        if game.vpmu_only:
            changes["preferred_engine"] = "vpmu"
        updated = replace(game, **changes)
        self.save(updated)
        return updated

    def record_played(self, game, *, shared_ok=False):
        """Update the play timestamp on the current copy of this pairing."""
        def mark_played(settings):
            rows = settings.get("games")
            if not isinstance(rows, list):
                return False
            for row in rows:
                stored = game_from_row(row)
                if stored and (stored.title, stored.image, stored.active_table) == (game.title, game.image, game.active_table):
                    row["last_played"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    if shared_ok and stored.native_pack and stored.native_pack == game.native_pack:
                        settings.setdefault("tested_rom_packs", {})[stored.native_pack] = stored.table
                    return True
            return False

        self.setup.update_settings(mark_played)

    def table_release(self, game):
        if game.uses_vpmu:
            return Path(game.vpmu_table).stem if game.vpmu_table else ""
        if game.table_release:
            return game.table_release
        if not game.table:
            return ""
        table = Path(game.table)
        matches = [m["table"].get("name") for m in padvpx.maps().values()
                   if m["game"].casefold() == game.title and m["table"].get("name")
                   and table.name.casefold() in (name.casefold() for name in padvpx.output_names(m))]
        return matches[0] if len(set(matches)) == 1 else table.stem

    def remove(self, game):
        """Remove *game* from the library and delete its unused app-managed card image.

        The removal is committed before the image is deleted, so a locked image
        does not undo it or report it as failed: the path of an image that could
        not be deleted is returned, else None.
        """
        previous = self.library_tables()
        self.setup.settings["games"] = [asdict(row) for row in self.library() if row != game]
        self.setup.save()
        self.prune_if_tables_changed(previous)
        try:
            self.retire_card(game, strict=True)
        except OSError:
            return game.image
        return None

    def relink_image(self, previous, image):
        if image.title != previous.title:
            raise ValueError(f"Choose an SD-card image for {previous.name}.")
        if previous.imported_set != image.imported_set:
            raise ValueError("Choose the same source type and ROM set to restore this game.")
        game = replace(previous, image=image.image, image_version=image.image_version)
        tables = self.library_tables()
        games = [row for row in self.library() if row != previous and
                 (row.title, Path(row.image)) != (game.title, Path(game.image))]
        self.setup.settings["games"] = [asdict(game), *(asdict(row) for row in games)]
        self.setup.save()
        self.prune_if_tables_changed(tables)
        return game

    def managed_card(self, game):
        """Recognize extracted card images managed under the app's Windows storage."""
        if game.imported_set:
            return None
        path = Path(game.image)
        try:
            images = storage.native_image_dir(self.setup.data, self.setup.settings).resolve(strict=True)
            if (not path.is_symlink() and path.is_file()
                    and path.resolve(strict=True).parent == images):
                return path
        except OSError:
            pass
        return None

    def install_image(self, image, previous=None):
        """Save an image, then retire a superseded app-managed import if it is no longer used."""
        library = self.library()
        if previous is None:
            shared = next((g for g in library if g.native_pack and g.title == image.title
                           and Path(g.source_card) == Path(image.image)), None)
            if shared:
                return shared, ""
        managed = self.managed_card(image)
        matches = [game for game in library if game.title == image.title and
                   bool(game.imported_set) == bool(image.imported_set)]
        if previous not in library:
            previous = None
        if previous is None and managed and len(matches) == 1:
            old = matches[0]
            if is_newer_image(image, old) and self.managed_card(old):
                previous = old
        if previous is None:
            saved = next((row for row in matches if Path(row.image) == Path(image.image)), None)
            if saved and image.native_pack and not saved.native_pack:
                saved = replace(saved, native_pack=image.native_pack, source_card=image.source_card)
                self.save(saved)
            if saved is None:
                self.save(image)
            return saved or image, ""

        saved = self.relink_image(previous, image)
        removed_version = ""
        if is_newer_image(image, previous) and self.retire_card(previous):
            removed_version = previous.image_version
        return saved, removed_version

    def retire_card(self, game, *, strict=False):
        try:
            old = self.managed_card(game)
            if old is None:
                return False
            resolved = old.resolve()
            if any(Path(row.image).resolve() == resolved or
                   (row.source_card and Path(row.source_card).resolve() == resolved) for row in self.library()):
                return False
            old.unlink()
        except OSError:
            self.setup.log.warning("Could not remove app-managed card image %s", game.image, exc_info=True)
            if strict:
                raise
            return False
        self.setup.log.info("Removed app-managed %s %s card image at %s", game.title, game.image_version, old)
        return True

    def inspect_image(self, path, expected=None, *, progress=None):
        if expected and expected.native_pack and padlaunch.matches_saved_path(path, expected.image):
            from spike2_vpx import shared_rom
            shared_rom.guest(self.setup.data, expected)
            return expected
        image = file_of_type(path, ".raw")
        native = native_session.configured_runtime()
        if not native:
            if vpmu.BUILDER.is_file() and (not expected or expected.uses_vpmu):
                home = self.import_home()
                def report(message, _playing):
                    if progress:
                        progress(message)
                rom = self._prepare_rom(image, home, None, "", report,
                                        expected.title if expected else None)
                return Game(rom.title, str(image), image_version=rom.version, preferred_engine="vpmu")
            raise ValueError("The Windows-native SPIKE 2 runtime is not configured. Open Setup for details.")
        title = native_card.identify_game(native, image, expected.title if expected else None)
        if not self.native_map_title(title):
            if vpmu.BUILDER.is_file() and any(item.title == title for item in vpmu.catalog().values()):
                return Game(title, str(image), image_version=image_version(image.name), preferred_engine="vpmu")
            raise ValueError(f"No SPIKE 2 VPX table map was found for {title}.")
        engine = self.setup.settings.get("default_engine", "auto")
        if engine in ("auto", "vpmu"):
            exe = self.setup.vpx_executable()
            if exe and not vpxsetup.native_player_supported(exe):
                engine = "unspike"
            elif engine == "auto":
                engine = "unspike"
                if exe and vpmu.BUILDER.is_file() and any(s.title == title for s in vpmu.catalog().values()):
                    engine = "vpmu"
        return Game(title, str(image), image_version=image_version(image.name),
                    preferred_engine=engine if engine in ("auto", "vpmu") else "unspike")

    def import_archive(self, path, expected=None, *, progress=None, prepare=None):
        source = file_of_type(path, ".zip")
        key = os.path.normcase(str(source))
        imports = self.setup.settings.get("zip_imports")
        if not isinstance(imports, dict):
            imports = {}
        try:
            with source.open("rb") as file, ZipFile(file) as archive:
                images = [member for member in archive.infolist()
                          if not member.is_dir() and Path(member.filename).suffix.casefold() == ".raw"
                          and not member.filename.startswith("__MACOSX/")]
                if len(images) != 1 or images[0].file_size == 0:
                    raise ValueError("Import a ZIP containing one non-empty .raw image, or extract the image yourself.")
                member = images[0]
                info = os.fstat(file.fileno())
                signature = [info.st_size, info.st_mtime_ns, info.st_ino,
                             member.filename, member.file_size, member.CRC]
                cached = imports.get(key)
                if not prepare and isinstance(cached, dict) and cached.get("signature") == signature:
                    game = game_from_row(cached.get("game"))
                    if game and Path(game.image).is_file():
                        self.check_image_title(game, expected)
                        return game
                with archive.open(member) as data:
                    version = image_version(Path(member.filename).name) or image_version(source.name)
                    if prepare:
                        return self.extract_card(data, member.file_size, expected, progress=progress, prepare=prepare)
                    game = self.extract_card(data, member.file_size, expected, version=version, progress=progress)
        except (BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise ValueError(f"Unable to extract this ZIP. Download it again or extract the .raw manually. {exc}") from exc
        game = replace(game, image_version=game.image_version or version)
        imports[key] = {"signature": signature, "game": asdict(game)}
        self.setup.settings["zip_imports"] = imports
        self.setup.save()
        return game

    @staticmethod
    def copy_card(data, out, size, message, progress):
        """Copy the image and return the byte ranges skipped for zero-filled blocks."""
        chunk = 1024 * 1024
        holes = []
        done = 0
        hole_start = None
        next_update = 0.0
        if progress:
            progress(message, 0, size)
            next_update = monotonic() + 0.25
        while block := data.read(chunk):
            if block == ZERO_BLOCK[:len(block)]:
                if hole_start is None:
                    hole_start = done
            else:
                if hole_start is not None:
                    holes.append((hole_start, done))
                    hole_start = None
                    out.seek(done)
                out.write(block)
            done += len(block)
            if progress:
                now = monotonic()
                if done == size or now >= next_update:
                    progress(message, done, size)
                    next_update = now + 0.25
        if hole_start is not None:
            holes.append((hole_start, done))
        out.truncate(size)
        return holes

    def extract_card(self, data, size, expected, *, version="", progress=None, prepare=None):
        directory = storage.native_image_dir(self.setup.data, self.setup.settings)
        directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory) as stage:
            extracted = Path(stage) / ("card.sdcard.raw" if prepare else "card.raw")
            try:
                with extracted.open("wb") as out:
                    sparse = False
                    if os.name == "nt":
                        try:
                            storage.set_sparse(out)
                        except OSError:
                            self.setup.log.info("Sparse storage unavailable for %s", directory, exc_info=True)
                        else:
                            sparse = True
                    if not sparse and size > shutil.disk_usage(directory).free:
                        raise ValueError(f"Free up space on {directory.anchor} to extract this image "
                                         f"({size / 1024**3:.1f} GiB required).")
                    self.copy_card(data, out, size, "Extracting the SD-card image…", progress)
            except OSError as exc:
                if exc.errno != errno.ENOSPC and getattr(exc, "winerror", None) not in (39, 112):
                    raise
                raise ValueError(f"Free up space on {directory.anchor} to extract this SD-card image.") from exc
            if progress:
                progress("Verifying the SD-card image…")
            if prepare:
                # Only legacy restore/relink operations need to publish a managed RAW.
                return prepare(extracted)
            game = self.inspect_image(extracted, expected, progress=progress)
            self.check_image_title(game, expected)
            title = re.sub(r"[^a-z0-9_-]+", "_", game.title.casefold()).strip("_") or "game"
            revision = re.sub(r"[^a-zA-Z0-9._-]", "_", game.image_version or version)
            destination = directory / f"{title}-{revision or 'unknown'}-{uuid4().hex}.raw"
            staged = vpmu.signature(extracted)
            extracted.replace(destination)
            # The fallback builder verified this exact file before its same-volume rename.
            # Persist the new path with the ZIP import, retaining ROM and builder signatures.
            cache = self.setup.settings.get("vpmu_cache")
            if game.uses_vpmu and isinstance(cache, dict):
                moved = vpmu.signature(destination)
                if staged[1:] == moved[1:]:
                    for record in cache.values():
                        if isinstance(record, list) and len(record) == 3 and record[0] == staged:
                            record[0] = moved
        return replace(game, image=str(destination))

    @staticmethod
    def check_image_title(game, expected):
        if expected and game.title != expected.title:
            raise ValueError(f"This image is for {game.name}. Choose an image for {expected.name}.")

    def import_home(self):
        """Read the VPX 10.9 PinMAME plugin setting afresh for every import."""
        exe = self.setup.vpx_executable(vr=self.setup.vr_wanted())
        version = vpxsetup.vpx_file_version(exe) if exe else None
        if exe and (not version or version[:2] == (10, 9)):
            # VPX's settings UI updates its own INI. Our private launch profile
            # is a snapshot and can retain a blank or outdated PinMAMEPath.
            ini = play_spike2._effective_bgfx_ini(exe, self.vpx_arguments())
        else:
            ini = Path(padvpx.vpx_ini_path()).parent / "10.9" / "VPinballX.ini"
        value = padvpx.vpx_ini_get(("PinMAMEPath",), section="Plugin.PinMAME", path=ini)["PinMAMEPath"]
        home = Path((value or "").strip('"').strip())
        if not home.is_absolute() or not home.is_dir() or (
                (home / "roms").exists() and not (home / "roms").is_dir()):
            raise ValueError("In VPX 10.9, open the PinMAME plugin settings and set PinMAME Folder "
                             "to the VPinMAME directory containing roms. Save and close VPX, then retry "
                             f"the import. Checked {ini}.")
        return home

    def rom_home(self, game):
        image = Path(game.image)
        if game.imported_set and image.parent.name.casefold() == "roms":
            return image.parent.parent
        return self.setup.data / "vpmu/pinmame"

    def prepare_image(self, path, expected=None, *, progress=None):
        """Prepare a canonical ROM before saving or reviewing a new pairing."""
        from spike2_vpx import shared_rom

        # Rechecking a saved pairing or relinking a legacy card isn't a new import.
        if expected and (not expected.imported_set or padlaunch.matches_saved_path(path, expected.image)):
            return self.read_source(path, expected, progress=progress)
        home = self.import_home()
        report = progress or (lambda message: None)

        def notify(message, _playing):
            report(message)

        def prepared(rom):
            image = home / "roms" / (rom.name + ".zip")
            game = Game(rom.title, str(image), imported_set=rom.name,
                        image_version=rom.version, preferred_engine="vpmu")
            self.check_image_title(game, expected)
            return game

        source = file_of_type(path, ".zip" if Path(path).suffix.lower() == ".zip" else ".raw")
        original = vpmu.signature(source)

        def prepare_card(card):
            runtime = native_session.configured_runtime()
            if not runtime:
                rom = self._prepare_rom(card, home, None, "", notify, expected.title if expected else None,
                                        origin=source)
                return prepared(rom)
            game = self.inspect_image(card, expected, progress=progress)
            self.check_image_title(game, expected)
            title = self.native_map_title(game.title)
            if title:
                return shared_rom.prepare(self, game, report, home, runtime, title, origin=source)
            return prepared(self._prepare_rom(card, home, None, "", notify, game.title, origin=source))

        if source.suffix.lower() != ".zip":
            game = prepare_card(source)
        elif rom := vpmu.inspect_set(source, allow_card=True):
            game = prepared(rom)
            self._prepare_rom(source, home, rom, rom.name, notify, rom.title)
        else:
            game = self.import_archive(source, expected, progress=progress, prepare=prepare_card)
        if original != vpmu.signature(source):
            raise ValueError("The source changed during import. Try again.")
        return game, f"Saved ROM at {game.image}"

    def native_map_title(self, title):
        for name, mapping in padvpx.maps().items():
            if mapping["game"].casefold() == title.casefold():
                return name
        return next((name for _, name, game, _ in padvpx.user_table_maps(self.setup.data / "maps")
                     if game.casefold() == title.casefold()), None)

    def read_source(self, path, expected=None, *, progress=None):
        if Path(path).suffix.casefold() == ".zip":
            source = file_of_type(path, ".zip")
            if rom := vpmu.inspect_set(source, allow_card=True):
                game = Game(rom.title, str(source), image_version=rom.version,
                            preferred_engine="vpmu", imported_set=rom.name)
                self.check_image_title(game, expected)
                return game, "VPMU ROM set verified."
            return self.import_archive(path, expected, progress=progress), "The verified local image is ready."
        game = self.inspect_image(path, expected, progress=progress)
        self.check_image_title(game, expected)
        return game, "Read directly from the source image."

    def layout(self, monitors):
        return cabinet.saved_layout(self.setup.settings, monitors)

    def preflight(self, game):
        if not Path(game.image).is_file():
            raise ValueError("The game image was moved or is missing. Use Import image to locate it again.")
        if not game.active_table or not Path(game.active_table).is_file():
            raise ValueError("The VPX table was moved or is missing. Use Choose table to locate it again.")
        if game.uses_vpmu:
            exe = self.setup.vpx_executable(vr=self.setup.vr_wanted())
            if not exe:
                return []
            args = standalone.arguments(self.setup.data, exe, self.vpx_arguments())
            return standalone.script_warnings(exe, args, Path(game.active_table), platforms.loader(game.imported_set))
        monitors = padisplay.monitors()
        roles = cabinet.resolve(self.layout(monitors), monitors)
        return cabinet.backglass_warnings(game.table, roles, legacy_vpx=self.setup.legacy_vpx_selected())

    def attach_backglass(self, game, path):
        table = file_of_type(game.active_table, ".vpx")
        source = file_of_type(path, ".directb2s")
        try:
            with source.open("rb") as file:
                events = iterparse(file, events=("start", "end"))
                if next(events)[1].tag != "DirectB2SData":
                    raise ValueError("Choose a valid .directb2s backglass file.")
                for event, element in events:
                    if event == "end":
                        element.clear()
        except (ParseError, StopIteration) as exc:
            raise ValueError("Choose a valid .directb2s backglass file.") from exc
        destination = table.with_suffix(".directb2s")
        if destination.exists():
            raise ValueError("A backglass already exists beside this VPX table.")
        with NamedTemporaryFile(dir=table.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            shutil.copyfile(source, temporary)
            # Publish without replacing an existing companion.
            if os.name == "nt":
                temporary.rename(destination)
            else:
                destination.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)
        return destination

    def export(self, game, path):
        """Write a Windows batch launcher with a snapshot of the current VPX arguments."""
        warnings = self.preflight(game)
        image = file_of_type(game.image, ".zip" if game.imported_set else ".raw")
        table = file_of_type(game.active_table, ".vpx")
        if game.uses_vpmu:
            vpmu.table_set(table, game.title, game.imported_set)
        else:
            inspected = self.inspect_image(image, game)
            if inspected.title != game.title:
                raise ValueError("The image now contains a different title. Select the image again.")
            self.compatible(game, table, play_spike2.embedded_script(table))
        target = Path(path)
        if target.suffix.casefold() not in (".cmd", ".bat"):
            raise ValueError("Save the launch script as a .cmd or .bat file.")

        values = json.dumps([str(APP / "Play-Spike2Vpx.ps1"), str(image), str(table), game.title,
                             self.vpx_arguments()])
        payload = b64encode(values.encode("ascii")).decode("ascii")
        command = (
            "try { $ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
            f"$json=[Text.Encoding]::ASCII.GetString([Convert]::FromBase64String('{payload}')); "
            "$values=ConvertFrom-Json $json; "
            "& $values[0] -Card $values[1] -Table $values[2] -AppGame $values[3] -VpxArguments $values[4]; "
            "exit $LASTEXITCODE } "
            "catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }"
        )
        encoded = b64encode(command.encode("utf-16-le")).decode("ascii")
        script = ("@echo off\n"
                  "setlocal DisableDelayedExpansion\n"
                  '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" '
                  f"-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded}\n"
                  "exit /b %errorlevel%\n")
        if max(map(len, script.splitlines())) > 8191:
            raise ValueError("The paths and VPX arguments are too long for a Windows launch script.")
        with NamedTemporaryFile(mode="w", encoding="ascii", newline="\r\n", dir=target.parent,
                                delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(script)
                file.close()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        return warnings

    def compatible(self, game, table, script, *, vpx_exe=None, require_helper=True):
        title = play_spike2.read_title(table, script)
        mapping = padlaunch.table_map(title)
        if not mapping or padlaunch.game_for(title).casefold() != game.title:
            raise ValueError(f"This table is prepared for {title}. Choose a table for {game.name}.")
        padvpx.require_script_release(script, mapping)
        if (require_helper and "padspike2.vbs" in script.casefold()
                and not (table.parent / "PADSPIKE2.vbs").is_file()):
            raise ValueError("PADSPIKE2.vbs is missing beside this table. Choose the original VPX file to prepare a new copy.")
        return padvpx.require_table_player(mapping, vpx_exe) if vpx_exe else "untested"

    def import_table_map(self, map_path):
        """Register a map and its catalog metadata without opening a VPX file."""
        from padcontroller import VpxMap

        mapping = read_map_for_import(map_path)
        title = mapping.get("title")
        if not isinstance(title, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", title):
            raise ValueError("The JSON map must specify a valid table title.")
        directory = self.setup.data / "maps"
        canonical = directory / f"{title}.vpxmap.json"
        saved = list(padvpx.user_table_maps(directory))
        previous = next((row for row in saved if row[1].casefold() == title.casefold()), None)
        source_title = (previous[3].get("_source_title") or title) if previous else title
        if not isinstance(source_title, str):
            source_title = title
        bundled = padvpx.maps().get(source_title.casefold())
        expected_game = bundled["game"] if bundled else (previous[2] if previous else "")
        game = mapping.get("game") or expected_game or title
        if not isinstance(game, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", game):
            raise ValueError("The map must name a valid SPIKE 2 game.")
        if expected_game and game.casefold() != expected_game.casefold():
            raise ValueError(f"This table belongs to {Game(expected_game, '').name}.")
        metadata = mapping.get("table", {})
        if not isinstance(metadata, dict):
            raise ValueError("The JSON table metadata must be an object.")
        if any(field in metadata and not isinstance(metadata[field], str) for field in ("name", "by", "url")):
            raise ValueError("The JSON table name, author, and URL must be text.")
        release = metadata.get("script_version")
        if release is not None and (not isinstance(release, dict)
                or not isinstance(release.get("constant"), str) or not release["constant"].strip()
                or not isinstance(release.get("values"), list) or not release["values"]
                or any(not isinstance(value, str) or not value.strip() for value in release["values"])):
            raise ValueError("The script version must name a constant and its supported values.")
        mapping.pop("_source_title", None)
        mapping.pop("_source_script_sha256", None)
        shadow = Path(map_path).name.casefold().endswith(".shadow.json") or (
            isinstance(mapping.get("switches"), dict) and bool(mapping.get("detect")) and not mapping.get("patcher"))
        destination = canonical
        retire_previous = False
        try:
            VpxMap().load_mapping(mapping)
            if shadow:
                if not isinstance(mapping.get("switches"), dict) or not mapping.get("detect") or mapping.get("patcher"):
                    raise ValueError("A shadow map needs switches and detection markers for the original table.")
                padvpx.shadow_output(mapping)
                identity = shadow_map_identity(mapping)
                matches = []
                for file, saved_title, saved_game, existing in saved:
                    old_source = existing.get("_source_title") or saved_title
                    if old_source != source_title or saved_game.casefold() != game.casefold():
                        continue
                    try:
                        if shadow_map_identity(existing) == identity:
                            matches.append(file)
                    except (AttributeError, TypeError, ValueError):
                        continue
                aliases = [file for file in matches if file != canonical]
                if len(aliases) == 1:
                    destination = aliases[0]
                elif bundled or (previous and canonical not in matches):
                    digest = sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()
                    destination = directory / f"{source_title[:160].lower()}_import_{digest[:16]}.vpxmap.json"
                retire_previous = bool(bundled and previous and previous[0] == canonical
                                       and previous[3] == mapping and canonical != destination)
                mapping["_source_title"] = source_title
            elif bundled and source_title == title:
                bundled_release = bundled["table"].get("script_version")
                if release and release != bundled_release:
                    raise ValueError("Use a shadow map with detection markers to register another table release.")
                if bundled_release:
                    mapping["table"] = {**metadata, "script_version": bundled_release}
            mapping["title"] = destination.name.removesuffix(".vpxmap.json")
            mapping["game"] = game
            content = json.dumps(mapping, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
            raise ValueError(f"The JSON is not a compatible SPIKE 2 table map. {exc}") from exc
        directory.mkdir(parents=True, exist_ok=True)
        support.atomic_write(destination, content.encode("utf-8"))
        if retire_previous:
            canonical.unlink(missing_ok=True)
        return destination

    def install_table_map(self, table_path, map_path):
        """Validate a map against the selected table and save it as a user override."""
        from padcontroller import VpxMap

        table = file_of_type(table_path, ".vpx")
        script = play_spike2.embedded_script(table)
        prepared = play_spike2.patched_script(script)
        mapping = read_map_for_import(map_path)
        title = play_spike2.read_title(table, script) if prepared else mapping.get("title")
        if not isinstance(title, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", title):
            raise ValueError("The map for an original table must specify a valid table title.")
        directory = self.setup.data / "maps"
        previous_path = directory / f"{title}.vpxmap.json"
        try:
            previous = padlaunch.read_table_map(previous_path)
        except (OSError, ValueError):
            previous = {}
        source_title = previous.get("_source_title", title) if prepared else title
        if not isinstance(source_title, str):
            source_title = title
        mapping.pop("_source_title", None)
        mapping.pop("_source_script_sha256", None)
        map_title = mapping.get("title", title)
        if not isinstance(map_title, str) or map_title.casefold() not in (title.casefold(), source_title.casefold()):
            raise ValueError(f"This table uses the map title {title}. Choose a map for that title.")
        mapping["title"] = title
        previous_game = previous.get("game") if prepared else None
        map_game = mapping.get("game") or previous_game or title
        if not isinstance(map_game, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", map_game):
            raise ValueError("The map must name a valid SPIKE 2 game.")
        if prepared and source_title != title and map_game.casefold() != (
                previous_game.casefold() if isinstance(previous_game, str) else source_title.casefold()):
            raise ValueError("Choose a map for the SPIKE 2 game already assigned to this prepared table.")
        bundled = padvpx.maps().get(source_title.casefold())
        if bundled and map_game.casefold() != bundled["game"].casefold():
            raise ValueError(f"Choose a map for {Game(bundled['game'], '').name} and the table title {title}.")
        retire_previous = False
        try:
            VpxMap().load_mapping(mapping)
            padvpx.require_script_release(script, mapping)
            if prepared:
                if bundled and source_title == title:
                    bundled_release = bundled["table"].get("script_version")
                    release = (mapping.get("table") or {}).get("script_version")
                    if release and release != bundled_release:
                        raise ValueError("Import this map with its original VPX table to keep other releases playable.")
                    if bundled_release:
                        mapping["table"] = {**(mapping.get("table") or {}), "script_version": bundled_release}
                        padvpx.require_script_release(script, mapping)
                if "_source_script_sha256" in previous:
                    mapping["_source_script_sha256"] = previous["_source_script_sha256"]
                    mapping["_source_title"] = source_title
            else:
                if not isinstance(mapping.get("switches"), dict) or mapping.get("patcher"):
                    raise ValueError("Choose a shadow map to prepare an original VPX table.")
                padvpx.shadow_output(mapping)
                if not padvpx.matches_table_script(script, mapping):
                    raise ValueError("The map's detection markers do not match this original VPX table.")
                identity = sha256(script.encode("utf-8")).hexdigest()
                if bundled or (previous and previous.get("_source_script_sha256") != identity and previous != mapping):
                    retire_previous = bool(bundled and previous == mapping)
                    title = f"{title[:160].lower()}_import_{identity[:16]}"
                mapping["_source_title"] = source_title
                mapping["_source_script_sha256"] = identity
                mapping["title"] = title
            if map_game != title:
                mapping["game"] = map_game
            content = json.dumps(mapping, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
            raise ValueError(f"The map is incompatible with this table. {exc}") from exc
        # Save shared maps with their wiring so one atomic replacement publishes the complete map.
        destination = directory / f"{title}.vpxmap.json"
        directory.mkdir(parents=True, exist_ok=True)
        support.atomic_write(destination, content.encode("utf-8"))
        if retire_previous:
            previous_path.unlink(missing_ok=True)
        return destination

    def prepare_table(self, game, path, progress, *, choose_map=None):
        """Validate a prepared table or publish a patched copy for the selected card."""
        table = file_of_type(path, ".vpx")
        if game.uses_vpmu:
            vpmu.table_set(table, game.title, game.imported_set)
            return replace(game, vpmu_table=str(table),
                           vpmu_original=game.vpmu_original if str(table) == game.vpmu_table else "")
        script = play_spike2.embedded_script(table)
        exe = self._table_player()
        if play_spike2.patched_script(script):
            self.compatible(game, table, script, vpx_exe=exe, require_helper=False)
            pairing = replace(game, table=str(table), table_release="",
                              original_table=game.original_table if str(table) == game.table else "")
            pairing = replace(pairing, table_release=self.table_release(pairing))
            _add_missing_helper(table.parent / "PADSPIKE2.vbs")
            return pairing
        user_maps = self.setup.data / "maps"
        matches = [(title, info) for title, info in padvpx.fitting(str(table), script, user_maps=user_maps)
                   if info["game"].casefold() == game.title]
        if not matches:
            raise ValueError(f"No patch map matches this table and {game.name}. Choose a compatible VPX file.")
        imported = [match for match in matches if match[1].get("imported")]
        source_matches = [match for match in imported if match[1].get("source_matched")]
        if source_matches or imported:
            title, info = padvpx.choose(source_matches or imported, title=game.title)
        elif len(matches) > 1 and choose_map is not None:
            chosen = choose_map(matches)
            if chosen is None:
                raise ValueError("Table preparation was cancelled.")
            title, info = chosen
        else:
            ready_builds_on = [
                match for match in matches
                if padvpx.maps_json(match[1]).get("builds_on") and match[1]["output"]
                and padvpx.existing_output(match[1], str(table.parent))
            ]
            if len(ready_builds_on) == 1:
                title, info = ready_builds_on[0]
            else:
                title, info = padvpx.choose(matches, title=game.title)
        padvpx.require_table_player(info, exe)
        if not info["output"]:
            raise ValueError("This table map does not name a prepared output file.")
        progress(f"Creating a playable copy for {game.name}…", False)
        builds_on = padvpx.maps_json(info).get("builds_on")
        # a table patched under a name an earlier release of the map used
        # keeps it: the library pairs the game with that path
        base_name = padvpx.existing_output(info, str(table.parent)) if builds_on else ""
        if builds_on and not base_name:
            what = builds_on.get("what", "the author's own table")
            url = builds_on.get("url", "its author")
            raise ValueError(
                f'{title} is made on top of {what}. Put "{info["output"]}" '
                f'in {table.parent} (from {url}), then choose this table again.'
            )
        with TemporaryDirectory(prefix=".spike2-vpx-", dir=table.parent, ignore_cleanup_errors=True) as stage:
            stage = Path(stage)
            if builds_on:
                base_table = table.with_name(base_name)
                shutil.copy2(base_table, stage / base_table.name)
                for extra_suffix in (".script.vbs", ".patch.json"):
                    side = base_table.with_name(base_table.stem + extra_suffix)
                    if side.is_file():
                        shutil.copy2(side, stage / side.name)
            with self.log_path.open("ab") as log:
                if padvpx.patch(str(table), outdir=str(stage), title=title, log=log,
                                configure_cabinet=False, user_maps=user_maps):
                    raise RuntimeError("Table conversion failed. See the player log for details.")
            prepared = stage / (base_name or info["output"])
            helper = stage / "PADSPIKE2.vbs"
            if not helper.exists():
                shutil.copyfile(RIG / "vpx" / helper.name, helper)
            self.compatible(game, prepared, play_spike2.embedded_script(prepared), vpx_exe=exe)

            for suffix in (".ini", ".pov", ".res"):
                source = table.with_suffix(suffix)
                if source.is_file():
                    shutil.copy2(source, prepared.with_suffix(suffix))

            companions = [file for file in stage.iterdir()
                          if file.name.startswith(prepared.stem + ".") and file != prepared]
            suffixes = [file.name[len(prepared.stem):] for file in companions]
            target = table.with_name(prepared.name)
            if builds_on:
                backup = stage / padvpx.BACKUPS / prepared.name
                if backup.is_file():
                    dest_backup = table.parent / padvpx.BACKUPS / prepared.name
                    dest_backup.parent.mkdir(parents=True, exist_ok=True)
                    backup.replace(dest_backup)
            else:
                copy_number = 2
                while any(os.path.lexists(target.with_name(target.stem + suffix))
                          for suffix in (*suffixes, ".vpx", ".ini", ".pov", ".res", ".directb2s", ".vbs")):
                    name = prepared.stem.removesuffix(" (PAD)")
                    target = table.with_name(f"{name} {copy_number} (PAD).vpx")
                    copy_number += 1

            published = []
            try:
                for file, suffix in zip(companions, suffixes):
                    destination = target.with_name(target.stem + suffix)
                    file.replace(destination)
                    published.append(destination)
                _install_helper(helper, table.parent / helper.name)
                prepared.replace(target)
            except OSError:
                for file in published:
                    if not builds_on:
                        file.unlink(missing_ok=True)
                raise
        if target.with_suffix(".directb2s").is_file():
            padvpx.cabinet_res(str(target))
        return replace(game, table=str(target), original_table=str(table),
                       table_release=info["table"].get("name") or prepared.stem)

    def play(self, game, progress, timeout=180, *, vpx_arguments=None, vr=None,
             hardware_video=None, perf_log=None, display_changes=None):
        if vpx_arguments is None:
            vpx_arguments = self.vpx_arguments()
        begun = monotonic()
        last_step = None
        played = False

        def report(message, playing):
            nonlocal last_step, played
            played = played or playing
            if message != last_step:
                self.setup.log.info("%s step at %.1f s: %s", LAUNCH, monotonic() - begun, message)
                last_step = message
            progress(message, playing)

        def ended(outcome):
            self.setup.log.info("%s ended at %.1f s%s: %s", LAUNCH, monotonic() - begun,
                                "" if played else ", before play began", outcome)

        self.setup.log.info("%s %s: %s, table %s, SD card %s", LAUNCH, BEGINS, game.title,
                            Path(game.active_table).name, game.image_version or "of unknown version")
        self.last_runtime_log = None
        self.last_perf_log = None
        self.last_session_started = False
        try:
            with ExitStack() as cleanup:
                result = self._play(cleanup, game, report, timeout, vpx_arguments, vr=vr,
                                    hardware_video=hardware_video, perf_log=perf_log,
                                    display_changes=display_changes)
        except BaseException as exc:
            ended(str(exc) or type(exc).__name__)
            raise
        ended(f"VPX exit code {result}")
        return result

    def prepare_download(self, source, progress):
        """Only skip raw extraction when there is no native companion to build."""
        source = file_of_type(source, ".zip")
        if not source.name.lower().endswith(".sdcard.raw.zip"):
            raise ValueError("Choose a SPIKE 2 .sdcard.raw.zip download.")
        if native_session.configured_runtime():
            return self.prepare_image(source, progress=lambda message, *args: progress(message, False))[0]
        home = self.import_home()
        rom = self._prepare_rom(source, home, None, "", progress, None)
        return Game(rom.title, str(home / "roms" / (rom.name + ".zip")), image_version=rom.version,
                    preferred_engine="vpmu", imported_set=rom.name)

    def prepare_vpmu_rom(self, game, home, progress, rom=None, *, origin=None):
        image = file_of_type(game.image, ".zip" if game.imported_set else ".raw")
        if game.imported_set and rom is None:
            rom = (vpmu.machine_rom(game.imported_set) if platforms.external(game.imported_set)
                   else vpmu.catalog().get(game.imported_set))
            if not rom or rom.title != game.title:
                raise ValueError("The imported set does not match this game.")
        return self._prepare_rom(image, home, rom, game.imported_set, progress, game.title, origin=origin)

    def _prepare_rom(self, image, home, rom, imported, progress, title, *, origin=None):
        cache = self.setup.settings.get("vpmu_cache")
        cache = dict(cache) if isinstance(cache, dict) else {}
        rom = vpmu.prepare(image, home, rom, imported, progress, cache, title=title, origin=origin)

        def remember(settings):
            latest = settings.get("vpmu_cache")
            merged = dict(latest) if isinstance(latest, dict) else {}
            key = str(home / "roms" / (rom.name + ".zip"))
            merged[key] = cache[key]
            settings["vpmu_cache"] = merged
            return True

        if self.setup.settings.get("vpmu_cache") != cache:
            self.setup.update_settings(remember)
        return rom

    def vpmu_display_plan(self, game, *, vr=None, layout=None, monitors=None, exe=None):
        vr = self.setup.vr_wanted() if vr is None else vr
        platform = platforms.machine(game.imported_set).get("platform") if game.imported_set else None
        if vr or not game.vpmu_table or (platform and platform != "spike2"):
            return ()
        table = file_of_type(game.vpmu_table, ".vpx")
        rom = vpmu.table_set(table, game.title, game.imported_set)
        if platforms.machine(rom.name).get("platform") != "spike2":
            return ()
        monitors = padisplay.monitors() if monitors is None else monitors
        layout = self.layout(monitors) if layout is None else layout
        lcd = cabinet.resolve(layout, monitors).get("lcd")
        if lcd:
            exe = exe or self.setup.vpx_executable(vr=False)
            if not exe:
                raise ValueError("Choose a VPX player in Setup before configuring a VPMU screen.")
            display = vpmu_display.vpx_display(exe, lcd)
        else:
            display = None
        return vpmu_display.plan(table, rom.name, layout, monitors, display)

    def _play_vpmu(self, game, progress, arguments, vr, display_changes=None):
        vr = self.setup.vr_wanted() if vr is None else vr
        exe = self.setup.vpx_executable(vr=vr)
        if exe:
            vpmu_install.require_complete(self.setup.data, exe)
            arguments = standalone.arguments(self.setup.data, exe, arguments)
        args = play_spike2.split_vpx_arguments(arguments)
        table = file_of_type(game.vpmu_table, ".vpx")
        rom = vpmu.table_set(table, game.title, game.imported_set)
        ini = vpmu.runtime(exe, args, rom.name, table, data=self.setup.data)
        local = table.parent / "pinmame"
        home = self.rom_home(game)
        if (local / "roms").is_dir():
            home = local
            if game.imported_set:
                vpmu.link_local_set(Path(game.image), local / "roms", rom)
        self.prepare_vpmu_rom(game, home, progress, rom)
        changes = self.vpmu_display_plan(game, vr=vr, exe=exe)
        if display_changes is not None and changes != display_changes:
            raise ValueError("The VPMU display files or layout changed since confirmation. Review them again.")
        vpmu_display.apply(changes, replace_existing=display_changes is not None)
        progress("Opening VPX with VPMU", False)
        with TemporaryDirectory(prefix="spike2-vpmu-") as temporary:
            command = vpmu.launch_args(exe, args, ini, Path(temporary), home, vr)
            with subprocess.Popen([*command, "-play", str(table)], cwd=exe.parent) as process:
                self.last_session_started = True
                progress("Playing in Visual Pinball X with VPMU", True)
                result = process.wait()
        if not result:
            try:
                self.record_played(game)
            except OSError:
                self.setup.log.exception("Could not save the last played date")
        return result

    def _play(self, cleanup, game, progress, timeout, vpx_arguments, *, vr=None,
              hardware_video=None, perf_log=None, display_changes=None):
        if game.uses_vpmu:
            return self._play_vpmu(game, progress, vpx_arguments, vr, display_changes)
        native = native_session.configured_runtime()
        if not native:
            raise ValueError("The Windows-native SPIKE 2 runtime is not configured. Open Setup for details.")
        vr = self.setup.vr_wanted() if vr is None else bool(vr)
        hardware_video = self.setup.hardware_video_enabled() if hardware_video is None else bool(hardware_video)
        perf_log = self.setup.perf_log_enabled() if perf_log is None else bool(perf_log)
        if self.setup.check_vpx().state != "Ready":
            raise ValueError(f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT} in Setup.")
        exe = self.setup.vpx_executable(vr=vr)
        if vr and not exe:
            _, why = self.setup.vr_status()
            raise ValueError(f"Enable VR is on, but VR is unavailable. {why} "
                             "Turn off Enable VR to play on the desktop.")
        if not exe:
            raise ValueError(f"Choose {vpxsetup.NATIVE_PLAYER_REQUIREMENT} in Setup.")
        vpx_arguments = standalone.arguments(self.setup.data, exe, vpx_arguments)
        version = vpxsetup.dotted(vpxsetup.vpx_file_version(exe))
        plugin = vpxsetup.vpx_is_bgfx(exe)
        self.setup.log.info("%s with %s %s, VR %s, LCD %s, VPX arguments: %s",
                            LAUNCH, exe.name, version or "of unknown version",
                            "on" if vr else "off", "plugin" if plugin else "window", vpx_arguments or "none")
        progress("Checking files", False)
        inspected = self.inspect_image(game.image, game)
        if inspected.title != game.title:
            raise ValueError("The image now contains a different title. Select the image again.")
        table = file_of_type(game.table, ".vpx")
        script = play_spike2.embedded_script(table)
        status = self.compatible(game, table, script, vpx_exe=exe)
        self.setup.log.info("Table player compatibility: %s", status)
        if plugin:
            play_spike2.require_native_lcd(exe, vr)
        title = play_spike2.read_title(table, script)
        progress("Preparing table", False)
        original_table = table
        self.prune_table_cache(extra_tables=(original_table,))
        table, lines = play_spike2.prepare_launch_table(cleanup, table, script, title, vr, plugin,
                                                       cache_dir=play_spike2.native_table_cache(self.setup.data),
                                                       stage_table=True)
        for line in lines:
            self.setup.log.info("%s", line)
        monitors = padisplay.monitors()
        layout = self.layout(monitors)
        roles = cabinet.resolve(layout, monitors)
        self.setup.log.info("%s on %s", LAUNCH, cabinet.describe(layout, roles, monitors))
        disable_b2s = layout.get("backglass") == cabinet.DISABLED_B2S
        board = self.setup.data / "rig-board"
        if self.setup.settings.get("cabinet_layout") is not None:
            cabinet.apply(board, roles, monitors, None if disable_b2s else table,
                          lcd_rect=layout.get(cabinet.LCD_RECT))
        else:
            cabinet.apply_lcd(board, roles.get("lcd"), monitors)
        progress("Starting Stern", False)
        started = False

        def report(message, playing):
            nonlocal started
            started = started or playing
            progress(message, playing)

        options = {}
        if game.native_pack:
            from spike2_vpx import shared_rom
            progress("Staging shared ROM for UnSpike", False)
            options["shared_guest"] = shared_rom.guest(self.setup.data, game)
        launch = native_session.NativeLaunch(title, game.image, runtime=native, data=self.setup.data,
                                             hardware_video=hardware_video, perf_log=perf_log, **options)
        try:
            result = play_spike2.play_native(launch, exe.resolve(), table, timeout, progress=report,
                                             disable_b2s=disable_b2s, vr=vr, vpx_arguments=vpx_arguments,
                                             original_table=original_table)
        finally:
            self.last_runtime_log = getattr(launch, "logfile", None)
            self.last_perf_log = getattr(launch, "perf_file", None)
            self.last_session_started = started
        if started:
            try:
                self.record_played(game, shared_ok=not result and bool(game.native_pack))
            except OSError:
                self.setup.log.exception("Could not save the last played date")
        if result:
            self.setup.log.error("Visual Pinball X exited with code %s. Runtime log: %s", result, launch.logfile)
        return result

    def profiles(self):
        profiles = self.setup.settings.get("display_profiles")
        return profiles if isinstance(profiles, dict) else {}

    def save_layout(self, layout, monitors, profile=None):
        board = self.setup.data / "rig-board"
        if cabinet.LCD_RECT in layout:
            layout = {**layout, cabinet.LCD_RECT: cabinet.lcd_rectangle(layout[cabinet.LCD_RECT])}
        if cabinet.EMBED_RECT in layout:
            layout = {**layout, cabinet.EMBED_RECT: cabinet.lcd_rectangle(layout[cabinet.EMBED_RECT])}
        cabinet.apply(board, cabinet.resolve(layout, monitors), monitors,
                      lcd_rect=layout.get(cabinet.LCD_RECT))
        self.setup.settings.pop("lcd_monitor", None)
        self.setup.settings["cabinet_layout"] = layout
        if profile:
            self.setup.settings["display_profiles"] = {**self.profiles(), profile: layout}
            self.setup.settings["display_profile"] = profile
        self.setup.save()

    def vpx_arguments(self):
        """Read the saved custom argument line, defaulting to empty for non-string settings."""
        arguments = self.setup.settings.get("vpx_arguments", "")
        return arguments if isinstance(arguments, str) else ""

    def save_preferences(self, volume, vpx_arguments=None, *, preserve_play_history=True):
        if vpx_arguments is not None:
            play_spike2.split_vpx_arguments(vpx_arguments)
        support.atomic_write(self.audio_path, json.dumps({"gain": volume / 100, "muted": volume == 0}).encode("utf-8"))
        self.setup.settings["volume"] = volume
        if vpx_arguments is not None:
            self.setup.settings["vpx_arguments"] = vpx_arguments
        self.setup.save(preserve_play_history=preserve_play_history)

    def restore(self, data):
        previous = self.setup.settings.copy()
        old_audio = self.audio_path.read_bytes() if self.audio_path.exists() else None
        preferences = data["preferences"]
        portable = support.backup(previous)["preferences"]
        self.setup.settings = {**{key: value for key, value in previous.items() if key not in portable},
                               **preferences}
        try:
            self.save_preferences(preferences.get("volume", 100), preserve_play_history=False)
        except OSError:
            self.setup.settings = previous
            try:
                if old_audio is None:
                    self.audio_path.unlink(missing_ok=True)
                else:
                    support.atomic_write(self.audio_path, old_audio)
            except OSError:
                self.setup.log.exception("Could not restore preferences after a failed backup import")
            raise
        self.prune_table_cache()
