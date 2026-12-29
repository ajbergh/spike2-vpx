import json
import os
from pathlib import Path
import sys
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import platforms, vpmu, vpmu_library


@pytest.fixture(autouse=True)
def clear_library(monkeypatch):
    platforms.set_library_catalog({}, {}, None)
    vpmu_library.reset()
    yield
    platforms.set_library_catalog({}, {}, None)
    vpmu_library.reset()


def game(name, description, source, manufacturer="Stern", flags=0, roms=()):
    return {"name": name, "description": description, "manufacturer": manufacturer,
            "source": source, "flags": flags, "roms": list(roms)}


def test_build_catalog_adds_new_spike2_external_and_spike3_sets():
    games = [
        game("newgame_100h", "New Game LE (1.00.0)", "spike2.c",
             roms=[{"name": "game", "length": 4, "crc": 1}, {"name": "root/lib/libc.so.6", "length": 2, "crc": 2}]),
        game("newgame_100", "New Game Pro (1.00.0)", "spike2.c", roms=[{"name": "no_game", "length": 1, "crc": 1}]),
        game("newcgc_100", "New CGC (1.00.0)", "cgcpf.c", "Chicago Gaming",
             roms=[{"name": "root/home/pin/pin", "length": 4, "crc": 3}]),
        game("newhaggis_100", "New Haggis (1.00.0)", "fast.c", "Haggis Pinball"),
        game("newgodot_100", "New Barrels (1.00.0)", "fast.c", "Barrels of Fun"),
        game("newpredator_102", "Predator (1.00.2)", "fast.c", "Pinball Brothers"),
        game("newpokemon_089h", "Pokemon LE (0.89.0, Spike 3 experimental)", "spike3_sets.inc", flags=8),
        game("skip_100", "Unknown (1.0)", "other.c"),
        game("not_a_driver", "Container", "spike2.c", flags=0x4000),
        game("known_100", "Known (1.0)", "spike2.c", roms=[{"name": "game", "length": 1, "crc": 1}]),
    ]
    result = vpmu_library.build_catalog(games, {"known_100": {"platform": "spike2"}})
    sets = result["platforms"]
    assert "newgame_100" not in sets  # no game ROM: cannot validate a SPIKE 2 card/set
    assert sets["newgame_100h"] == {
        "platform": "spike2", "title": "New Game LE (1.00.0)", "files": {},
        "version": "1.00.0", "dynamic": True}
    assert result["roms"]["newgame_100h"]["files"] == {
        "game": [4, 1], "root/lib/libc.so.6": [2, 2]}
    assert sets["newcgc_100"]["platform"] == "cgc"
    assert sets["newcgc_100"]["files"] == {"root/home/pin/pin": [4, 3]}
    assert sets["newhaggis_100"]["platform"] == "mpf"
    assert sets["newgodot_100"]["platform"] == "fast"
    assert sets["newpredator_102"]["platform"] == "pb"
    assert sets["newpokemon_089h"] == {
        "platform": "spike3", "title": "Pokemon LE (0.89.0)", "files": {},
        "version": "0.89.0", "dynamic": True}
    assert "known_100" not in sets and "skip_100" not in sets and "not_a_driver" not in sets


