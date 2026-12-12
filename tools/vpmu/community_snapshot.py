"""Snapshot a downloaded community workbook without evaluating spreadsheet formulas."""

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

OUTPUT = Path(__file__).resolve().parents[2] / "catalogs"
FIELDS = {
    "Tables": ("game", "edition", "table", "url", "lighting", "vr_room", "notes"),
    "Patches & Maps": ("game", "edition", "type", "item", "base_table", "posted_by", "date", "where", "url", "notes")
}
HEADERS = {
    "Tables": ("Stern game", "SD-card edition", "VPX Table", "Download URL", "Expression lighting", "VR Room", "Notes"),
    "Patches & Maps": ("Stern game", "SD card", "Type", "File / item", "For base table", "Posted by", "Date",
                       "Where", "Link", "Notes")
}


def content(node):
    return "".join(t.text or "" for t in node.findall(".//{*}t")).strip()


def relation_id(node):
    return next(value for key, value in node.items() if key.endswith("}id"))


def safe_url(value):
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.hostname.endswith("cryptpad.fr") or any(c.isspace() for c in value)):
        raise ValueError("Unexpected source link. Review the worksheet before publishing.")
    return value


def read_sheet(archive, path, name, strings, epoch):
    sheet = ET.fromstring(archive.read(path))
    rel_path = posixpath.join(posixpath.dirname(path), "_rels", posixpath.basename(path) + ".rels")
    rels = {}
    if rel_path in archive.namelist():
        rels = {e.get("Id"): e.get("Target") for e in ET.fromstring(archive.read(rel_path))
                if e.get("Type", "").endswith("/hyperlink")}
    links = {e.get("ref"): safe_url(rels[relation_id(e)]) for e in sheet.findall(".//{*}hyperlink")}
    rows = []
    fields = FIELDS[name]
    for row in sheet.findall(".//{*}row"):
        number = int(row.get("r"))
        values = [""] * len(fields)
        for cell in row.findall("{*}c"):
            ref = cell.get("r")
            raw = cell.findtext("{*}v") or ""
            kind = cell.get("t")
            if kind == "s":
                raw = strings[int(raw)]
            elif kind == "inlineStr":
                raw = content(cell)
            formula = cell.findtext("{*}f")
            if formula:
                match = re.fullmatch(r'HYPERLINK\("([^"]+)"\s*[,;]\s*"((?:[^"]|"")*)"\)', formula, re.I)
                if not match:
                    raise ValueError(f"Review formula at {name} {ref}")
                links[ref] = safe_url(match[1])
                raw = raw or match[2].replace('""', '"')
            if not raw.strip():
                continue
            index = ord(ref[0]) - ord("A")
            if not ref[1:].isdigit() or not 0 <= index < len(fields):
                raise ValueError(f"Unexpected column at {name} {ref}")
            values[index] = raw.strip()
        if number == 1:
            # The CryptPad export has a numeric 5 in the second tab's game header.
            if name == "Patches & Maps" and values[0] == "5":
                values[0] = "Stern game"
            if tuple(values) != HEADERS[name]:
                raise ValueError(f"Review changed headers in {name}")
            continue
        if not any(values):
            continue
        record = dict(zip(fields, values))
        if not record["game"]:
            raise ValueError(f"Missing game at {name} row {number}")
        if record.get("date"):
            value = record["date"]
            record["date"] = ((epoch + timedelta(days=float(value))).date().isoformat()
                              if re.fullmatch(r"\d+(\.\d+)?", value) else datetime.fromisoformat(value).date().isoformat())
        urls = []
        if record["url"].startswith("https://"):
            urls.append(safe_url(record["url"]))
        for col in range(len(fields)):
            url = links.get(f"{chr(65 + col)}{number}")
            if url and url not in urls:
                urls.append(url)
        record["url"] = urls[0] if urls else ""
        record["additional_urls"] = urls[1:]
        record["row"] = number
        rows.append(record)
    if not rows:
        raise ValueError(f"No records in {name}")
    return rows


def capture(source, output=OUTPUT):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with source.open("rb") as file, ZipFile(file) as archive:
        if sum(item.file_size for item in archive.infolist()) > 32 * 1024**2:
            raise ValueError("Workbook exceeds the metadata size limit")
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        props = book.find("{*}workbookPr")
        epoch = datetime(1904, 1, 1) if props is not None and props.get("date1904") in ("1", "true") else datetime(1899, 12, 30)
        rels = {e.get("Id"): e.get("Target") for e in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))}
        paths = {e.get("name"): posixpath.normpath(posixpath.join("xl", rels[relation_id(e)])).lstrip("/")
                 for e in book.findall(".//{*}sheet")}
        strings = ([content(s) for s in ET.fromstring(archive.read("xl/sharedStrings.xml"))]
                   if "xl/sharedStrings.xml" in archive.namelist() else [])
        sheets = {name: read_sheet(archive, paths[name], name, strings, epoch) for name in FIELDS}
        file.seek(0)
        fingerprint = sha256(file.read()).hexdigest()
    snapshot = dict(source="SPIKE2 VPX Supported Tables - Community Maintained",
                    captured_utc=now.isoformat().replace("+00:00", "Z"), workbook_sha256=fingerprint, sheets=sheets)
    text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    if "cryptpad.fr/" in text.casefold():
        raise ValueError("Workbook access links cannot be published")
    destination = output / f"CommunityPatches-{now:%Y%m%dT%H%M%SZ}.json"
    with destination.open("x", encoding="utf-8", newline="\n") as file:
        file.write(text)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    print(capture(parser.parse_args().workbook))
