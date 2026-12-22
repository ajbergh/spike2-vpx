"""Run stenou/vpmu-patcher with its own PAD modules and publish a verified copy."""

from pathlib import Path
import os
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from spike2_vpx import platforms, vpmu

PATCHER = Path(__file__).resolve().parents[1] / "vpmu-patcher"
VPX_MODULES = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "vpx"
WPC = {"afmr_100": "afm_113b", "ccr_115": "cc_13", "mmr_300": "mm_109",
       "mbr_103": "mb_106", "fh2_11": "fh_905"}
# Upstream changes sys.path and monkey-patches vpxshadow. Keep that out of the player.
WORKER = r"""
import re
import sys
patcher = sys.argv.pop(1)
sys.path.insert(0, sys.argv.pop(1))
from vpxole import VpxOleFile
sys.path.pop(0)
import olefile
# Limit the adapter override to this isolated process.
olefile.OleFileIO = VpxOleFile
sys.path.insert(0, patcher)
from vpmu_patcher import __version__, cli, convert

# Map conversions load spike2.vbs, which declares VPMKeys constants itself.
# Only remove the redundant standalone load and its matching error dialog.
edit = convert.edit_table_part
def edit_keys(head, set_name):
    result = edit(head, set_name)
    redundant = (r'(?im)^[ \t]*ExecuteGlobal[ \t]+GetTextFile\("VPMKeys\.vbs"\)[ \t]*\r?\n'
                 r'[ \t]*If Err Then MsgBox "[^"\r\n]*VPMKeys\.vbs[^"\r\n]*"[ \t]*\r?$')
    if len(re.findall(redundant, result)) == 1:
        print("Using VPMKeys.vbs from spike2.vbs to avoid duplicate key declarations.")
        return re.sub(redundant, "' VPMKeys.vbs comes with spike2.vbs", result)
    return result
convert.edit_table_part = edit_keys

print("vpmu-patcher", __version__)
sys.exit(cli.main())
"""


def invoke(*args):
    folder = Path(os.environ.get("SPIKE2_VPMU_PATCHER", PATCHER)).resolve()
    if not (folder / "vpmu_patcher" / "cli.py").is_file():
        raise ValueError("Missing vpmu-patcher. Run python tools/vpmu/stage_patcher.py or reinstall.")
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", WORKER,
                             folder, VPX_MODULES, *args],
                            capture_output=True, encoding="utf-8", errors="replace",
                            creationflags=vpmu.HIDDEN)
    if result.returncode:
        raise ValueError("vpmu-patcher failed. " + (result.stderr or result.stdout).strip()[-1500:])
    return result.stdout


def verify(path):
    import vpxfile
    table = vpxfile.VpxTable(str(path))
    try:
        if not table.verify():
            raise ValueError(f"Table integrity check failed for {path.name}.")
    finally:
        table.ole.close()


def source_script(path):
    import play_spike2

    sidecar = path.with_suffix(".vbs")
    return (sidecar.read_text(encoding="utf-8-sig", errors="replace") if sidecar.is_file()
            else play_spike2.embedded_script(path))


def bundled_map(path, title):
    """Offer only a single standalone bundled shadow map for this game and script."""
    import padvpx

    script = source_script(path)
    matches = [info for _, info in padvpx.fitting(str(path), script)
               if info["kind"] == "shadow" and info["game"] == title and not info.get("builds_on")]
    if len(matches) != 1:
        return None
    info = matches[0]
    target = info["table"].get("name") or Path(info["map"]).name
    version = re.search(r'(?im)^[ \t]*(?:(?:public|private)\s+)?(?:const\s+)?'
                        r'(?:myVersion|TableVersion)\s*=\s*"([\d.]+)"', script)
    revision = f"Script version {version[1]}. " if version else ""
    return Path(info["map"]), f"{revision}Bundled map target · {target}"


def check_source(path, key=""):
    import play_spike2

    path = Path(path).resolve(strict=True)
    if path.suffix.lower() != ".vpx":
        raise ValueError("Select an original VPX table.")
    script = source_script(path)
    if platforms.external(key):
        names = re.findall(r'(?im)^\s*(?:(?:private|public)\s+)?const\s+cgamename\s*=\s*"(\w+)"', script)
        if (key not in WPC or [name.lower() for name in names] != [WPC[key]]
                or not re.search(r'(?im)^[ \t]*LoadVPM\s+"[^"]*",\s*"WPC\.vbs"', script)):
            raise ValueError(f"Choose a ready-made VPMU table for {key} or a tested original WPC revision.")
    if vpmu.pad_vpmu_set(script) or (re.search(r'(?im)^\s*LoadVPMALT\b', script) and vpmu.script_set(script)):
        raise ValueError("This looks like a VPMU table. Use Choose table to pair it directly.")
    if play_spike2.patched_script(script) or "==== pad:" in script.lower():
        raise ValueError("Already patched by PAD. Select the original unmodified VPX table.")
    return path


def convert(player, game, source, progress, mapping=None, *, preview=False, fades=False, link=False,
            review_script=False):
    source = check_source(source, game.imported_set)
    root = player.setup.data / "vpmu"
    root.mkdir(parents=True, exist_ok=True)
    home = player.rom_home(game)
    rom = player.prepare_vpmu_rom(game, home, progress)
    args = ["--rom", home / "roms" / (rom.name + ".zip")]
    if fades:
        args.append("--modsol")
    if link:
        args.append("--link-dmd")
    if mapping:
        if platforms.external(game.imported_set):
            raise ValueError("Use automatic detection for WPC originals.")
        if not Path(mapping).name.lower().endswith(".shadow.json"):
            raise ValueError("Choose a trusted PAD .shadow.json map.")
        args.extend(["--map", mapping, "--set", rom.name])
    # Automatic mode keeps the set named by upstream. Never relabel another game's map.
    progress("Running vpmu-patcher", False)
    if preview:
        # An explicit --rom alone does not constrain the set named by an automatic map.
        with TemporaryDirectory(dir=root) as folder:
            script = Path(folder) / "review.vbs"
            report = invoke(source, "--dry-run", *args, "--script-out", script)
            if (fades or link) and " -> converting with " in report:
                raise ValueError("This conversion uses a map. Clear lamp fades and DMD linking and review again.")
            if not script.is_file():
                raise ValueError("No script was generated for review.")
            vpmu.table_set(script.with_suffix(".vpx"), game.title, rom.name)
            if platforms.external(game.imported_set):
                report = "! Experimental WPC conversion. Verify gameplay before switching.\n" + report
            if review_script:
                try:
                    text = script.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    text = script.read_text(encoding="cp1252", errors="replace")
                report += "\n\nGenerated script\n" + text
        return rom.name, report
    tables = root / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tables) as folder:
        staged = Path(folder) / "output"
        staged.mkdir()
        output = staged / (source.stem + " (VPMU).vpx")
        report = invoke(source, "-o", output, *args)
        if not output.is_file():
            raise ValueError("No copy generated. " + report.strip()[-500:])
        verify(output)
        vpmu.table_set(output, game.title, rom.name)
        destination = tables / (rom.name + "-" + Path(folder).name)
        # The standalone tool expects a sibling ROM folder. SPIKE supplies PinMAMEPath at launch.
        lines = [line for line in report.splitlines() if not line.strip().startswith("! to play, VPMU needs ")]
        report = "\n".join(lines).replace(str(staged), str(destination))
        (staged / "patcher.log").write_text(f"{report}\nSPIKE 2 VPX PinMAMEPath = {home}\n", encoding="utf-8")
        staged.rename(destination)
    return destination / output.name
