"""Tables made for another code version. Synthetic scripts only."""

from unittest.mock import patch

import pytest

from spike2_vpx import versions, vpmu
from spike2_vpx.player import Game, Player
from spike2_vpx_setup import Setup

SETS = {name: vpmu.RomSet(name, title, "1.0", {}) for name, title in (
    ("test_116", "test_pro"), ("test_117", "test_pro"), ("test_117h", "test_le"))}
SPIKE2 = ("' Needs \"test_113\"\r\n"
          'Const cGameName = "test_113"  \' was "test_113"\r\n'
          'LoadVPM "1", "spike2.vbs", 1\r\n')


@pytest.fixture
def scripts(monkeypatch):
    embedded = {}
    monkeypatch.setattr(vpmu, "catalog", lambda: SETS)
    monkeypatch.setattr("spike2_vpx.vpx.embedded_script", lambda path, errors="replace": embedded[path.name])
    return embedded


@pytest.fixture
def player(tmp_path):
    player = Player(Setup(tmp_path / "data", log_to_file=False))
    with patch.object(player, "installed_games", return_value=[]):
        yield player


def add_table(tmp_path, scripts, script):
    table = tmp_path / "table.vpx"
    table.write_bytes(b"table")
    scripts[table.name] = script
    return table


def game(tmp_path, key="test_116"):
    image = tmp_path / (key + ".zip")
    image.touch()
    return Game(SETS[key].title, str(image), imported_set=key)


def test_running_anyway_writes_a_sidecar_and_leaves_the_table(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, SPIKE2)
    owned = game(tmp_path)
    mismatch = player.version_offer(owned, table)
    assert (mismatch.requested, mismatch.wanted, mismatch.can_run) == ("test_113", "test_116", True)

    prepared, backup = player.run_anyway(owned, table)

    sidecar = table.with_suffix(".vbs")
    text = sidecar.read_bytes().decode()
    assert 'Const cGameName = "test_116"  \' was "test_113"\r\n' in text
    assert "' Needs \"test_113\"\r\n" in text
    assert backup is None and table.read_bytes() == b"table"
    assert prepared.vpmu_table == str(table) and player.library() == [prepared]
    assert player.version_offer(owned, table) is None


def test_a_table_update_is_not_hidden_by_the_old_sidecar(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, SPIKE2)
    player.run_anyway(game(tmp_path), table)
    scripts[table.name] = SPIKE2.replace('cGameName = "test_113"', 'cGameName = "test_116"')

    with pytest.raises(ValueError, match="has changed"):
        vpmu.table_set(table, "test_pro", "test_116")
    assert player.version_offer(game(tmp_path), table) is None
    assert table.with_suffix(".vbs").exists()
    player.prepare_table(game(tmp_path), table)
    assert not table.with_suffix(".vbs").exists()
    assert (tmp_path / "table.vbs.old").is_file()


def test_an_existing_sidecar_is_kept_and_put_back(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, "' not used: the sidecar runs")
    sidecar = table.with_suffix(".vbs")
    original = SPIKE2.encode() + b"' caf\xe9\r\n"
    sidecar.write_bytes(original)

    _, backup = player.run_anyway(game(tmp_path), table)

    assert backup.read_bytes() == original
    assert b"' caf\xe9\r\n" in sidecar.read_bytes()
    versions.retire(table, "test_117")
    assert sidecar.read_bytes() == original and not backup.exists()


def test_the_installed_set_is_used_when_there_is_one(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, SPIKE2.replace("test_113", "test_117"))
    owned, newer = game(tmp_path), game(tmp_path, "test_117")
    player.save(owned)
    assert player.game_for_set("test_117") is None
    player.save(newer)
    assert player.version_offer(owned, table).requested == "test_117"

    prepared = player.switch_table(table, "test_117")

    assert prepared.imported_set == "test_117" and prepared.vpmu_table == str(table)
    assert not table.with_suffix(".vbs").exists()


def test_another_edition_cannot_be_run(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, SPIKE2.replace("test_113", "test_117h"))
    assert not player.version_offer(game(tmp_path), table).can_run
    with pytest.raises(versions.VersionMismatch):
        player.run_anyway(game(tmp_path), table)
    assert not table.with_suffix(".vbs").exists()


def test_pad_conversions_keep_their_local_game_name():
    script = 'Const cGameName = "test_113"\nConst PadVpmuSet = "TEST_113"\n'
    assert versions.rewrite(script, "test_113", "test_116") == (
        'Const cGameName = "test_113"\nConst PadVpmuSet = "test_116"\n')


@pytest.mark.parametrize("script", [
    'Set c = CreateObject("VPMU.Controller")\nc.GameName = "test_113"',
    'Const Rom = "test_113"\nSet c = CreateObject("VPMU.Controller")\nWith c : .GameName = Rom : End With',
])
def test_direct_controller_tables_can_be_changed(script):
    changed = versions.rewrite(script, "test_113", "test_116")
    assert vpmu.requested_set(changed) == "test_116"


