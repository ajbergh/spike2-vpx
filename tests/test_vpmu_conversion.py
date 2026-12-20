"""Exercise the staged patcher against small generated compound documents."""

import os
from pathlib import Path
import struct
import sys
from unittest.mock import Mock

import pytest

from spike2_vpx import vpmu_patch
from spike2_vpx.player import Game
import cfbwrite
import vpxfile


def test_worker_avoids_duplicate_key_loader_only_for_matching_pair(tmp_path, monkeypatch):
    package = tmp_path / "vpmu_patcher"
    package.mkdir()
    (package / "__init__.py").write_text('__version__ = "test"')
    (package / "convert.py").write_text("def edit_table_part(head, set_name): return head")
    (package / "cli.py").write_text(
        "import sys\nfrom . import convert\n"
        "def main(): print(repr(convert.edit_table_part(sys.argv[1], 'demo')))")
    monkeypatch.setenv("SPIKE2_VPMU_PATCHER", str(tmp_path))
    load = 'ExecuteGlobal GetTextFile("VPMKeys.vbs")'
    pair = load + '\r\nIf Err Then MsgBox "Cannot open VPMKeys.vbs"'
    result = vpmu_patch.invoke(pair + "\r\nKeepThis")
    assert load not in result and "KeepThis" in result and "spike2.vbs" in result
    for other in (load, pair + "\n" + pair, pair.replace("Then MsgBox", "Then Stop : MsgBox")):
        assert repr(other) in vpmu_patch.invoke(other)


def test_worker_uses_iterative_reader_without_changing_parent(tmp_path, monkeypatch):
    olefile = pytest.importorskip("olefile")
    package = tmp_path / "vpmu_patcher"
    package.mkdir()
    (package / "__init__.py").write_text('__version__ = "test"')
    (package / "convert.py").write_text("def edit_table_part(head, set_name): return head")
    (package / "cli.py").write_text(
        "import olefile, sys\n"
        "def main():\n"
        "    with olefile.OleFileIO(sys.argv[1]) as table:\n"
        "        print('streams:', len(table.listdir()))\n"
        "    return 0\n")
    source = tmp_path / "deep.vpx"
    cfbwrite.write(str(source), {("Storage",) * 1100 + ("Leaf",): b"data"})
    monkeypatch.setenv("SPIKE2_VPMU_PATCHER", str(tmp_path))
    reader = olefile.OleFileIO
    limit = sys.getrecursionlimit()

    assert "streams: 1" in vpmu_patch.invoke(source)
    assert olefile.OleFileIO is reader
    assert sys.getrecursionlimit() == limit


def table(path, name, loader="WPC.vbs"):
    def number(n):
        return struct.pack("<I", n)
    record = vpxfile.biff_record
    code = f'Const cGameName = "{name}"\r\nLoadVPM "03000000", "{loader}", 3.61\r\n'.encode()
    end = record("ENDB", b"")
    data = record("SEDT", number(1)) + record("CODE", number(len(code)) + code) + end
    item = number(20) + record("NAME", vpxfile.wide("Screen")) + record("IDMD", number(1)) + end
    cfbwrite.write(str(path), {("GameStg", "Version"): number(1080), ("GameStg", "GameData"): data,
                               ("GameStg", "GameItem0"): item})


@pytest.mark.skipif(sys.platform != "win32" or not Path(os.getenv("SPIKE2_VPMU_PATCHER", vpmu_patch.PATCHER)).exists(),
                    reason="requires staged Windows patcher")
def test_staged_patcher_reads_deep_directory_in_isolated_worker(tmp_path):
    source = tmp_path / "source.vpx"
    table(source, "afm_113b")
    with vpxfile.VpxTable(str(source)).ole as ole:
        streams = {tuple(entry): ole.openstream(entry).read() for entry in ole.listdir()}
    streams.update({("GameStg", f"Extra{i:05}"): b"" for i in range(20100)})
    cfbwrite.write(str(source), streams)
    content = bytearray(source.read_bytes())
    directory = (struct.unpack_from("<I", content, 48)[0] + 1) * cfbwrite.SECTOR
    count = len(streams)
    struct.pack_into("<I", content, directory + 128 + 76, 2)
    for sid in range(2, count + 2):
        struct.pack_into("<II", content, directory + sid * 128 + 68, cfbwrite.NOSTREAM,
                         sid + 1 if sid < count + 1 else cfbwrite.NOSTREAM)
    source.write_bytes(content)
    original = source.read_bytes()

    report = vpmu_patch.invoke(source, "--dry-run")

    assert "afm_113b" in report
    assert source.read_bytes() == original


@pytest.mark.skipif(sys.platform != "win32" or not Path(os.getenv("SPIKE2_VPMU_PATCHER", vpmu_patch.PATCHER)).exists(),
                    reason="requires staged Windows patcher")
@pytest.mark.parametrize("name,key", [("afm_113b", "afmr_100"), ("cc_13", "ccr_115"), ("mm_109", "mmr_300"),
                                      ("mb_106", "mbr_103"), ("fh_905", "fh2_11")])
def test_wpc_patcher_copies_and_verifies(tmp_path, name, key):
    source = tmp_path / "source.vpx"
    table(source, name)
    original = source.read_bytes()
    game = Game(key, "test.zip", imported_set=key)
    player = Mock()
    player.setup.data = tmp_path
    (tmp_path / "vpmu").mkdir()
    player.rom_home.return_value = tmp_path / "pinmame"
    player.prepare_vpmu_rom.return_value = vpmu_patch.vpmu.machine_rom(key)
    detected, review = vpmu_patch.convert(player, game, source, Mock(), preview=True, review_script=True,
                                           fades=True, link=True)
    assert key == detected and "UseVPMModSol = 2" in review and "Experimental WPC" in review
    assert not (tmp_path / "vpmu/tables").exists()
    output = vpmu_patch.convert(player, game, source, Mock(), fades=True, link=True)
    vpmu_patch.verify(output)
    assert vpmu_patch.vpmu.table_set(output, key, key).name == key
    assert b"ctrl://VPMU/display?id=0" in output.read_bytes()
    assert source.read_bytes() == original


def test_unsupported_wpc_revision_and_wrong_machine_refused(tmp_path):
    original = tmp_path / "source.vpx"
    table(original, "afm_113b")
    for key in ("mmr_300", "ccr_117", "pulpf_102"):
        with pytest.raises(ValueError, match="tested original"):
            vpmu_patch.check_source(original, key)
