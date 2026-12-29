import hashlib
from pathlib import Path
from zipfile import ZipFile

import pytest

from spike2_vpx import collection, platforms, vpmu


def write_set(path, folder="demo", executable=b"game", *, lib=True, compression=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", compression=compression) as archive:
        archive.writestr(f"games/{folder}/game", executable)
        if lib:
            archive.writestr("lib/ld-linux-aarch64.so.1", b"loader")
        archive.writestr("usr/share/data.txt", b"data")
    return path


def test_the_bundled_catalog_lists_the_twenty_one_spike3_sets():
    names, snapshot = platforms.data()
    spike3 = {key: row for key, row in snapshot["sets"].items() if row["platform"] == "spike3"}
    assert set(spike3) == {
        "acdr_087h", "fallout_080h", "fallout_080", "fallout_081",
        "pokemon_081h", "pokemon_082h", "pokemon_083h", "pokemon_084h",
        "pokemon_085h", "pokemon_086h", "pokemon_087h", "pokemon_088h", "pokemon_085",
        "swars_085h", "swars_097h", "swars_098h",
        "tfmt_086h", "tfmt_087h", "tfmt_100h", "twdr_091h", "twdr_093h",
    }
    assert names["spike3"] == "Stern SPIKE 3"
    assert platforms.manufacturer("pokemon_087h") == "Stern"
    assert platforms.external("pokemon_087h") and platforms.built_in_vpmu("pokemon_087h")
    assert not platforms.loader("pokemon_087h")
    for key, row in spike3.items():
        assert row["files"] == {}
        assert row["executable"]["path"].startswith("games/") and row["executable"]["path"].endswith("/game")
        assert (row["version"] or "") and row["title"].endswith(f"({row['version']})")


def test_spike3_set_is_identified_by_its_executable_and_validated(tmp_path, monkeypatch):
    executable = b"spike 3 game executable"
    row = {"platform": "spike3", "title": "Spike 3 Demo (0.87.0)", "files": {},
           "executable": {"path": "games/demo/game", "sha256": hashlib.sha256(executable).hexdigest()},
           "version": "0.87.0"}
    monkeypatch.setattr(platforms, "data", lambda: (platforms.NAMES, {"sets": {"s3_demo_087": row}}))
    path = write_set(tmp_path / "renamed.zip", executable=executable)
    rom = vpmu.inspect_set(path)
    assert (rom.name, rom.version) == ("s3_demo_087", "0.87.0")
    assert vpmu.inspect_set(path, "s3_demo_087") == rom
    assert vpmu.machine_rom("s3_demo_087").version == "0.87.0"
    with pytest.raises(ValueError, match="requires other_087"):
        vpmu.inspect_set(path, "other_087")
    with pytest.raises(ValueError, match="Unknown SPIKE 3 executable version"):
        vpmu.inspect_set(write_set(tmp_path / "wrong.zip", executable=b"other"))
    with pytest.raises(ValueError, match="Incomplete SPIKE 3"):
        vpmu.inspect_set(write_set(tmp_path / "nolib.zip", lib=False, executable=executable))
    with pytest.raises(ValueError, match="stored, unencrypted"):
        vpmu.inspect_set(write_set(tmp_path / "deflated.zip", executable=executable, compression=8))


def test_spike3_unverified_version_needs_its_set_filename(tmp_path):
    path = write_set(tmp_path / "swars_098h.zip", folder="star_wars_2025_le", executable=b"unverified")
    rom = vpmu.inspect_set(path)
    assert (rom.name, rom.version) == ("swars_098h", "0.98.0")
    renamed = write_set(tmp_path / "renamed.zip", folder="star_wars_2025_le", executable=b"unverified")
    with pytest.raises(ValueError, match="Unknown SPIKE 3 executable version"):
        vpmu.inspect_set(renamed)


def test_spike3_tables_use_the_direct_vpmu_controller(tmp_path):
    table = tmp_path / "spike3.vpx"
    table.touch()
    script = 'Set Controller = CreateObject("VPMU.Controller")\nController.GameName = "pokemon_087h"\n'
    table.with_suffix(".vbs").write_text(script)
    assert platforms.identify_script(script) == "pokemon_087h"
    rom = vpmu.table_set(table, "pokemon_087h", "pokemon_087h")
    assert (rom.name, rom.version) == ("pokemon_087h", "0.87.0")


def test_spike3_zip_is_recognized_by_collection_scan(tmp_path):
    path = write_set(tmp_path / "swars_098h.zip", folder="star_wars_2025_le", executable=b"unverified")
    item = collection.identify(path, {}, [])
    assert (item.kind, item.rom, item.platform) == ("ROM", "swars_098h", "Stern SPIKE 3")


def test_spike3_set_allows_linux_case_distinct_files_and_rejects_exact_duplicates(tmp_path):
    path = write_set(tmp_path / "swars_098h.zip", folder="star_wars_2025_le", executable=b"unverified")
    with ZipFile(path, "a") as archive:
        archive.writestr("lib/modules/xt_DSCP.ko.xz", b"upper")
        archive.writestr("lib/modules/xt_dscp.ko.xz", b"lower")
    assert vpmu.inspect_set(path, check_data=False).name == "swars_098h"
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with ZipFile(path, "a") as archive:
            archive.writestr("lib/modules/xt_dscp.ko.xz", b"duplicate")
    with pytest.raises(ValueError, match="Duplicate filenames"):
        vpmu.inspect_set(path, check_data=False)


def test_spike3_validation_matches_vpmu_path_rules(tmp_path):
    from spike2_vpx import advice

    path = write_set(tmp_path / "swars_098h.zip", folder="star_wars_2025_le", executable=b"unverified")
    assert vpmu.inspect_set(str(path), check_data=False).name == "swars_098h"

    with ZipFile(path, "a") as archive:
        archive.writestr("./games/star_wars_2025_le/game", b"unverified")
    with pytest.raises(ValueError, match="Duplicate filenames"):
        vpmu.inspect_set(path, check_data=False)

    for unsafe in ("../evil", "C:/x", "/abs", "a//b", "games/../x"):
        bad = write_set(tmp_path / ("unsafe_" + str(abs(hash(unsafe))) + ".zip"), folder="star_wars_2025_le",
                        executable=b"unverified")
        with ZipFile(bad, "a") as archive:
            archive.writestr(unsafe, b"bad")
        with pytest.raises(ValueError, match="unsafe entry name"):
            vpmu.inspect_set(bad, check_data=False)

    dotted = tmp_path / "dotted" / "swars_098h.zip"
    dotted.parent.mkdir()
    with ZipFile(dotted, "w") as archive:
        archive.writestr("./games/star_wars_2025_le/game", b"unverified")
        archive.writestr("./lib/ld-linux-aarch64.so.1", b"loader")
    assert vpmu.inspect_set(dotted, check_data=False).name == "swars_098h"

    missing = tmp_path / "swars_098h_missing.zip"
    with ZipFile(missing, "w") as archive:
        archive.writestr("lib/ld-linux-aarch64.so.1", b"loader")
    missing_case = tmp_path / "missing_case" / "swars_098h.zip"
    missing_case.parent.mkdir()
    missing_case.write_bytes(missing.read_bytes())
    with pytest.raises(ValueError, match="needs one game filesystem"):
        vpmu.inspect_set(missing_case, check_data=False)

    mismatch = write_set(tmp_path / "pokemon.zip", folder="pokemon_le", executable=b"game")
    with pytest.raises(ValueError, match=r"This table requires swars_098h, but this is a SPIKE 3 set for games/pokemon_le/game"):
        vpmu.inspect_set(mismatch, "swars_098h", check_data=False)

    for error in ("Unknown SPIKE 3 executable version (game SHA-256 abc).",
                  "A SPIKE 3 set needs one game filesystem under games/<title>/game.",
                  "Name this SPIKE 3 ROM set <set>.zip or verify its game executable."):
        assert advice.explain(error)[1] == "software"
    assert advice.explain("This table requires swars_098h, but this is a SPIKE 3 set.")[1] == "table"
