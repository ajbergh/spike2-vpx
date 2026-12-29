"""Plain-language help: what a chosen file is, and what to do about an error."""

from pathlib import Path
import re
from zipfile import BadZipFile

from spike2_vpx import vpmu
from spike2_vpx.player import image_version

DISCORD = "https://discord.gg/7p3n6wugn"
GUIDE = "https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md"

# (what the message contains, what to tell the player, where the fix is)
_RULES = (
    (r"interrupted", "Finish the VPMU restore before doing anything else.", "setup"),
    (r"PinMAME|Choose (a )?VPX 10\.9|Choose Visual Pinball|Choose a VPX player",
     "Setup is not finished.", "setup"),
    (r"CRC|Unknown or incomplete|Incomplete .*set|Missing or unknown VPMU|stored, unencrypted|"
     r"Unable to extract|Duplicate filenames|Unknown SPIKE 3|SPIKE 3 set needs|SPIKE 3 ROM set needs|"
     r"Name this SPIKE 3|unsafe entry name",
     "This game software is damaged, or is not a version VPMU knows. Download it again, "
     "or choose the original card image.", "software"),
    (r"Import a ZIP containing", "This ZIP does not hold game software.", "software"),
    (r"VPMU table|VPMU-ready|table requires|Selected set",
     "This table does not go with this game. Choose a VPMU table made for it.", "table"),
)


def explain(error):
    """(text for the player, "setup", "software", "table" or "logs")."""
    detail = str(error)
    for pattern, advice, action in _RULES:
        if re.search(pattern, detail, re.IGNORECASE):
            return f"{advice}\n{detail}", action
    return detail, "logs"


def describe(path):
    """Which table the chosen game software needs, as far as a quick look can tell.

    A VPMU ZIP names its set in its file list. A card image is only built later, so
    its file name is all there is to go on. Empty when neither says.
    """
    path = Path(path)
    try:
        if not path.is_file():
            return ""
        if path.suffix.casefold() == ".zip":
            if rom := vpmu.inspect_set(path, allow_card=True, check_data=False):
                return _needs("This is", rom)
        name = path.name.casefold()
        version = image_version(path.name)
        for rom in vpmu.catalog().values():
            if name.startswith(f"{rom.title.casefold()}-") and version and image_version(rom.version) == version:
                return _needs("From its name, this is", rom)
    except (OSError, ValueError, BadZipFile):
        pass  # Checking the files reports what is wrong.
    return ""


def _needs(lead, rom):
    game = rom.title.replace("_", " ").title().replace(" Le", " LE").replace(" Se", " SE")
    version = f" {rom.version}" if rom.version else ""
    return f"{lead} {game}{version}. You need a VPMU table for {rom.name}."
