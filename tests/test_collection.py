"""Inventory and pairing checks with synthetic assets."""

from dataclasses import asdict, replace
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile
import zlib

import pytest

from spike2_vpx import collection as lib, community, support, vpmu
from spike2_vpx.player import Game, Player, game_from_row
from spike2_vpx_setup import Setup


@pytest.fixture
def player(tmp_path):
    return Player(Setup(tmp_path, log_to_file=False))


def test_discovery_separates_script_zip_and_name(tmp_path, monkeypatch):
    table = tmp_path / "unrelated.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(
        '\' PAD.Controller\nConst cGameName = "godzilla_116"\nLoadVPMALT "", "spike2.vbs", 3.61')
    rom = vpmu.RomSet("godzilla_116", "godzilla_pro", "1.16.0", {"game": (4, zlib.crc32(b"test"))})
    monkeypatch.setattr(vpmu, "BUILDER", table)
    monkeypatch.setattr(vpmu, "catalog", lambda: {rom.name: rom})
    with ZipFile(tmp_path / "renamed.zip", "w") as file:
        file.writestr("game", b"test")
        file.writestr("image.bin", b"assets")
    patch = tmp_path / "Godzilla limited edition.dif"
    patch.touch()
    with ZipFile(tmp_path / "godzilla_le-1_16_0.zip", "w") as file:
        file.writestr("godzilla_le-1_16_0.raw", b"test")
    (tmp_path / "damaged.zip").touch()
    before = sorted(tmp_path.iterdir())
    result = lib.scan([tmp_path, tmp_path], ["Godzilla LE"], Mock())
    assert before == sorted(tmp_path.iterdir())
    assert len(result["errors"]) == 1
    rows = {entry["kind"]: entry for entry in result["files"]}
    assert len(result["files"]) == 3
    assert rows["VPMU"]["rom"] == rows["ROM"]["rom"] == "godzilla_116"
    assert rows["ROM"]["evidence"] == "ZIP metadata"
    assert "DIF" not in rows
    assert rows["Card ZIP"]["title"] == "godzilla_le"
    lib.save_scan(tmp_path, result)
    assert lib.load_scan(tmp_path) == result
    old = {"kind": "DIF", "path": str(patch), "title": "godzilla_le"}
    lib.save_scan(tmp_path, {**result, "files": [*result["files"], old]})
    assert lib.load_scan(tmp_path) == result


def test_restore_preserves_other_preferences_and_checks_script(player, tmp_path, monkeypatch):
    game = Game("godzilla_pro", str(tmp_path / "game.raw"),
                vpmu_table=str(tmp_path / "first.vpx"), vpmu_original=str(tmp_path / "base.vpx"))
    Path(game.vpmu_table).touch()
    player.save(game)
    current = replace(game, vpmu_table=str(tmp_path / "second.vpx"), favorite=True)
    player.save(current)
    previous, = lib.history(current, player.setup.settings)
    assert previous == game
    check = Mock(side_effect=ValueError("Wrong ROM"))
    monkeypatch.setattr(vpmu, "table_set", check)
    with pytest.raises(ValueError, match="Wrong ROM"):
        lib.restore(player, current, previous)
    assert player.library() == [current]
    check.side_effect = None
    restored = lib.restore(player, current, previous)
    assert restored.favorite and restored.vpmu_table == game.vpmu_table
    assert restored.vpmu_original == game.vpmu_original
    assert next(lib.history(game, player.setup.settings)) == current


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


def test_listings_hold_local_pairings_and_the_vpmu_catalog(tmp_path):
    game = Game("deadpool_le", str(tmp_path / "card.raw"), vpmu_table=str(tmp_path / "Deadpool.vpx"))
    rows, dates = community.listings(tmp_path, [game, Game("jaws_le", "card.raw")])
    local = [row for row in rows if row.source == "Local"]
    assert [row.title for row in local] == ["Deadpool.vpx"] and local[0].detail.startswith("VPMU")
    assert "VPMU " in dates
    assert {row.source for row in rows} <= {"Local", "VPMU", "VPS", "VRRooms", *community.WORKSHEETS}
    assert not (community.CATALOGS / "pad.json").exists()


def test_alternate_platform_data_and_filtering(tmp_path):
    from spike2_vpx import platforms

    rows, _ = community.listings(tmp_path, [])
    assert len(platforms.options()) == 6
    assert all(list(community.matches(rows, "", platform=name)) for name in platforms.options()[1:])
    chicago = list(community.matches(rows, "", "VPMU", "Chicago Gaming"))
    assert {r.rom for r in chicago} == {"pulpf_102", "pulpf_104", "ccr_115", "ccr_117", "mmr_300", "afmr_100", "mbr_103"}
    assert next(community.matches(rows, "fh2_11", "VPMU")).platform == "Pedretti Gaming"
    assert all("builder only" in row.detail for row in community.matches(rows, "", "VPMU", "Stern SPIKE 1"))
    assert next(community.matches(rows, "pulpf_102", "VPMU")).title.startswith("Pulp Fiction")
    assert not list(community.matches(rows, "Pulp Fiction", platform="Stern SPIKE 2"))


@pytest.mark.parametrize("key,loader", [("afmr_100", "WPC"), ("fh2_11", "wpc"), ("pulpf_102", "cgc"),
                                        ("gbust_117h", "spike1")])
def test_other_platform_discovery_is_distinct_from_playback(key, loader, tmp_path):
    from spike2_vpx import platforms

    names, data = platforms.data()
    row = data["sets"][key]
    members = {k: tuple(v) for k, v in row["files"].items()}
    assert platforms.identify_zip(members) == key
    members.pop(next(iter(members)))
    assert platforms.identify_zip(members) != key
    table = tmp_path / "example.vpx"
    script = f'Const cGameName = "{key}"\nLoadVPMALT "", "{loader}.vbs", 3.61'
    table.with_suffix(".vbs").write_text(script)
    item = lib.identify(table, {}, [])
    assert item.rom == key and item.platform == names[row["platform"]]
    assert not vpmu.script_set(script)
    assert not platforms.identify_script(script.replace(key, "unknown"))