def test_runtime_overlay_is_merged_but_bundled_sets_win_and_validation_works(tmp_path):
    vpmu_library_score = {
        "platforms": {
            "newgame_100h": {"platform": "spike2", "title": "New Game LE (1.00.0)", "files": {},
                              "version": "1.00.0", "dynamic": True},
            "newpokemon_089h": {"platform": "spike3", "title": "Pokemon LE (0.89.0)", "files": {},
                                 "version": "0.89.0", "dynamic": True},
            "newgodot_100": {"platform": "fast", "title": "New Barrels (1.00.0)", "files": {},
                              "version": "1.00.0", "dynamic": True, "manufacturer": "Barrels of Fun"},
        },
        "roms": {
            "newgame_100h": {"name": "newgame_100h", "title": "New Game LE (1.00.0)", "version": "1.00.0",
                              "files": {"game": [4, zlib.crc32(b"game")],
                                        "root/lib/libc.so.6": [3, zlib.crc32(b"lib")]}},
        },
    }
    platforms.set_library_catalog(vpmu_library_score["platforms"], vpmu_library_score["roms"], "test")
    sets = platforms.data()[1]["sets"]
    assert sets["newgame_100h"]["platform"] == "spike2"
    assert platforms.manufacturer("newgodot_100") == "Barrels of Fun"
    assert platforms.external("newpokemon_089h") and platforms.built_in_vpmu("newpokemon_089h")
    # A bundled key is never replaced by the runtime overlay.
    platforms.set_library_catalog({"godzilla_117h": {"platform": "spike3", "title": "bad", "files": {}}}, {}, "test")
    assert platforms.machine("godzilla_117h")["platform"] == "spike2"
    platforms.set_library_catalog(vpmu_library_score["platforms"], vpmu_library_score["roms"], "test")

    static = Mock(return_value={})
    monkeypatch = pytest.MonkeyPatch()
    (tmp_path / "builder").write_bytes(b"")
    monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "builder")
    monkeypatch.setattr(vpmu, "_catalog", static)
    try:
        with ZipFile(tmp_path / "newgame.zip", "w") as archive:
            archive.writestr("game", b"game")
            archive.writestr("image.bin", b"image")
            archive.writestr("boot/zImage", b"kernel")
            archive.writestr("root/lib/libc.so.6", b"lib")
        rom = vpmu.inspect_set(tmp_path / "newgame.zip")
        assert (rom.name, rom.version) == ("newgame_100h", "1.00.0")
        s3 = tmp_path / "newpokemon_089h.zip"
        with ZipFile(s3, "w") as archive:
            archive.writestr("games/pokemon_le/game", b"game")
            archive.writestr("lib/ld-linux-aarch64.so.1", b"loader")
        assert vpmu.inspect_set(s3).name == "newpokemon_089h"
        fast = tmp_path / "newgodot_100.zip"
        with ZipFile(fast, "w") as archive:
            archive.writestr("anything.txt", b"data")
        assert vpmu.inspect_set(fast).name == "newgodot_100"
    finally:
        monkeypatch.undo()


def test_refresh_queries_once_caches_and_falls_back_on_failure(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    dll = tmp_path / "plugins/vpmu/vpmu64.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"dll one")
    setup = Mock(data=data, log=Mock())
    setup.vpx_executable.return_value = tmp_path / "VPX.exe"
    setup.dof_arguments.return_value = ""
    monkeypatch.setattr(vpmu_library, "plugin_dll", lambda *_: (dll, "1.9.9"))
    calls = []
    def query(path):
        calls.append(path)
        return [game("fresh_100", "Fresh (1.00.0)", "spike2.c",
                     roms=[{"name": "game", "length": 1, "crc": 1}])]
    assert vpmu_library.refresh(setup, query=query)
    assert len(calls) == 1 and platforms.machine("fresh_100")["platform"] == "spike2"
    cached = json.loads((data / "vpmu-library.json").read_text())
    assert cached["source"]["version"] == "1.9.9" and "fresh_100" in cached["platforms"]
    vpmu_library.reset()
    assert vpmu_library.refresh(setup, query=query)
    assert len(calls) == 1  # same DLL hash: cache reused
    dll.write_bytes(b"dll two")
    vpmu_library.reset()
    def broken(path):
        raise OSError("bad DLL")
    assert not vpmu_library.refresh(setup, query=broken)
    assert platforms.library_source() is None
    assert "godzilla_117h" in platforms.bundled_sets()


def installed_vpmu_dll():
    """A real vpmu64.dll on this machine, or None when the test should skip."""
    candidates = []
    explicit = os.environ.get("SPIKE2_VPMU_DLL")
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(Path(__file__).resolve().parents[1] / "plugins/vpmu/vpmu64.dll")
    settings_path = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Spike2Vpx/setup.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        exe = settings.get("vpx_exe")
        if isinstance(exe, str) and exe:
            candidates.append(Path(exe).parent / "plugins/vpmu/vpmu64.dll")
    except (OSError, ValueError, TypeError):
        pass
    if os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "VPinballX/10.9/plugins/vpmu/vpmu64.dll")
    return next((path for path in candidates if path.is_file()), None)