def test_other_machines_offer_their_versions(scripts):
    script = ('Const cGameName = "pulpf_101"\nSet c = CreateObject("VPMU.Controller")\n'
              'c.GameName = cGameName')
    with pytest.raises(versions.VersionMismatch) as raised:
        vpmu.check_script(script, "pulpf_104", "pulpf_104")
    assert raised.value.requested == "pulpf_101"
    changed = versions.rewrite(script, "pulpf_101", "pulpf_104")
    assert vpmu.check_script(changed, "pulpf_104", "pulpf_104").name == "pulpf_104"


@pytest.mark.parametrize("name", ["mm_109c", "test", "othergame_116"])
def test_a_different_game_is_not_a_version(name):
    assert not versions.same_game(name, "test_116")


def override_for(tmp_path, scripts, player, script=SPIKE2.replace("test_113", "test_117")):
    """A table made for test_117 that was run with test_116 through an override."""
    table = add_table(tmp_path, scripts, script)
    player.run_anyway(game(tmp_path), table)
    return table, table.with_suffix(".vbs")


def test_a_refused_or_cancelled_choice_leaves_the_override(tmp_path, scripts, player):
    table, sidecar = override_for(tmp_path, scripts, player)
    before = sidecar.read_bytes()
    other = Game("test_le", str(game(tmp_path, "test_117h").image), imported_set="test_117h")
    with pytest.raises(ValueError):
        player.prepare_table(other, table)
    assert player.version_offer(other, table) is not None
    # The set that the table itself names is offered without moving anything either.
    assert player.version_offer(game(tmp_path, "test_117"), table) is None
    assert sidecar.read_bytes() == before and not list(tmp_path.glob("*.old*"))

    player.prepare_table(game(tmp_path, "test_117"), table)  # Play or pair commits it.
    assert not sidecar.exists() and (tmp_path / "table.vbs.old").read_bytes() == before


def test_a_failed_check_changes_no_files(tmp_path, scripts, player):
    table, sidecar = override_for(tmp_path, scripts, player)
    before = sidecar.read_bytes()

    def refuse(_script):
        raise ValueError("no")

    with pytest.raises(ValueError, match="no"):
        versions.write_override(table, "test_113", vpmu.requested_set, refuse)
    assert sidecar.read_bytes() == before
    assert sorted(p.name for p in tmp_path.glob("table.*")) == ["table.vbs", "table.vpx"]


def test_set_aside_files_are_never_overwritten(tmp_path, scripts, player):
    table, sidecar = override_for(tmp_path, scripts, player)
    sidecar.write_bytes(sidecar.read_bytes() + b"' tuned by hand\r\n")
    versions.retire(table, "test_117")
    player.run_anyway(game(tmp_path), table)
    versions.retire(table, "test_117")
    assert (tmp_path / "table.vbs.old").read_bytes().endswith(b"' tuned by hand\r\n")
    assert (tmp_path / "table.vbs.old2").is_file()


def test_a_backup_from_a_deleted_override_does_not_come_back(tmp_path, scripts, player):
    table = add_table(tmp_path, scripts, SPIKE2)
    sidecar = table.with_suffix(".vbs")
    sidecar.write_bytes(SPIKE2.encode())
    _, backup = player.run_anyway(game(tmp_path), table)
    sidecar.unlink()  # "Delete this file to undo it."
    player.run_anyway(game(tmp_path), table)
    versions.retire(table, "test_117")
    assert not sidecar.exists() and backup.read_bytes() == SPIKE2.encode()


@pytest.mark.parametrize("own", [True, False])
def test_a_failed_write_leaves_the_folder_as_it_was(tmp_path, scripts, player, monkeypatch, own):
    table = add_table(tmp_path, scripts, SPIKE2)
    sidecar = table.with_suffix(".vbs")
    if own:
        sidecar.write_bytes(SPIKE2.encode())

    def full(_fd):
        raise OSError("disk full")

    monkeypatch.setattr(versions.os, "fsync", full)
    with pytest.raises(OSError, match="disk full"):
        player.run_anyway(game(tmp_path), table)
    assert sorted(p.name for p in tmp_path.glob("*table*")) == (["table.vbs"] if own else []) + ["table.vpx"]
    assert not list(tmp_path.glob("*.tmp"))
    assert not own or sidecar.read_bytes() == SPIKE2.encode()


def test_running_the_set_the_table_names_only_sets_the_override_aside(tmp_path, scripts, player):
    table, sidecar = override_for(tmp_path, scripts, player)
    player.run_anyway(game(tmp_path, "test_117"), table)
    assert not sidecar.exists() and (tmp_path / "table.vbs.old").is_file()


def test_looking_for_a_replacement_table_moves_nothing(tmp_path, scripts, player):
    table, sidecar = override_for(tmp_path, scripts, player)
    missing = Game("test_pro", str(game(tmp_path, "test_117").image), imported_set="test_117",
                   vpmu_table=str(tmp_path / "gone.vpx"))
    assert player.replacement_table(missing) == table
    assert sidecar.exists()
