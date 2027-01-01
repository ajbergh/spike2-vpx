"""Backup, cache and platform checks with synthetic assets."""

from dataclasses import asdict
import json
from pathlib import Path

import pytest

from spike2_vpx import collection as lib, community, support, vpmu
from spike2_vpx.player import Game, Player, game_from_row
from spike2_vpx_setup import Setup


@pytest.fixture
def player(tmp_path):
    return Player(Setup(tmp_path, log_to_file=False))


def test_originals_and_vpmu_set_survive_backup(tmp_path):
    game = Game("godzilla_le", str(tmp_path / "image.zip"), vpmu_table=str(tmp_path / "play.vpx"),
                imported_set="godzilla_116h", vpmu_original=str(tmp_path / "original.vpx"))
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(support.backup({"games": [asdict(game)]})))
    assert game_from_row(support.read_backup(path)["preferences"]["games"][0]) == game


def test_vpmu_cache_matches_card_through_path_alias(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    image = source / "card.raw"
    image.write_bytes(b"card")
    link = tmp_path / "linked-source"
    try:
        link.symlink_to(source, target_is_directory=True)
        image_path = link / image.name
    except OSError:
        image_path = source / ".." / source.name / image.name

    cache = tmp_path / "vpmu" / "set.zip"
    cache.parent.mkdir()
    cache.write_bytes(b"cached set")
    builder = tmp_path / "vpmu-rombuilder.exe"
    builder.touch()
    monkeypatch.setattr(vpmu, "BUILDER", builder)
    game = Game("godzilla_le", str(image_path))
    signatures = [vpmu.signature(Path(game.image)), vpmu.signature(cache), vpmu.signature(builder)]

    assert lib.cached(game, {"vpmu_cache": {str(cache): signatures}}) == cache.stem


def test_the_machine_list_covers_the_catalog_and_names_each_maker():
    from spike2_vpx import platforms

    rows = community.platform_listings()
    assert {row.rom for row in rows} == set(platforms.data()[1]["sets"])
    assert {platforms.manufacturer(row.rom) for row in rows} == {
        "Stern", "Chicago Gaming", "Pedretti Gaming", "Spooky Pinball", "American Pinball", "Dutch Pinball",
        "Barrels of Fun", "Haggis Pinball", "Heighway Pinball", "HEXA Pinball", "Pinball Brothers"}
    for key in ("tank_260727b", "okto_220919", "lov_250827", "bbq_240704"):
        assert platforms.manufacturer(key) == "American Pinball"
    for key in ("t3m_1002", "spacehunt_0998"):
        assert (platforms.machine(key)["platform"], platforms.manufacturer(key)) == ("mpf", "HEXA Pinball")
    for key in ("alienh_14", "alienh_18"):
        assert (platforms.machine(key)["platform"], platforms.manufacturer(key)) == ("pb", "Heighway Pinball")
    assert {row.rom for row in rows if row.platform == "Chicago Gaming"} == {
        "pulpf_102", "pulpf_104", "ccr_115", "ccr_117", "mmr_300", "afmr_100", "mbr_103"}
    assert all("builder only" in row.detail for row in rows if row.platform == "Stern SPIKE 1")
    assert platforms.machine("bm66_114s") == {"platform": "spike2", "title": "Batman 66 SLE 1.14.0", "files": {}}


@pytest.mark.parametrize("key,loader", [("afmr_100", "WPC"), ("fh2_11", "wpc"), ("pulpf_102", "cgc"),
                                        ("gbust_117h", "spike1")])
def test_other_platform_discovery_is_distinct_from_playback(key, loader):
    from spike2_vpx import platforms

    _names, data = platforms.data()
    row = data["sets"][key]
    members = {k: tuple(v) for k, v in row["files"].items()}
    assert platforms.identify_zip(members) == key
    members.pop(next(iter(members)))
    assert platforms.identify_zip(members) != key
    script = f'Const cGameName = "{key}"\nLoadVPMALT "", "{loader}.vbs", 3.61'
    assert not vpmu.script_set(script)
    assert platforms.identify_script(script) == key
    assert not platforms.identify_script(script.replace(key, "unknown"))
