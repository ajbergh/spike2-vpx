import json
import os
from pathlib import Path
import sys
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import collection, community, platforms, vpmu, vpmu_library


@pytest.fixture(autouse=True)
def clear_library():
    platforms.set_library_catalog({}, {}, None)
    vpmu_library.reset()
    yield
    platforms.set_library_catalog({}, {}, None)
    vpmu_library.reset()


def game(name, description, source, manufacturer="Stern", flags=0, roms=()):
    return {"name": name, "description": description, "manufacturer": manufacturer,
            "source": source, "flags": flags, "roms": list(roms)}


def test_build_catalog_adds_new_spike2_and_external_sets():
    games = [
        game("newgame_100h", "New Game LE (1.00.0)", "spike2.c",
             roms=[{"name": "game", "length": 4, "crc": 1}, {"name": "root/lib/libc.so.6", "length": 2, "crc": 2}]),
        game("newgame_100", "New Game Pro (1.00.0)", "spike2.c", roms=[{"name": "no_game", "length": 1, "crc": 1}]),
        game("newcgc_100", "New CGC (1.00.0)", "cgcpf.c", "Chicago Gaming",
             roms=[{"name": "root/home/pin/pin", "length": 4, "crc": 3}]),
        game("newhaggis_100", "New Haggis (1.00.0)", "fast.c", "Haggis Pinball"),
        game("newgodot_100", "New Barrels (1.00.0)", "fast.c", "Barrels of Fun"),
        game("newpredator_102", "Predator (1.00.2)", "fast.c", "Pinball Brothers",
             roms=[{"name": "game/root/opt/game/pinprog", "length": 4, "crc": 4}]),
        game("newpokemon_089h", "Pokemon LE (0.89.0)", "spike3_sets.inc", flags=8),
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
    assert sets["newgodot_100"]["manufacturer"] == "Barrels of Fun"
    assert sets["newpredator_102"]["platform"] == "pb"
    assert "newpokemon_089h" not in sets and "known_100" not in sets
    assert "skip_100" not in sets and "not_a_driver" not in sets


def test_runtime_overlay_is_merged_bundled_sets_win_and_inspection_works(tmp_path, monkeypatch):
    overlay = {
        "platforms": {
            "newgame_100h": {"platform": "spike2", "title": "New Game LE (1.00.0)", "files": {},
                              "version": "1.00.0", "dynamic": True},
            "newgodot_100": {"platform": "fast", "title": "New Barrels (1.00.0)", "files": {},
                              "version": "1.00.0", "dynamic": True, "manufacturer": "Barrels of Fun"},
        },
        "roms": {
            "newgame_100h": {"name": "newgame_100h", "title": "New Game LE (1.00.0)", "version": "1.00.0",
                              "files": {"game": [4, zlib.crc32(b"game")],
                                        "image.bin": [5, zlib.crc32(b"image")],
                                        "boot/zImage": [6, zlib.crc32(b"kernel")],
                                        "root/lib/libc.so.6": [3, zlib.crc32(b"lib")]}},
        },
    }
    platforms.set_library_catalog(overlay["platforms"], overlay["roms"], "test")
    sets = platforms.data()[1]["sets"]
    assert sets["newgame_100h"]["platform"] == "spike2"
    assert platforms.manufacturer("newgodot_100") == "Barrels of Fun"
    assert platforms.external("newgodot_100") and platforms.built_in_vpmu("newgodot_100")
    listings = {row.rom: row for row in community.platform_listings()}
    assert listings["newgame_100h"].platform == "Stern SPIKE 2"
    assert listings["newgame_100h"].title == "New Game LE (1.00.0)"
    assert listings["newgodot_100"].title == "New Barrels (1.00.0)"
    assert "Barrels of Fun" in platforms.manufacturers()
    # A bundled key is never replaced by the runtime overlay.
    platforms.set_library_catalog({"godzilla_117h": {"platform": "spike2", "title": "bad", "files": {}}}, {}, "test")
    assert platforms.machine("godzilla_117h")["title"] != "bad"
    platforms.set_library_catalog(overlay["platforms"], overlay["roms"], "test")

    (tmp_path / "builder").write_bytes(b"")
    monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "builder")
    monkeypatch.setattr(vpmu, "_catalog", Mock(return_value={}))
    with ZipFile(tmp_path / "newgame.zip", "w") as archive:
        archive.writestr("game", b"game")
        archive.writestr("image.bin", b"image")
        archive.writestr("boot/zImage", b"kernel")
        archive.writestr("root/lib/libc.so.6", b"lib")
    rom = vpmu.inspect_set(tmp_path / "newgame.zip")
    assert (rom.name, rom.title, rom.version) == ("newgame_100h", "New Game LE (1.00.0)", "1.00.0")
    assert vpmu.catalog()["newgame_100h"] == rom

    # Dynamic external sets without ROM metadata are accepted by their set filename.
    fast = tmp_path / "newgodot_100.zip"
    with ZipFile(fast, "w") as archive:
        archive.writestr("anything.txt", b"data")
    assert vpmu.inspect_set(fast).name == "newgodot_100"
    assert vpmu.machine_rom("newgodot_100").files == {}
    assert collection.identify(fast, vpmu.catalog(), []).rom == "newgodot_100"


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
    assert vpmu_library.refresh(setup, query=query) and len(calls) == 1  # same DLL identity: fast path
    cached = json.loads((data / "vpmu-library.json").read_text())
    assert cached["source"]["version"] == "1.9.9" and "fresh_100" in cached["platforms"]
    vpmu_library.reset()
    assert vpmu_library.refresh(setup, query=query)
    assert len(calls) == 1  # same DLL hash: cache reused
    # A different bundled catalog revision invalidates the cached additions.
    cached["bundled"] = "other catalog"
    (data / "vpmu-library.json").write_text(json.dumps(cached))
    vpmu_library.reset()
    assert vpmu_library.refresh(setup, query=query) and len(calls) == 2
    # Same size and timestamp but different bytes: the hash must still miss the cache.
    original = dll.stat()
    dll.write_bytes(b"dll two")
    os.utime(dll, ns=(original.st_atime_ns, original.st_mtime_ns))
    vpmu_library.reset()

    def broken(path):
        raise OSError("bad DLL")

    assert not vpmu_library.refresh(setup, query=broken)
    assert platforms.library_source() is None
    assert "godzilla_117h" in platforms.bundled_sets()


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
    # Inconsistent rows are rejected too: a SPIKE 2 dynamic row needs empty files and game metadata.
    bad["bundled"] = vpmu_library._bundled_key()
    bad["source"] = fixed["source"]
    bad["platforms"] = {"bad_100": {"platform": "spike2", "title": "Bad", "files": {"x": [1, 1]},
                                     "version": "1", "dynamic": True}}
    bad["roms"] = {}
    (data / vpmu_library.CACHE_NAME).write_text(json.dumps(bad))
    vpmu_library.reset()
    calls.clear()
    assert vpmu_library.refresh(setup, query=query) and len(calls) == 1
    assert "bad_100" not in platforms.data()[1]["sets"]


