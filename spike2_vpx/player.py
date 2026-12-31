"""Manage the desktop player's images, VPMU tables, library, and launch sessions."""

from dataclasses import asdict, dataclass, replace
from base64 import b64encode
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic
from uuid import uuid4
from xml.etree import ElementTree
from xml.etree.ElementTree import ParseError, iterparse
from zipfile import BadZipFile, ZipFile

from spike2_vpx_setup import APP
from spike2_vpx import (cabinet, dof_migration, dof_overlay, lights_plugin, platforms, spike2_devices, standalone,
                        storage, support, versions, vpmu, vpmu_display, vpmu_install, vpx)

LAUNCH, BEGINS = "Launch", "begins"
STERN_IMAGES = "https://www.sternpinball.com/support/sd-cards/"
BACKGLASS_ART = APP / "assets" / "backglasses"
ZERO_BLOCK = bytes(1024 * 1024)


@dataclass(frozen=True)
class Game:
    title: str
    image: str
    image_version: str = ""
    artwork: str = ""
    favorite: bool = False
    last_played: str = ""
    vpmu_table: str = ""
    imported_set: str = ""
    vpmu_original: str = ""
    source_card: str = ""
    speaker_led_level: int = dof_overlay.SPEAKER_PERCENT
    rail_led_level: int = dof_overlay.RAIL_PERCENT

    @property
    def name(self):
        if platforms.external(self.imported_set):
            return platforms.machine(self.imported_set)["title"]
        parts = self.title.replace("_", " ").split()
        acronyms = {"le", "se", "tmnt", "jp", "aiq"}
        return " ".join(word.upper() if word in acronyms else word.title() for word in parts)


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
    optional = {k: row[k] for k in ("image_version", "artwork", "last_played", "vpmu_table",
                                    "imported_set", "vpmu_original", "source_card")
                if isinstance(row.get(k), str)}
    for key in ("speaker_led_level", "rail_led_level"):
        value = row.get(key)
        if type(value) is int and 0 <= value <= 100:
            optional[key] = value
    return Game(row["title"], row["image"], **optional, favorite=row.get("favorite") is True)


def matches_saved_path(path, *saved_paths):
    """Exports use resolved paths, but the library can retain junctions or symlinks."""
    target = Path(path).resolve()
    return any(saved and Path(saved).resolve() == target for saved in saved_paths)


def file_of_type(path, suffix):
    file = Path(path).resolve()
    if not file.is_file() or file.suffix.casefold() != suffix:
        raise ValueError(f"Choose an existing {suffix} file.")
    return file


def folder_images(folder):
    return sorted((p for p in Path(folder).iterdir() if p.suffix.casefold() == ".raw"
                   and p.is_file()), key=lambda p: p.name.casefold())


