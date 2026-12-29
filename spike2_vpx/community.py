"""The machines VPMU supports, listed from its catalog."""

from dataclasses import dataclass

from spike2_vpx import platforms


@dataclass(frozen=True)
class Listing:
    source: str
    title: str
    context: str
    detail: str
    link: str = ""
    platform: str = ""
    rom: str = ""


def platform_listings(folder=None):
    """A listing for each ROM set in the offline VPMU catalog."""
    rows = []
    names, vpmu = platforms.data(platforms.CATALOGS if folder is None else folder)
    for rom, entry in vpmu.get("sets", {}).items():
        key = entry["platform"]
        status = {"spike1": "ROM builder only", "spike2": "SPIKE 2 VPX"}.get(key, "VPX + VPMU")
        if platforms.external(rom) and platforms.loader(rom):
            status += f"  |  Requires {platforms.loader(rom)}"
        repository = str(vpmu.get("repository") or "https://github.com/VPMUnleashed/vpmu").rstrip("/")
        base = f"{repository}/tree/{vpmu['commit']}"
        link = base + ("/src/vpmu-app/rombuild" if key == "spike1" else "#supported-machines")
        rows.append(Listing("VPMU", entry["title"], names[key], f"{rom}  |  {status}", link, names[key], rom))
    return rows


def table_catalog(machines):
    """(id, listing, manufacturer, game, set) for each ROM set, in that order of names."""
    rows = []
    for index, row in enumerate(machines):
        note = "  (ROM building only)" if row.platform == "Stern SPIKE 1" else ""
        rows.append((f"machine:{index}", row, platforms.manufacturer(row.rom), row.title + note, row.rom))
    return sorted(rows, key=lambda item: (item[2], item[3].casefold(), item[4]))
