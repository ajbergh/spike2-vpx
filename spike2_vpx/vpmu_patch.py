"""Run stenou/vpmu-patcher with its own PAD modules and publish a verified copy."""

from pathlib import Path
import json
import os
import re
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
if sys.argv[1] == "--s2v-devices":
    import json
    from vpmu_patcher import rom
    devices = rom.read(sys.argv[2])
    print(json.dumps(dict(switches={i: n for i, (n, _) in devices.switches.items()},
                          coils={f"{a},{b}": n for (a,b), n in devices.coils.items()},
                          leds={f"{a},{b}": n for (a,b), (n, _) in devices.leds.items()})))
    sys.exit(0)
if sys.argv[1] == "--s2v-shadow":
    sys.argv.pop(1)
    from vpmu_patcher import convert
    import re
    original = convert.Conversion
    # Upstream translates map keys before generating a bridge. An existing
    # bridge already contains the old numeric SolCallback assignments.
    translate = convert.translate_coils
    numbers = {}
    def capture(mapping, devices):
        before = dict(mapping.get("solenoids", {}))
        warnings = translate(mapping, devices)
        after = {id(v): k for k, v in mapping["solenoids"].items()}
        numbers.update({k: after.get(id(v)) for k, v in before.items() if k != "_"})
        return warnings
    convert.translate_coils = capture
    to_vpmu = convert.to_vpmu
    def rewire(script, mapping, devices, name):
        head, marker, tail = script.partition(convert.MARKER)
        def number(match):
            target = numbers.get(match[2], match[2])
            if target is None:
                raise convert.ConvertError("No matching VPMU coil for callback " + match[2])
            return match[1] + target
        tail = re.sub(r"(?im)^([ \\t]*SolCallback\\()(\\d+)(?=\\))", number, tail)
        return to_vpmu(head + marker + tail, mapping, devices, name)
    convert.to_vpmu = rewire
    def prepared(source, script, *args):
        old = "'==== UnSpike: the SPIKE 2 game drives this table (spike2-vpx's vpxshadow.py) ===="
        script = script.replace(old, convert.MARKER)
        if script.count(convert.MARKER) != 1:
            raise convert.ConvertError("The prepared table has no unique shadow section.")
        return original(source, script, *args)
    convert.Conversion = prepared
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


def source_script(path):
    import play_spike2
    sidecar = path.with_suffix(".vbs")
    return (sidecar.read_text(encoding="utf-8-sig", errors="replace") if sidecar.is_file()
            else play_spike2.embedded_script(path))


SHADOW_MARKERS = ("'==== PAD: the Spike 2 emulator drives this table (vpxshadow.py) ====",
                  "'==== UnSpike: the SPIKE 2 game drives this table (spike2-vpx's vpxshadow.py) ====")


def shadow_title(script):
    if sum(script.count(marker) for marker in SHADOW_MARKERS) != 1 or vpmu.script_set(script):
        return ""
    titles = re.findall(r'(?im)^\s*Controller\.GameName\s*=\s*"([\w-]+)"', script)
    return titles[0] if len(titles) == 1 else ""


def has_bridge(script):
    import play_spike2
    lower = script.lower()
    return play_spike2.patched_script(script) or any(
        token in lower for token in ("==== pad:", "==== unspike:", "unspike.controller", "unspike.vbs"))


def prepared_map(data, game, title):
    """Only reuse a bridge for its own map. Prefer exact IDs to source aliases."""
    from spike2_vpx import map_port
    matches = {True: [], False: []}
    for _, path in map_port.candidates(data, game):
        try:
            rule, kind = map_port.resolve(path, game)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if kind == "shadow" and title in (rule.get("title"), rule.get("_source_title")):
            matches[rule.get("title") == title].append(path)
    paths = matches[True] or matches[False]
    if len(paths) > 1:
        raise ValueError(f"Multiple maps match {title}. Select the exact map in Patch for VPMU.")
    if paths:
        return paths[0]
    # The canonical patcher also ships shadow maps absent from the S2V catalog.
    folder = Path(os.environ.get("SPIKE2_VPMU_PATCHER", PATCHER)).resolve()
    bundled = folder / "maps" / (title + ".shadow.json")
    if bundled.is_file():
        rule, kind = map_port.resolve(bundled, game)
        if kind == "shadow" and rule.get("title") == title:
            return bundled
    raise ValueError(f"No matching shadow map for {title} and {game}. "
                     "Choose its trusted map in Patch for VPMU or use the original VPX.")


