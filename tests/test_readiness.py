from dataclasses import replace
from pathlib import Path

from spike2_vpx import community, readiness
from spike2_vpx.player import Game


def test_pairing_filters_need_exact_sets_and_existing_files(tmp_path):
    rom = community.Listing("VPMU", "Deadpool", "", "", rom="dpool_116")
    hint = replace(rom, source="Tables")
    image = tmp_path / "rom.zip"
    table = tmp_path / "table.vpx"
    game = Game("deadpool_pro", str(image), vpmu_table=str(table), imported_set=rom.rom)
    image.touch()
    table.touch()

    def snapshot(profile=readiness.Profile()):
        return readiness.Library([game], {}, profile, lambda p: Path(p).is_file())

    library = snapshot()
    assert library.matches(rom, "Paired VPMU sets")
    assert library.matches(rom, "VPMU playback")
    assert not library.matches(rom, "ROM builder only")
    assert library.matches(hint, "All listings")
    assert not library.matches(hint, "Paired VPMU sets")
    assert not library.matches(replace(rom, rom="dpool_116h"), "Paired VPMU sets")
    assert not library.matches(rom, "Missing requirements")
    broken = snapshot(readiness.Profile("Enable VPMU"))
    assert broken.matches(rom, "Paired VPMU sets")
    assert broken.matches(rom, "Missing requirements")
    assert broken.action(rom.rom) == "Enable VPMU"
    table.unlink()
    assert library.matches(rom, "Paired VPMU sets")  # no file I/O while searching
    assert not snapshot().matches(rom, "Paired VPMU sets")
    assert "Choose" in snapshot().action(rom.rom)
    image.unlink()
    assert "Add" in snapshot().action(rom.rom)


def test_spike1_sets_are_builder_only():
    library = readiness.Library([], {}, readiness.Profile(), lambda _: False)
    row = community.Listing("VPMU", "Ghostbusters", "", "", rom="gbust_117h")
    assert library.matches(row, "ROM builder only")
    assert not library.matches(row, "VPMU playback")
    assert not library.matches(row, "Missing requirements")
