from dataclasses import replace
from pathlib import Path

from spike2_vpx import community, readiness
from spike2_vpx.player import Game, SupportedTable


def test_pairing_filters_need_exact_sets_and_existing_files(tmp_path):
    rom = community.Listing("VPMU", "Deadpool", "", "", rom="dpool_116")
    hint = replace(rom, source="PAD data")
    patch = replace(rom, source="Patcher")
    image = tmp_path / "rom.zip"
    table = tmp_path / "table.vpx"
    game = Game("deadpool_pro", str(image), vpmu_table=str(table), imported_set=rom.rom)
    image.touch()
    table.touch()

    def snapshot(profile=readiness.Profile()):
        return readiness.Library([hint, patch, rom], [game], {}, profile, lambda p: Path(p).is_file())

    library = snapshot()
    assert library.matches(rom, "Paired VPMU sets")
    assert not library.matches(hint, "Paired VPMU sets")
    assert not library.matches(replace(rom, rom="dpool_116h"), "Paired VPMU sets")
    assert not library.matches(rom, "Missing requirements")
    assert library.matches(patch, "Conversion maps")
    assert library.matches(SupportedTable("Deadpool", "Release", "", ""), "UnSpike maps")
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


def test_review_only_suggested_for_saved_original_and_exact_conversion_map(monkeypatch):
    patch = community.Listing("Patcher", "Deadpool", "", "", rom="dpool_116")
    game = Game("deadpool_pro", "card.raw", table="pad.vpx", original_table="original.vpx")
    monkeypatch.setattr(readiness.collection, "cached", lambda *_: patch.rom)

    def action(entry, rows):
        library = readiness.Library(rows, [entry], {}, readiness.Profile(), lambda p: bool(p))
        return library.action(patch.rom)

    assert "Review" in action(game, [patch])
    assert "Review" not in action(game, [replace(patch, rom="dpool_116h")])
    assert "Review" not in action(replace(game, original_table=game.table), [patch])
    assert "Review" not in action(replace(game, original_table=""), [patch])


def test_conversion_review_distinguishes_unverified_missing_and_paired_entries():
    unspike = Game("deadpool_pro", "card.raw", table="pad.vpx", original_table="original.vpx")
    missing = replace(unspike, image="missing.raw")
    original = replace(unspike, original_table="missing.vpx")
    paired = replace(unspike, vpmu_table="paired.vpx")
    imported = replace(unspike, imported_set="dpool_116")
    library = readiness.Library([], [unspike, missing, original, paired, imported],
                                {"vpmu_cache": None}, readiness.Profile(),
                                lambda p: not str(p).startswith("missing"))
    assert library.conversions == {unspike: "Verify ROM in preview", missing: "Locate the card",
                                   original: "Locate the original VPX"}