def check_source(path, script=None):
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() != ".vpx":
        raise ValueError("Select an original VPX table.")
    if script is None:
        script = source_script(path)
    if vpmu.script_set(script):
        raise ValueError("This looks like a VPMU table. Use Choose table to pair it directly.")
    if has_bridge(script) and not shadow_title(script):
        raise ValueError("Already patched with an incomplete or custom PAD / UnSpike controller. "
                         "Choose the original VPX or a supported shadow table.")
    return path


def convert(player, game, source, progress, mapping=None, *, prepared=False):
    if platforms.external(game.imported_set):
        raise ValueError("Choose a ready-made VPMU table for this set.")
    from spike2_vpx import map_port
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() != ".vpx":
        raise ValueError("Choose a VPX table.")
    script = source_script(source)
    check_source(source, script)
    title = shadow_title(script)
    if prepared and not title:
        raise ValueError("The selected table no longer has a unique prepared shadow bridge.")
    prepared = bool(title)
    if prepared:
        mapping = mapping or prepared_map(player.setup.data, game.title, title)
        resolved, kind = map_port.resolve(mapping, game.title)
        if kind != "shadow" or title not in (resolved.get("title"), resolved.get("_source_title")):
            raise ValueError("The prepared shadow title does not match the selected map.")
        progress(f"Reusing the PAD / UnSpike bridge for {title}", False)
    if mapping:
        if not prepared:
            resolved, kind = map_port.resolve(mapping, game.title, script)
        if kind == "wiring":
            raise ValueError("This map needs a table-specific script adapter. Use Port map to export its VPMU wiring.")
    root = player.setup.data / "vpmu"
    home = root / "pinmame"
    rom = player.prepare_vpmu_rom(game, home, progress)
    args = ["--rom", home / "roms" / (rom.name + ".zip")]
    # Automatic mode keeps the set named by upstream. Never relabel another game's map.
    progress("Running vpmu-patcher", False)
    tables = root / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=tables) as folder:
        staged = Path(folder) / "output"
        staged.mkdir()
        output = staged / (source.stem + " (VPMU).vpx")
        if mapping:
            port = resolved.get("vpmu") or {}
            if port.get("set") and port["set"] != rom.name:
                raise ValueError(f"This map targets {port['set']}. Select the matching ROM set.")
            # Upstream dispatches by suffix. S2V imports shadow maps as .vpxmap.json.
            normalized = Path(folder) / ("resolved." + kind + ".json")
            normalized.write_text(json.dumps(resolved, ensure_ascii=False), encoding="utf-8")
            args.extend(["--map", normalized, "--set", rom.name])
        command = [source, "-o", output, *args]
        if prepared:
            command.insert(0, "--s2v-shadow")
        report = invoke(*command)
        if mapping:
            report += f"\nSPIKE 2 VPX map: {Path(mapping).name} ({kind})\n"
        if not output.is_file():
            raise ValueError("No copy generated. " + report.strip()[-500:])
        # Upstream emits the standard 1360x768 Nixie template even for smaller LCD games.
        nix = output.with_suffix(".nix")
        lcd = platforms.drivers().get(rom.title, {}).get("lcd")
        if nix.is_file() and lcd == [800, 480]:
            text = nix.read_text(encoding="utf-8-sig")
            if "drawn by VPMU" in text and "ctrl://VPMU/display?id=0" in text:
                text = text.replace("1360", "800").replace("768", "480")
                nix.write_text(text, encoding="utf-8")
        verify(output)
        vpmu.table_set(output, game.title, rom.name)
        if prepared:
            script = source_script(output)
            if re.search(r'(?im)^[^\'\r\n]*(?:CreateObject\s*\(\s*"(?:UnSpike|Spike2Vpx|PAD)\.Controller"|PADSPIKE2\.vbs|UnSpike\.vbs)', script):
                raise ValueError("The result still loads the previous controller.")
        destination = tables / (rom.name + "-" + Path(folder).name)
        # The standalone tool expects a sibling ROM folder. SPIKE supplies PinMAMEPath at launch.
        lines = [line for line in report.splitlines() if not line.strip().startswith("! to play, VPMU needs ")]
        report = "\n".join(lines).replace(str(staged), str(destination))
        (staged / "patcher.log").write_text(f"{report}\nSPIKE 2 VPX PinMAMEPath = {home}\n", encoding="utf-8")
        staged.rename(destination)
    return destination / output.name