def test_dynamic_set_cache_tracks_builder_and_library_source(tmp_path, monkeypatch):
    overlay = {
        "platforms": {"fresh_100": {"platform": "spike2", "title": "Fresh (1.00.0)", "files": {},
                                      "version": "1.00.0", "dynamic": True}},
        "roms": {"fresh_100": {"name": "fresh_100", "title": "Fresh (1.00.0)", "version": "1.00.0",
                                 "files": {"game": [4, zlib.crc32(b"game")],
                                           "image.bin": [5, zlib.crc32(b"image")],
                                           "boot/zImage": [6, zlib.crc32(b"kernel")]}}},
    }
    platforms.set_library_catalog(overlay["platforms"], overlay["roms"], "source-one")
    source = tmp_path / "fresh.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("game", b"game")
        archive.writestr("image.bin", b"image")
        archive.writestr("boot/zImage", b"kernel")
    rom = vpmu.machine_rom("fresh_100")
    home = tmp_path / "home"
    cache = {}
    monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "missing-builder")
    assert vpmu.prepare(source, home, rom, rom.name, Mock(), cache) == rom
    target = home / "roms" / "fresh_100.zip"
    original = vpmu.inspect_set

    def counted(path, *args, **kwargs):
        raise AssertionError("verified imported set was re-read")

    monkeypatch.setattr(vpmu, "inspect_set", counted)
    assert vpmu.prepare(target, home, rom, rom.name, Mock(), cache) == rom
    assert vpmu.cache_builder() == [None, "source-one"]
    monkeypatch.setattr(vpmu, "inspect_set", original)
    game = Mock(image=str(source), imported_set="", title="Fresh")
    assert collection.cache_path(game, {"vpmu_cache": cache}) == target
    platforms.set_library_catalog(overlay["platforms"], overlay["roms"], "source-two")
    assert vpmu.cache_builder() == [None, "source-two"]
    assert collection.cache_path(game, {"vpmu_cache": cache}) is None
    # External-only dynamic sets also invalidate cached imports.
    platforms.set_library_catalog(
        {"predator_102": {"platform": "pb", "title": "Predator (1.0.2)", "files": {},
                          "version": "1.0.2", "dynamic": True}}, {}, "external-only")
    assert platforms.library_roms() == {}
    assert vpmu.cache_builder() == [None, "external-only"]


