import json
from pathlib import Path
from dataclasses import replace

import pytest

from spike2_vpx import migration as m
from spike2_vpx.player import Player
from spike2_vpx_setup import Setup


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "UnSpike"
    for folder in ("roms", "vpx", "config", "nvram", "compat/vpx"):
        (root / folder).mkdir(parents=True)
    (root / "nvram/game").write_bytes(b"private")
    (root / "roms/card.raw").touch()
    table = root / "vpx/mod (UnSpike).vpx"
    table.touch()
    table.with_suffix(".vbs").write_text(m.vpmu_patch.SHADOW_MARKERS[1] +
        '\nSet Controller = CreateObject("UnSpike.Controller")\nController.GameName = "mod"')
    mapping = root / "compat/vpx/mod.shadow.json"
    mapping.write_text(json.dumps(dict(title="mod", game="test", switches={}, trough={"balls": 6})))
    monkeypatch.setattr(m.padvpx, "maps", lambda: {})
    monkeypatch.setattr(m.native_session, "configured_runtime", lambda: root)
    monkeypatch.setattr(m.native_card, "identify_game", lambda *args: "test")
    monkeypatch.setattr(m.vpmu, "catalog", lambda: {"abc": m.vpmu.RomSet("abc", "test", "1", {})})
    return root, Player(Setup(tmp_path / "profile", log_to_file=False), prune=False)


def scan(library):
    root, player = library
    plans, errors, _ = m.scan(player, root, lambda _: None)
    assert not errors
    return plans[0]


def test_standalone_unspike(library, monkeypatch):
    root, player = library
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    item = scan(library)
    assert item.action == "Convert shadow"
    assert not player.library()
    assert item.mapping.parent == root / "compat/vpx"
    output = player.setup.data / "new.vpx"
    def convert(player, game, source, progress, mapping, *, prepared):
        assert prepared and source == item.source and mapping == item.mapping
        output.touch()
        return output
    monkeypatch.setattr(m.vpmu_patch, "convert", convert)
    result = m.run(player, [item], lambda _: None)
    assert result[0].action == "Prepared"
    assert player.library()[0].uses_vpmu
    assert player.library()[0].vpmu_table == str(output)
    backup = next((player.setup.data / "backups").glob("*.json"))
    assert m.support.read_backup(backup)["preferences"].get("games", []) == []
    assert next((player.setup.data / "migration").glob("*/*.shadow.json"))
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_require_unique_edition_and_bridge(library):
    item = scan(library)
    other = item.source.with_name("another.vpx")
    other.touch()
    other.with_suffix(".vbs").write_bytes(item.source.with_suffix(".vbs").read_bytes())
    assert scan(library).action == "Choose table"
    other.with_suffix(".vbs").write_text("unrelated")
    assert scan(library).eligible
    item.source.with_suffix(".vbs").write_text(m.vpmu_patch.SHADOW_MARKERS[1] + '\nController.GameName = "wrong"')
    assert not scan(library).eligible
    assert not m.vpmu_patch.shadow_title("\n".join(m.vpmu_patch.SHADOW_MARKERS) + '\nController.GameName = "mod"')


def test_existing_pairing_and_backup(library, monkeypatch):
    root, player = library
    item = scan(library)
    game = replace(item.game, table=str(item.source), favorite=True)
    player.save(game)
    saved = player.setup.settings_path.read_bytes()
    plan = scan(library)
    assert plan.game.favorite
    def fail(*args, **kwargs):
        raise ValueError("wrong revision")
    monkeypatch.setattr(m.vpmu_patch, "convert", fail)
    assert m.run(player, [plan], print, lambda: True) == []
    result = m.run(player, [plan], print)
    assert result[0].action == "Failed" and result[0].detail == "wrong revision"
    assert player.library() == [game]
    assert player.setup.settings_path.read_bytes() == saved
    assert list(m.read_library(next((player.setup.data / "backups").glob("*.json")))) == [game]


def test_vpmu_sidecars_and_card_alias(library, monkeypatch):
    root, player = library
    item = scan(library)
    item.source.with_suffix(".vbs").write_text('Const cGameName = "abc"\nLoadVPMALT "1", "spike2.vbs"')
    item.source.with_suffix(".nix").write_text("layout")
    item = scan(library)
    assert item.action == "Pair VPMU"
    monkeypatch.setattr(m.vpmu_patch, "verify", lambda _: None)
    monkeypatch.setattr(player, "prepare_vpmu_rom", lambda *args: None)
    alias = Path(item.game.image).with_suffix(".img")
    alias.write_bytes(b"card")
    result = m.prepare(player, replace(item, game=replace(item.game, image=str(alias))), print)
    assert Path(result.image).read_bytes() == b"card"
    assert Path(result.image).suffix == ".raw"
    assert Path(result.vpmu_table).is_relative_to(player.setup.data)
    assert Path(result.vpmu_table).with_suffix(".nix").read_text() == "layout"
    assert m.vpmu.table_set(Path(result.vpmu_table), "test").name == "abc"


def test_portable_relative_paths(tmp_path):
    profile = tmp_path / "Profile/Spike2Vpx"
    profile.mkdir(parents=True)
    (profile / "setup.json").write_text(json.dumps(dict(games=[
        dict(title="test", image="card.raw", table="table.vpx"), None])))
    [game] = m.read_library(m.profiles(tmp_path)[0])
    assert Path(game.table) == profile / "table.vpx"
    assert Path(game.image) == profile / "card.raw"


