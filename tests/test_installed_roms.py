from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile
import zlib

from spike2_vpx import platforms, readiness, vpmu
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup

FILES = {"game": b"game", "image.bin": b"image", "boot/zImage": b"kernel"}
ROM = vpmu.RomSet("dpool_116", "deadpool_pro", "1.16.0",
                  {name: (len(data), zlib.crc32(data)) for name, data in FILES.items() if name == "game"})


def write_zip(path, files, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", **options) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


def installed(tmp_path, player):
    with patch.object(player, "import_home", return_value=tmp_path), \
            patch.object(vpmu, "catalog", return_value={ROM.name: ROM}):
        return player.installed_games()


def test_only_supported_sets_named_as_vpx_loads_them_are_installed(tmp_path):
    player = Player(Setup(tmp_path / "data", log_to_file=False))
    roms = tmp_path / "roms"
    good = write_zip(roms / "dpool_116.zip", FILES)
    write_zip(roms / "renamed.zip", FILES)
    write_zip(roms / "mm_109c.zip", {"mm_1_09c.bin": b"ordinary PinMAME set"})
    (roms / "broken.zip").write_bytes(b"not a zip")

    with patch.object(ZipFile, "testzip", side_effect=AssertionError("read ROM data")):
        games = installed(tmp_path, player)

    assert games == [Game("deadpool_pro", str(good), imported_set="dpool_116", image_version="1.16.0")]
    assert player.library() == []

    write_zip(good, FILES, compression=ZIP_DEFLATED)  # VPMU cannot load it
    assert installed(tmp_path, player) == []


def test_external_platform_sets_are_installed_and_spike1_is_not(tmp_path):
    player = Player(Setup(tmp_path / "data", log_to_file=False))
    sets = {"cgc_demo": {"platform": "cgc", "title": "Demo", "files": {"a.bin": [1, zlib.crc32(b"a")]}},
            "s1_demo": {"platform": "spike1", "title": "Old", "files": {"b.bin": [1, zlib.crc32(b"b")]}}}
    write_zip(tmp_path / "roms/cgc_demo.zip", {"a.bin": b"a"})
    write_zip(tmp_path / "roms/s1_demo.zip", {"b.bin": b"b"})

    with patch.object(platforms, "data", return_value=(platforms.NAMES, {"sets": sets})):
        games = installed(tmp_path, player)

    assert [game.imported_set for game in games] == ["cgc_demo"]


def test_unset_pinmame_folder_lists_nothing(tmp_path):
    player = Player(Setup(tmp_path, log_to_file=False))
    with patch.object(player, "import_home", side_effect=ValueError("Set PinMAME Folder")):
        assert player.installed_games() == []


def test_library_lists_an_installed_set_until_it_has_an_entry():
    found = Game("deadpool_pro", "roms/dpool_116.zip", imported_set="dpool_116")

    def library(*games):
        return readiness.Library(games, {}, readiness.Profile(), lambda _: True, installed=[found])

    assert library().unpaired == [found]
    assert library().installed == library().images == {"dpool_116"}
    saved = Game("deadpool_pro", "elsewhere.zip", imported_set="dpool_116")
    assert library(saved).unpaired == []
    assert library(saved).installed == {"dpool_116"}
    card = Game("deadpool_pro", "card.raw")
    assert library(card).unpaired == []
    missing = readiness.Library([card], {}, readiness.Profile(), lambda path: path != "card.raw",
                                installed=[found])
    assert missing.unpaired == [found]
    gone = readiness.Library((), {}, readiness.Profile(), lambda _: False, installed=[found])
    assert not gone.unpaired and not gone.installed


def test_installed_games_cache_avoids_reopening_unchanged_roms(tmp_path):
    player = Player(Setup(tmp_path / "data", log_to_file=False))
    roms = tmp_path / "roms"
    good = write_zip(roms / "dpool_116.zip", FILES)
    calls = []
    original = vpmu.inspect_set

    def counted(path, *args, **kwargs):
        calls.append(path)
        return original(path, *args, **kwargs)

    with patch.object(player, "import_home", return_value=tmp_path), \
            patch.object(vpmu, "catalog", return_value={ROM.name: ROM}), \
            patch.object(vpmu, "inspect_set", side_effect=counted):
        first = player.installed_games()
        second = player.installed_games()
        write_zip(good, FILES, compression=ZIP_DEFLATED)
        third = player.installed_games()
    assert first == second == [Game("deadpool_pro", str(good), imported_set="dpool_116", image_version="1.16.0")]
    assert len(calls) == 2 and third == []
    assert (tmp_path / "data" / "installed-roms.json").is_file()
