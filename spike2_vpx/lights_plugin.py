"""Put the cabinet strip plugin (tools/vpmu/lights) where VPX loads plugins from.

VPX only loads it when a launch's private profile enables it, so tables started outside the app
are not affected.
"""

from pathlib import Path

from spike2_vpx import support

SECTION = "Plugin.Spike2Lights"
BUNDLE = Path(__file__).resolve().parents[1] / "plugins/spike2lights"
FILES = ("plugin-spike2lights64.dll", "plugin.cfg")  # the DLL first: VPX finds a plugin by its cfg


def folder(preferences):
    return preferences / "plugins/spike2lights"


def install(preferences):
    """Copy the plugin into the VPX preference folder. False when this build does not include it."""
    if not all((BUNDLE / name).is_file() for name in FILES):
        return False
    target = folder(preferences)
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        data = (BUNDLE / name).read_bytes()
        if not (target / name).is_file() or (target / name).read_bytes() != data:
            support.atomic_write(target / name, data)
    return True


def remove(target):
    """Delete the plugin's own files, and its folder when nothing else is in it."""
    if not target.is_dir() or target.is_symlink() or target.is_junction():
        return
    for name in FILES:
        (target / name).unlink(missing_ok=True)
    if next(target.iterdir(), None) is None:
        target.rmdir()