def test_real_installed_vpmu_library_query_when_available(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("VPMU library queries require Windows")
    dll = installed_vpmu_dll()
    if dll is None:
        pytest.skip("No installed vpmu64.dll found")

    games = vpmu_library.query_dll(dll)
    assert games and all(isinstance(game["name"], str) for game in games)
    assert all(game["name"].islower() and all(c.isalnum() or c == "_" for c in game["name"])
               for game in games)
    sources = {game["source"] for game in games if game["source"]}
    assert sources, "the real VPMU library exposed no driver source names"

    built = vpmu_library.build_catalog(games, {})
    assert built["platforms"] and built["roms"]
    assert any(row["platform"] == "spike2" for row in built["platforms"].values())
    spike2 = next((game for game in games if game["source"] == "spike2.c"
                   and any(rom["name"] == "game" for rom in game["roms"])), None)
    assert spike2 is not None
    files = built["roms"][spike2["name"]]["files"]
    assert files["game"][0] > 0 and files["game"][1] != 0

    setup = Mock(data=tmp_path, log=Mock())
    setup.vpx_executable.return_value = dll.parent.parent / "VPinballX_BGFX64.exe"
    setup.dof_arguments.return_value = ""
    monkeypatch.setattr(vpmu_library, "plugin_dll", lambda *_: (dll, "real"))
    assert vpmu_library.refresh(setup)
    digest = vpmu_library._digest(dll)
    assert platforms.library_source() == digest
    assert any(name.startswith("spike2") or name.startswith("spike3") for name in sources)
    cache = json.loads((tmp_path / vpmu_library.CACHE_NAME).read_text(encoding="utf-8"))
    assert cache["source"]["sha256"] == digest
    assert all(row["platform"] in platforms.NAMES for row in cache["platforms"].values())
    assert set(platforms.bundled_sets()) <= set(platforms.data()[1]["sets"])


def test_malformed_cache_is_rejected_and_requeried(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    dll = tmp_path / "plugins/vpmu/vpmu64.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"dll bytes")
    setup = Mock(data=data, log=Mock())
    setup.vpx_executable.return_value = tmp_path / "VPX.exe"
    setup.dof_arguments.return_value = ""
    monkeypatch.setattr(vpmu_library, "plugin_dll", lambda *_: (dll, "1.0"))
    digest = vpmu_library._digest(dll)
    bad = {"version": vpmu_library.CACHE_VERSION,
           "source": {"dll": str(dll.resolve()), "size": dll.stat().st_size,
                      "mtime_ns": dll.stat().st_mtime_ns, "sha256": digest, "version": "1.0"},
           "platforms": {"bad_100": "not-a-row"}, "roms": {"badspike2": {"files": "bad"}}}
    (data / vpmu_library.CACHE_NAME).write_text(json.dumps(bad))
    calls = []
    def query(path):
        calls.append(path)
        return [game("fixed_100", "Fixed (1.00.0)", "spike2.c",
                     roms=[{"name": "game", "length": 1, "crc": 1}])]
    assert vpmu_library.refresh(setup, query=query)
    assert len(calls) == 1
    assert platforms.machine("fixed_100")["platform"] == "spike2"
    fixed = json.loads((data / vpmu_library.CACHE_NAME).read_text())
    assert fixed["version"] == vpmu_library.CACHE_VERSION and "fixed_100" in fixed["platforms"]


def test_imported_set_prepare_reuses_verified_cache_without_rehashing(tmp_path, monkeypatch):
    source = tmp_path / "swars_098h.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("games/star_wars_2025_le/game", b"unverified")
        archive.writestr("lib/ld-linux-aarch64.so.1", b"loader")
    rom = vpmu.machine_rom("swars_098h")
    home = tmp_path / "home"
    cache = {}
    monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "missing-builder")
    assert vpmu.prepare(source, home, rom, rom.name, Mock(), cache) == rom
    target = home / "roms" / "swars_098h.zip"
    original = vpmu.inspect_set
    def counted(path, *args, **kwargs):
        raise AssertionError("verified imported set was re-read")
    monkeypatch.setattr(vpmu, "inspect_set", counted)
    assert vpmu.prepare(target, home, rom, rom.name, Mock(), cache) == rom
    monkeypatch.setattr(vpmu, "inspect_set", original)
