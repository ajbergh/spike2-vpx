"""One library operation at a time. Pause and cancel only between complete entries."""

from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path

from spike2_vpx import add_table, shared_rom, storage, vpmu


def sources(paths):
    """Discover cards and ZIPs without traversing directory links or junctions."""
    found, errors = set(), []

    def linked(path):
        return path.is_symlink() or path.is_junction()

    def add(path):
        if path.suffix.lower() in (".raw", ".zip") and not linked(path) and path.is_file():
            found.add(path)

    for source in paths:
        path = Path(source)
        if linked(path):
            continue
        if not path.is_dir():
            add(path)
            continue
        for folder, dirs, names in os.walk(path, onerror=lambda exc: errors.append(str(exc))):
            parent = Path(folder)
            dirs[:] = [d for d in dirs if not d.startswith(".") and not linked(parent / d)]
            for name in names:
                add(parent / name)
    return sorted(found), errors


def legacy_cards(player):
    """Find existing pairings, direct table registrations and local cache files."""
    settings = player.setup.settings
    games = player.library()
    known = {Path(g.source_card) for g in games if g.source_card}
    ignored = settings.get("keep_raw_cards", [])
    if isinstance(ignored, list):
        known.update(Path(p) for p in ignored if isinstance(p, str))
    found = []

    def include(path, game=None):
        if path in known or path.suffix.lower() != ".raw" or not path.is_absolute():
            return
        try:
            if not path.is_file() or path.is_symlink():
                return
        except (OSError, ValueError):
            return
        known.add(path)
        details = [str(path)]
        if game:
            details.extend(p for p in (game.table, game.vpmu_table) if p)
        found.append(Entry(path, game, "Raw card", "\n".join(details)))

    for game in games:
        if not game.imported_set:
            include(Path(game.image), game)
    folders = [storage.native_image_dir(player.setup.data, settings)]
    try:
        kit = json.loads((player.setup.data / "vpx.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        kit = {}
    if isinstance(kit, dict):
        cards = kit.get("cards")
        if isinstance(cards, dict):
            for path in cards.values():
                if isinstance(path, str):
                    include(Path(path))
        libraries = kit.get("libraries")
        for folder in (kit.get("library"), libraries.get("spike2") if isinstance(libraries, dict) else None):
            if isinstance(folder, str) and Path(folder).is_absolute():
                folders.append(Path(folder))
    for folder in dict.fromkeys(folders):
        try:
            if storage.plain_directory(folder):
                for path in storage.cached_raw_files(folder):
                    include(path)
        except (OSError, RuntimeError, ValueError):
            continue
    return found


def keep_raw(setup, entries):
    def change(settings):
        previous = settings.get("keep_raw_cards", [])
        paths = {p for p in previous if isinstance(p, str)} if isinstance(previous, list) else set()
        paths.update(str(row.source) for row in entries if row.source.suffix.lower() == ".raw")
        settings["keep_raw_cards"] = sorted(paths)
        return True

    setup.update_settings(change)


def prepare(player, path, progress):
    def report(message, _playing):
        progress(message)

    if path.name.lower().endswith(".sdcard.raw.zip"):
        game = player.prepare_download(path, report)
    else:
        game, _ = player.prepare_image(path, progress=progress)
    key = game.imported_set
    existing = add_table.existing_pairing(player, game)
    if existing:
        if existing.imported_set != game.imported_set:
            raise ValueError("The saved image now identifies a different ROM. Review it in Games.")
        if game.native_pack and not existing.native_pack:
            player.install_image(game)
        return f"Verified {key} · existing pairing kept"
    # Batch imports never retire an older card, even for the same title.
    player.save(game)
    return f"Prepared {key} · saved in Games."


@dataclass
class Entry:
    source: Path
    game: object = None
    status: str = "Pending"
    detail: str = ""
    plan: add_table.Review | None = None
    complete: bool = False

    def perform(self, player, operation, progress, *, destination=None, remove_source=False):
        if operation in ("Share ROMs", "Restore cards", "Clean up"):
            self.plan = None
            if operation == "Share ROMs":
                source = self.source if remove_source and self.source.suffix.lower() == ".raw" else None
                before = vpmu.signature(source) if source else None
                if self.game:
                    self.game = shared_rom.migrate(player, self.game, progress, destination=destination)
                else:
                    # Older direct-table registrations may never have been saved in Games.
                    if destination != player.import_home():
                        raise ValueError("The PinMAME folder changed. Review the destination and retry.")
                    prepared, _ = player.prepare_image(self.source, progress=progress)
                    if not prepared.native_pack:
                        raise ValueError("No compatible UnSpike map or runtime. Original card kept.")
                    if Path(prepared.image).parent != destination / "roms":
                        raise ValueError("The PinMAME folder changed. Original card kept.")
                    if existing := add_table.existing_pairing(player, prepared):
                        if Path(existing.source_card) != self.source:
                            raise ValueError("This ROM is already paired with another source. Review Games.")
                    self.game, _ = player.install_image(prepared)
                if source:
                    remove_converted_raw(player, source, self.game, before)
                    self.detail = f"Verified {self.game.image}\nRemoved converted RAW at {source}"
                else:
                    self.detail = f"Verified {self.game.image}\nOriginal retained at {self.game.source_card}"
                self.status = "Shared"
            elif operation == "Restore cards":
                self.game = shared_rom.restore(player, self.game)
                self.detail = "Restored the original card. The ROM ZIP and saves remain available."
                self.status = "Restored"
            else:
                shared_rom.cleanup(player, self.game, progress)
                self.detail = "Removed the verified managed copy. The original ZIP download is unchanged."
                self.status = "Cleaned"
            self.source = Path(self.game.image)
            return
        if operation == "Prepare":
            self.detail = prepare(player, self.source, progress)
            self.status = "Prepared"
            self.complete = True
        elif operation == "Preview":
            self.plan = None
            if not self.game.original_table or not Path(self.game.original_table).is_file():
                raise ValueError("Locate the original VPX in Games before conversion.")
            if self.game.original_table == self.game.table:
                raise ValueError("Choose an original VPX instead of the UnSpike copy.")
            plan = add_table.review(player, self.game.image, self.game.original_table, add_table.CONVERT,
                                    progress, expected_game=self.game.name)
            if plan.existing != self.game:
                raise ValueError("The saved pairing changed. Reopen conversion review.")
            self.plan = plan
            self.status = "Experimental" if "experimental" in plan.report.lower() else "Reviewed"
            self.detail = f"{plan.rom}\n{plan.report}"
        elif operation == "Convert" and self.plan:
            result = add_table.finish(player, self.plan, lambda message, _: progress(message))
            self.detail = f"Saved {result.vpmu_table}\n{self.detail}"
            self.status = "Converted"
            self.complete = True
        else:
            raise ValueError("Preview this entry first.")

    def failed(self, error):
        self.plan = None
        self.detail = str(error)
        if isinstance(error, add_table.MapAvailable):
            self.status = "Needs attention"
            self.detail += "\nUse Games → Convert to review the bundled map individually."
            return
        message = self.detail.lower()
        if any(word in message for word in ("different set", "does not match", "but the image", "wrong rom",
                                            "requires the", "different rom", "this rom does not have",
                                            "this table requests", "mismatch")):
            self.status = "Mismatch"
        elif any(word in message for word in ("unsupported", "no map", "no vpmu set", "no matching",
                                              "no remake", "no supported", "no conversion", "no pinmame",
                                              "vpmu only runs tables")):
            self.status = "Unsupported"
        else:
            self.status = "Needs attention"


def remove_converted_raw(player, source, game, before):
    """Delete a startup-migrated RAW only while it is unchanged and no other game uses it."""
    if not source.exists() and not source.is_symlink():
        return
    if source.is_symlink() or not source.is_file() or vpmu.signature(source) != before:
        raise ValueError("The original RAW changed during migration. Keep it and review the game.")
    resolved = source.resolve()
    for saved in player.library():
        if saved == game:
            continue
        if any(path and Path(path).resolve() == resolved for path in (saved.image, saved.source_card)):
            raise ValueError("Another game still references this RAW. Keep it and review the library.")
    source.unlink()


class Queue:
    def __init__(self):
        self.pending = deque()
        self.paused = False
        self.operation = ""

    def start(self, operation, rows):
        if self.pending:
            raise ValueError("Resume or cancel the current queue first.")
        self.operation = operation
        self.paused = False
        self.pending.extend(row for row in rows if not row.complete and (operation != "Convert" or row.plan))

    def next(self):
        if self.pending and not self.paused:
            return self.pending.popleft()

    def cancel(self):
        self.pending.clear()
        self.paused = False
