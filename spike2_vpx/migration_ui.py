"""Review a read-only scan and prepare selected games in the active profile."""

from dataclasses import replace
import os
from pathlib import Path
from threading import Event
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import migration, vpmu


class MigrationDialog:
    def __init__(self, app):
        self.app = app
        self.win = win = app.collection.dialog("Migrate to VPMU")
        self.rows = []
        self.errors = []
        self.controls = []
        self.cancel = Event()
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)
        ttk.Label(win, text="Choose a VPX table for a saved card, or a SPIKE 2 VPX or UnSpike folder. "
                  "Scanning reads files only.", wraplength=750).grid(sticky="w")
        top = ttk.Frame(win)
        top.grid(row=1, sticky="ew", pady=8)
        self.root = ttk.Combobox(top, values=[str(p) for p in migration.defaults(app.setup.data)], width=44)
        self.root.pack(side="left", fill="x", expand=True)
        self.root.current(0)
        self.button(top, "Folder...", lambda: self.browse(False))
        self.button(top, "File...", lambda: self.browse(True))
        self.button(top, "Scan", self.scan)
        self.tree = ttk.Treeview(win, show="headings", columns=("Game", "Set", "Action", "Table"), height=10)
        for name, width in zip(self.tree["columns"], (185, 122, 145, 315)):
            self.tree.heading(name, text=name)
            self.tree.column(name, width=width)
        self.tree.grid(row=2, sticky="nsew")
        bar = ttk.Scrollbar(win, command=self.tree.yview)
        bar.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", self.show)
        self.detail = ttk.Label(win, wraplength=755, text="Select a row to review its source and map.")
        self.detail.grid(row=3, sticky="w", pady=6)
        ttk.Label(win, wraplength=755, text="Preparation backs up this library and selects VPMU for successful games. "
                  "Keep source cards available. UnSpike saves, controls and cabinet settings stay in the original install. "
                  "VPMU starts with its own machine state.").grid(row=4, sticky="w")
        actions = ttk.Frame(win)
        actions.grid(row=5, sticky="ew", pady=8)
        self.choose = self.button(actions, "Choose table...", self.locate)
        self.selected = self.button(actions, "Prepare selected", lambda: self.prepare(False))
        self.all = self.button(actions, "Prepare all compatible", lambda: self.prepare(True))
        self.cards = self.button(actions, "Build ROMs only", lambda: self.prepare(False, True))
        footer = ttk.Frame(win)
        footer.grid(row=7, sticky="ew", pady=(6, 0))
        self.listings = self.button(footer, "Community listings", self.matches)
        self.backups = self.button(footer, "Open backups", lambda: os.startfile(app.setup.data / "backups"))
        self.reports = self.button(footer, "Migration reports", lambda: os.startfile(app.setup.data / "migration"))
        self.issues = self.button(footer, "Scan issues", lambda: messagebox.showinfo(
            "Scan issues", "\n".join(self.errors[:15]), parent=win))
        self.stop = ttk.Button(actions, text="Stop after game", command=self.cancel.set, state="disabled")
        self.stop.pack(side="right")
        self.status = ttk.Label(win, wraplength=755)
        self.status.grid(row=6, sticky="w")
        self.root.bind("<<ComboboxSelected>>", self.reset)
        self.root.bind("<KeyRelease>", self.reset)
        self.show()

    def button(self, parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side="left", padx=(5, 0))
        self.controls.append(button)
        return button

    def close(self):
        if not self.app.busy:
            self.win.destroy()

    def reset(self, event=None):
        self.populate(([], [], {}))

    def browse(self, backup):
        path = (filedialog.askopenfilename(parent=self.win, filetypes=[
            ("Tables, libraries and launchers", "*.vpx *.json *.exe *.pyw *.cmd *.ini"),
            ("Visual Pinball X table", "*.vpx"), ("Library or launcher", "*.json *.exe *.pyw *.cmd *.ini")])
                if backup else filedialog.askdirectory(parent=self.win))
        if path:
            self.root.set(path)
            self.scan()

    def start(self, work, done, batch=False):
        for widget in [*self.controls, self.root]:
            widget.configure(state="disabled")
        self.stop.configure(state="normal" if batch else "disabled")
        self.message = "Preparing..." if batch else "Inspecting files..."
        self.cancel.clear()

        def finish(value, error=False):
            self.stop.configure(state="disabled")
            for widget in [*self.controls, self.root]:
                widget.configure(state="normal")
            if error:
                self.status.configure(text=str(value))
            else:
                done(value)
            self.show()

        def poll():
            if self.win.winfo_exists() and self.app.busy:
                self.status.configure(text=self.message)
                self.win.after(150, poll)

        self.app.start(work, finish, self.message, failed=lambda e: finish(e, True))
        poll()

    def progress(self, message):
        self.message = message
        self.app.report_activity(message)

    def scan(self):
        root = Path(self.root.get()).resolve()
        inventory = self.app.collection.inventory["files"]
        self.reset()
        self.start(lambda: migration.scan(self.app.player, root, self.progress, inventory), self.populate)

    def populate(self, result):
        self.rows, self.errors, self.maps = result
        self.tree.delete(*self.tree.get_children())
        for i, p in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=(p.game.name, p.rom or "Check card", p.action,
                             p.source.name if p.source else "-"))
        if self.rows:
            self.tree.selection_set("0")
        self.status.configure(text=f"{len(self.rows)} games    {sum(p.eligible for p in self.rows)} ready to prepare"
                              f"    {len(self.errors)} scan issues")
        if not self.rows and self.errors:
            self.status.configure(text=self.errors[0])
        self.show()

    def show(self, event=None):
        if self.app.busy:
            return
        rows = [self.rows[int(i)] for i in self.tree.selection()]
        p = rows[0] if rows else None
        self.detail.configure(text=(f"{p.detail}\n{p.game.image}\n{p.source or ''}   {p.mapping or ''}" if p else
                                    "Select a row to review its source and map."))
        self.choose.configure(text="Locate card..." if p and p.action == "Locate image" else "Choose table...")
        for button, enabled in ((self.choose, len(rows) == 1), (self.listings, len(rows) == 1),
                                (self.backups, (self.app.setup.data / "backups").is_dir()),
                                (self.reports, (self.app.setup.data / "migration").is_dir()),
                                (self.cards, any(r.can_build for r in rows)), (self.selected, any(r.eligible for r in rows)),
                                (self.all, any(r.eligible for r in self.rows)), (self.issues, self.errors)):
            button.configure(state="normal" if enabled else "disabled")

    def matches(self):
        from spike2_vpx import community
        game = self.rows[int(self.tree.selection()[0])].game
        win = community.browse(self.app, game)
        win.transient(self.win)
        win.grab_set()
        win.bind("<Destroy>", lambda event: self.win.grab_set() if event.widget == win else None)

    def locate(self):
        index = int(self.tree.selection()[0])
        card = self.rows[index].action == "Locate image"
        types = [("SD card", "*.raw *.img *.bin")] if card else [("Visual Pinball", "*.vpx")]
        path = filedialog.askopenfilename(parent=self.win, filetypes=types)
        if path:
            def done(plan):
                self.rows[index] = plan
                self.populate((self.rows, self.errors, self.maps))
                self.tree.selection_set(str(index))
                self.tree.see(str(index))
            setup = self.app.setup

            def inspect():
                game = self.rows[index].game
                if card:
                    game = replace(game, image=path)
                    if any(Path(g.image) == Path(path) and g.title == game.title for g in self.app.player.library()):
                        raise ValueError("This card is already in Games. Scan the current profile to migrate it.")
                return migration.inspect(game, setup.data, self.maps, vpmu.catalog(), setup.settings,
                                         override=None if card else path)
            self.start(inspect, done)

    def prepare(self, everything, cards_only=False):
        ids = self.tree.get_children() if everything else self.tree.selection()
        indices = [int(i) for i in ids if (self.rows[int(i)].can_build if cards_only
                                             else self.rows[int(i)].eligible)]
        action = "Build ROMs only for" if cards_only else "Prepare"
        if not messagebox.askokcancel("Prepare VPMU games",
                f"{action} {len(indices)} games? Only use trusted tables and maps. "
                "Building ROM sets and copying tables can require several GB per game.", parent=self.win):
            return
        plans = [self.rows[i] for i in indices]

        def done(results):
            for i, plan in zip(indices, results):
                self.rows[i] = plan
            self.populate((self.rows, self.errors, self.maps))
            good = [p.game for p in results if p.action in ("Prepared", "ROM ready")]
            self.app.reload_library(good[-1] if good else self.app.game)
            self.status.configure(text=f"{len(good)} prepared    {len(results)-len(good)} failed    "
                                  f"{len(indices)-len(results)} stopped. Review failures or rescan to retry.")

        self.start(lambda: migration.run(self.app.player, plans, self.progress, self.cancel.is_set,
                                         cards_only=cards_only), done, True)
