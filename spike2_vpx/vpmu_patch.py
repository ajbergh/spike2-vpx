"""Run stenou/vpmu-patcher with its own PAD modules and publish a verified copy."""

from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

from spike2_vpx import platforms, vpmu

PATCHER = Path(__file__).resolve().parents[1] / "vpmu-patcher"
# Upstream changes sys.path and monkey-patches vpxshadow. Keep that out of the player.
WORKER = """
import sys
sys.path.insert(0, sys.argv.pop(1))
from vpmu_patcher import __version__, cli
print("vpmu-patcher", __version__)
sys.exit(cli.main())
"""


def invoke(*args):
    folder = Path(os.environ.get("SPIKE2_VPMU_PATCHER", PATCHER)).resolve()
    if not (folder / "vpmu_patcher" / "cli.py").is_file():
        raise ValueError("Missing vpmu-patcher. Run python tools/vpmu/stage_patcher.py or reinstall.")
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", WORKER, folder, *args],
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


def check_source(path):
    import play_spike2

    path = Path(path).resolve(strict=True)
    if path.suffix.lower() != ".vpx":
        raise ValueError("Select an original VPX table.")
    sidecar = path.with_suffix(".vbs")
    script = (sidecar.read_text(encoding="utf-8-sig", errors="replace") if sidecar.is_file()
              else play_spike2.embedded_script(path))
    if vpmu.script_set(script):
        raise ValueError("This looks like a VPMU table. Use Choose table to pair it directly.")
    if play_spike2.patched_script(script) or "==== pad:" in script.lower():
        raise ValueError("Already patched by PAD. Select the original unmodified VPX table.")
    return path


def convert(player, game, source, progress, mapping=None):
    if platforms.external(game.imported_set):
        raise ValueError("Choose a ready-made VPMU table for this set.")
    source = check_source(source)
    root = player.setup.data / "vpmu"
    home = root / "pinmame"
    rom = player.prepare_vpmu_rom(game, home, progress)
    args = ["--rom", home / "roms" / (rom.name + ".zip")]
    if mapping:
        if not Path(mapping).name.lower().endswith(".shadow.json"):
            raise ValueError("Choose a trusted PAD .shadow.json map.")
        args.extend(["--map", mapping, "--set", rom.name])
    # Automatic mode keeps the set named by upstream. Never relabel another game's map.
    progress("Running vpmu-patcher", False)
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
