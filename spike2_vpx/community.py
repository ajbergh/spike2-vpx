"""Local, searchable listings. No table downloads and no automatic pairing by name."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode
import webbrowser

from spike2_vpx import net, platforms, support

VPS = "https://virtualpinballspreadsheet.github.io/"
DATABASE = VPS + "vps-db/db/vpsdb.json"
CATALOGS = Path(__file__).resolve().parents[1] / "catalogs"


@dataclass(frozen=True)
class Listing:
    source: str
    title: str
    context: str
    detail: str
    link: str = ""
    platform: str = ""
    rom: str = ""
    category: str = ""
    vpu_link: str = ""
    vpu_status: str = ""


def query_for(game):
    if game is None:
        return ""
    if platforms.external(game.imported_set):
        return re.split(r" \d+\.\d+|:", game.name)[0]
    return re.sub(r" (?:LE|Pro|Premium)$", "", game.name, flags=re.I)


def matches(rows, search, source="All", platform=platforms.ALL):
    tokens = search.replace("_", " ").casefold().split()
    for row in rows:
        if platform != platforms.ALL and row.platform != platform:
            continue
        if source != "All" and source != row.source:
            continue
        text = f"{row.title} {row.context} {row.detail} {row.platform} {row.rom}".replace("_", " ").casefold()
        if all(t in text for t in tokens):
            yield row


def vpu_id(url):
    match = re.match(r"^https://(?:www\.)?vpuniverse\.com/files/file/(\d+)(?=[-/?#]|$)", url, re.I)
    return match[1] if match else ""


def vpu_files(item):
    for entry in item.get("urls") or []:
        if isinstance(entry, dict) and not entry.get("broken"):
            url = entry.get("url") or ""
            if key := vpu_id(url):
                yield key, url


def resolve_vpu(row, index):
    match = re.search(r"\bVPU\s*#\s*(\d+)\b", " ".join([row["where"], row["base_table"]]), re.I)
    if not match:
        return "", "", ""
    key = match[1]
    if key not in index:
        return "", "ID only", f"VPU #{key} unresolved. Refresh VPS to check."
    title, version, url, source = index[key]
    label = f"{source} lists VPU #{key} as {title} {version}".strip()
    # Rethemes can use a different base game. Check the named file and base as well.
    def normalized(text):
        return " ".join(re.findall(r"[a-z0-9]+", text.casefold())).removeprefix("the ")

    name = re.sub(r" \(Pro\)$", "", title, flags=re.I)
    target = normalized(name).removeprefix("jp s ")
    variants = [target, target.replace("60th", "60 th")]
    text = normalized(" ".join([row["game"], row["item"], row["base_table"]]))
    if not any(value and f" {value} " in f" {text} " for value in variants):
        return "", "ID conflict", f"ID conflict. {label}. Check the game before using this file."
    return url, "VPU #" + key, label


def vps_rows(records):
    for game in records:
        name, key = game.get("name"), game.get("id")
        if not name or not isinstance(key, str) or game.get("broken"):
            continue
        context = f"{game.get('manufacturer') or ''} {game.get('year') or ''}".strip()
        files = [f for f in game.get("tableFiles") or []
                 if f.get("tableFormat") == "VPX" and not f.get("broken")]
        for item in files or [{}]:
            params = {"game": key}
            if item.get("id"):
                params["fileId"] = item["id"]
            detail = ("VPX " + str(item.get("version") or "") + "  " +
                      ", ".join(item.get("authors") or [])) if item else "Game listing only"
            for number, _ in vpu_files(item):
                detail += f"  |  VPU #{number}"
            yield Listing("VPS", name, context, detail, VPS + "?" + urlencode(params))


def refresh(data):
    with net.urlopen(DATABASE, timeout=30) as response:
        payload = response.read(32 * 1024 * 1024 + 1)
    if len(payload) > 32 * 1024 * 1024:
        raise ValueError("VPS listing exceeds the local size limit.")
    records = json.loads(payload)
    if not isinstance(records, list) or not list(vps_rows(records)):
        raise ValueError("VPS returned no usable listings.")
    support.atomic_write(data / "vps.json", payload)


def candidates(game, platform, sets):
    # Keep variants and editions visible as leads, never automatic pairings.
    if platform not in ("spike1", "cgc"):
        return ""
    prefix = re.sub(r" (pro|le|replica)$", "", game.replace("_", " "), flags=re.I).casefold()
    return ", ".join(key for key, info in sets.items()
                     if info["platform"] == platform and info["title"].casefold().startswith(prefix + " "))


WORKSHEETS = ("Tables", "Patches & Maps")


def patch_listings(folder=CATALOGS, *, records=()):
    snapshot = max(folder.glob("CommunityPatches-*.json"), default=None)
    if not snapshot:
        return [], ""
    doc = json.loads(snapshot.read_bytes())
    rows = []
    index = {}
    for entry in doc["sheets"]["Tables"]:
        if number := vpu_id(entry["url"]):
            index[number] = (entry["game"], "", entry["url"], "The Tables sheet")
    for game in records:
        if not game.get("name"):
            continue
        for item in game.get("tableFiles") or []:
            if item.get("tableFormat") == "VPX" and not item.get("broken"):
                for key, url in vpu_files(item):
                    source = "VPS (game record flagged broken)" if game.get("broken") else "VPS"
                    index[key] = (game["name"], item.get("version") or "", url, source)
    for name in WORKSHEETS:
        for row in doc["sheets"][name]:
            context = f"{row['game']} / {row['edition']}"
            vpu_link = status = ""
            if name == "Tables":
                title, category = row["table"], "Table"
                details = [f"Lighting: {row['lighting']}" if row["lighting"] else "",
                           f"VR room: {row['vr_room']}" if row["vr_room"] else ""]
            else:
                title = row["item"] or row["where"] or row["game"]
                category = row["type"]
                details = [category, f"Base: {row['base_table']}" if row["base_table"] else "",
                           row["posted_by"], row["date"], row["where"]]
                vpu_link, status, info = resolve_vpu(row, index)
                if info:
                    details.insert(0, info)
            details.extend((row["notes"], f"{name} row {row['row']}"))
            link = row["url"]
            if not link and vpu_link:
                link, vpu_link = vpu_link, ""
            rows.append(Listing(name, title, context, "  |  ".join(filter(None, details)),
                                link if link.startswith("https://") else "", platforms.SPIKE2, category=category,
                                vpu_link=vpu_link, vpu_status=status))
    return rows, doc["captured_utc"]


def platform_listings(folder=CATALOGS):
    """Load machine and map metadata without reading the VPS and media indexes."""
    rows, dates = [], []
    names, snapshot, vpmu = platforms.data(folder)
    if vpmu:
        dates.append("VPMU " + vpmu["commit"][:8])
        for rom, entry in vpmu["sets"].items():
            key = entry["platform"]
            status = {"spike1": "ROM builder only", "spike2": "SPIKE 2 VPX"}.get(
                key, f"VPX + VPMU  |  Requires {platforms.loader(rom)}")
            base = f"https://github.com/VPMUnleashed/vpmu/tree/{vpmu['commit']}"
            link = base + ("/src/vpmu-app/rombuild" if key == "spike1" else "#supported-machines")
            rows.append(Listing("VPMU", entry["title"], names[key], f"{rom}  |  {status}", link, names[key], rom))
    if snapshot:
        dates.append("PAD " + snapshot["commit"][:8])
        for entry in snapshot["tables"]:
            link = entry["url"] or ""
            rows.append(Listing("PAD data", entry["name"], entry["title"].replace("_", " "),
                                f"{entry['author']}  |  {entry['file']}",
                                link if link.startswith(("https://", "http://")) else "", platforms.SPIKE2))
        for entry in snapshot.get("references", []) + snapshot.get("other_maps", []):
            link = entry["url"] or ""
            platform = names.get(entry["platform"], entry["platform"])
            info = entry.get("file") or ("Game reference" if not entry["name"] else
                                         f"{entry['by']} {entry.get('version', '')}".strip())
            games_list = [entry["game"]] if entry["name"] else entry["game"].split(", ")
            for title in games_list:
                leads = candidates(title, entry["platform"], vpmu.get("sets", {}))
                hint = f"  |  Possible sets: {leads}" if leads else ""
                rows.append(Listing("PAD data", entry["name"] or title, title.replace("_", " "),
                                    f"{platform}  |  Catalog only  |  {info}{hint}",
                                    link if link.startswith(("https://", "http://")) else "", platform, leads))
    if folder == CATALOGS:
        from spike2_vpx.vpmu_patch import PATCHER
        maps_dir = Path(os.environ.get("SPIKE2_VPMU_PATCHER", PATCHER)) / "maps"
        for path in sorted(maps_dir.glob("*.json")):
            mapping = json.loads(path.read_bytes())
            game = mapping.get("title", "").replace("_", " ")
            rom = (mapping.get("vpmu") or {}).get("set", "")
            rows.append(Listing("Patcher", (mapping.get("table") or {}).get("name") or game, game,
                                f"{rom}  |  {path.name}", "https://github.com/stenou/vpmu-patcher", platforms.SPIKE2, rom))
    return rows, dates


def table_catalog(maps, machines):
    """Keep map compatibility separate from ROM and reference information."""
    rows = []
    releases = {row.table.casefold() for row in maps if row.map_key.startswith("bundled:")}
    for row in maps:
        label = "Imported map" if row.map_key.startswith("local:") else "UnSpike map"
        rows.append((row.map_key, row, platforms.SPIKE2, row.table, row.game, label))
    for index, row in enumerate(machines):
        if row.source == "PAD data":
            if row.platform == platforms.SPIKE2 and row.title.casefold() in releases:
                continue
            label = "PAD catalog"
        elif row.source == "Patcher":
            label = "VPMU patcher"
        elif row.platform == "Stern SPIKE 1":
            label = "ROM builder only"
        elif row.platform == platforms.SPIKE2:
            label = "VPMU ROM"
        else:
            label = "VPMU plugin"
        identifier = row.rom if row.source != "PAD data" else ("Possible sets" if row.rom else "")
        rows.append((f"machine:{index}", row, row.platform, row.title, identifier, label))
    return sorted(rows, key=lambda item: (item[2], item[3].casefold(), item[5]))


def listings(data, maps, games, folder=CATALOGS):
    rows = []
    for game in games:
        for label, table in (("PAD", game.table), ("VPMU", game.vpmu_table)):
            if table:
                rows.append(Listing("Local", Path(table).name, f"Stern {game.name} {game.image_version}",
                                    f"{label}  |  {Path(game.image).name}", platform=platforms.SPIKE2))
    for row in maps:
        rows.append(Listing("PAD", row.table, row.game, f"{row.author}  |  {row.map_id}", platform=platforms.SPIKE2))
    dates = []
    cache = data / "vps.json"
    records = json.loads(cache.read_bytes()) if cache.is_file() else []
    patches, captured = patch_listings(folder, records=records)
    if captured:
        rows.extend(patches)
        dates.append("Community " + captured)
    machines, commits = platform_listings(folder)
    rows.extend(machines)
    dates.extend(commits)
    if cache.is_file():
        rows.extend(vps_rows(records))
        dates.append("VPS " + datetime.fromtimestamp(cache.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d"))
    snapshot = max(folder.glob("VRRooms-*.json"), default=None)
    if snapshot:
        doc = json.loads(snapshot.read_bytes())
        dates.append("VRRooms " + doc["finished_utc"])
        for entry in doc["entries"]:
            size = entry["size_bytes"]
            info = "Folder" if size is None else f"{size:,} bytes"
            rows.append(Listing("VRRooms", entry["name"], entry["path"].rsplit("/", 1)[0],
                                f"{info}  |  {entry['modified_utc']}"))
    return rows, "   /   ".join(dates)


def browse(app, game=None):
    import tkinter as tk
    from tkinter import ttk, messagebox

    win = tk.Toplevel(app.root)
    win.title("Table listings  |  SPIKE 2 VPX")
    win.geometry("1020x600")
    win.minsize(760, 400)
    pane = ttk.Frame(win, padding=16)
    pane.pack(fill="both", expand=True)
    top = ttk.Frame(pane)
    top.pack(fill="x")
    query = tk.StringVar(win, value=query_for(game or app.game))
    source = tk.StringVar(win, value="All")
    search = ttk.Entry(top, textvariable=query)
    search.pack(side="left", fill="x", expand=True)
    ttk.Button(top, text="Clear", command=lambda: query.set("")).pack(side="left", padx=5)
    ttk.Combobox(top, textvariable=source, values=("All", "Local", *WORKSHEETS, "PAD", "PAD data", "Patcher", "VPMU", "VPS", "VRRooms"),
                 width=16, state="readonly").pack(side="left")
    platform = tk.StringVar(win, value=platforms.ALL)
    picker = ttk.Combobox(top, textvariable=platform, values=platforms.options(), width=18, state="readonly")
    picker.pack(side="left", padx=(6, 0))
    picker.bind("<<ComboboxSelected>>", lambda _: query.set("") if query.get() == query_for(game or app.game) else None)
    status = tk.StringVar(win)
    ttk.Label(pane, textvariable=status, style="Hint.TLabel").pack(anchor="w", pady=8)
    footer = ttk.Frame(pane)
    footer.pack(side="bottom", fill="x", pady=(8, 0))
    detail = tk.StringVar(win)
    ttk.Label(footer, textvariable=detail, wraplength=660, justify="left").pack(side="left")
    grid = ttk.Treeview(pane, columns=("source", "table", "game", "info"), show="headings", selectmode="browse")
    for col, heading, width in zip(grid["columns"], ("Source", "Table or filename", "Game or folder", "Details"),
                                   (134, 310, 235, 275)):
        grid.heading(col, text=heading)
        grid.column(col, width=width, stretch=col != "source")
    scroll = ttk.Scrollbar(pane, command=grid.yview)
    scroll.pack(side="right", fill="y")
    grid.configure(yscrollcommand=scroll.set)
    grid.pack(fill="both", expand=True)
    visible = []
    rows, dates = [], ""

    def selected(*_):
        row = visible[int(grid.selection()[0])] if grid.selection() else None
        detail.set(f"{row.title}\n{row.context}  |  {row.detail}" if row else
                   "Only Local rows show saved pairings. Catalog names do not establish compatibility.")
        open_vpu.configure(state="normal" if row and row.vpu_link else "disabled",
                           command=lambda: webbrowser.open(row.vpu_link) if row and row.vpu_link else None)
        open_link.configure(state="normal" if row and row.link else "disabled",
                            command=lambda: webbrowser.open(row.link) if row and row.link else None)

    def render(*_):
        grid.delete(*grid.get_children())
        visible[:] = matches(rows, query.get(), source.get(), platform.get())
        for i, row in enumerate(visible):
            grid.insert("", "end", iid=str(i), values=(row.source, row.title, row.context, row.detail))
        status.set(f"{len(visible):,} listings    {dates}")
        selected()

    def load():
        nonlocal rows, dates
        if not win.winfo_exists():
            return
        try:
            rows, dates = listings(app.setup.data, app.table_rows, app.player.library())
            render()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            messagebox.showerror("Table listings", str(exc), parent=win)

    def update():
        button.configure(state="disabled")
        status.set("Fetching public VPS listings...")
        job = app.preview_executor.submit(refresh, app.setup.data)

        def check():
            if not job.done():
                win.after(100, check)
                return
            button.configure(state="normal")
            if job.exception():
                status.set("VPS refresh failed. Cached rows retained.")
                messagebox.showerror("VPS", str(job.exception()), parent=win)
            else:
                load()
        check()

    button = ttk.Button(top, text="Refresh VPS", command=update)
    button.pack(side="left", padx=6)
    open_link = ttk.Button(footer, text="Open listing")
    open_link.pack(side="right")
    open_vpu = ttk.Button(footer, text="Open VPU")
    open_vpu.pack(side="right", padx=4)
    grid.bind("<<TreeviewSelect>>", selected)
    query.trace_add("write", render)
    source.trace_add("write", render)
    platform.trace_add("write", render)
    load()
    search.focus_set()
    return win
