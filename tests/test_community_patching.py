"""No VPX assets or network access required."""

from io import BytesIO
import json
from zipfile import ZipFile
import pytest

from spike2_vpx import community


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
    rows, dates = community.listings(tmp_path, [], tmp_path)
    assert len(rows) == 3 and "VRRooms" in dates
    assert list(community.matches(rows, "game stern"))[0].detail == "Game listing only"
    assert list(community.matches(rows, "game team"))[0].link.endswith("?game=x&fileId=r")
    assert list(community.matches(rows, "Game VR", "VRRooms"))[0].context == "/VRRooms/Creator"
    assert not list(community.matches(rows, "Game", "Local"))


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
    rows, dates = community.listings(tmp_path, [], tmp_path)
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
