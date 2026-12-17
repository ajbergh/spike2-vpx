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
    return Player(Setup(tmp_path, log_to_file=False), prune=False)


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
    assert len(result["files"]) == 4
    assert rows["VPMU"]["rom"] == rows["ROM"]["rom"] == "godzilla_116"
    assert rows["ROM"]["evidence"] == "ZIP metadata"
    assert rows["DIF"]["evidence"] == "Suggested by name"
    assert rows["Card ZIP"]["title"] == "godzilla_le"
    lib.save_scan(tmp_path, result)
    assert lib.load_scan(tmp_path) == result


def test_restore_preserves_other_preferences_and_checks_script(player, tmp_path, monkeypatch):
    game = Game("godzilla_pro", str(tmp_path / "game.raw"), preferred_engine="vpmu",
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
        lib.restore(player, current, previous, Mock())
    assert player.library() == [current]
    check.side_effect = None
    restored = lib.restore(player, current, previous, Mock())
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


def test_pinned_data_only_catalog(tmp_path):
    snapshot = json.loads((community.CATALOGS / "pad.json").read_bytes())
    assert len(snapshot["commit"]) == 40 and "MIT License" in snapshot["license"]
    assert all(set(row) == {"title", "map_id", "versions", "author", "name", "url", "file"}
               for row in snapshot["tables"])
    rows, dates = community.listings(tmp_path, [], [])
    assert "PAD " in dates
    assert list(community.matches(rows, "deadpool", "PAD data"))
    if (community.CATALOGS.parent / "vpmu-patcher").exists():
        assert list(community.matches(rows, "godzilla", "Patcher"))


def test_prepare_unspike_in_private_folder(player, tmp_path, monkeypatch):
    source = tmp_path / "external" / "original.vpx"
    source.parent.mkdir()
    source.write_bytes(b"before")
    game = Game("godzilla_le", "image.raw", vpmu_table="preserve.vpx", preferred_engine="vpmu")
    monkeypatch.setattr(lib.play_spike2, "embedded_script", lambda path: "")
    def prepare(game, path, progress, choose_map):
        assert path.parent != source.parent and path.read_bytes() == b"before"
        target = path.with_name("patched.vpx")
        target.write_bytes(b"after")
        return replace(game, table=str(target), original_table=str(path))
    monkeypatch.setattr(player, "prepare_table", prepare)
    result = lib.prepare_copy(player, game, source, Mock(), None)
    assert Path(result.table).read_bytes() == b"after" and result.original_table == str(source)
    assert result.vpmu_table == game.vpmu_table and not result.uses_vpmu
    assert list(source.parent.iterdir()) == [source]


def test_alternate_platform_data_and_filtering(tmp_path):
    from spike2_vpx import platforms

    rows, _ = community.listings(tmp_path, [], [])
    assert len(platforms.options()) == 14
    assert all(list(community.matches(rows, "", platform=name)) for name in platforms.options()[1:])
    chicago = list(community.matches(rows, "", "VPMU", "Chicago Gaming"))
    assert {r.rom for r in chicago} == {"pulpf_102", "ccr_115", "ccr_117", "mmr_300", "afmr_100", "mbr_103"}
    assert next(community.matches(rows, "fh2_11", "VPMU")).platform == "Pedretti Gaming"
    assert all("builder only" in row.detail for row in community.matches(rows, "", "VPMU", "Stern SPIKE 1"))
    assert next(community.matches(rows, "pulpf_102", "PAD data")).title == "Pulp Fiction"
    assert next(community.matches(rows, "Harry Potter", "PAD data")).title == "Harry Potter"
    assert not list(community.matches(rows, "Pulp Fiction", platform="Stern SPIKE 2"))


@pytest.mark.parametrize("key,loader", [("afmr_100", "WPC"), ("fh2_11", "wpc"), ("pulpf_102", "cgc"),
                                        ("gbust_117h", "spike1")])
def test_other_platform_discovery_is_distinct_from_playback(key, loader, tmp_path):
    from spike2_vpx import platforms

    names, _, data = platforms.data()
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
