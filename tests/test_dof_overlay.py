import json
import struct
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from spike2_vpx import dof_migration, dof_overlay, spike2_devices, vpmu, vpx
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
        put(devices + index * 24, 0, 0, index, string_list(index, name), 1, kind)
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

    assert [(d.kind, d.number, d.name, d.node) for d in devices] == [
        (COIL, 3, "Left Flipper", 2), (LED, 220, "Speaker 1-R", 2),
        (LED, 221, "Speaker 1-G", 2), (LED, 222, "Speaker 1-B", 2)]
    assert spike2_devices.read(archive, cache) == devices
    assert len(json.loads(cache.read_bytes())["devices"]) == 4


def lamp(number, name):
    return Device(LED, number, name, 2, number)


def rgb(start, name):
    return [lamp(start + offset, f"{name}-{channel}") for offset, channel in enumerate("RGB")]


def test_strips_fall_back_from_blades_to_speakers_to_playfield_to_gi():
    speaker = rgb(220, "Speaker 1")
    playfield = rgb(10, "Left Arrow") + rgb(20, "Right Arrow")
    blades = rgb(303, "Expression Lighting L 2") + rgb(300, "Expression Lighting L 1") + rgb(
        444, "Expression Lighting R 1")

    lights = dof_overlay.lighting(blades + speaker + playfield)
    assert lights.source == "expression lighting"
    assert [pixel["R"] for pixel in lights.left] == [300, 303]
    assert [pixel["R"] for pixel in lights.speaker] == [220]
    assert dof_overlay.lighting(speaker + playfield).source == "speaker lights"
    older = dof_overlay.lighting(blades + speaker, blades_fitted=False)
    assert older.source == "speaker lights"
    lights = dof_overlay.lighting(playfield)
    assert lights.source == "playfield color lamps"
    assert [pixel["R"] for pixel in lights.left] == [10]
    assert [pixel["R"] for pixel in lights.right] == [20]
    lights = dof_overlay.lighting([lamp(1, "Upper GI 1")])
    assert lights.source == "general illumination"
    assert dof_overlay.zone_rules(lights.left, 12, area=False) == "(((L1)>0)) #FFFFFF"


def test_zone_rules_have_no_commas_and_start_at_the_bottom():
    pixels = [{"R": 300, "G": 301, "B": 302}, {"R": 303, "G": 304, "B": 305}]

    rules = dof_overlay.zone_rules(pixels, 12, area=True).split("/")

    assert len(rules) == 2 * len(dof_overlay.COLORS)
    assert not any("," in rule for rule in rules)
    assert rules[0] == "(((L300)>0) and ((L301)=0) and ((L302)=0)) #FF0000 AT50 AH50 AW100"
    assert rules[-1].endswith("#FFFFFF AT0 AH50 AW100")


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
    base = tmp_path / "base/directoutputconfig"
    cabinet(base, ["Flipper Left"])
    (base / "directoutputconfig30.ini").write_text("[Config DOF]\nother,E1\n")
    monkeypatch.setattr(dof_migration, "resolve_vpx_10_9_context",
                        lambda **_: SimpleNamespace(effective_base_dir=tmp_path / "base"))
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
