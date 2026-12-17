"""No VPX assets or network access required."""

from io import BytesIO
import json
from zipfile import ZipFile
import pytest

from spike2_vpx import community, vpmu_patch, vpu_dif


def test_dif_commands_and_escaped_bytes(monkeypatch):
    monkeypatch.setattr(vpu_dif, "CHUNK", 3)
    data = (b"\xa7\xa3\x01"              # copy ab
            b"\xa7\xa6xy\xa7\xa7"        # replace cde
            b"\xa7\xa5+\xa7\x01"         # insert including literal escape
            b"\xa7\xa4\x00"              # skip f
            b"\xa7\xa2\x03"              # back to c
            b"\xa7\xa3\x02")
    out = BytesIO()
    vpu_dif.apply(BytesIO(b"abcdefgh"), data, out)
    assert out.getvalue() == b"abxy\xa7+\xa7\x01cde"


@pytest.mark.parametrize("length,expected", [(b"\xfb", 252), (b"\xfc\xff", 508),
                                             (b"\xfd\x02\x00", 512), (b"\xfe\x00\x02\x00\x00", 131072)])
def test_dif_lengths(length, expected):
    assert list(vpu_dif.operations(b"\xa7\xa3" + length)) == [(vpu_dif.COPY, expected)]


@pytest.mark.parametrize("data", [b"", b"not a patch", b"\xa7\xa2\x00", b"\xa7\xa3\xfe\x01",
                                  b"\xa7\xa3\x10", b"\xa7\xa5"])
def test_bad_dif_rejected(data):
    with pytest.raises(ValueError):
        vpu_dif.apply(BytesIO(b"abc"), data, BytesIO())


def test_failed_verify_does_not_publish(tmp_path, monkeypatch):
    original, patch, target = [tmp_path / x for x in ("original.vpx", "test.dif", "new.vpx")]
    original.write_bytes(b"abc")
    patch.write_bytes(b"\xa7\xa3\x02")

    def validate(path):
        if path != original:
            raise ValueError("bad checksum")

    monkeypatch.setattr(vpmu_patch, "verify", validate)
    with pytest.raises(ValueError, match="verification"):
        vpu_dif.patch(original, patch, target)
    assert not target.exists() and original.read_bytes() == b"abc"
    with pytest.raises(ValueError, match="unused"):
        vpu_dif.patch(original, patch, original)


def test_no_double_patch_with_external_script(tmp_path):
    table = tmp_path / "original.vpx"
    table.touch()
    table.with_suffix(".vbs").write_text("'==== PAD: the Spike 2 emulator drives this table")
    with pytest.raises(ValueError, match="Already patched"):
        vpmu_patch.check_source(table)


def test_catalog_separates_manufacturers_and_local_files(tmp_path):
    (tmp_path / "vps.json").write_text(json.dumps([
        {"id": "g", "name": "Game", "manufacturer": "Stern", "year": 2021,
         "tableFiles": [{"tableFormat": "FP"}]},
        {"id": "x", "name": "Game", "manufacturer": "Original",
         "tableFiles": [{"id": "r", "tableFormat": "VPX", "authors": ["Team"]}]}]))
    (tmp_path / "VRRooms-test.json").write_text(json.dumps({
        "finished_utc": "2026-12-12T00:00:00Z",
        "entries": [{"name": "Game_VR.vpx", "path": "/VRRooms/Creator/Game_VR.vpx",
                     "modified_utc": None, "size_bytes": 50}]}))
    rows, dates = community.listings(tmp_path, [], [], tmp_path)
    assert len(rows) == 3 and "VRRooms" in dates
    assert list(community.matches(rows, "game stern"))[0].detail == "Game listing only"
    assert list(community.matches(rows, "game team"))[0].link.endswith("?game=x&fileId=r")
    assert list(community.matches(rows, "Game VR", "VRRooms"))[0].context == "/VRRooms/Creator"
    assert not list(community.matches(rows, "Game", "Local"))


@pytest.mark.parametrize("count", [1, 252, 253, 508, 509, 65535, 65536, 2**32 - 1, 2**32])
def test_dif_length_round_trip(count):
    stream = BytesIO()
    vpu_dif._command(stream, vpu_dif.COPY, count)
    assert list(vpu_dif.operations(stream.getvalue())) == [(vpu_dif.COPY, count)]


