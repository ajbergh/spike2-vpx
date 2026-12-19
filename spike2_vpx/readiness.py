"""Local VPMU setup and library evidence. Launch still verifies the actual table and ROM."""

from dataclasses import dataclass
from pathlib import Path

from spike2_vpx import collection, community, platforms, standalone, vpmu, vpmu_install


FILTERS = ("All listings", "UnSpike maps", "VPMU playback", "Conversion maps",
           "ROM builder only", "Paired VPMU sets", "Missing requirements")
REVIEW = "Review UnSpike conversions"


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
        loaders = {platforms.loader(key) for key in platforms.data()[2].get("sets", {})}
        return Profile(missing=frozenset(name for name in loaders
                       if not standalone.system_script(exe, prefs, name).is_file()))
    except (ValueError, OSError) as exc:
        return Profile(str(exc))


class Library:
    """Snapshot once per library reload. Filtering never probes drives or runs a builder."""

    def __init__(self, machines, games, settings, profile, present, cached_sets=None):
        self.profile = profile
        self.maps = {row.rom for row in machines if row.source == "Patcher" and row.rom}
        self.sets = {}
        self.issues = {}
        self.images = set()
        self.paired = set()
        self.playable = set()
        self.originals = set()
        self.conversions = {}
        for game in games:
            key = (cached_sets[game] if cached_sets is not None and game in cached_sets
                   else collection.cached(game, settings))
            self.sets[game] = key
            self.issues[game] = profile.issue(key, game.vpmu_table, present)
            image = present(game.image)
            paired = game.vpmu_table and present(game.vpmu_table)
            if game.table and not game.uses_vpmu and not paired:
                if not image:
                    reason = "Locate the card"
                elif (not game.original_table or game.original_table == game.table
                      or not present(game.original_table)):
                    reason = "Locate the original VPX"
                elif not key:
                    reason = "Verify ROM in preview"
                elif key not in self.maps:
                    reason = "No bundled map for set"
                else:
                    reason = "Review conversion"
                    self.originals.add(key)
                self.conversions[game] = reason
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
        if key in self.maps and key in self.originals:
            return "Review the saved original in Games → Convert to VPMU."
        return "Choose a matching VPMU table in Add table."

    def matches(self, row, choice):
        if choice == "All listings":
            return True
        if choice == "UnSpike maps":
            return not isinstance(row, community.Listing)
        if not isinstance(row, community.Listing):
            return False
        if choice == "Conversion maps":
            return row.source == "Patcher" and bool(row.rom)
        if row.source != "VPMU":
            return False
        if platforms.machine(row.rom).get("platform") == "spike1":
            return choice == "ROM builder only"
        return (choice == "VPMU playback"
                or choice == "Paired VPMU sets" and row.rom in self.paired
                or choice == "Missing requirements" and row.rom not in self.playable)