def test_cards_only_preserves_existing_engine(library, monkeypatch):
    _, player = library
    plan = scan(library)
    game = replace(plan.game, favorite=True, table=str(plan.source))
    player.save(game)
    built = []
    monkeypatch.setattr(player, "prepare_vpmu_rom", lambda game, *_: built.append(game.image))
    result = m.run(player, [replace(plan, action="Choose table")], print, cards_only=True)
    assert result[0].action == "ROM ready"
    assert built == [plan.game.image]
    assert player.library() == [game]


def test_summary_excludes_private_data(library):
    _, player = library
    plan = scan(library)
    game = replace(plan.game, table=str(plan.source))
    files = {"settings.json": '{"version":"1","selected_game":{"engine":"unspike"}}',
             "vpx.json": '{"version":"10.9","plugins":{}}', "support-report.txt": "private"}
    summary = m.support.discord_summary(files, game)
    assert "SHA-256" in summary and "private" not in summary and game.table not in summary
    assert "UnSpike.Controller" not in summary


def test_partial_unspike_marker_cannot_be_patched_twice(tmp_path):
    table = tmp_path / "mod.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text("'==== UnSpike: the SPIKE 2 game drives this table")
    with pytest.raises(ValueError, match="Already patched"):
        m.vpmu_patch.check_source(table)


@pytest.mark.parametrize("directory", [".", "Profile/Spike2Vpx", "backup-arbitrary/data", "app/Profile/Spike2Vpx"])
def test_versionless_library_moves_and_preserves_metadata(library, directory):
    root, _ = library
    dest = root / directory
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "setup.json").write_text(json.dumps(dict(games=[
        dict(title="test", image="missing/card.raw", table="missing/mod (UnSpike).vpx",
             favorite=True, table_release="custom", unknown_option=4)])))
    item = scan(library)
    assert item.game.favorite and item.game.table_release == "custom"
    assert Path(item.game.image) == root / "roms/card.raw"
    assert Path(item.game.table) == root / "vpx/mod (UnSpike).vpx"
    assert item.action == "Convert shadow"


@pytest.mark.parametrize("version", [None, 1, 50])
def test_backup_projects_only_recognized_games(library, version):
    root, player = library
    backup = root / "backup.json"
    backup.write_text(json.dumps(dict(format=m.support.BACKUP_FORMAT, version=version, preferences=dict(
        games=[dict(title="test", image="roms/card.raw")], vpx_arguments="-Other", dof_backend="other"))))
    (root / "roms/extra.raw").touch()
    plans, errors, _ = m.scan(player, backup, print)
    assert not errors and len(plans) == 1 and plans[0].eligible
    assert "vpx_arguments" not in player.setup.settings


def test_standalone_index_without_prepared_table(library):
    root, _ = library
    original = root / "elsewhere/100% edition.vpx"
    original.parent.mkdir()
    original.touch()
    original.with_suffix(".vbs").write_text('Const cGameName = "abc"\nLoadVPMALT "1", "spike2.vbs"')
    ini = root / "vpx/tables.ini"
    ini.write_text(f"[Missing (UnSpike).vpx]\nsource={original}\nstem=mod\nrev=1\n", encoding="utf-16")
    launcher = root / "UnSpike.exe"
    launcher.touch()
    for pick in (root, launcher, ini, root / "roms", root / "vpx"):
        row = scan((pick, library[1]))
        assert row.action == "Pair VPMU" and row.source == original


def test_nested_images_and_ambiguous_moved_path(library):
    root, _ = library
    nested = root / "images/archive"
    nested.mkdir(parents=True)
    (nested / "card.raw").touch()
    layout = m.sources.discover(root)
    missing = root / "old/card.raw"
    assert len(layout.cards) == 2
    assert layout.relocate(missing, image=True) == missing


def test_broken_profile_still_scans_cards(library):
    root, player = library
    (root / "setup.json").write_text("invalid")
    plans, errors, _ = m.scan(player, root, print)
    assert errors and plans[0].eligible


@pytest.mark.parametrize("marker", m.vpmu_patch.SHADOW_MARKERS)
def test_direct_table_migration_uses_saved_card_and_active_bridge(library, monkeypatch, marker):
    root, player = library
    plan = scan(library)
    player.save(plan.game)
    source = plan.source
    source.with_suffix(".vbs").write_text(marker + '\nController.GameName = "mod"')
    monkeypatch.setattr(m.padvpx, "maps", lambda: {"mod": dict(game="test", map=str(plan.mapping))})
    plans, errors, _ = m.scan(player, source, lambda _: None)
    assert not errors and len(plans) == 1
    assert plans[0].source == source and plans[0].action == "Convert shadow"
    assert m.vpmu_patch.prepared_map(player.setup.data, "test", "mod") == plan.mapping
    assert m.vpmu_patch.check_source(source) == source
    output = root / "new.vpx"
    calls = []
    def convert(_player, _game, path, progress, *, prepared):
        calls.append((path, prepared))
        return output
    monkeypatch.setattr(m.vpmu_patch, "convert", convert)
    result = player.prepare_table(replace(plan.game, preferred_engine="vpmu"), source,
                                  print, convert_shadow=True)
    assert result.vpmu_table == str(output) and calls == [(source, True)]
    assert result.table == plan.game.table and not result.vpmu_original