def test_dif_moves_sectors_and_escapes_literals(monkeypatch):
    monkeypatch.setattr(vpu_dif, "CHUNK", 7)
    data = b"A" * 512 + b"B" * 512
    edited = data[512:] + data[:512] + bytes(range(256)) + b"\xa7\xa7\xa2\xa7"
    patch = BytesIO()
    vpu_dif.encode(data, edited, patch)
    ops = list(vpu_dif.operations(patch.getvalue()))
    assert (vpu_dif.BACK, 1024) in ops
    assert len(patch.getvalue()) < len(edited)
    output = BytesIO()
    vpu_dif.apply(BytesIO(data), patch.getvalue(), output)
    assert output.getvalue() == edited


def test_create_dif_and_reapply(tmp_path, monkeypatch):
    from spike2_vpx.dif_page import suggested

    original, edit, delta = [tmp_path / name for name in ("a.vpx", "b.vpx", "test.dif")]
    original.write_bytes(b"x" * 2048)
    edit.write_bytes(b"y" + b"x" * 2047)
    monkeypatch.setattr(vpmu_patch, "verify", lambda path: None)
    assert vpu_dif.create(original, edit, delta) == delta
    with pytest.raises(ValueError, match="unused"):
        vpu_dif.create(original, edit, delta)
    assert suggested(tmp_path, "test", ".dif").name == "test (2).dif"
    (tmp_path / "out.vbs").touch()
    output = suggested(tmp_path, "out", ".vpx")
    assert output.name == "out (2).vpx"
    vpu_dif.patch(original, delta, output)
    assert output.read_bytes() == edit.read_bytes()
    assert original.read_bytes() == b"x" * 2048


def test_create_rejects_identical_or_corrupt_results(tmp_path, monkeypatch):
    original, edit, delta = [tmp_path / name for name in ("a.vpx", "b.vpx", "test.dif")]
    original.write_bytes(b"foo")
    edit.write_bytes(b"foo")
    monkeypatch.setattr(vpmu_patch, "verify", lambda path: None)
    with pytest.raises(ValueError, match="identical"):
        vpu_dif.create(original, edit, delta)
    edit.write_bytes(b"bar")
    monkeypatch.setattr(vpu_dif, "encode", lambda a, b, output: output.write(b"\xa7\xa5bad"))
    with pytest.raises(ValueError, match="verification failed"):
        vpu_dif.create(original, edit, delta)
    assert not delta.exists() and not list(tmp_path.glob(".vpu-*"))


def test_community_workbook_snapshot_has_both_tabs_and_references():
    from datetime import datetime

    path = community.CATALOGS / "CommunityPatches-20261212T074832Z.json"
    snapshot = json.loads(path.read_bytes())
    assert datetime.fromisoformat(snapshot["captured_utc"]).strftime("%Y%m%dT%H%M%SZ") in path.name
    assert "cryptpad.fr" not in path.read_text(encoding="utf8")
    tables, patches = [snapshot["sheets"][name] for name in community.WORKSHEETS]
    assert [row["row"] for row in tables] == list(range(2, 26))
    assert [row["row"] for row in patches] == list(range(2, 29))
    assert tables[6]["url"].startswith("https://drive.google.com/")
    assert tables[11]["url"].startswith("https://vpuniverse.com/")
    assert patches[0]["date"] == "2026-12-03"
    assert patches[24]["where"] == "VPU #16087" and not patches[24]["url"]
    assert sum(bool(r["url"]) for r in tables + patches) == 47


def test_workbook_snapshot_handles_internal_and_range_hyperlinks():
    from datetime import datetime
    from tools.vpmu import community_snapshot

    headers = community_snapshot.HEADERS["Tables"]
    header_cells = "".join(
        f'<c r="{chr(65 + index)}1" t="inlineStr"><is><t>{header}</t></is></c>'
        for index, header in enumerate(headers)
    )
    data_cells = '<c r="A2" t="inlineStr"><is><t>Example Game</t></is></c>'
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheetData><row r="1">{header_cells}</row><row r="2">{data_cells}'
        '</row></sheetData><hyperlinks>'
        '<hyperlink ref="B2" location="Sheet2!A1"/>'
        '<hyperlink ref="D2:D3" r:id="rId1"/>'
        '</hyperlinks></worksheet>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        'Target="https://example.com/table" TargetMode="External"/>'
        '</Relationships>'
    )
    with ZipFile(BytesIO(), "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
        archive.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels)
        result = community_snapshot.read_sheet(
            archive, "xl/worksheets/sheet1.xml", "Tables", [], datetime(1899, 12, 30)
        )

    assert result[0]["url"] == "https://example.com/table"


