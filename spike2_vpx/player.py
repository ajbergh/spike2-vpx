"""Manage the desktop player's images, prepared tables, library, and launch sessions."""

from dataclasses import asdict, dataclass, replace
from base64 import b64encode
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory, TemporaryFile
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4
from xml.etree.ElementTree import ParseError, iterparse
from zipfile import BadZipFile, ZipFile

from spike2_vpx_setup import APP, DISTRO, RIG, distro_registration

# The setup module loads the VPX kit from the same location as the console launcher.
import padisplay
import padlaunch
import cardcopy
from inspect_vpx_card import imported_image_name
import padvpx
import play_spike2
import vpxsetup
from spike2_vpx import cabinet, runtime, sessions, storage, support

# Starts each launch's lines in setup.log; support reports find launches by it.
LAUNCH, BEGINS = "Launch", "begins"
STERN_IMAGES = "https://www.sternpinball.com/support/sd-cards/"
BACKGLASS_ART = APP / "assets" / "backglasses"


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

    @property
    def name(self):
        parts = self.title.replace("_", " ").split()
        acronyms = {"le", "se", "tmnt", "jp", "aiq"}
        return " ".join(word.upper() if word in acronyms else word.title() for word in parts)


@dataclass(frozen=True)
class SupportedTable:
    game: str
    table: str
    author: str
    url: str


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
    optional = {k: row[k] for k in ("table", "image_version", "table_release", "artwork", "last_played")
                if isinstance(row.get(k), str)}
    return Game(row["title"], row["image"], **optional, favorite=row.get("favorite") is True)


