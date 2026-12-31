import json
import struct
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from spike2_vpx import dof_config, dof_migration, dof_overlay, spike2_devices, vpmu, vpx
from spike2_vpx.player import Player
from spike2_vpx.spike2_devices import COIL, LED, Device
from spike2_vpx_setup import Setup

BASE, RW = 0x10000, 2


def game_program():
    """A minimal SPIKE 2 program: one coil and one RGB pixel on node 2, in the real table layouts."""
    blob = bytearray(0x2000)
    def put(address, *words):
        struct.pack_into(f"<{len(words)}I", blob, address - BASE, *words)
    def string_list(slot, text):
        at = BASE + 0x1800 + slot * 0x40
        blob[at + 4 - BASE:at + 4 - BASE + len(text)] = text.encode()
        put(at, at + 4)
        return at
    names = ["INVALID", "Left Flipper", "Speaker 1-R", "Speaker 1-G", "Speaker 1-B"]
    kinds = [0, 2, 4, 4, 4]
    devices, boards, coils, lights = BASE + 0x100, BASE + 0x400, BASE + 0x500, BASE + 0x700
    for index in range(16):
        name = names[index] if index < len(names) else f"Spare {index}"
        kind = kinds[index] if index < len(kinds) else 7
        put(devices + index * 24, 0, 0, index, string_list(index, name), index << 16 | 1, kind)
    put(boards, 0, 0, string_list(16, "INVALID"), 0)
    put(boards + 16, 0, 0, string_list(17, "Cabinet"), 2 << 16)
    put(coils + 56 + 32, 1)
    put(coils + 56 + 48, 3 << 16)
    for order, (index, number) in enumerate(((2, 220), (3, 221), (4, 222)), start=1):
        put(lights + order * 24 + 12, index << 16 | number)
    put(BASE, devices, 16, 24, boards, 2, 16, coils, 2, 56, lights, 4, 24)
    header = bytearray(84)
    header[:6] = b"\x7fELF\x01\x01"
    struct.pack_into("<I", header, 28, 52)
    struct.pack_into("<HH", header, 42, 32, 1)
    struct.pack_into("<8I", header, 52, 1, len(header), BASE, BASE, len(blob), len(blob), RW | 4, 4)
    return bytes(header + blob)


def test_game_program_tables_give_names_and_numbers(tmp_path):
    archive = tmp_path / "set.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("game", game_program())
    cache = tmp_path / "cache/set.json"

    devices = spike2_devices.read(archive, cache)

    assert [(d.kind, d.number, d.name, d.node, d.position) for d in devices] == [
        (COIL, 3, "Left Flipper", 2, 1), (LED, 220, "Speaker 1-R", 2, 2),
        (LED, 221, "Speaker 1-G", 2, 3), (LED, 222, "Speaker 1-B", 2, 4)]
    assert spike2_devices.read(archive, cache) == devices
    saved = json.loads(cache.read_bytes())
    assert saved["format"] == spike2_devices.CACHE_FORMAT and len(saved["devices"]) == 4
    saved["format"] = 1
    cache.write_bytes(json.dumps(saved).encode())
    assert spike2_devices.read(archive, cache) == devices
    assert json.loads(cache.read_bytes())["format"] == spike2_devices.CACHE_FORMAT


def lamp(number, name):
    return Device(LED, number, name, 2, number)


def rgb(start, name):
    return [lamp(start + offset, f"{name}-{channel}") for offset, channel in enumerate("RGB")]


def test_strips_follow_the_blades_else_the_speaker_lights_else_nothing():
    speaker = rgb(220, "Speaker 1")
    playfield = rgb(10, "Left Arrow") + rgb(20, "Right Arrow")
    blades = rgb(303, "Expression Lighting L 2") + rgb(300, "Expression Lighting L 1") + rgb(
        444, "Expression Lighting R 1")

    lights = dof_overlay.lighting(blades + speaker + playfield)
    assert lights.source == "expression lighting"
    assert [pixel["R"] for pixel in lights.left] == [300, 303]
    assert [pixel["R"] for pixel in lights.speaker] == [220]
    assert lights.ambient == lights.left + lights.right
    speaker_only = dof_overlay.lighting(speaker + playfield)
    assert speaker_only.source == "speaker lights"
    assert speaker_only.ambient == speaker_only.speaker
    older = dof_overlay.lighting(blades + speaker, blades_fitted=False)
    assert older.source == "speaker lights"
    # Playfield inserts and general illumination stay lit too long to stand in for expression lighting.
    assert dof_overlay.lighting(playfield + [lamp(1, "Upper GI 1")]) == dof_overlay.Lighting("")
    continuous = sum((rgb(1000 + n * 3, f"Expression Lighting {n + 1}") for n in range(96)), [])
    split = dof_overlay.lighting(continuous)
    assert split.source == "expression lighting"
    assert [pixel["R"] for pixel in split.left] == [1000 + n * 3 for n in range(48)]
    assert [pixel["R"] for pixel in split.right] == [1000 + n * 3 for n in range(48, 96)]


