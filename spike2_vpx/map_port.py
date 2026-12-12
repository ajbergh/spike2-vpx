"""Resolve SPIKE 2 VPX map variants and translate their wiring against a user's VPMU set."""

from hashlib import sha256
import json
from pathlib import Path
import re

from spike2_vpx import platforms, vpmu_patch


def candidates(data, title):
    import padvpx
    for path, name, game, _ in padvpx.user_table_maps(data / "maps"):
        if game.casefold() == title.casefold():
            yield f"Imported   {name}", path
    for name, info in padvpx.maps().items():
        if info["game"].casefold() == title.casefold():
            yield f"Bundled   {name}", Path(info["map"])


def resolve(path, title, script=None):
    import padvpx
    from spike2_vpx.player import read_map_for_import

    mapping = read_map_for_import(path)
    name = mapping.get("_source_title") or mapping.get("title")
    game = mapping.get("game") or name
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("A map needs a valid SPIKE 2 table title.")
    if not isinstance(game, str) or game.casefold() != title.casefold():
        raise ValueError(f"Map {name} belongs to {game}. Choose a map for {title}.")
    if script is not None:
        if mapping.get("detect") and not padvpx.matches_table_script(script, mapping):
            raise ValueError("The table script does not match this map's detection markers or release.")
        padvpx.require_script_release(script, mapping)
        expected = mapping.get("_source_script_sha256")
        if expected and expected != sha256(script.encode("utf-8")).hexdigest():
            raise ValueError("This imported map is bound to a different table script.")
    if isinstance(mapping.get("switches"), dict) and mapping.get("trough") and not mapping.get("patcher"):
        kind = "shadow"
    elif (title == "godzilla_le" and mapping.get("patcher") == "patch_godzilla.py"
          and mapping.get("switch_rewrite")):
        kind = "vpxmap"
    else:
        kind = "wiring"
    return mapping, kind


def translate(mapping, devices):
    """Keep table object names and report unmapped addresses instead of guessing."""
    missing = []
    def lookup(group, key, label):
        result = devices[group].get(str(key))
        if result is None:
            missing.append(f"{label}: no {group} entry for {key}")
        return result

    def switch(value, label):
        if isinstance(value, list):
            return [switch(n, label) for n in value]
        if not isinstance(value, int) or not value:
            return value
        if value in (9008, 9009, 9010, 9011):
            return ("swEnter", "swUp", "swDown", "swCancel")[value - 9008]
        return lookup("switches", value - 1000 if 1000 <= value < 2000 else value, label)

    def entries(section):
        return ((key, val) for key, val in section.items() if key != "_")

    out = {}
    for section in ("switch_by_object", "switch_rewrite", "switch_extra", "cabinet"):
        out[section] = {k: switch(v, k) for k, v in entries(mapping.get(section, {}))}
    out["switches"] = {obj: {**val, "id": switch(val["id"], obj)}
                       for obj, val in entries(mapping.get("switches", {}))}
    out["switch_subs"] = {obj: {k: switch(v, obj) if k in ("pulse", "hold", "switch") else v
                                for k, v in val.items()} for obj, val in entries(mapping.get("switch_subs", {}))}
    for section in ("switch_holds", "trough"):
        out[section] = {k: switch(v, k) for k, v in entries(mapping.get(section, {}))
                        if k not in ("balls", "trough_eject_solenoid", "kick") and isinstance(v, (int, list))}
    out["saucers"] = {obj: {key: switch(item[key], obj) for key in ("switch", "stack") if key in item}
                      for obj, item in entries(mapping.get("saucers", {}))}
    out["solenoids"] = {}
    for key, item in entries(mapping.get("solenoids", {})):
        number = int(key) if key in ("46", "48") else lookup("coils", address(item.get("coil")), key)
        out["solenoids"][key] = {"number": number, "callback": item.get("callback")}
    eject = mapping.get("switch_holds", {}).get("trough_eject_solenoid")
    if eject:
        out["switch_holds"]["trough_eject_solenoid"] = out["solenoids"].get(str(eject), {}).get("number")
    for section in ("lamps", "lamp_calls", "retrofit_lights"):
        lights = mapping.get(section, {})
        if section == "retrofit_lights":
            lights = lights.get("lights", {})
        out[section] = {name: [lookup("leds", address(a), name) for a in lamp.get("leds", ())]
                        for name, lamp in entries(lights)}
    return out, missing


def address(pair):
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        return "unspecified"
    return f"{pair[0]},{pair[1]}"


def export(player, game, path, destination, progress):
    """Export the translated reference and the resolved source for repeatable patching."""
    mapping, kind = resolve(path, game.title)
    home = player.setup.data / "vpmu/pinmame"
    rom = player.prepare_vpmu_rom(game, home, progress)
    progress("Reading VPMU switch, coil and lamp numbers", False)
    devices = json.loads(vpmu_patch.invoke("--s2v-devices", home / "roms" / (rom.name + ".zip")))
    wiring, warnings = translate(mapping, devices)
    if not any(wiring.values()):
        raise ValueError("No SPIKE 2 wiring was found in this map.")
    if kind == "wiring":
        warnings.append("Wiring only. This map requires a table-specific script adapter.")
    for field in ("switch_fakes", "raw_lamp_rewrite", "mechs", "encoder_lamps"):
        if mapping.get(field):
            warnings.append(f"Check controller-specific behavior in {field}.")
    driver = platforms.drivers().get(rom.title, {})
    mapping["vpmu"] = dict(set=rom.name, conversion=kind, wiring=wiring, driver=driver, warnings=warnings)
    content = json.dumps(mapping, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
    try:
        with Path(destination).open("xb") as file:
            file.write(content)
    except FileExistsError as exc:
        raise ValueError("Choose a new filename to keep the existing map.") from exc
    return warnings