def test_workbook_snapshot_rejects_unknown_hyperlink_relationship():
    from datetime import datetime
    from tools.vpmu import community_snapshot

    with ZipFile(BytesIO(), "w") as archive:
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheetData><row r="1"/></sheetData><hyperlinks>'
            '<hyperlink ref="A2" r:id="missing"/>'
            '</hyperlinks></worksheet>',
        )
        with pytest.raises(ValueError, match="Unknown hyperlink relationship"):
            community_snapshot.read_sheet(
                archive, "xl/worksheets/sheet1.xml", "Tables", [], datetime(1899, 12, 30)
            )


def test_latest_community_snapshot_preserves_multiple_editions(tmp_path):
    data = json.loads((community.CATALOGS / "CommunityPatches-20261212T074832Z.json").read_bytes())
    (tmp_path / "CommunityPatches-20260101T000000Z.json").write_text("{}")
    (tmp_path / "CommunityPatches-20261212T074832Z.json").write_text(json.dumps(data))
    rows, dates = community.listings(tmp_path, [], [], tmp_path)
    assert len(rows) == 51 and data["captured_utc"] in dates
    assert len(list(community.matches(rows, "Godzilla", "Tables"))) == 2
    assert len(list(community.matches(rows, "Godzilla Pro", "Patches & Maps"))) == 2
    assert list(community.matches(rows, "r2z2 0.94", "Patches & Maps"))
    assert not next(community.matches(rows, "Munsters 16087", "Patches & Maps")).link


def test_vpu_id_uses_site_and_checks_game_before_linking():
    url = "https://vpuniverse.com/files/file/16087-the-mandalorian/"
    records = [{"name": "The Mandalorian", "id": "abc", "tableFiles": [
        {"tableFormat": "VPX", "version": "3.0", "urls": [{"url": url}]}]}]
    assert not community.vpu_id("https://www.vpforums.org/index.php?showfile=16087")
    assert not community.vpu_id("https://vpuniverse.com.example.org/files/file/16087-fake/")
    rows, _ = community.patch_listings(records=records)
    mando = next(community.matches(rows, "Mandalorian 16087", "Patches & Maps"))
    assert mando.link.startswith("https://discord.com/") and mando.vpu_link == url
    other = next(row for row in rows if row.context.startswith("The Munsters /") and row.source == "Patches & Maps")
    assert other.vpu_status == "ID conflict" and "The Mandalorian" in other.detail
    assert not other.link and not other.vpu_link
    assert list(community.matches(community.vps_rows(records), "16087"))


def test_dif_uses_active_engine_original_and_preserves_manual_choices(tmp_path):
    from dataclasses import replace
    from unittest.mock import Mock
    from spike2_vpx.dif_page import DifPage
    from spike2_vpx.player import Game

    page = DifPage.__new__(DifPage)
    page.window = Mock()
    page.game_label = page.paired = page.render = Mock()
    page.files, page.results, page.custom = {}, {}, set()
    page.game_key, page.creating = None, False
    game = Game("godzilla_le", "card.raw", original_table=str(tmp_path / "a.vpx"),
                vpmu_original=str(tmp_path / "b.vpx"))
    page.window.game = game
    page.sync_game()
    assert page.paths == [tmp_path / "a.vpx", None, None]
    manual = [tmp_path / name for name in ("other.vpx", "edit.dif", "out.vpx")]
    page.paths[:] = manual
    page.custom.add(False)
    page.sync_game()
    assert page.paths == manual
    page.window.game = replace(game, preferred_engine="vpmu")
    page.sync_game()
    assert page.paths == [tmp_path / "b.vpx", None, None]
    assert not page.custom
    page.window.game = replace(game, original_table="", table="modified.vpx")
    page.sync_game()
    assert not any(page.paths)


def test_edited_picker_starts_in_original_folder(tmp_path):
    from unittest.mock import Mock, patch
    from spike2_vpx.dif_page import DifPage

    page = DifPage.__new__(DifPage)
    page.creating = True
    page.window = Mock()
    page.rows = [None, (Mock(), None)]
    page.rows[1][0].cget.return_value = "2. Edited VPX"
    page.files = {True: [tmp_path / "original.vpx", None, None]}
    with patch("spike2_vpx.dif_page.filedialog.askopenfilename", return_value="") as browse:
        page.pick(1)
        assert browse.call_args.kwargs["initialdir"] == str(tmp_path)
        assert "initialfile" not in browse.call_args.kwargs
        assert page.paths[1] is None
        edited = tmp_path / "edits" / "custom.vpx"
        page.paths[1] = edited
        page.pick(1)
        assert browse.call_args.kwargs["initialdir"] == str(edited.parent)
        assert browse.call_args.kwargs["initialfile"] == edited.name
