from pathlib import Path

from spike2_vpx import community, readiness
from spike2_vpx.player import Game


def test_playable_sets_need_existing_files(tmp_path):
    rom = community.Listing("VPMU", "Deadpool", "", "", rom="dpool_116")
    image = tmp_path / "rom.zip"
    table = tmp_path / "table.vpx"
    game = Game("deadpool_pro", str(image), vpmu_table=str(table), imported_set=rom.rom)
    image.touch()
    table.touch()

    def snapshot(profile=readiness.Profile()):
        return readiness.Library([game], {}, profile, lambda p: Path(p).is_file())

    library = snapshot()
    broken = snapshot(readiness.Profile("Enable VPMU"))
    assert broken.action(rom.rom) == "Enable VPMU"
    table.unlink()
    assert rom.rom in library.playable  # a snapshot: no file I/O when it is read
    assert rom.rom not in snapshot().playable
    assert "Choose" in snapshot().action(rom.rom)
    image.unlink()
    assert "Add" in snapshot().action(rom.rom)