class Player:
    def __init__(self, setup):
        self.setup = setup

    def library(self):
        rows = self.setup.settings.get("games")
        if not isinstance(rows, list):
            return []
        return [game for row in rows if (game := game_from_row(row))]

    def _rows(self, games, relinked=None):
        """Serialize *games*, keeping fields this version does not use (older UnSpike pairings).

        *relinked* is (game, previous) when a pairing moved to another image.
        """
        saved = self.setup.settings.get("games")
        extra = {(row.get("title"), row.get("image")): row
                 for row in (saved if isinstance(saved, list) else ()) if game_from_row(row)}
        if relinked:
            game, previous = relinked
            extra[game.title, game.image] = extra.get((previous.title, previous.image), {})
        return [{**extra.get((game.title, game.image), {}), **asdict(game)} for game in games]

    def save(self, game):
        games = []
        for row in self.library():
            if (row.title, Path(row.image)) != (game.title, Path(game.image)):
                games.append(row)
            elif row.vpmu_table != game.vpmu_table:
                history = self.setup.settings.setdefault("pairing_history", [])
                history.insert(0, asdict(row))
                del history[100:]
        self.setup.settings["games"] = self._rows([game, *games])
        self.setup.save()

    def update_game(self, game, **changes):
        updated = replace(game, **changes)
        self.save(updated)
        return updated

    def record_played(self, game):
        """Update the play timestamp on the current copy of this pairing."""
        def mark_played(settings):
            rows = settings.get("games")
            if not isinstance(rows, list):
                return False
            for row in rows:
                stored = game_from_row(row)
                if stored and (stored.title, stored.image, stored.vpmu_table) == (game.title, game.image,
                                                                                  game.vpmu_table):
                    row["last_played"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    return True
            return False

        self.setup.update_settings(mark_played)

    def remove(self, game):
        """Remove *game* from the library and delete its unused app-managed card image.

        The removal is committed before the image is deleted, so a locked image
        does not undo it or report it as failed: the path of an image that could
        not be deleted is returned, else None.
        """
        self.setup.settings["games"] = self._rows([row for row in self.library() if row != game])
        self.setup.save()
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
        rows = [row for row in self.library() if row != previous and
                (row.title, Path(row.image)) != (game.title, Path(game.image))]
        self.setup.settings["games"] = self._rows([game, *rows], (game, previous))
        self.setup.save()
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
        image = file_of_type(path, ".raw")

        def report(message, _playing):
            if progress:
                progress(message)

        rom = self._prepare_rom(image, self.import_home(), None, "", report,
                                expected.title if expected else None)
        return Game(rom.title, str(image), image_version=rom.version)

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
            if isinstance(cache, dict):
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
        exe = self.setup.vpx_executable()
        version = vpx.vpx_file_version(exe) if exe else None
        if exe and (not version or version[:2] == (10, 9)):
            # VPX's settings UI updates its own INI. Our private launch profile
            # is a snapshot and can retain a blank or outdated PinMAMEPath.
            ini = vpx.effective_ini(exe, self.vpx_arguments())
        else:
            ini = Path(vpx.vpx_ini_path()).parent / "10.9" / "VPinballX.ini"
        value = vpx.vpx_ini_get(("PinMAMEPath",), section="Plugin.PinMAME", path=ini)["PinMAMEPath"]
        home = Path((value or "").strip('"').strip())
        if not home.is_absolute() or not home.is_dir() or (
                (home / "roms").exists() and not (home / "roms").is_dir()):
            raise ValueError("In VPX 10.9, open the PinMAME plugin settings and set PinMAME Folder "
                             "to the VPinMAME directory containing roms. Save and close VPX, then retry "
                             f"the import. Checked {ini}.")
        return home

    def installed_games(self):
        """Games for the playable VPMU sets in VPX's PinMAME folder. Nothing is saved or changed."""
        try:
            roms = self.import_home() / "roms"
            archives = sorted(p for p in roms.iterdir() if p.suffix.casefold() == ".zip" and p.is_file())
        except (OSError, ValueError):
            return []
        signature = []
        for path in archives:
            try:
                info = path.stat()
            except OSError:
                continue
            signature.append([path.name, info.st_size, info.st_mtime_ns])
        cache_path = self.setup.data / "installed-roms.json"
        try:
            catalog_key = vpmu.cache_builder()
        except (OSError, ValueError):
            catalog_key = None
        cache_key = {
            "version": 1, "folder": str(roms.resolve()), "files": signature,
            "app": support.app_version(), "catalog": catalog_key,
            "library": platforms.library_source(),
        }
        try:
            saved = json.loads(cache_path.read_text(encoding="utf-8"))
            if saved.get("key") == cache_key:
                games = [game_from_row(row) for row in saved.get("games", [])]
                if all(games):
                    return games
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        # VPX loads a set by its ZIP file name. Skip unrelated archives (cards,
        # other emulators, old downloads) without opening them.
        known = {key.casefold() for key in platforms.data()[1].get("sets", {})}
        games = []
        for path in archives:
            if path.stem.casefold() not in known:
                continue
            try:
                # Launch verifies the data. Reading every image here would take minutes.
                rom = vpmu.inspect_set(path, allow_card=True, check_data=False)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                self.setup.log.debug("Not an installed VPMU set: %s. %s", path, exc)
                continue
            # VPX loads a set by its file name, so a renamed ZIP is not installed.
            if rom and path.stem.casefold() == rom.name:
                games.append(Game(rom.title, str(path), imported_set=rom.name, image_version=rom.version))
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            support.atomic_write(cache_path, json.dumps(
                {"key": cache_key, "games": [asdict(game) for game in games]}, indent=2).encode("utf-8"))
        except OSError:
            pass
        return games

    def prepare_dof(self, temporary, exe, arguments, rom, archive, game=None):
        """Point this launch's private profile at DOF rules for the game's lights and coils.

        Lighting is an extra: a problem with it is logged and the game still plays.
        """
        ini = temporary / "VPinballX.ini"
        try:
            if vpx.vpx_ini_get(("Enable",), section="Plugin.DOF", path=ini)["Enable"] != "1":
                return
            base = dof_migration.resolve_vpx_10_9_context(vpx_exe=exe, vpx_arguments=arguments).effective_base_dir
            folder = standalone.vpmu_paths(exe, vpx.split_vpx_arguments(arguments))[0]
            plugin = standalone.read_plugin(folder / "plugin.cfg")
            blades = not plugin or standalone.version_number(plugin.version) >= (1, 2, 13)
            spike2 = dof_overlay.follows(rom.name) is None
            strip_plugin = self.install_lights(
                standalone.preferences(exe, vpx.split_vpx_arguments(arguments)))
            summary = dof_overlay.build(
                temporary / "dof", base, rom.name, rom.title,
                lambda: spike2_devices.read(
                    archive, self.setup.data / "dof-devices" / (rom.name + ".json")),
                blades_fitted=blades, strip_plugin=strip_plugin,
                rom_only=spike2 and self.setup.settings.get("dof_rom_only") is True,
                log=self.setup.data / "logs" / "DirectOutput.log",
                rail_percent=game.rail_led_level if game else dof_overlay.RAIL_PERCENT,
                speaker_percent=game.speaker_led_level if game else dof_overlay.SPEAKER_PERCENT)
            if summary:
                vpx.vpx_ini_set({"DOFPath": str(temporary / "dof")}, section="Plugin.DOF", path=ini)
                if (zones := temporary / "dof" / "lights.txt").is_file():
                    vpx.vpx_ini_set({"Enable": 1, "Zones": str(zones)}, section=lights_plugin.SECTION, path=ini)
            self.setup.log.info("DOF for %s: %s", rom.name, summary or "no matching cabinet outputs")
            if summary and not blades:
                self.setup.log.warning("VPMU %s leaves the side lighting boards dark. Install VPMU 1.2.13 "
                                       "or later.", plugin.version)
        except (OSError, ValueError, RuntimeError, ElementTree.ParseError):
            self.setup.log.warning("Could not prepare DOF lighting for %s", rom.name, exc_info=True)

    def install_lights(self, preferences):
        """Put the strip plugin in place and remember where, for uninstall. False leaves strips alone."""
        try:
            if not lights_plugin.install(preferences):
                return False
            target = str(lights_plugin.folder(preferences))

            def remember(settings):
                known = settings.get("lights_plugins")
                known = known if isinstance(known, list) else []
                if target in known:
                    return False
                settings["lights_plugins"] = [*known, target]
                return True

            self.setup.update_settings(remember)
            return True
        except OSError:
            self.setup.log.warning("Could not install the cabinet strip plugin in %s", preferences, exc_info=True)
            return False

    def rom_home(self, game):
        image = Path(game.image)
        if game.imported_set and image.parent.name.casefold() == "roms":
            return image.parent.parent
        return self.setup.data / "vpmu/pinmame"

    def prepare_image(self, path, expected=None, *, progress=None, expected_set=""):
        """Prepare a canonical ROM before saving or reviewing a new pairing."""
        # Rechecking a saved pairing or relinking a legacy card isn't a new import.
        if expected and (not expected.imported_set or matches_saved_path(path, expected.image)):
            if expected_set:
                return self.read_source(path, expected, progress=progress, expected_set=expected_set)
            return self.read_source(path, expected, progress=progress)
        home = self.import_home()
        report = progress or (lambda message: None)

        def notify(message, _playing):
            report(message)

        def prepared(rom):
            image = home / "roms" / (rom.name + ".zip")
            game = Game(rom.title, str(image), imported_set=rom.name, image_version=rom.version)
            self.check_image_title(game, expected)
            return game

        source = file_of_type(path, ".zip" if Path(path).suffix.lower() == ".zip" else ".raw")
        original = vpmu.signature(source)

        def prepare_card(card):
            return prepared(self._prepare_rom(card, home, None, "", notify,
                                              expected.title if expected else None, origin=source))

        if source.suffix.lower() != ".zip":
            game = prepare_card(source)
        elif rom := vpmu.inspect_set(
                source, allow_card=True,
                expected=expected_set if expected_set and platforms.machine(expected_set).get("dynamic") else None):
            game = prepared(rom)
            self._prepare_rom(source, home, rom, rom.name, notify, rom.title)
        else:
            game = self.import_archive(source, expected, progress=progress, prepare=prepare_card)
        if original != vpmu.signature(source):
            raise ValueError("The source changed during import. Try again.")
        return game, f"Saved ROM at {game.image}"

    def read_source(self, path, expected=None, *, progress=None, expected_set=""):
        if Path(path).suffix.casefold() == ".zip":
            source = file_of_type(path, ".zip")
            expected_trusted = (expected_set if expected_set
                                and platforms.machine(expected_set).get("dynamic") else None)
            if rom := vpmu.inspect_set(source, allow_card=True, expected=expected_trusted):
                game = Game(rom.title, str(source), image_version=rom.version, imported_set=rom.name)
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
            raise ValueError("The game image was moved or is missing. Use Import game software to locate it again.")
        if not game.vpmu_table or not Path(game.vpmu_table).is_file():
            raise ValueError("The VPX table was moved or is missing. Use Choose table to locate it again.")
        exe = self.setup.vpx_executable()
        if not exe:
            return []
        args = standalone.arguments(self.setup.data, exe, self.vpx_arguments())
        return standalone.script_warnings(exe, args, Path(game.vpmu_table), platforms.loader(game.imported_set))

    def attach_backglass(self, game, path):
        table = file_of_type(game.vpmu_table, ".vpx")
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
        table = file_of_type(game.vpmu_table, ".vpx")
        vpmu.table_set(table, game.title, game.imported_set)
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

    def replacement_table(self, game):
        """The one table beside a missing one that runs the same set, such as a newer version of it."""
        found = []
        for path in sorted(Path(game.vpmu_table).parent.glob("*.vpx")):
            try:
                vpmu.pairing_set(path, game.title, self.known_set(game))  # Look only; move nothing.
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                continue
            found.append(path)
        return found[0] if len(found) == 1 else None

    def known_set(self, game):
        """The game's ROM set, including a card's set once it has been built."""
        from spike2_vpx import collection  # collection imports this module
        return collection.cached(game, self.setup.settings)

    def game_for_set(self, key):
        """The library or installed game that has this ROM set, or None."""
        for game in (*self.library(), *self.installed_games()):
            if self.known_set(game) == key and Path(game.image).is_file():
                return game
        return None

    def version_offer(self, game, path):
        """Why a table needs another version of this game, or None when it pairs as it is."""
        table = file_of_type(path, ".vpx")
        try:
            vpmu.pairing_set(table, game.title, self.known_set(game))
        except versions.VersionMismatch as mismatch:
            return mismatch
        return None

    def switch_table(self, path, key):
        """Pair the table with the installed set that it asks for."""
        table = file_of_type(path, ".vpx")
        game = self.game_for_set(key)
        if not game:
            raise ValueError(f"The {key} ROM set is no longer there.")
        prepared = self.prepare_table(game, table)
        self.save(prepared)
        return prepared

    def run_anyway(self, game, path):
        """Pair a table made for another version of this game, through a .vbs beside it."""
        table = file_of_type(path, ".vpx")
        key = self.known_set(game)
        backup = versions.write_override(table, key, vpmu.requested_set,
                                         lambda script: vpmu.check_script(script, game.title, key))
        prepared = self.prepare_table(game, table)
        self.save(prepared)
        return prepared, backup

    def prepare_table(self, game, path, key=None):
        """Check that a table loads this game's ROM set and pair it.

        An override for another version is set aside only once the table has passed."""
        table = file_of_type(path, ".vpx")
        key = self.known_set(game) if key is None else key
        if vpmu.pairing_set(table, game.title, key)[1]:
            versions.retire(table, key)
        return replace(game, vpmu_table=str(table),
                       vpmu_original=game.vpmu_original if str(table) == game.vpmu_table else "")

    def play(self, game, progress, *, vpx_arguments=None, vr=None, display_changes=None):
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
                            Path(game.vpmu_table).name, game.image_version or "of unknown version")
        try:
            result = self._play(game, report, vpx_arguments, vr, display_changes)
        except BaseException as exc:
            ended(str(exc) or type(exc).__name__)
            raise
        ended(f"VPX exit code {result}")
        return result

    def prepare_download(self, source, progress):
        source = file_of_type(source, ".zip")
        if not source.name.lower().endswith(".sdcard.raw.zip"):
            raise ValueError("Choose a SPIKE 2 .sdcard.raw.zip download.")
        home = self.import_home()
        rom = self._prepare_rom(source, home, None, "", progress, None)
        return Game(rom.title, str(home / "roms" / (rom.name + ".zip")), image_version=rom.version,
                    imported_set=rom.name)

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
        if vr or not game.vpmu_table:
            return ()
        platform = platforms.machine(game.imported_set).get("platform") if game.imported_set else None
        if platform and platform != "spike2" and not Path(game.vpmu_table).is_file():
            return ()  # Nothing to place beside a table that is not there.
        table = file_of_type(game.vpmu_table, ".vpx")
        monitors = vpx.monitors() if monitors is None else monitors
        layout = self.layout(monitors) if layout is None else layout
        backglass_screen = None
        if layout.get("backglass") and table.with_suffix(".directb2s").is_file():
            backglass_screen = cabinet.backglass_screen(layout, monitors)
        displays = {}

        def display_for(screen):
            key = cabinet.screen_key(screen)
            if key not in displays:
                player_exe = exe or self.setup.vpx_executable()
                if not player_exe:
                    raise ValueError("Choose a VPX player in Setup before configuring a VPMU screen.")
                displays[key] = vpmu_display.vpx_display(player_exe, screen)
            return displays[key]

        # Every platform's backglass is placed. Only SPIKE 2 has the Stern LCD files.
        if platform and platform != "spike2":
            display = display_for(backglass_screen) if backglass_screen is not None else None
            return vpmu_display.backglass_plan(table, layout, monitors, display)
        rom = vpmu.table_set(table, game.title, game.imported_set)
        if platforms.machine(rom.name).get("platform") != "spike2":
            display = display_for(backglass_screen) if backglass_screen is not None else None
            return vpmu_display.backglass_plan(table, layout, monitors, display)
        lcd = cabinet.resolve(layout, monitors, require_backglass=False).get("lcd")
        display = display_for(lcd) if lcd else None
        backglass_display = display_for(backglass_screen) if backglass_screen is not None else None
        return (*vpmu_display.plan(table, rom.name, layout, monitors, display,
                                   backglass_screen=backglass_screen,
                                   backglass_display=backglass_display),
                *vpmu_display.backglass_res_plan(table, layout, monitors))

    def _play(self, game, progress, arguments, vr, display_changes=None):
        vr = self.setup.vr_wanted() if vr is None else vr
        exe = self.setup.vpx_executable()
        if not exe:
            raise ValueError(f"Choose {vpx.PLAYER_REQUIREMENT} in Setup.")
        vpmu_install.require_complete(self.setup.data, exe)
        arguments = standalone.arguments(self.setup.data, exe, arguments)
        args = vpx.split_vpx_arguments(arguments)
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
            if not platforms.external(rom.name) or dof_overlay.follows(rom.name):
                self.prepare_dof(Path(temporary), exe, arguments, rom, home / "roms" / (rom.name + ".zip"),
                                 game=game)
            staged_ini = Path(temporary) / "VPinballX.ini"
            before_settings = vpx.vpx_ini_values(staged_ini)
            with subprocess.Popen([*command, "-play", str(table)], cwd=exe.parent) as process:
                progress("Playing in Visual Pinball X with VPMU", True)
                result = process.wait()
            try:
                vpmu.save_launch_settings(ini, staged_ini, before_settings)
            except (OSError, ValueError):
                self.setup.log.warning("Could not save VPX settings changed during play", exc_info=True)
        if not result:
            try:
                self.record_played(game)
            except OSError:
                self.setup.log.exception("Could not save the last played date")
        return result

    def profiles(self):
        profiles = self.setup.settings.get("display_profiles")
        if not isinstance(profiles, dict):
            return {}
        return {name: cabinet.current_choices(layout) for name, layout in profiles.items()
                if isinstance(name, str) and isinstance(layout, dict)}

    def save_layout(self, layout, monitors, profile=None):
        if cabinet.LCD_RECT in layout:
            layout = {**layout, cabinet.LCD_RECT: cabinet.lcd_rectangle(layout[cabinet.LCD_RECT])}
        if cabinet.EMBED_RECT in layout:
            layout = {**layout, cabinet.EMBED_RECT: cabinet.lcd_rectangle(layout[cabinet.EMBED_RECT])}
        cabinet.resolve(layout, monitors)
        previous = self.setup.settings
        candidate = {key: value for key, value in previous.items() if key != "lcd_monitor"}
        candidate["cabinet_layout"] = layout
        if profile:
            candidate["display_profiles"] = {**self.profiles(), profile: layout}
            candidate["display_profile"] = profile
        self.setup.settings = candidate
        try:
            self.setup.save()
        except OSError:
            self.setup.settings = previous
            raise

    def vpx_arguments(self):
        """Read the saved custom argument line, defaulting to empty for non-string settings."""
        arguments = self.setup.settings.get("vpx_arguments", "")
        return arguments if isinstance(arguments, str) else ""

    def save_preferences(self, vpx_arguments, *, preserve_play_history=True):
        vpx.split_vpx_arguments(vpx_arguments)
        previous = self.setup.settings
        self.setup.settings = {**previous, "vpx_arguments": vpx_arguments}
        try:
            self.setup.save(preserve_play_history=preserve_play_history)
        except OSError:
            self.setup.settings = previous
            raise

    def restore(self, data):
        previous = self.setup.settings.copy()
        preferences = data["preferences"]
        portable = support.backup(previous)["preferences"]
        self.setup.settings = {**{key: value for key, value in previous.items() if key not in portable},
                               **preferences}
        try:
            self.save_preferences(self.vpx_arguments(), preserve_play_history=False)
        except OSError:
            self.setup.settings = previous
            raise
