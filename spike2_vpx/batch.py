"""One library operation at a time. Pause and cancel only between complete entries."""

from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path

from spike2_vpx import add_table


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
    else:
        game, _ = player.prepare_image(path, progress=progress)
    key = game.imported_set
    existing = add_table.existing_pairing(player, game)
    if existing:
        if existing.imported_set != game.imported_set:
            raise ValueError("The saved image now identifies a different ROM. Review it in Games.")
        return f"Verified {key} · existing pairing kept"
    # Batch imports never retire an older card, even for the same title.
    player.save(game)
    return f"Prepared {key} · saved in Games."


@dataclass
class Entry:
    source: Path
    status: str = "Pending"
    detail: str = ""
    complete: bool = False

    def perform(self, player, progress):
        self.detail = prepare(player, self.source, progress)
        self.status = "Prepared"
        self.complete = True

    def failed(self, error):
        self.detail = str(error)
        message = self.detail.lower()
        if any(word in message for word in ("different set", "does not match", "but the image", "wrong rom",
                                            "requires the", "different rom", "this rom does not have",
                                            "this table requests", "mismatch")):
            self.status = "Mismatch"
        elif any(word in message for word in ("unsupported", "no vpmu set", "no matching", "no supported",
                                              "no pinmame", "vpmu only runs tables")):
            self.status = "Unsupported"
        else:
            self.status = "Needs attention"


class Queue:
    def __init__(self):
        self.pending = deque()
        self.paused = False

    def start(self, rows):
        if self.pending:
            raise ValueError("Resume or cancel the current queue first.")
        self.paused = False
        self.pending.extend(row for row in rows if not row.complete)

    def next(self):
        if self.pending and not self.paused:
            return self.pending.popleft()

    def cancel(self):
        self.pending.clear()
        self.paused = False