def test_strip_parts_get_an_event_per_color_and_share_them():
    pixels = tuple({"R": 300 + 3 * n, "G": 301 + 3 * n, "B": 302 + 3 * n} for n in range(2))
    zones = dof_overlay.Zones()

    rules = zones.rules(pixels, 24, area=True).split("/")

    assert len(rules) == 2 * len(dof_overlay.COLORS)
    assert not any("," in rule for rule in rules)
    assert rules[0] == "E30000 #FF0000 AT50 AH50 AW100 NOBOOL"
    assert rules[-1] == "E30015 #FFFFFF AT0 AH50 AW100 NOBOOL"
    assert zones.rules(pixels, 24, area=True).split("/") == rules
    assert zones.rules(pixels, 1, area=False, percent=25).split("/")[0] == "E30016 #FF0000 NOBOOL"
    assert zones.text() == ("zone 30000 100 300,301,302\nzone 30008 100 303,304,305\n"
                            "zone 30016 25 300,301,302 303,304,305\n")


@pytest.mark.parametrize("layout", ["directoutputconfig", "Config", ""])
def test_spike2_strips_keep_faded_plugin_zones_with_direct_lamp_fallback(tmp_path, layout):
    base = tmp_path / "base" / layout
    base.mkdir(parents=True)
    (base / "GlobalConfig_B2SServer.xml").write_text("<GlobalConfig />", encoding="utf-8")
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys><LedStrip><Name>Speaker Ring</Name></LedStrip><LedWizEquivalent><LedWizNumber>30"
        "</LedWizNumber><Outputs><LedWizEquivalentOutput><OutputName>Speaker Ring</OutputName>"
        "<LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nmtlr_105h,E5 Red\n")
    devices = rgb(220, "Speaker 1")

    def build(out, **options):
        dof_overlay.build(tmp_path / out, tmp_path / "base", "mtlr_105h", "metallica_spike",
                          lambda: devices, fallbacks=True, **options)
        return tmp_path / out

    out = build("with")
    text = (out / "directoutputconfig/directoutputconfig30.ini").read_text()
    assert "mtlr_105h,E30000 #FF0000 AT0 AH100 AW100 NOBOOL/" in text
    assert (out / "lights.txt").read_text() == "zone 30000 25 220,221,222\n"

    out = build("without", strip_plugin=False)
    text = (out / "directoutputconfig/directoutputconfig30.ini").read_text()
    assert "mtlr_105h," in text and "E30000" not in text and "NOBOOL" not in text
    assert "(L220>48 and L221<=48 and L222<=48) #FF000040 AT0 AH100 AW100 F120" in text
    assert "(L220<=48 and L221<=48 and L222>48) #0000FF40 AT0 AH100 AW100 F120" in text
    assert "(L220>48 and L221>48 and L222>48) #FFFFFF40 AT0 AH100 AW100 F120" in text
    assert not (out / "lights.txt").exists()


def test_per_table_led_levels_scale_rails_and_speakers_only(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    base.mkdir(parents=True)
    toys = ["Left Side", "Right Side", "Speaker Ring", "Undercab"]
    toy_xml = "".join(
        (f"<RGBAToy><Name>{name}</Name></RGBAToy>" if name == "Undercab"
         else f"<LedStrip><Name>{name}</Name></LedStrip>")
        for name in toys)
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys>" + toy_xml
        + "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>"
        + "".join(
            f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
            f"<LedWizEquivalentOutputNumber>{port}</LedWizEquivalentOutputNumber>"
            "</LedWizEquivalentOutput>" for port, name in enumerate(toys, start=1))
        + "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1,E2,E3,E4\n", encoding="utf-8")
    devices = (rgb(300, "Expression Lighting L 1") + rgb(400, "Expression Lighting R 1")
               + rgb(220, "Speaker 1"))

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "Metallica",
                      lambda: devices, rail_percent=70, speaker_percent=40)

    assert (tmp_path / "out/lights.txt").read_text() == (
        "zone 30000 70 300,301,302\nzone 30008 70 400,401,402\n"
        "zone 30016 40 220,221,222\nzone 30024 100 300,301,302 400,401,402\n")

    dof_overlay.build(tmp_path / "fallback", tmp_path / "base", "mtlr_105h", "Metallica",
                      lambda: devices, rail_percent=50, speaker_percent=40, strip_plugin=False)
    row = next(line for line in (tmp_path / "fallback/directoutputconfig/directoutputconfig30.ini")
               .read_text().splitlines() if line.startswith("mtlr_105h,")).split(",")
    assert "#FF000080" in row[1] and "#FF000080" in row[2]
    assert "#FF000066" in row[3]
    assert "#FF0000 " in row[4] and "#FF000080" not in row[4]


def test_external_machine_strips_still_need_their_plugin(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    base.mkdir(parents=True)
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys><LedStrip><Name>Speaker Ring</Name></LedStrip><LedWizEquivalent><LedWizNumber>30"
        "</LedWizNumber><Outputs><LedWizEquivalentOutput><OutputName>Speaker Ring</OutputName>"
        "<LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\ntotanr_0992,E5 Red\n")

    def unread():
        raise AssertionError("only a SPIKE 2 game has a program to read")

    dof_overlay.build(tmp_path / "with", tmp_path / "base", "totanr_0992", "Tales", unread)
    out = tmp_path / "with/directoutputconfig/directoutputconfig30.ini"
    assert "E30000 #FF0000" in out.read_text()
    assert (tmp_path / "with/lights.txt").is_file()
    dof_overlay.build(tmp_path / "without", tmp_path / "base", "totanr_0992", "Tales", unread,
                      strip_plugin=False)
    assert "E30000" not in (tmp_path / "without/directoutputconfig/directoutputconfig30.ini").read_text()
    assert not (tmp_path / "without/lights.txt").exists()