def test_zero_expected_crc_matches_by_length_only(tmp_path):
    platforms.set_library_catalog(
        {"fresh_100": {"platform": "spike2", "title": "Fresh (1.00.0)", "files": {},
                        "version": "1.00.0", "dynamic": True},
         "newext_100": {"platform": "fast", "title": "New Ext", "files": {"anything.bin": [4, 0]},
                        "version": "1.0", "dynamic": True}},
        {"fresh_100": {"name": "fresh_100", "title": "Fresh (1.00.0)", "version": "1.00.0",
                        "files": {"game": [4, 0], "image.bin": [5, zlib.crc32(b"image")],
                                  "boot/zImage": [6, zlib.crc32(b"kernel")]}}},
        "source")
    source = tmp_path / "fresh.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("game", b"game")  # CRC is not 0, but the expected CRC is unknown
        archive.writestr("image.bin", b"image")
        archive.writestr("boot/zImage", b"kernel")
    assert vpmu.inspect_set(source).name == "fresh_100"
    external = tmp_path / "renamed-ext.zip"
    with ZipFile(external, "w") as archive:
        archive.writestr("anything.bin", b"data")
    assert platforms.identify_zip({"anything.bin": (4, zlib.crc32(b"data"))}) == "newext_100"
    assert collection.identify(external, vpmu.catalog(), []).rom == "newext_100"


def installed_vpmu_dll():
    """A real vpmu64.dll explicitly selected by SPIKE2_VPMU_DLL, or None to skip."""
    explicit = os.environ.get("SPIKE2_VPMU_DLL")
    if not explicit:
        return None
    path = Path(explicit)
    return path if path.is_file() else None


def test_real_vpmu_query_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("SPIKE2_VPMU_DLL", raising=False)
    assert installed_vpmu_dll() is None


def test_real_installed_vpmu_library_query_when_available(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("VPMU library queries require Windows")
    dll = installed_vpmu_dll()
    if dll is None:
        pytest.skip("Set SPIKE2_VPMU_DLL to a real vpmu64.dll to run this test")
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
    cache = json.loads((tmp_path / vpmu_library.CACHE_NAME).read_text(encoding="utf-8"))
    assert cache["source"]["sha256"] == digest
    assert all(row["platform"] in platforms.NAMES for row in cache["platforms"].values())
    assert set(platforms.bundled_sets()) <= set(platforms.data()[1]["sets"])


def test_runtime_discovered_sets_trust_vpmu_validation(tmp_path, monkeypatch):
    from spike2_vpx.player import Player
    from spike2_vpx_setup import Setup

    overlay = {
        "platforms": {
            "fresh_100": {"platform": "spike2", "title": "Fresh (1.00.0)", "files": {},
                          "version": "1.00.0", "dynamic": True},
            "predator_102": {"platform": "pb", "title": "Predator (1.0.2)", "files": {},
                             "version": "1.0.2", "dynamic": True, "manufacturer": "Pinball Brothers"},
        },
        "roms": {
            "fresh_100": {"name": "fresh_100", "title": "Fresh (1.00.0)", "version": "1.00.0",
                          "files": {"game": [4, 1], "image.bin": [5, 2], "boot/zImage": [6, 3]}},
        },
    }
    platforms.set_library_catalog(overlay["platforms"], overlay["roms"], "test")
    monkeypatch.setattr(vpmu, "BUILDER", tmp_path / "missing-builder")

    # Deliberately wrong contents, compressed entries and a renamed file: VPMU owns validation
    # for sets reported by its installed library.
    source = tmp_path / "unrelated-download.zip"
    with ZipFile(source, "w") as archive:
        archive.writestr("anything.bin", b"not the catalog CRC", compress_type=8)
    assert vpmu.inspect_set(source, expected="predator_102").name == "predator_102"
    assert vpmu.inspect_set(source, expected="fresh_100").title == "Fresh (1.00.0)"
    assert vpmu.inspect_set(source, expected="fresh_100").version == "1.00.0"

    named = tmp_path / "predator_102.zip"
    with ZipFile(named, "w") as archive:
        archive.writestr("game/root/opt/game/pinprog", b"wrong", compress_type=8)
    assert vpmu.inspect_set(named).name == "predator_102"
    assert collection.identify(named, vpmu.catalog(), []).rom == "predator_102"

    setup = Setup(tmp_path / "data", log_to_file=False)
    player = Player(setup)
    home = tmp_path / "pinmame"
    home.mkdir()
    monkeypatch.setattr(player, "import_home", lambda: home)
    game, _ = player.prepare_image(source, progress=None, expected_set="predator_102")
    assert (game.imported_set, game.title) == ("predator_102", "predator_102")
    assert Path(game.image).is_file()
