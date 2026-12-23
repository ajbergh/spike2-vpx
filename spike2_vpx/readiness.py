"""Local VPMU setup and library evidence. Launch still verifies the actual table and ROM."""

from dataclasses import dataclass
from pathlib import Path

from spike2_vpx import collection, platforms, standalone, vpmu, vpmu_install


FILTERS = ("All listings", "VPMU playback", "ROM builder only", "Installed ROMs", "Paired VPMU sets", "Missing requirements")


@dataclass(frozen=True)
class Profile:
    problem: str = ""
    missing: frozenset = frozenset()

    def issue(self, key, table="", present=Path.is_file):
        if self.problem:
            return self.problem
        loader = platforms.loader(key)
        if loader in self.missing and not (table and present(Path(table).parent / loader)):
            return f"Provide {loader} in the VPX scripts folder or beside the table."
        return ""


def inspect_profile(data, exe, args):
    try:
        vpmu_install.require_complete(data, exe)
        _, prefs = vpmu.installation(exe, args, data=data)
        loaders = {platforms.loader(key) for key in platforms.data()[1].get("sets", {})} - {""}
        return Profile(missing=frozenset(name for name in loaders
                       if not standalone.system_script(exe, prefs, name).is_file()))
    except (ValueError, OSError) as exc:
        return Profile(str(exc))


class Library:
    """Snapshot once per library reload. Filtering never probes drives or runs a builder."""

    def __init__(self, games, settings, profile, present, cached_sets=None, installed=()):
        self.profile = profile
        self.sets = {}
        self.issues = {}
        self.images = set()
        self.paired = set()
        self.playable = set()
        keys = {game: cached_sets[game] if cached_sets is not None and game in cached_sets
                else collection.cached(game, settings) for game in games}
        installed = [game for game in installed if present(game.image)]
        self.installed = {game.imported_set for game in installed}
        # Installed sets that no library entry covers yet.
        paired_sets = set(keys.values())
        # A card whose set is not known yet (no cached build) covers its title.
        cards = {game.title for game, key in keys.items() if not key and present(game.image)}
        self.unpaired = [game for game in installed
                         if game.imported_set not in paired_sets and game.title not in cards]
        keys.update((game, game.imported_set) for game in self.unpaired)
        for game, key in keys.items():
            self.sets[game] = key
            self.issues[game] = profile.issue(key, game.vpmu_table, present)
            image = present(game.image)
            paired = game.vpmu_table and present(game.vpmu_table)
            if not key or not image:
                continue
            self.images.add(key)
            if paired:
                self.paired.add(key)
                if not self.issues[game]:
                    self.playable.add(key)

    def action(self, key):
        if key in self.playable:
            return "Paired · Play in Games to verify the table and ROM."
        if issue := self.profile.issue(key):
            return issue
        if key not in self.images:
            return "Add a matching ROM or prepare the source files."
        return "Choose a matching VPMU table in Add table."

    def matches(self, row, choice):
        if choice == "All listings":
            return True
        if row.source != "VPMU":
            return False
        if platforms.machine(row.rom).get("platform") == "spike1":
            return choice == "ROM builder only"
        return (choice == "VPMU playback"
                or choice == "Installed ROMs" and row.rom in self.installed
                or choice == "Paired VPMU sets" and row.rom in self.paired
                or choice == "Missing requirements" and row.rom not in self.playable)