def test_foo_fighters_speaker_lights_are_where_vpmu_puts_them():
    speaker, other = Device(LED, 20, "Speaker 1-R", 7, 1), Device(LED, 20, "Arrow-R", 2, 2)
    assert [d.number for d in dof_overlay.lamp_numbers("ff_105h", [speaker, other])] == [620, 20]
    assert dof_overlay.lamp_numbers("mtlr_105h", [speaker]) == [speaker]


def cabinet(folder, names):
    folder.mkdir(parents=True)
    outputs = "".join(
        f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
        f"<LedWizEquivalentOutputNumber>{port}</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        for port, name in enumerate(names, start=1))
    (folder / "Cabinet.xml").write_text(
        "<Cabinet><Toys><LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>"
        f"{outputs}</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")


def test_session_copy_drives_game_coils_and_leaves_the_users_files_alone(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left", "Knocker", "Flashers"])
    ini = base / "directoutputconfig30.ini"
    original = b"[Config DOF]\r\nmetallica_spike,E101 I48,S9 M100,E20 Red\r\n"
    ini.write_bytes(original)
    devices = [Device(COIL, 3, "Left Flipper", 9, 1)]

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                                lambda: devices)

    staged = (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text()
    assert summary.startswith("1 toy")
    # The knocker is silenced: the game has none, and S9 belongs to another machine's numbering.
    assert "mtlr_105h,S3 I48,0,E20 Red" in staged.splitlines()
    assert ini.read_bytes() == original
    assert sorted(p.name for p in base.iterdir()) == ["Cabinet.xml", "directoutputconfig30.ini"]


def test_same_card_alias_row_uses_runtime_name_and_borrows_parent(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left"])
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nbm66_114h,S3 I48\n")
    devices = [Device(COIL, 3, "Left Flipper", 9, 1)]

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "bm66_114h", "batman",
                                lambda: devices, row_rom="bm66_114s")

    staged = (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text()
    assert summary.startswith("1 toy")
    assert "bm66_114s,S3 I48" in staged.splitlines()
    assert "bm66_114h,S3 I48" in staged.splitlines()


def test_other_machines_change_only_the_strips_and_borrow_the_originals_row(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    base.mkdir(parents=True)
    toys = ["Flipper Left", "Left Side", "Right Side", "Speaker Ring"]
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys>" + "".join(f"<LedStrip><Name>{name}</Name></LedStrip>" for name in toys[1:])
        + "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>" + "".join(
            f"<LedWizEquivalentOutput><OutputName>{name}</OutputName><LedWizEquivalentOutputNumber>{port}"
            "</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>" for port, name in enumerate(toys, start=1))
        + "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\ntotan,S46 M100,E1 Red,E2 Red,E3 Red\n")

    def unread():
        raise AssertionError("only a SPIKE 2 game has a program to read")

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "totanr_0992", "Tales", unread)

    staged = (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text()
    row = next(line for line in staged.splitlines() if line.startswith("totanr_0992,")).split(",")
    assert row[1] == "S46 M100"  # the original's coil, not renumbered or silenced
    assert [cell.split()[0] for cell in row[2:]] == ["E30000", "E30008", "E30016"]
    assert (tmp_path / "out/lights.txt").read_text() == (
        "zone 30000 100 738,741,742\nzone 30008 100 743,744,745\nzone 30016 25 762,763,764\nswitched\n")
    assert summary == "0 toy and button outputs, 3 light strips from side strips"


def test_only_machines_with_located_lights_are_followed():
    assert dof_overlay.follows("pulpf_104").left != dof_overlay.follows("pulpf_104").right
    assert dof_overlay.follows("ccr_117") and dof_overlay.follows("rickmorty_230322").speaker
    for unlisted in ("mmr_300", "fh2_11", "evildead_261030", "tbl_115", "godzilla_117"):
        assert dof_overlay.follows(unlisted) is None


def test_no_cabinet_means_no_session_copy_and_no_program_read(tmp_path):
    def unread():
        raise AssertionError("read the game program")

    assert not dof_overlay.build(tmp_path / "out", tmp_path, "mtlr_105h", "metallica_spike", unread)
    assert not (tmp_path / "out").exists()


def test_extra_coils_are_numbered_from_51():
    devices = [Device(COIL, 33, "Ticket Meter", 1, 2), Device(COIL, 0, "Coin Meter", 1, 1),
               Device(COIL, 7, "Shaker Motor", 1, 3)]
    assert dof_overlay.solenoids(devices) == {"Coin Meter": 51, "Ticket Meter": 52, "Shaker Motor": 7}


def test_launch_points_only_the_private_profile_at_the_session_copy(tmp_path, monkeypatch):
    # The launch copies the strip plugin into the VPX preference folder: keep that out of the real one.
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left"])
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1\n")
    monkeypatch.setattr(dof_migration, "resolve_vpx_10_9_context",
                        lambda **_: SimpleNamespace(effective_base_dir=tmp_path / "base",
                                                    libdof_reads_fallbacks=False))
    archive = tmp_path / "mtlr_105h.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("game", game_program())
    temporary = tmp_path / "launch"
    temporary.mkdir()
    profile = temporary / "VPinballX.ini"
    rom = vpmu.RomSet("mtlr_105h", "metallica_spike", "1.05.0", {})
    player = Player(Setup(tmp_path / "data", log_to_file=False))

    def launch(enabled):
        profile.write_text(f"[Plugin.DOF]\nEnable = {enabled}\n")
        player.prepare_dof(temporary, tmp_path / "VPinballX_BGFX64.exe", "", rom, archive)
        return vpx.vpx_ini_get(("DOFPath",), section="Plugin.DOF", path=profile)["DOFPath"]

    assert not launch(0)
    assert launch(1) == str(temporary / "dof")
    assert (tmp_path / "data/dof-devices/mtlr_105h.json").is_file()

    # A game program that cannot be read must not stop the game.
    (tmp_path / "data/dof-devices/mtlr_105h.json").unlink()
    archive.write_bytes(b"not a zip")
    (temporary / "dof").rename(temporary / "earlier")
    assert not launch(1)


def test_unreadable_game_program_is_a_value_error():
    header = b"\x7fELF\x01\x01" + bytes(22) + struct.pack("<I", 9999) + bytes(10) + struct.pack("<HH", 32, 3)
    with pytest.raises(ValueError, match="damaged"):
        spike2_devices.parse(header + bytes(40))


def test_dof_folder_follows_pref_path_and_relative_dof_path(tmp_path):
    exe = tmp_path / "vpx" / "VPinballX_BGFX64.exe"
    exe.parent.mkdir()
    exe.touch()
    prefs = tmp_path / "cab"
    prefs.mkdir()
    arguments = f'-PrefPath "{prefs}"'

    def base():
        return dof_migration.resolve_vpx_10_9_context(
            vpx_exe=exe, vpx_arguments=arguments, appdata=tmp_path / "appdata").effective_base_dir

    with patch.object(dof_migration, "_selected_vpx_executable", return_value=exe):
        assert base() == prefs.resolve()
        (prefs / "VPinballX.ini").write_text("[Plugin.DOF]\nDOFPath = dofdata\n", encoding="utf-8")
        assert base() == exe.parent / "dofdata"


def test_ini_bytes_cp1252_does_not_define_survive_the_copy(tmp_path):
    source = tmp_path / "directoutputconfig30.ini"
    source.write_bytes(b"[Config DOF]\r\n; caf\xe9 \x81\x9d\r\ngame,S48\r\n")
    ini = dof_overlay._read_ini(source)
    assert "\r\n".join(ini.lines).encode(ini.encoding, errors="surrogateescape") + b"\r\n" == source.read_bytes()


def test_mechanical_output_role_aliases_cover_common_cabinet_names():
    assert dof_overlay.output_role("Left Sling") == "slingshot left"
    assert dof_overlay.output_role("Right Pop Bumper") == "bumper right"
    assert dof_overlay.output_role("Bottom Pop Bumper") == "bumper center"
    assert dof_overlay.output_role("Shaker Motor") == "shaker"
    assert dof_overlay.output_role("Tournament Start Button") == "tournament start"


def test_direct_lamp_rules_omit_missing_channels_from_conditions():
    rules = dof_overlay.LampZones.rules(({"R": 42, "G": 0, "B": 0},), 1, area=False)
    assert rules == "L42>48 #FF0000 F120"


def test_explicit_zero_disables_a_mechanical_output_and_conditions_are_retriggered(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left", "Start Button"])
    (base / "directoutputconfig30.ini").write_text(
        "[Config DOF]\nmtlr_105h,0,(L5>48) #00FF00\n")
    devices = [Device(COIL, 3, "Left Flipper", 8, 1), Device(LED, 7, "Start Button", 8, 2)]

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                                lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,")).split(",")
    assert row[1] == "0"  # explicit 0 in the authored row stays disabled
    assert row[2] == "(L7>48) #00FF00"
    assert summary.startswith("1 toy")


def test_dof_variables_and_condition_polarity_are_preserved_for_mechanical_outputs(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left", "Start Button"])
    (base / "directoutputconfig30.ini").write_text(
        "[TableVariables]\nmetallica_spike, trig=(S9=0)/ pulse={M250}/ strength=I35/\n"
        "[Variables DOF]\ncolor=#FFFFFF\n"
        "[Config DOF]\nmetallica_spike,@trig@ @pulse@ @strength@,(L5>48) @color@\n")
    devices = [Device(COIL, 3, "Left Flipper", 8, 1), Device(LED, 7, "Start Button", 8, 2)]

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                      lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,")).split(",")
    assert row[1] == "(S3=0) M250 I35"  # polarity and resolved timing/power are kept
    assert row[2] == "(L7>48) #FFFFFF"


def test_shapes_and_their_bitmap_are_staged_for_the_session(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left"])
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1\n")
    shapes = base / "Shapes"
    shapes.mkdir()
    (shapes / "Letters.png").write_bytes(b"png")
    (shapes / "Letters.xml").write_text(
        "<DirectOutputShapes><BitmapFilePattern>Letters.png</BitmapFilePattern>"
        "<Shape><Name>LetterM</Name></Shape></DirectOutputShapes>", encoding="utf-8")
    (base / "GlobalConfig_B2SServer.xml").write_text(
        "<GlobalConfig><ShapeDefinitionFilePattern>{GlobalConfigDir}\\Shapes\\Letters.xml"
        "</ShapeDefinitionFilePattern></GlobalConfig>", encoding="utf-8")

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                      lambda: [Device(COIL, 3, "Left Flipper", 8, 1)])

    target = tmp_path / "out/directoutputconfig"
    settings = dof_config.xml_root(target / "GlobalConfig_B2SServer.xml")
    assert settings.findtext("ShapeDefinitionFilePattern") == str(target / "Letters.xml")
    staged_shapes = dof_config.xml_root(target / "Letters.xml")
    assert staged_shapes.findtext("BitmapFilePattern") == str(target / "Letters.png")
    assert (target / "Letters.png").read_bytes() == b"png"


def matrix_cabinet(folder, width=32):
    folder.mkdir(parents=True)
    (folder / "Cabinet.xml").write_text(
        "<Cabinet><Toys><LedStrip><Name>Matrix</Name><Width>{0}</Width><Height>8</Height></LedStrip>"
        "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs><LedWizEquivalentOutput>"
        "<OutputName>Matrix</OutputName><LedWizEquivalentOutputNumber>1</LedWizEquivalentOutputNumber>"
        "</LedWizEquivalentOutput></Outputs></LedWizEquivalent></Toys></Cabinet>".format(width),
        encoding="utf-8")
    (folder / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1\n", encoding="utf-8")
    letters = "".join(f"<Shape><Name>Letter{letter}</Name></Shape>" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    (folder / "DirectOutputShapes.xml").write_text(
        f"<DirectOutputShapes><BitmapFilePattern>DirectOutputShapes.png</BitmapFilePattern>{letters}</DirectOutputShapes>",
        encoding="utf-8")
    (folder / "DirectOutputShapes.png").write_bytes(b"png")


def test_matrix_progress_letters_use_the_rom_lamp_references(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    matrix_cabinet(base)
    devices = [Device(LED, 300 + index, f"Loop {index}", 9, index, 46 + index) for index in range(9)]

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                                lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,")).split(",")
    assert "matrix METALLICA" in summary
    assert row[1].count("SHPLetter") == 9
    assert "L300 #FFBF00 AT0 AH100" in row[1] and "SHPLetterM" in row[1]
    assert "L308 #FFBF00 AT0 AH100" in row[1] and "SHPLetterA" in row[1]


def test_matrix_named_word_and_caption_lamp_rules(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    matrix_cabinet(base)
    word = "DEMODOG"
    devices = [Device(LED, 400 + index, f"{word[:index]}({letter}){word[index + 1:]}", 8, index)
               for index, letter in enumerate(word)]
    devices.append(Device(LED, 500, "EXTRA BALL", 8, 10))

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "stle_113h", "stranger_things_le",
                      lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("stle_113h,")).split(",")
    assert row[1].count("SHPLetter") == len(word) + len("EXTRABALL")
    for index, letter in enumerate(word):
        assert f"L{400 + index} #FFFFFF AT0 AH100" in row[1] and f"SHPLetter{letter}" in row[1]
    assert "L500 #70FF94 AT0 AH100" in row[1] and "SHPLetterE" in row[1]


def test_rom_only_profile_starts_from_scratch_and_drops_table_aliases(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left", "Flashers"])
    (base / "directoutputconfig30.ini").write_text(
        "[Config DOF]\nmetallica_spike,S9 M100,E20 Red\n")
    (base / "tablemappings.xml").write_text("<TableMapping/>")
    (base / "GlobalConfig_B2SServer.xml").write_text(
        "<GlobalConfig><TableConfigFilePatterns><FilePattern>tablemappings.xml</FilePattern>"
        "</TableConfigFilePatterns></GlobalConfig>")
    devices = [Device(COIL, 3, "Left Flipper", 8, 1)]

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                      lambda: devices, rom_only=True)

    target = tmp_path / "out/directoutputconfig"
    row = next(line for line in (target / "directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,")).split(",")
    assert row[1] == "S3" and row[2] == "0"  # fresh row, no borrowed alias effects
    assert not (target / "tablemappings.xml").exists()
    assert not dof_config.xml_root(target / "GlobalConfig_B2SServer.xml").findall(
        "./TableConfigFilePatterns/FilePattern")


def test_classic_tables_derive_expression_lighting_from_playfield_lamps():
    rgb_devices = (rgb(100, "Left Ramp Arrow") + rgb(200, "Right Ramp Arrow")
                   + rgb(300, "Center Orbit") + rgb(310, "Center Ramp") + rgb(320, "Center Loop"))
    lights = dof_overlay.lighting(rgb_devices, rom="bm66_113h", title="Batman 66")
    assert lights.source == "playfield RGB lights"
    assert [pixel["R"] for pixel in lights.left] == [100]
    assert [pixel["R"] for pixel in lights.right] == [200]
    assert [pixel["R"] for pixel in lights.speaker] == [300, 310, 320]
    ambient_only = dof_overlay.lighting(rgb_devices, rom="godzilla_117h", title="Godzilla")
    assert ambient_only.left == ambient_only.right == ambient_only.speaker == ()
    assert ambient_only.source == "playfield RGB lights"
    assert [pixel["R"] for pixel in ambient_only.ambient] == [100, 200, 300, 310, 320]

    single = [lamp(10, "Left Ramp Arrow"), lamp(11, "Left Loop Flash"),
              lamp(20, "Right Ramp Arrow"), lamp(21, "Right Loop Flash")]
    fallback = dof_overlay.lighting(single, rom="beatles_128h", title="The Beatles")
    assert fallback.source == "playfield lamps"
    assert [any(10 in pixel.values() for pixel in fallback.left)] == [True]
    assert [any(20 in pixel.values() for pixel in fallback.right)] == [True]
    assert fallback.speaker


def test_fallback_ignores_parenthesized_letters_and_uses_speaker_lamps():
    devices = [lamp(10, "Left Ramp Arrow"), lamp(20, "Right Ramp Arrow"),
               lamp(30, "Left Speaker 1"), lamp(31, "Right Speaker 2"),
               lamp(40, "FOU(R)"), lamp(41, "BEAT(L)EMANIA"), lamp(42, "Left GI-Vio(x9)"),
               lamp(43, "U/P TARGET 1 (L)"), lamp(44, "U/P TARGET 5 (R)")]
    fallback = dof_overlay.lighting(devices, rom="bm66_114h", title="Batman 66")
    left = {number for pixel in fallback.left for number in pixel.values() if number}
    right = {number for pixel in fallback.right for number in pixel.values() if number}
    speaker = {number for pixel in fallback.speaker for number in pixel.values() if number}
    assert 10 in left and 42 in left and 43 in left and 40 not in left and 41 not in left
    assert 20 in right and 44 in right and 40 not in right and 41 not in right
    assert speaker == {30, 31}
    violet = next(pixel for pixel in fallback.left if 42 in pixel.values())
    assert violet["R"] == violet["B"] == 42 and violet["G"] == 0


def test_strip_roles_cover_side_specific_and_ambient_addressable_strips():
    assert dof_overlay.strip_role("Left Side") == "left"
    assert dof_overlay.strip_role("PF Right") == "right"
    assert dof_overlay.strip_role("Backboard Left") == "left"
    assert dof_overlay.strip_role("Undercab Left") == "left"
    assert dof_overlay.strip_role("Speaker Ring") == "speaker"
    for name in ("Undercab", "Undercabinet", "Underglow", "Topper", "Backboard", "Rear Strip",
                 "Apron Strip", "Cabinet LED", "Mystery Addressable Strip"):
        assert dof_overlay.strip_role(name) == "ambient"
    for name in ("Matrix", "Flashers", "Beacon", "Backglass", "GI Strip", "Knocker"):
        assert dof_overlay.strip_role(name) == ""


def test_classic_fallback_drives_every_addressable_strip_and_speaker_ring(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    base.mkdir(parents=True)
    toys = [
        ("Left Side", "<LedStrip><Name>Left Side</Name><Width>1</Width><Height>48</Height></LedStrip>"),
        ("Right Side", "<LedStrip><Name>Right Side</Name><Width>1</Width><Height>48</Height></LedStrip>"),
        ("Speaker Ring", "<LedStrip><Name>Speaker Ring</Name><Width>1</Width><Height>16</Height></LedStrip>"),
        ("Undercab", "<RGBAToy><Name>Undercab</Name></RGBAToy>"),
        ("Topper", "<LedStrip><Name>Topper</Name><Width>1</Width><Height>32</Height></LedStrip>"),
        ("Matrix", "<LedStrip><Name>Matrix</Name><Width>32</Width><Height>8</Height></LedStrip>"),
        ("Flashers", "<LedStrip><Name>Flashers</Name></LedStrip>"),
    ]
    names = [name for name, _ in toys]
    outputs = "".join(
        f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
        f"<LedWizEquivalentOutputNumber>{port}</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        for port, name in enumerate(names, start=1))
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys>" + "".join(xml for _, xml in toys)
        + "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>" + outputs
        + "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1,E2,E3,E4,E5,E6,E7\n",
                                                 encoding="utf-8")
    devices = (rgb(100, "Left Ramp Arrow") + rgb(200, "Right Ramp Arrow")
               + rgb(300, "Center Orbit") + rgb(310, "Center Ramp") + rgb(320, "Center Loop"))

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "bm66_114h", "Batman 66",
                                lambda: devices)

    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("bm66_114h,")).split(",")
    assert summary == "0 toy and button outputs, 5 light strips from playfield RGB lights"
    assert len(row[1].split("/")) == 8   # one left zone
    assert len(row[2].split("/")) == 8   # one right zone
    assert len(row[3].split("/")) == 24  # three addressable speaker-ring zones, not one flat color
    assert row[4] and "E" in row[4]      # single RGB undercab toy follows the show
    assert len(row[5].split("/")) == 40  # five zones across the addressable topper strip
    assert row[6] == "0" and row[7] == "0"  # matrix and flasher outputs stay untouched
    lights = (tmp_path / "out/lights.txt").read_text()
    assert " 25 300,301,302\n" in lights and " 25 310,311,312\n" in lights
    assert " 25 320,321,322\n" in lights


def test_any_spike2_table_drives_undercab_without_touching_side_or_speaker_rules(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    base.mkdir(parents=True)
    toys = ["Left Side", "Right Side", "Speaker Ring", "Undercab"]
    toy_xml = "".join(
        (f"<RGBAToy><Name>{name}</Name></RGBAToy>" if name == "Undercab"
         else f"<LedStrip><Name>{name}</Name></LedStrip>")
        for name in toys)
    (base / "Cabinet.xml").write_text(
        "<Cabinet><Toys>" + toy_xml
        + "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>"
        + "".join(
            f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
            f"<LedWizEquivalentOutputNumber>{port}</LedWizEquivalentOutputNumber>"
            "</LedWizEquivalentOutput>" for port, name in enumerate(toys, start=1))
        + "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    (base / "directoutputconfig30.ini").write_text(
        "[Config DOF]\nother,E1,E2,E3,E4\n", encoding="utf-8")
    devices = (rgb(100, "Left Ramp Arrow") + rgb(200, "Right Ramp Arrow")
               + rgb(300, "Center Orbit") + [lamp(400, "Upper GI 1")])

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "godzilla_117h", "Godzilla",
                                lambda: devices)

    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("godzilla_117h,")).split(",")
    assert summary == "0 toy and button outputs, 1 light strips from playfield RGB lights"
    assert row[1] == "0" and row[2] == "0" and row[3] == "0"
    assert row[4] and "E" in row[4]
    assert (tmp_path / "out/lights.txt").is_file()


def test_non_classic_spike2_ambient_includes_rgb_groups_and_plain_named_lamps():
    devices = (rgb(100, "Left Ramp Arrow") + rgb(200, "Right Ramp Arrow")
               + [lamp(400, "Upper GI 1"), lamp(401, "Left Loop Flash")])

    lights = dof_overlay.lighting(devices, rom="godzilla_117h", title="Godzilla")

    assert lights.source == "playfield RGB lights"
    assert lights.left == lights.right == lights.speaker == ()
    assert lights.ambient[:2] == (
        {"R": 100, "G": 101, "B": 102},
        {"R": 200, "G": 201, "B": 202},
    )
    assert lights.ambient[2] == {"R": 400, "G": 400, "B": 400}
    assert lights.ambient[3] == {"R": 401, "G": 0, "B": 0}
    numbers = {number for pixel in lights.ambient for number in pixel.values() if number}
    assert numbers == {100, 101, 102, 200, 201, 202, 400, 401}


def _ledwiz_strip_cabinet(folder, toys):
    folder.mkdir(parents=True, exist_ok=True)
    toy_xml = "".join(
        f"<LedStrip><Name>{name}</Name><OutputControllerName>Teensy</OutputControllerName>"
        f"<Width>1</Width><Height>48</Height></LedStrip>" for name, _ in toys)
    outputs = "".join(
        f"<LedWizEquivalentOutput><OutputName>{name}</OutputName>"
        f"<LedWizEquivalentOutputNumber>{port}</LedWizEquivalentOutputNumber></LedWizEquivalentOutput>"
        for name, port in toys)
    path = folder / "Cabinet.xml"
    path.write_text(
        "<Cabinet><OutputControllers><TeensyStripController><Name>Teensy</Name>"
        "</TeensyStripController></OutputControllers><Toys>" + toy_xml
        + "<LedWizEquivalent><LedWizNumber>30</LedWizNumber><Outputs>" + outputs
        + "</Outputs></LedWizEquivalent></Toys></Cabinet>", encoding="utf-8")
    return path


def test_issue97_empty_rgb_outputs_keep_later_columns_aligned(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    toys = [
        ("Back Flash Left", 1), ("Strobe", 4), ("Back Flash Right", 7),
        ("PF Left", 10), ("PF Rear", 13), ("PF Right", 16),
        ("Undercab Five", 19), ("Undercab", 22), ("TheMatrix", 25),
    ]
    cabinet_path = _ledwiz_strip_cabinet(base, toys)
    original = "mtlr_105h,RGB,0,0,0,RGB,RGB,RGB,RGB,RGB,RGB,RGB"
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\n" + original + "\n", encoding="utf-8")
    cells = original.split(",")[1:]
    ini = dof_overlay._read_ini(base / "directoutputconfig30.ini")
    cabinet = dof_config.xml_root(cabinet_path)
    expected = {
        0: "Back Flash Left", 1: "Strobe", 4: "Back Flash Right",
        5: "PF Left", 6: "PF Rear", 7: "PF Right",
        8: "Undercab Five", 9: "Undercab", 10: "TheMatrix",
    }

    slots = dof_overlay._row_slots(cabinet, 30, cells)

    assert {index: name for index, (name, _) in slots.items()} == expected
    assert slots[1] == ("Strobe", [2, 3])
    assert all(not extras for index, (_, extras) in slots.items() if index != 1)
    assert dof_overlay._columns(cabinet, 30, ini) == expected
    assert dof_overlay._columns(cabinet, 30, ini, cells) == expected

    devices = rgb(300, "Expression Lighting L 1") + rgb(400, "Expression Lighting R 1")
    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "Metallica Remastered",
                                lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,"))
    staged = row.split(",")[1:]

    assert summary == "0 toy and button outputs, 7 light strips from expression lighting"
    assert len(staged) == 11
    assert staged[1:4] == ["0", "0", "0"]  # empty Strobe output is still three zero cells
    assert staged[10] == "RGB"  # TheMatrix stays on the last configured output
    assert staged[0] != staged[4]  # left and right strips are different rules
    assert staged[5] == staged[0]  # PF Left lands on the left-strip cell
    assert staged[7] == staged[4]  # PF Right lands on the right-strip cell
    assert staged[6] == staged[8] == staged[9]  # PF Rear and undercab ambient cells


def test_issue97_filling_an_empty_rgb_output_drops_its_filler_cells(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet_path = _ledwiz_strip_cabinet(base, [("Left Side", 1), ("Right Side", 4), ("Undercab", 7)])
    original = "bm66_114h,0,0,0,RGB,RGB"
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\n" + original + "\n", encoding="utf-8")
    cells = original.split(",")[1:]
    slots = dof_overlay._row_slots(dof_config.xml_root(cabinet_path), 30, cells)
    assert slots == {
        0: ("Left Side", [1, 2]),
        3: ("Right Side", []),
        4: ("Undercab", []),
    }

    devices = rgb(300, "Expression Lighting L 1") + rgb(400, "Expression Lighting R 1")
    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "bm66_114h", "Batman 66",
                                lambda: devices)
    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("bm66_114h,"))
    staged = row.split(",")[1:]

    assert summary == "0 toy and button outputs, 3 light strips from expression lighting"
    assert len(staged) == 3
    assert all(cell.startswith("E") for cell in staged)
    assert staged[0] != staged[1]


def test_issue97_rom_only_fresh_row_keeps_empty_rgb_filler_cells(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    toys = [
        ("Back Flash Left", 1), ("Strobe", 4), ("Back Flash Right", 7),
        ("PF Left", 10), ("PF Rear", 13), ("PF Right", 16),
        ("Undercab Five", 19), ("Undercab", 22), ("TheMatrix", 25),
    ]
    _ledwiz_strip_cabinet(base, toys)
    (base / "directoutputconfig30.ini").write_text(
        "[Config DOF]\nother,RGB,RGB\n", encoding="utf-8")
    devices = rgb(300, "Expression Lighting L 1") + rgb(400, "Expression Lighting R 1")

    summary = dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "Metallica Remastered",
                                lambda: devices, rom_only=True)

    row = next(line for line in (tmp_path / "out/directoutputconfig/directoutputconfig30.ini").read_text().splitlines()
               if line.startswith("mtlr_105h,"))
    staged = row.split(",")[1:]
    assert summary == "0 toy and button outputs, 7 light strips from expression lighting"
    # Strobe and TheMatrix have no rule, so each keeps three zero filler cells.
    assert len(staged) == 13
    assert staged[1:4] == ["0", "0", "0"]
    assert staged[10:13] == ["0", "0", "0"]
    assert all(staged[index].startswith("E") for index in (0, 4, 5, 6, 7, 8, 9))
    assert staged[0] != staged[4]
    assert staged[5] == staged[0]
    assert staged[7] == staged[4]
    assert staged[6] == staged[8] == staged[9]


def test_ini_header_is_read_despite_comments_and_variable_sections(tmp_path):
    path = tmp_path / "directoutputconfig30.ini"
    path.write_text("[Variables DOF]\n# pulse=100\n[Config DOF]\n# \"Rom\", \"Flipper Left\", \"Right Side\"\n"
                    "game,S3,E4\n", encoding="utf-8")
    ini = dof_overlay._read_ini(path)
    assert ini.header == ["Flipper Left", "Right Side"]
    assert dof_overlay._retrigger("(S9=0 or S10=0) M100", "S3", "") == "(S3=0 or S3=0) M100"
    assert dof_overlay._retrigger("(L5=0) #00FF00", "(L7>48)", " #FFFFFF", inverse="(L7<=48)") == "(L7<=48) #00FF00"
    assert ini.variables == {}
    assert ini.rows == [(4, "game", ["S3", "E4"])]


def test_per_shape_bitmap_reference_is_staged_and_rewritten(tmp_path):
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left"])
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1\n")
    assets = base / "Assets"
    assets.mkdir()
    (assets / "letter.png").write_bytes(b"png")
    (base / "DirectOutputShapes.xml").write_text(
        "<DirectOutputShapes><Shape><Name>LetterA</Name><Bitmap>Assets/letter.png</Bitmap></Shape>"
        "</DirectOutputShapes>", encoding="utf-8")

    dof_overlay.build(tmp_path / "out", tmp_path / "base", "mtlr_105h", "metallica_spike",
                      lambda: [Device(COIL, 3, "Left Flipper", 8, 1)])

    target = tmp_path / "out/directoutputconfig"
    assert (target / "letter.png").read_bytes() == b"png"
    shapes = dof_config.xml_root(target / "DirectOutputShapes.xml")
    assert shapes.findtext("./Shape/Bitmap") == str(target / "letter.png")
