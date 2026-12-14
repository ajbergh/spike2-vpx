"""One library operation at a time. Pause and cancel only between complete entries."""

from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path

from spike2_vpx import add_table, shared_rom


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


def prepare(player, path, progress):
    def report(message, _playing):
        progress(message)

    if path.name.lower().endswith(".sdcard.raw.zip"):
        game = player.prepare_download(path, report)
        key = game.imported_set
    else:
        game, _ = player.prepare_image(path, progress=progress)
        key = player.prepare_vpmu_rom(game, player.setup.data / "vpmu/pinmame", report).name
    existing = add_table.existing_pairing(player, game)
    if existing:
        if existing.imported_set != game.imported_set:
            raise ValueError("The saved image now identifies a different ROM. Review it in Games.")
        return f"Verified {key} · existing pairing kept"
    # Batch imports never retire an older card, even for the same title.
    player.save(game)
    _, note = shared_rom.automatic(player, game, progress)
    return f"Prepared {key} · saved in Games. {note}".strip()


@dataclass
class Entry:
    source: Path
    game: object = None
    status: str = "Pending"
    detail: str = ""
    plan: add_table.Review | None = None
    complete: bool = False

    def perform(self, player, operation, progress):
        if operation in ("Share ROMs", "Restore cards", "Clean up"):
            self.plan = None
            if operation == "Share ROMs":
                self.game = shared_rom.migrate(player, self.game, progress)
                self.detail = f"Verified {self.game.imported_set} · original retained at {self.game.source_card}"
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
