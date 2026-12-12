"""Game inventory, preparation and pairing history."""

from dataclasses import replace
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk
import webbrowser

from spike2_vpx import collection as lib, community, matching, platforms
from spike2_vpx.dif_page import original_for


class LibraryPage:
    def __init__(self, app, page):
        self.app, self.page = app, page
        self.inventory = lib.load_scan(app.setup.data)
        self.exclude = None
        self.items = []
        self.rows = []
        self.controls = []
        page.columnconfigure(0, weight=1)
        page.rowconfigure(4, weight=1)
        header = ttk.Frame(page)
        header.grid(row=0, sticky="ew")
        self.games = ttk.Combobox(header, state="readonly", width=30)
        self.games.pack(side="left", expand=True, fill="x")
        self.games.bind("<<ComboboxSelected>>", self.switch)
        self.engine = ttk.Combobox(header, width=10, values=("UnSpike", "VPMU"), state="readonly")
        self.engine.pack(side="left", padx=(5, 0))
        self.engine.bind("<<ComboboxSelected>>", self.change_engine)
        self.action(header, "Add table...", self.add_table)
        self.action(header, "Migrate...", self.migrate)
        self.action(header, "Scan folders...", self.folders)
        self.action(header, "Pairing history", self.history)
        self.overview = ttk.Label(page, style="Unsaved.TLabel", wraplength=710)
        self.overview.grid(row=1, sticky="w", pady=(9, 4))
        self.count = ttk.Label(page, style="Hint.TLabel")
        self.count.grid(row=2, sticky="w")
        filters = ttk.Frame(page)
        filters.grid(row=3, sticky="ew", pady=8)
        self.scope = ttk.Combobox(filters, state="readonly", width=20,
                                  values=("Related files", "All local files", "Catalog matches", "Platform catalog", "Community patches"))
        self.scope.current(0)
        self.scope.pack(side="left")
        self.scope.bind("<<ComboboxSelected>>", self.refresh)
        self.platform = ttk.Combobox(filters, state="readonly", width=18, values=platforms.options())
        self.platform.current(0)
        self.platform.bind("<<ComboboxSelected>>", self.refresh)
        self.sheet = ttk.Combobox(filters, state="readonly", width=16,
                                  values=("Both tabs", *community.WORKSHEETS))
        self.sheet.current(0)
        self.sheet.bind("<<ComboboxSelected>>", self.refresh)
        self.search = tk.StringVar(page)
        self.entry = ttk.Entry(filters, textvariable=self.search, width=16)
        self.entry.pack(side="left", expand=True, fill="x", padx=8)
        self.search.trace_add("write", lambda *_: self.render())
        self.action(filters, "Clear search", lambda: self.search.set(""))
        self.action(filters, "All listings...", lambda: community.browse(app))

        frame = ttk.Frame(page)
        frame.grid(row=4, sticky="nsew")
        self.grid = ttk.Treeview(frame, columns=("type", "name", "title", "rom", "evidence"),
                                 show="headings", selectmode="browse", height=6)
        for col, name, width in zip(self.grid["columns"], ("Type", "File / release", "Game", "Set / version", "Evidence"),
                                     (80, 234, 122, 116, 135)):
            self.grid.heading(col, text=name)
            self.grid.column(col, width=width, minwidth=55)
        scroll = ttk.Scrollbar(frame, command=self.grid.yview)
        scroll.pack(side="right", fill="y")
        self.grid.configure(yscrollcommand=scroll.set)
        self.grid.pack(fill="both", expand=True)
        self.grid.bind("<<TreeviewSelect>>", self.selected)
        self.grid.bind("<ButtonPress-1>", self.begin_link)
        self.grid.bind("<ButtonRelease-1>", self.open_source)
        self.pressed_link = ""
        self.grid.bind("<Motion>", self.link_cursor)
        self.grid.bind("<Return>", self.open_selected_source)
        self.grid.bind("<Configure>", self.resize_links)
        self.link_font = font.Font(root=page, family="Segoe UI", size=10)
        self.link_width = 0
        self.detail = ttk.Label(page, style="Hint.TLabel", wraplength=710, justify="left")
        self.detail.grid(row=5, sticky="w", pady=6)
        self.actions = ttk.Frame(page)
        self.actions.grid(row=6, sticky="ew")

    def action(self, parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side="left", padx=(5, 0))
        if parent != getattr(self, "actions", None):
            self.controls.append(button)
        return button

    def busy(self):
        for button in self.controls + self.actions.winfo_children():
            button.state(["disabled" if self.app.busy else "!disabled"])
        self.games.configure(state="disabled" if self.app.busy else "readonly")
        game = self.app.game
        self.engine.configure(state="disabled" if self.app.busy or not game or game.imported_set else "readonly")

    def change_engine(self, event):
        if self.app.game and not self.app.game.imported_set:
            self.app.edit_game(preferred_engine=self.engine.get().lower())

    def switch(self, event):
        self.app.select_game(self.app.saved[self.games.current()])
        self.scope.current(0)
        self.search.set("")
        self.refresh()

    def refresh(self, event=None):
        app, game = self.app, self.app.game
        self.games["values"] = [f"{g.name}   {g.image_version or g.imported_set}   |   {Path(g.image).name}"
                                for g in app.saved]
        self.engine.set(("VPMU" if game.uses_vpmu else "UnSpike") if game else "")
        if game in app.saved:
            self.games.current(app.saved.index(game))
        else:
            self.games.set("Select a saved image")
        if not game and self.scope.current() in (0, 2):
            self.scope.current(1)
        current = list(lib.assets(game, app.setup.settings)) if game else []
        if game:
            native = "unavailable" if game.imported_set else ("paired" if game.table else "unpaired")
            vpmu = "paired" if game.vpmu_table else "unpaired"
            self.overview.configure(text=f"UnSpike {native}    •    VPMU {vpmu}    •    "
                                    f"ROM {current[0].rom or 'not cached'}")
        else:
            self.overview.configure(text="Add a VPX table or scan folders. Import a matching card or ROM set in Games to play.")
        self.items = []
        self.local_hits = {}
        self.grid.heading("title", text="Platform" if self.scope.current() == 3 else "Game")
        self.grid.heading("rom", text="Type" if self.scope.current() == 4 else "Set / version")
        patches = self.scope.current() == 4
        self.grid.heading("evidence", text="Source URL (click to open)" if patches else "Evidence")
        self.grid.configure(displaycolumns=("name", "title", "rom", "evidence") if patches else "#all",
                            style="Patches.Treeview" if patches else "Treeview", cursor="")
        self.grid.column("evidence", width=310 if patches else 135, minwidth=290 if patches else 55)
        self.grid.configure(height=4 if patches else 6)
        self.sheet.pack_forget()
        self.platform.pack_forget()
        if self.scope.current() == 4:
            self.sheet.pack(side="left", before=self.entry, padx=(6, 0))
            cache = app.setup.data / "vps.json"
            rows, captured = community.patch_listings(records=json.loads(cache.read_bytes()) if cache.is_file() else [])
            self.overview.configure(text=f"Community tables, patches and maps    /    Snapshot {captured or 'missing'}")
            for row in rows:
                if self.sheet.current() == 0 or row.source == self.sheet.get():
                    label = "Table" if row.source == "Tables" else "Patch / map"
                    self.items.append(((label, row.title, row.context, row.category,
                                        row.link or row.vpu_status or "No link"), row))
            self.render()
            self.busy()
            return
        if self.scope.current() == 3:
            self.platform.pack(side="left", before=self.entry, padx=(6, 0))
            self.overview.configure(text="Play SPIKE 2, Chicago Gaming and FunHouse 2.0 with VPX. SPIKE 1 is builder only.")
            rows, _ = community.listings(app.setup.data, app.table_rows, [])
            for row in community.matches(rows, "", platform=self.platform.get()):
                if row.source in ("PAD data", "VPMU", "Patcher", *community.WORKSHEETS):
                    note = "Builder only" if row.source == "VPMU" and row.platform == "Stern SPIKE 1" else "Catalog"
                    if row.source == "VPMU" and platforms.external(row.rom):
                        note = "VPX + VPMU"
                    if row.source in community.WORKSHEETS:
                        note = row.category
                    if row.source == "PAD data" and row.rom:
                        note = "Possible sets"
                    self.items.append(((row.source, row.title, row.platform, row.rom, note), row))
            self.items.sort(key=lambda pair: (pair[0][2], pair[0][1].casefold()))
            self.count.configure(text="")
            self.render()
            self.busy()
            return
        if self.scope.current() == 2 and game:
            rows, _ = community.listings(app.setup.data, app.table_rows, [])
            files = {Path(a.path): a for a in [lib.Asset(**r) for r in self.inventory["files"]] + current}
            for row, evidence, hit in matching.recommendations(game, current[0].rom, rows, files.values()):
                if hit and not Path(hit.path).is_file():
                    evidence, hit = "File missing", None
                if hit:
                    self.local_hits[row] = hit
                self.items.append(((row.source, row.title, row.context, row.rom or row.category, evidence), row))
        else:
            seen = set()
            for item in current + [lib.Asset(**r) for r in self.inventory["files"]]:
                path = Path(item.path)
                if path in seen:
                    continue
                note = item.evidence
                if game and item not in current:
                    match = matching.local_match(game, current[0].rom, item)
                    if self.scope.current() == 0 and not match:
                        continue
                    note = match or item.platform or note
                seen.add(path)
                if item in current and not path.is_file():
                    note = "Missing"
                self.items.append(((item.kind, path.name, item.title.replace("_", " "), item.rom or item.version, note),
                                   item))
        self.render()
        self.busy()

    def render(self):
        self.grid.delete(*self.grid.get_children())
        tokens = lib.words(self.search.get()).split()
        self.rows = []
        for values, row in self.items:
            text = " ".join(values)
            if isinstance(row, community.Listing):
                text += " " + row.detail
            normalized = lib.words(text)
            if all(token in normalized for token in tokens):
                self.grid.insert("", "end", iid=str(len(self.rows)), values=values)
                self.rows.append(row)
        self.resize_links()
        inv = self.inventory
        self.count.configure(text=f"{len(self.rows)} shown     |     {len(inv['files'])} discovered     |     "
                             f"{len(inv['errors'])} unreadable     |     Last scan {inv['scanned'] or 'never'}")
        if self.scope.current() == 3:
            self.count.configure(text=f"{len(self.rows)} records     |     VPMU, PAD and community data")
        if self.scope.current() == 4:
            self.count.configure(text=f"{len(self.rows)} records     |     Search by game, edition, base table or contributor")
        self.selected()

    def resize_links(self, event=None):
        if self.scope.current() != 4:
            return
        width = self.grid.column("evidence", "width") - 16
        if event and self.link_width == width:
            return
        self.link_width = width
        lines = 1
        for i, row in enumerate(self.rows):
            if not row.link:
                continue
            remaining = row.link
            parts = []
            while remaining:
                lo, hi = 1, len(remaining)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if self.link_font.measure(remaining[:mid]) <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                parts.append(remaining[:lo])
                remaining = remaining[lo:]
            self.grid.set(str(i), "evidence", "\n".join(parts))
            lines = max(lines, len(parts))
        ttk.Style(self.page).configure("Patches.Treeview", font=self.link_font,
                                       rowheight=lines * self.link_font.metrics("linespace") + 8)

    def link_at(self, event):
        if self.scope.current() != 4 or self.app.busy or self.grid.identify_region(event.x, event.y) != "cell":
            return ""
        column = self.grid.identify_column(event.x)
        if not column or self.grid.column(column, "id") != "evidence":
            return ""
        iid = self.grid.identify_row(event.y)
        return self.rows[int(iid)].link if iid else ""

    def link_cursor(self, event):
        cursor = "hand2" if self.link_at(event) else ""
        if str(self.grid.cget("cursor")) != cursor:
            self.grid.configure(cursor=cursor)

    def begin_link(self, event):
        self.pressed_link = self.link_at(event)

    def open_source(self, event):
        url, self.pressed_link = self.pressed_link, ""
        if url and url == self.link_at(event):
            self.open_url(url)
        if self.scope.current() == 4 and self.grid.column("evidence", "width") - 16 != self.link_width:
            self.resize_links()

    def open_selected_source(self, event):
        selected = self.grid.selection()
        if self.scope.current() == 4 and selected and not self.app.busy:
            if url := self.rows[int(selected[0])].link:
                self.open_url(url)

    def open_url(self, url):
        try:
            if not webbrowser.open(url):
                raise OSError("No browser accepted the link.")
        except (OSError, webbrowser.Error) as exc:
            messagebox.showerror("Open link", f"{exc}\n\nCopy the URL below and paste it into your browser.",
                                 parent=self.page)

    def show_link(self, url):
        caption = ttk.Label(self.actions, text="Click to copy", style="Hint.TLabel")
        caption.pack(side="left", padx=(12, 6))
        link = ttk.Label(self.actions, text=url, style="CopyLink.TLabel", cursor="hand2",
                         takefocus=True, wraplength=350, justify="left")
        link.pack(side="left", fill="x", expand=True, padx=(0, 4))
        link.bind("<Configure>", lambda event: link.configure(wraplength=max(100, event.width - 4)))

        def copy(event):
            if self.app.busy:
                return
            try:
                self.app.root.clipboard_clear()
                self.app.root.clipboard_append(url)
            except tk.TclError as exc:
                messagebox.showerror("Copy link", str(exc), parent=self.page)
                return
            caption.configure(text="Copied!")
            caption.after(1800, lambda: caption.configure(text="Click to copy"))

        for event in ("<Button-1>", "<Return>", "<space>"):
            link.bind(event, copy)

    def selected(self, event=None):
        for child in self.actions.winfo_children():
            child.destroy()
        self.detail.configure(text="Select a row for actions. Suggested matches need verification.")
        selected = self.grid.selection()
        if not selected:
            return
        item = self.rows[int(selected[0])]
        app, game = self.app, self.app.game
        add = lambda label, fn: self.action(self.actions, label, fn)
        if isinstance(item, community.Listing):
            full_description = description = f"{item.title}   |   {item.detail}"
            if item.source in community.WORKSHEETS:
                add("View details", lambda: messagebox.showinfo(item.source, f"{item.context}\n\n{full_description}",
                                                              parent=self.page))
                if len(description) > 208:
                    description = description[:205] + "..."
            if hit := self.local_hits.get(item):
                description = f"Filename match (verify release)   |   {hit.path}\n{description}"
                add("Show local file", lambda: self.show_local(hit))
            if (self.scope.current() == 2 and game and item.source in ("Patcher", "VPMU")
                    and item.rom == lib.cached(game, app.setup.settings)):
                add("Related files", self.related)
            self.detail.configure(text=description)
            if item.link:
                add("Open release page", lambda: self.open_url(item.link))
                if item.vpu_link:
                    add(item.vpu_status, lambda: self.open_url(item.vpu_link))
                self.show_link(item.link)
        else:
            path = Path(item.path)
            self.detail.configure(text=str(path))
            if not path.is_file():
                self.detail.configure(text=f"Missing file. Rescan or locate it in Games. {path}")
                return
            if item.platform:
                playable = platforms.external(item.rom)
                note = "VPX + VPMU" if playable else "ROM builder only"
                self.detail.configure(text=f"{item.platform}   |   {note}   |   {path}")
                if playable and item.kind == "ROM":
                    add("Verify and import", lambda: app.load_image(str(path)))
                if item.kind == "VPX":
                    if playable and game and game.imported_set == item.rom:
                        add("Pair VPMU", lambda: self.pair(game, path))
                    add("Apply DIF...", lambda: self.dif(False, path))
                    add("Create DIF...", lambda: self.dif(True, path, item.kind))
            elif item.kind in ("ROM", "Card ZIP", "Card"):
                if item.evidence not in ("Saved image", "Verified cache"):
                    add("Verify and import", lambda: app.load_image(str(path)))
                if game:
                    add("Change table...", app.choose_table)
            elif item.kind == "DIF":
                if base := matching.dif_base(game, item):
                    self.detail.configure(text=f"{path}\nBase filename matches {base.name}. Verify the release.")
                add("Apply DIF...", lambda: self.dif(False, path))
            else:
                if game and item.kind in ("VPX", "Original"):
                    if not game.imported_set:
                        add("Prepare UnSpike", lambda: self.prepare(game, path))
                    if not platforms.external(game.imported_set):
                        add("Prepare VPMU...", lambda: app.patch_vpmu(str(path)))
                if (game and item.kind == "VPMU" and Path(game.vpmu_table) != path
                        and (not item.rom or not lib.cached(game, app.setup.settings)
                             or item.rom == lib.cached(game, app.setup.settings))):
                    add("Pair VPMU", lambda: self.pair(game, path))
                if game and item.kind == "UnSpike" and not platforms.external(game.imported_set):
                    add("Prepare VPMU...", lambda: app.patch_vpmu(str(path)))
                if game and item.kind == "UnSpike" and not game.imported_set and Path(game.table) != path:
                    add("Pair UnSpike copy", lambda: self.prepare(game, path))
                add("Apply DIF...", lambda: self.dif(False, path))
                add("Create DIF...", lambda: self.dif(True, path, item.kind))
        self.busy()

    def related(self):
        self.scope.current(0)
        self.search.set("")
        self.refresh()

    def show_local(self, hit):
        self.scope.current(1)
        self.search.set(Path(hit.path).name)
        self.refresh()
        for index, item in enumerate(self.rows):
            if Path(item.path) == Path(hit.path):
                self.grid.selection_set(str(index))
                self.grid.see(str(index))
                self.selected()
                break

    def pair(self, game, path):
        app = self.app

        def work():
            selected = replace(game, preferred_engine="vpmu")
            lib.vpmu.table_set(path, game.title, lib.cached(game, app.setup.settings))
            prepared = app.player.prepare_table(selected, path, app.report)
            app.player.save(prepared)
            return prepared

        app.start(work, self.saved, "Checking VPMU pairing...")

    def prepare(self, game, path):
        app = self.app

        def work():
            ready = lib.prepare_copy(app.player, game, path, app.report, app.choose_map_variant)
            app.player.save(ready)
            return ready

        app.start(work, self.saved, "Preparing an UnSpike copy in app data...")

    def saved(self, game):
        self.app.reload_library(game)
        self.app.summary.configure(text=f"Saved pairing for {game.name}.")

    def dif(self, creating, path, kind=""):
        game = self.app.game
        dif = self.app.dif
        dif.select(creating)
        dif.clear()
        if path.suffix.lower() == ".dif":
            dif.paths[1] = path
            base = matching.dif_base(game, lib.Asset("DIF", str(path)))
            if base or self.scope.current() == 0:
                dif.paths[0] = base or original_for(game)
        elif creating and kind in ("UnSpike", "VPMU"):
            dif.paths[1] = path
            if game:
                for paired, source in ((game.table, game.original_table), (game.vpmu_table, game.vpmu_original)):
                    if source and Path(paired) == path:
                        dif.paths[0] = Path(source)
        else:
            dif.paths[0] = path
        dif.changed()
        self.app.open_tab(self.app.dif_page)

    def add_table(self, path=None):
        app = self.app
        path = path or filedialog.askopenfilename(parent=app.root, title="Add a VPX table to Library",
                                                  filetypes=[("Visual Pinball X table", "*.vpx")])
        if not path:
            return
        titles = [r.game for r in app.table_rows] + [g.title for g in app.saved]

        def work():
            report, item = lib.add_table(self.inventory, path, titles)
            lib.save_scan(app.setup.data, report)
            return report, item

        def done(result):
            self.inventory, item = result
            app.open_tab(self.page)
            self.show_local(item)
            app.summary.configure(text=f"Added {Path(item.path).name} to Library. Select a matching image to pair it.")

        app.start(work, done, "Reading the VPX table script...")

    def folders(self):
        win = self.dialog("Discovery folders")
        ttk.Label(win, text="Scan selected folders recursively. Removing a folder only changes the index.").pack()
        roots = tk.Listbox(win, width=75, height=8)
        roots.pack(fill="both", expand=True, pady=8)
        for path in self.inventory["roots"]:
            roots.insert("end", path)

        def add():
            path = filedialog.askdirectory(parent=win)
            if path and str(Path(path)) not in roots.get(0, "end"):
                roots.insert("end", str(Path(path)))

        def run():
            selected = roots.get(0, "end")
            win.destroy()
            app = self.app
            titles = [r.game for r in app.table_rows] + [g.title for g in app.saved]

            def work():
                report = lib.rescan(selected, titles, app.report_activity, self.inventory, exclude=self.exclude)
                lib.save_scan(app.setup.data, report)
                return report

            def done(report):
                self.inventory = report
                self.scope.current(1)
                self.search.set("")
                self.refresh()
                app.summary.configure(text="Discovery finished. No pairings were changed.")

            app.start(work, done, "Reading local table and image metadata...")

        bar = ttk.Frame(win)
        bar.pack(fill="x")
        for text, command in (("Add folder...", add), ("Remove", lambda: roots.delete("active")),
                              ("Scan now", run)):
            ttk.Button(bar, text=text, command=command).pack(side="left", padx=4)
        if self.inventory["errors"]:
            ttk.Button(bar, text="Scan errors", command=lambda: messagebox.showinfo(
                "Unreadable files", "\n".join(self.inventory["errors"][:10]), parent=win)).pack(side="right")

    def migrate(self):
        from spike2_vpx.migration_ui import MigrationDialog
        if not self.app.busy:
            return MigrationDialog(self.app)

    def dialog(self, title):
        win = tk.Toplevel(self.app.root)
        win.title(title)
        win.transient(self.app.root)
        win.grab_set()
        win.configure(padx=12, pady=12)
        return win

    def history(self):
        game = self.app.game
        rows = list(lib.history(game, self.app.setup.settings)) if game else []
        if not rows:
            return messagebox.showinfo("Pairing history", "No previous pairings for this image.", parent=self.page)
        win = self.dialog("Restore pairing  |  " + game.name)
        options = tk.Listbox(win, width=90, height=8)
        options.pack(padx=12, pady=8)
        for row in rows:
            options.insert("end", f"{row.preferred_engine}  |  {Path(row.table).name or '-'}  |  "
                           f"{Path(row.vpmu_table).name or '-'}")
        detail = ttk.Label(win, wraplength=640)
        detail.pack()
        def show_paths(event):
            if options.curselection():
                old = rows[options.curselection()[0]]
                detail.configure(text=f"{old.table}\n{old.vpmu_table}")
        options.bind("<<ListboxSelect>>", show_paths)

        def restore():
            if options.curselection():
                old = rows[options.curselection()[0]]
                win.destroy()
                self.app.start(lambda: lib.restore(self.app.player, game, old, self.app.report),
                               self.saved, "Checking saved pairing...")

        ttk.Button(win, text="Verify and restore", command=restore).pack(pady=8)