def supported_tables():
    """List actual bundled patch maps with the VPX release each map targets."""
    rows = set()
    for mapping in padvpx.maps().values():
        metadata = mapping["table"]
        if not mapping["listed"] or not metadata.get("name"):
            continue
        source = metadata.get("url") or ""
        link = urlsplit(source)
        url = source if link.scheme == "https" and link.hostname else ""
        rows.add(SupportedTable(Game(mapping["game"], "").name, metadata["name"],
                                metadata.get("by") or "", url))
    return sorted(rows, key=lambda row: (row.game.casefold(), row.table.casefold(), row.url))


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
        self.log_path = setup.log_path.with_name("player.log")
        self.audio_path = setup.data / "audio.json"

    def library(self):
        rows = self.setup.settings.get("games")
        if not isinstance(rows, list):
            return []
        return [game for row in rows if (game := game_from_row(row))]

    def save(self, game):
        games = [row for row in self.library()
                 if (row.title, Path(row.image)) != (game.title, Path(game.image))]
        self.setup.settings["games"] = [asdict(game), *(asdict(row) for row in games)]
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
                if stored and (stored.title, stored.image, stored.table) == (game.title, game.image, game.table):
                    row["last_played"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    return True
            return False

        self.setup.update_settings(mark_played)

    def table_release(self, game):
        if game.table_release:
            return game.table_release
        if not game.table:
            return ""
        table = Path(game.table)
        matches = [m["table"].get("name") for m in padvpx.maps().values()
                   if m["game"].casefold() == game.title and m["output"]
                   and m["output"].casefold() == table.name.casefold() and m["table"].get("name")]
        return matches[0] if len(set(matches)) == 1 else table.stem

    def remove(self, game):
        self.setup.settings["games"] = [asdict(row) for row in self.library() if row != game]
        self.setup.save()

    def relink_image(self, previous, image):
        if image.title != previous.title:
            raise ValueError(f"Choose an SD-card image for {previous.name}.")
        game = replace(previous, image=image.image, image_version=image.image_version)
        games = [row for row in self.library() if row != previous and
                 (row.title, Path(row.image)) != (game.title, Path(game.image))]
        self.setup.settings["games"] = [asdict(game), *(asdict(row) for row in games)]
        self.setup.save()
        return game

    def managed_card(self, game):
        """Recognize compact imports in the app's Windows or WSL import directories."""
        path = Path(game.image)
        if not re.fullmatch(re.escape(game.title[:200]) + r"-[0-9a-f]{32}\.raw", path.name):
            return None
        windows = PureWindowsPath(game.image)
        wsl = (windows.drive.casefold() in (rf"\\wsl.localhost\{DISTRO}".casefold(), rf"\\wsl$\{DISTRO}".casefold())
               and len(windows.parts) == 8
               and windows.parts[1] == "home"
               and windows.parts[3:-1] == (".local", "share", "spike2-vpx", "images"))
        try:
            if wsl:
                folder = path.parent
            else:
                cache = next((root for root in storage.cache_folders(APP) if path.parent == root / "imports"), None)
                if cache is None:
                    return None
                folder = cache.resolve(strict=True) / "imports"
            if not path.is_symlink() and path.is_file() and path.resolve(strict=True) == folder / path.name:
                return path
        except OSError:
            pass
        return None

    def install_image(self, image, previous=None):
        """Save an image, then retire a superseded compact import if it is no longer used."""
        library = self.library()
        managed = self.managed_card(image)
        matches = [game for game in library if game.title == image.title]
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

    def retire_card(self, game):
        try:
            old = self.managed_card(game)
            if old is None:
                return False
            resolved = old.resolve()
            if any(Path(row.image).resolve() == resolved for row in self.library()):
                return False
            if any(sessions.records(self.setup, game.title)):
                return False
            old.unlink()
        except (OSError, RuntimeError):
            self.setup.log.warning("Could not remove superseded card image %s", game.image, exc_info=True)
            return False
        self.setup.log.info("Removed superseded %s %s import at %s", game.title, game.image_version, old)
        return True

    def inspect_image(self, path):
        image = file_of_type(path, ".raw")
        paths = padlaunch.padpath.to_wsl_many([str(RIG), str(image)], DISTRO)
        script = paths[0] + "/inspect_vpx_card.py"
        out = self.setup.wsl("python3", "-B", script, paths[1], timeout=150)
        if out.returncode:
            try:
                error = json.loads(out.stdout)["error"]
            except (ValueError, TypeError, KeyError):
                error = runtime._why(out)
            raise ValueError(error)
        return Game(json.loads(out.stdout)["title"], str(image), image_version=image_version(image.name))

    def import_archive(self, path, expected=None, *, progress=None):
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
                if isinstance(cached, dict) and cached.get("signature") == signature:
                    game = game_from_row(cached.get("game"))
                    if game and Path(game.image).is_file():
                        self.check_image_title(game, expected)
                        return game
                with archive.open(member) as data:
                    if padlaunch.cache_on():
                        game = self.import_local_card(data, member.file_size, expected, progress=progress)
                    else:
                        game = self.extract_card(data, member.file_size, expected, progress=progress)
        except (BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise ValueError(f"Unable to extract this ZIP. Download it again or extract the .raw manually. {exc}") from exc
        game = replace(game, image_version=image_version(Path(member.filename).name) or image_version(source.name))
        imports[key] = {"signature": signature, "game": asdict(game)}
        self.setup.settings["zip_imports"] = imports
        self.setup.save()
        return game

    @staticmethod
    def copy_card(data, out, size, message, progress, *, sparse=False):
        if not progress and not sparse:
            shutil.copyfileobj(data, out, length=1024 * 1024)
            return
        chunk = 128 * 1024 if sparse else 1024 * 1024
        zero = bytes(chunk) if sparse else None
        done = 0
        if progress:
            progress(message, 0, size)
        next_update = monotonic() + 0.25
        while block := data.read(chunk):
            if zero is not None and block == zero[:len(block)]:
                out.seek(len(block), os.SEEK_CUR)
            else:
                out.write(block)
            done += len(block)
            now = monotonic()
            if progress and (done == size or now >= next_update):
                progress(message, done, size)
                next_update = now + 0.25
        if sparse:
            if done != size:
                raise ValueError("The ZIP image transfer stopped before it was complete.")
            out.truncate(size)

    def extract_card(self, data, size, expected, *, progress=None):
        directory = self.setup.data / "images"
        directory.mkdir(parents=True, exist_ok=True)
        if size > shutil.disk_usage(directory).free:
            raise ValueError(f"Free up space on {directory.anchor} to extract this image "
                             f"({size / 1024**3:.1f} GiB required).")
        with TemporaryDirectory(dir=directory) as stage:
            extracted = Path(stage) / "card.raw"
            with extracted.open("wb") as out:
                self.copy_card(data, out, size, "Extracting the SD-card image…", progress)
            if progress:
                progress("Verifying the SD-card image…")
            game = self.inspect_image(extracted)
            self.check_image_title(game, expected)
            destination = directory / (uuid4().hex + ".raw")
            extracted.replace(destination)
        return replace(game, image=str(destination))

    def import_local_card(self, data, size, expected, *, progress=None):
        cache = storage.cache_folder(APP)
        if cache is not None:
            return self.import_windows_card(data, size, expected, cache / "imports", progress=progress)
        # The Windows process already has access to the ZIP, including on an SMB share.
        # WSL only receives bytes, so it does not need the share mounted or credentials.
        rig = padlaunch.padpath.to_wsl(str(RIG), DISTRO)
        registration = distro_registration()
        runtime_dir = registration[0] if registration else self.setup.runtime_dir
        # Leave the same host-drive margin as the runtime cache. WSL's virtual disk
        # can report free space even when its backing drive is almost full.
        budget = max(0, shutil.disk_usage(runtime_dir.anchor).free - 4 * 1024**3)
        command = padlaunch.wsl_head(DISTRO) + ["-e", "python3", "-B", rig + "/import_vpx_card.py",
                                                str(size), str(budget), expected.title if expected else "-"]
        with TemporaryFile() as output:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, WSL_UTF8="1"),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
                try:
                    with child.stdin as stream:
                        self.copy_card(data, stream, size, "Copying the SD-card image to local storage…", progress)
                        # ZIP CRC checking finishes at EOF. Only publish after that succeeds.
                        stream.write(b"\x01")
                    if progress:
                        progress("Verifying and compacting the local image…")
                except BrokenPipeError:
                    pass  # The importer stopped reading and reports the reason below.
            output.seek(0)
            reply = runtime._text(output.read()).strip()
        try:
            result = json.loads(reply.splitlines()[-1])
        except (IndexError, ValueError) as exc:
            raise ValueError(reply or "The SPIKE 2 runtime did not finish importing the image.") from exc
        if child.returncode:
            raise ValueError(result["error"])
        game = Game(result["title"], result.get("image", ""))
        self.check_image_title(game, expected)
        return game

    def import_windows_card(self, data, size, expected, directory, *, progress=None):
        directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory) as stage:
            extracted = Path(stage) / "card.raw"
            with extracted.open("w+b") as out:
                try:
                    storage.set_sparse(out)
                except OSError as exc:
                    raise ValueError(f"Could not create a sparse file in {directory}. "
                                     f"Use a cache folder on a drive that supports sparse files. {exc}") from exc
                self.copy_card(data, out, size, "Copying the SD-card image to the selected cache…", progress,
                               sparse=True)
                out.flush()
                if progress:
                    progress("Verifying and compacting the local image…")
                game = self.inspect_image(extracted)
                self.check_image_title(game, expected)
                storage.set_sparse(out, unused=cardcopy.unused_ranges(extracted))
                os.fsync(out.fileno())
            destination = directory / imported_image_name(game.title)
            extracted.replace(destination)
        return replace(game, image=str(destination))

    @staticmethod
    def check_image_title(game, expected):
        if expected and game.title != expected.title:
            raise ValueError(f"This image is for {game.name}. Choose an image for {expected.name}.")

    def prepare_image(self, path, expected=None, *, progress=None):
        if Path(path).suffix.casefold() == ".zip":
            return self.import_archive(path, expected, progress=progress), "The verified local image is ready."
        game = self.inspect_image(path)
        self.check_image_title(game, expected)
        if not padlaunch.cache_on():
            return game, "Read directly from the source image."
        if progress:
            progress("Checking space for the SD-card cache…")
        launch = padlaunch.Launch(game.title, game.image, dist=DISTRO, prepared=True)
        info = launch.cache_check()
        return game, padlaunch.space_words(info or {})[1] + "."

    def layout(self, monitors):
        return cabinet.saved_layout(self.setup.settings, monitors)

    def preflight(self, game):
        if not Path(game.image).is_file():
            raise ValueError("The SD-card image was moved or is missing. Use Import image to locate it again.")
        if not game.table or not Path(game.table).is_file():
            raise ValueError("The VPX table was moved or is missing. Use Choose table to locate it again.")
        monitors = padisplay.monitors()
        roles = cabinet.resolve(self.layout(monitors), monitors)
        return cabinet.backglass_warnings(game.table, roles)

    def attach_backglass(self, game, path):
        table = file_of_type(game.table, ".vpx")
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
        table = file_of_type(game.table, ".vpx")
        image = file_of_type(game.image, ".raw")
        if self.inspect_image(image).title != game.title:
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
                  "rem WSL may stay running after VPX closes. Leave it running between games.\n"
                  f"rem When done playing, run wsl --terminate {DISTRO} in PowerShell to free WSL memory.\n"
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

    def compatible(self, game, table, script):
        title = play_spike2.read_title(table, script)
        mapping = padlaunch.table_map(title)
        if not mapping or padlaunch.game_for(title).casefold() != game.title:
            raise ValueError(f"This table is prepared for {title}. Choose a table for {game.name}.")
        padvpx.require_script_release(script, mapping)
        if ("padspike2.vbs" in script.casefold()
                and not (table.parent / "PADSPIKE2.vbs").is_file()):
            raise ValueError("PADSPIKE2.vbs is missing beside this table. Choose the original VPX file to prepare a new copy.")

    def prepare_table(self, game, path, progress):
        """Validate a prepared table or publish a patched copy for the selected card."""
        table = file_of_type(path, ".vpx")
        script = play_spike2.embedded_script(table)
        if play_spike2.patched_script(script):
            self.compatible(game, table, script)
            pairing = replace(game, table=str(table), table_release="")
            return replace(pairing, table_release=self.table_release(pairing))
        matches = [(title, info) for title, info in padvpx.fitting(str(table), script)
                   if info["game"].casefold() == game.title]
        if not matches:
            raise ValueError(f"No patch map matches this table and {game.name}. Choose a compatible VPX file.")
        title, info = padvpx.choose(matches, title=game.title)
        if not info["output"]:
            raise ValueError("This table map does not name a prepared output file.")
        progress(f"Creating a playable copy for {game.name}…", False)
        with TemporaryDirectory(prefix=".spike2-vpx-", dir=table.parent) as stage:
            stage = Path(stage)
            with self.log_path.open("ab") as log:
                if padvpx.patch(str(table), outdir=str(stage), title=title, log=log,
                                configure_cabinet=False):
                    raise RuntimeError("Table conversion failed. See the player log for details.")
            prepared = stage / info["output"]
            helper = stage / "PADSPIKE2.vbs"
            if not helper.exists():
                shutil.copyfile(RIG / "vpx" / helper.name, helper)
            self.compatible(game, prepared, play_spike2.embedded_script(prepared))

            for suffix in (".ini", ".pov", ".res"):
                source = table.with_suffix(suffix)
                if source.is_file():
                    shutil.copy2(source, prepared.with_suffix(suffix))

            companions = [file for file in stage.iterdir()
                          if file.name.startswith(prepared.stem + ".") and file != prepared]
            suffixes = [file.name[len(prepared.stem):] for file in companions]
            target = table.with_name(prepared.name)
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
                    file.rename(destination)
                    published.append(destination)
                helper.replace(table.parent / helper.name)
                prepared.rename(target)
            except OSError:
                for file in published:
                    file.unlink(missing_ok=True)
                raise
        if target.with_suffix(".directb2s").is_file():
            padvpx.cabinet_res(str(target))
        return replace(game, table=str(target),
                       table_release=info["table"].get("name") or prepared.stem)

    def play(self, game, progress, timeout=180, *, cache_update=None, activity=None, vpx_arguments=None):
        if vpx_arguments is None:
            vpx_arguments = self.vpx_arguments()
        begun = monotonic()
        shown = None
        played = False

        def step(message):
            nonlocal shown
            if message != shown:
                shown = message
                self.setup.log.info("%s step at %.1f s: %s", LAUNCH, monotonic() - begun, message)

        def logged_progress(message, playing):
            nonlocal played
            played = played or playing
            step(message)
            progress(message, playing)

        def ended(how):
            before = "" if played else ", before play began"
            self.setup.log.info("%s ended at %.1f s%s: %s", LAUNCH, monotonic() - begun, before, how)

        def logged_activity(message, *more):
            step(message)
            activity(message, *more)

        self.setup.log.info("%s %s: %s, table %s, SD card %s", LAUNCH, BEGINS, game.title, Path(game.table).name,
                            game.image_version or "of unknown version")
        try:
            with ExitStack() as cleanup:
                result = self._play(cleanup, game, logged_progress, timeout, cache_update,
                                    activity and logged_activity, vpx_arguments)
        except BaseException as exc:
            ended(exc or type(exc).__name__)
            raise
        ended(f"VPX exit code {result}")
        return result

    def _play(self, cleanup, game, progress, timeout, cache_update, activity, vpx_arguments):
        vr = self.setup.vr_wanted()
        if self.setup.check_vpx().state != "Ready":
            raise ValueError("Choose a compatible Visual Pinball X folder in Setup.")
        native_lcd = self.setup.native_lcd_wanted()
        if vr:
            runtime, why = self.setup.vr_status()
            if not runtime:
                raise ValueError(f"Enable VR is on, but VR is unavailable. {why} "
                                 "Turn off Enable VR to play on the desktop.")
        exe = self.setup.vpx_executable(vr=vr)
        self.setup.log.info("%s with %s %s, VR %s, native LCD %s, VPX arguments: %s", LAUNCH, exe.name,
                            vpxsetup.dotted(vpxsetup.vpx_file_version(exe)) or "of unknown version",
                            "on" if vr else "off", "on" if native_lcd else "off", vpx_arguments or "none")
        if native_lcd:
            play_spike2.require_native_lcd(exe, vr)
        progress("Checking files", False)
        overlap = play_spike2.check_controller()
        if self.inspect_image(game.image).title != game.title:
            raise ValueError("The image now contains a different title. Select the image again.")
        table = file_of_type(game.table, ".vpx")
        script = play_spike2.embedded_script(table)
        self.compatible(game, table, script)
        title = play_spike2.read_title(table, script)
        if native_lcd:
            progress("Preparing the native LCD table", False)
        table, lines = play_spike2.prepare_launch_table(cleanup, table, script, title, vr, native_lcd,
                                                       cache_dir=play_spike2.native_table_cache(self.setup.data))
        for line in lines:
            self.setup.log.info("%s", line)
        monitors = padisplay.monitors()
        layout = self.layout(monitors)
        roles = cabinet.resolve(layout, monitors)
        disable_b2s = layout.get("backglass") == cabinet.DISABLED_B2S
        self.setup.log.info("%s on %s", LAUNCH, cabinet.describe(layout, roles, monitors))
        sessions.check_available(self.setup, game.title)
        board = self.setup.data / "rig-board"
        if self.setup.settings.get("cabinet_layout") is not None:
            cabinet.apply(board, roles, monitors, None if disable_b2s else table,
                          lcd_rect=layout.get(cabinet.LCD_RECT))
        else:
            cabinet.apply_lcd(board, roles.get("lcd"), monitors)
        progress("Starting Stern", False)
        launch = padlaunch.Launch(title, game.image, dist=DISTRO, minutes=0, prepared=True,
                                  audio_control=str(self.audio_path), cache_update=cache_update, activity=activity)
        started = False

        def report(message, playing):
            nonlocal started
            started = started or playing
            progress(message, playing)

        result = play_spike2.play(launch, exe.resolve(), table, timeout, progress=report, overlap=overlap,
                                  disable_b2s=disable_b2s, vr=vr, native_lcd=native_lcd,
                                  vpx_arguments=vpx_arguments)
        if started:
            try:
                self.record_played(game)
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

    def save_preferences(self, volume, cache, vpx_arguments=None, *, preserve_play_history=True):
        if vpx_arguments is not None:
            play_spike2.split_vpx_arguments(vpx_arguments)
        support.atomic_write(self.audio_path, json.dumps({"gain": volume / 100, "muted": volume == 0}).encode("utf-8"))
        padlaunch.set_cache_on(cache)
        self.setup.settings["volume"] = volume
        if vpx_arguments is not None:
            self.setup.settings["vpx_arguments"] = vpx_arguments
        self.setup.save(preserve_play_history=preserve_play_history)

    def restore(self, data):
        previous = self.setup.settings.copy()
        old_audio = self.audio_path.read_bytes() if self.audio_path.exists() else None
        old_cache = padlaunch.cache_on()
        preferences = data["preferences"]
        portable = support.backup(previous, old_cache)["preferences"]
        self.setup.settings = {**{key: value for key, value in previous.items() if key not in portable},
                               **preferences}
        try:
            self.save_preferences(preferences.get("volume", 100), data["card_cache"], preserve_play_history=False)
        except OSError:
            self.setup.settings = previous
            try:
                if old_audio is None:
                    self.audio_path.unlink(missing_ok=True)
                else:
                    support.atomic_write(self.audio_path, old_audio)
                padlaunch.set_cache_on(old_cache)
            except OSError:
                self.setup.log.exception("Could not restore preferences after a failed backup import")
            raise
