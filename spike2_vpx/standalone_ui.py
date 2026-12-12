"""Manage standalone copies and launch profiles without changing the source VPX folder."""

from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import standalone as st


def needs_choice(setup):
    """Only new profiles need onboarding. Setup handles a missing player."""
    return not (setup.settings.get("player_welcome_seen") or setup.settings.get("vpx_exe")
                or setup.settings.get("vpx_dir") or setup.settings.get("games"))


def remember_welcome(setup):
    def mark(settings):
        settings["player_welcome_seen"] = True
        return True

    setup.update_settings(mark)


class Welcome:
    def __init__(self, root, setup, finish):
        self.root, self.setup, self.finish = root, setup, finish
        self.events = queue.Queue()
        root.minsize(720, 450)
        root.geometry("800x500")
        page = self.page = ttk.Frame(root, padding=(36, 28))
        page.pack(fill="both", expand=True)
        ttk.Label(page, text="SPIKE 2 VPX", style="Unsaved.TLabel").pack(anchor="w")
        ttk.Label(page, text="Choose your VPX player", style="Heading.TLabel").pack(anchor="w", pady=(2, 18))
        cards = ttk.Frame(page)
        cards.pack(fill="x")
        cards.columnconfigure((0, 1), weight=1, uniform="choice")
        self.buttons = []
        for i, (title, label, body, action) in enumerate((
                ("Use new", "Recommended for desktop",
                 "Start with VPMU in a separate, windowed VPX copy. Your installed player, settings and controller "
                 "registration stay untouched.", self.new),
                ("Use installed", "Choose an existing player",
                 "Select a VPX executable and keep its display setup. S2V can add the SPIKE 2 LCD plugin "
                 "to the selected 10.9 folder.", self.installed))):
            card = ttk.Frame(cards, padding=18, style="Activity.TFrame")
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 8) if not i else (8, 0))
            ttk.Label(card, text=label, style="Activity.TLabel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
            text = ttk.Label(card, text=body, style="ActivityDetail.TLabel", wraplength=265, justify="left")
            text.pack(anchor="w", pady=(8, 16))
            button = ttk.Button(card, text=title, command=action, style="TButton" if i else "Primary.TButton")
            button.pack(side="bottom", fill="x", ipady=5 if i else 0)
            self.buttons.append(button)
        self.buttons[0].focus_set()
        self.bar = ttk.Progressbar(page, style="Activity.Horizontal.TProgressbar")
        self.bar.pack(fill="x", pady=(20, 8))
        self.status = ttk.Label(page, text="Use new downloads VPX and plugins and fits the playfield, score and backglass to your screen.",
                                style="Hint.TLabel", wraplength=635, justify="left")
        self.status.pack(anchor="w")
        self.later = ttk.Button(page, text="Set up later", command=self.skip)
        self.later.pack(anchor="e", pady=(6, 0))
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        # Closing without a selection also counts as seeing the welcome screen.
        remember_welcome(setup)

    def skip(self):
        self.page.destroy()
        self.finish(False)

    def installed(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose your installed VPX player",
                                          filetypes=[("Visual Pinball X", "VPinballX*.exe")])
        if path:
            self.select(Path(path), False)

    def select(self, path, new):
        previous = self.setup.settings.copy()
        try:
            if not path.is_file() or not self.setup._supported_vpx(path):
                raise ValueError("Choose a supported VPX 10.9 BGFX or 10.8 x64 executable.")
            if new:
                self.setup.settings.setdefault("default_engine", "vpmu")
            self.setup.choose_vpx(path)
        except (ValueError, OSError) as exc:
            self.setup.settings = previous
            self.status.configure(text=str(exc))
            return
        self.page.destroy()
        self.finish(new)

    def new(self):
        for button in [*self.buttons, self.later]:
            button.state(["disabled"])
        area = st.window_layout.work_area(self.root)
        self.bar.configure(mode="indeterminate")
        self.bar.start()
        self.root.protocol("WM_DELETE_WINDOW", lambda: self.status.configure(text="Please wait for VPX setup to finish."))

        def progress(message, done=None, total=None):
            self.events.put(("progress", message, done, total))

        def work():
            try:
                exe = st.prepare_preferred(self.setup.data, progress, area)
                self.events.put(("ready", exe, None, None))
            except Exception as exc:
                self.setup.log.exception("Could not prepare the new player")
                self.events.put(("error", str(exc), None, None))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(60, self.poll)

    def poll(self):
        while True:
            try:
                kind, value, done, total = self.events.get_nowait()
            except queue.Empty:
                self.root.after(60, self.poll)
                return
            if kind == "progress":
                if total:
                    self.bar.stop()
                    self.bar.configure(mode="determinate", value=100 * done / total)
                    value += f"   {done / 2**20:.1f} / {total / 2**20:.1f} MB"
                self.status.configure(text=value)
                continue
            self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
            self.bar.stop()
            self.bar.configure(mode="determinate", value=0)
            for button in [*self.buttons, self.later]:
                button.state(["!disabled"])
            if kind == "ready":
                self.select(value, True)
            else:
                self.status.configure(text=f"{value}  Retry Use new or choose your installed player.")
            return


class Manager:
    def __init__(self, app):
        import vpxsetup
        self.app = app
        self.data = app.setup.data
        self.assets = st.VPX, st.VPMU
        self.win = win = tk.Toplevel(app.root)
        win.title("VPX Standalone & plugins")
        win.transient(app.root)
        win.grab_set()
        pane = ttk.Frame(win, padding=16)
        pane.pack(fill="both", expand=True)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(4, weight=1)
        self.players = []
        active = app.setup.vpx_executable()
        if active and vpxsetup.vpx_is_bgfx(active):
            self.players.append(active)
        self.players.extend(item for item in st.builds(self.data) if item != active)
        self.exe = None
        line = ttk.Frame(pane)
        line.grid(row=0, sticky="ew")
        self.choice = ttk.Combobox(line, state="readonly", width=55)
        self.choice.pack(side="left", expand=True, fill="x")
        self.choice.bind("<<ComboboxSelected>>", lambda _: self.select(self.players[self.choice.current()]))
        ttk.Button(line, text="Browse VPX...", command=self.browse).pack(side="left", padx=(8, 0))
        self.use = ttk.Button(line, text="Use this player", command=self.activate)
        self.use.pack(side="left", padx=(8, 0))
        self.location = ttk.Label(pane, style="Hint.TLabel", wraplength=730)
        self.location.grid(row=1, sticky="w", pady=5)
        self.versions = ttk.Label(pane, style="Unsaved.TLabel")
        self.versions.grid(row=2, sticky="w")
        downloads = ttk.Frame(pane)
        downloads.grid(row=3, sticky="ew", pady=8)
        ttk.Button(downloads, text="Use preferred VPX", command=self.preferred).pack(side="left", padx=(0, 6))
        ttk.Button(downloads, text="Check releases", command=self.check).pack(side="left")
        ttk.Button(downloads, text="Get VPX + plugins", command=lambda: self.download(False)).pack(side="left", padx=6)
        self.update = ttk.Button(downloads, text="Update VPMU in a copy", command=lambda: self.download(True))
        self.update.pack(side="left")
        area = ttk.Frame(pane)
        area.grid(row=4, sticky="nsew")
        area.rowconfigure(0, weight=1)
        area.columnconfigure(0, weight=1)
        left = ttk.LabelFrame(area, text="Plugins", padding=8)
        left.grid(row=0, column=0, sticky="nsew")
        self.tree = tree = ttk.Treeview(left, columns=("name", "version", "state", "folder"),
                                         show="headings", height=9, selectmode="browse")
        for col, title, width in zip(tree["columns"], ("Plugin", "Version", "State", "From"), (115, 65, 78, 68)):
            tree.heading(col, text=title)
            tree.column(col, width=width, minwidth=48)
        scroll = ttk.Scrollbar(left, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        switches = ttk.Frame(left)
        switches.pack(fill="x", pady=(6, 0))
        for value, label in (("1", "On"), ("0", "Off"), ("", "Default")):
            ttk.Button(switches, text=label, command=lambda v=value: self.toggle(v)).pack(side="left", padx=2)
        tree.bind("<Return>", lambda _: self.toggle())
        tree.bind("<Double-1>", lambda _: self.toggle())
        right = ttk.LabelFrame(area, text="ScoreView and playfield", padding=8)
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.mode = ttk.Combobox(right, state="readonly", values=st.MODES, width=24)
        self.mode.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        self.fields = {}
        for col, title in enumerate(("X", "Y", "Width", "Height")):
            ttk.Label(right, text=title).grid(row=1, column=col)
        for i, prefix in enumerate(("ScoreView", "Playfield")):
            ttk.Label(right, text=prefix).grid(row=2 + 2*i, column=0, columnspan=4, sticky="w", pady=(4, 0))
            for col, name in enumerate(("WndX", "WndY", "Width", "Height")):
                var = self.fields[prefix + name] = tk.StringVar(win)
                ttk.Entry(right, width=8, textvariable=var).grid(row=3 + 2*i, column=col, padx=2)
        ttk.Button(right, text="Small desktop", command=self.small).grid(row=6, column=0, columnspan=2, pady=6)
        self.rotation = ttk.Combobox(right, state="readonly", width=10, values=("0 degrees", "90 degrees",
                                                                              "180 degrees", "270 degrees"))
        self.rotation.grid(row=6, column=2, columnspan=2)
        ttk.Label(right, text="Nixie layout folder (optional)").grid(row=7, column=0, columnspan=4, sticky="w")
        self.folder = tk.StringVar(win)
        ttk.Entry(right, textvariable=self.folder, width=20).grid(row=8, column=0, columnspan=3, sticky="ew")
        ttk.Button(right, text="...", width=4, command=self.pick_folder).grid(row=8, column=3)
        self.layout = ttk.Label(right, style="Hint.TLabel", wraplength=292)
        self.layout.grid(row=9, column=0, columnspan=4, sticky="w", pady=5)
        self.folder.trace_add("write", self.show_layout)
        self.profile = ttk.Label(pane, style="Hint.TLabel", wraplength=730)
        self.profile.grid(row=5, sticky="w", pady=8)
        bottom = ttk.Frame(pane)
        bottom.grid(row=6, sticky="ew")
        self.load_ini = ttk.Button(bottom, text="Import INI...", command=self.import_ini)
        self.load_ini.pack(side="left")
        self.save_button = ttk.Button(bottom, text="Save launch profile", command=self.save, style="Primary.TButton")
        self.save_button.pack(side="right")
        ttk.Button(bottom, text="Close", command=win.destroy).pack(side="right", padx=8)
        self.select(self.players[0] if self.players else None)
        self.version_text("Pinned ZIPs")

    def version_text(self, label):
        vpx, plugin = self.assets
        self.versions.configure(text=f"{label}   |   VPX {vpx.version} (Standalone)   |   VPMU {plugin.version}"
                                     "   |   Nixie updates with VPX")

    def select(self, exe):
        import vpxsetup
        self.exe = exe
        if exe and exe not in self.players:
            self.players.insert(0, exe)
        active = self.app.setup.vpx_executable()
        self.choice["values"] = [f"{'Active  |  ' if p == active else ''}VPX {vpxsetup.dotted(vpxsetup.vpx_file_version(p))}"
                                 f"  |  {p.parent.name}" for p in self.players]
        for button in (self.use, self.update, self.load_ini, self.save_button):
            button.state(["!disabled" if exe else "disabled"])
        if not exe:
            self.location.configure(text="Choose a 10.9 BGFX player or download Standalone from the release ZIP.")
            return
        self.choice.current(self.players.index(exe))
        self.location.configure(text=str(exe))
        args = self.app.player.vpx_arguments() if exe == active else ""
        self.inventory = st.plugins(exe, st.arguments(self.data, exe, args))
        self.read(st.source_ini(self.data, exe, args))

    def read(self, source):
        import padvpx
        self.source = source
        self.changes = {}
        self.tree.delete(*self.tree.get_children())
        def get(section, key):
            return padvpx.vpx_ini_get((key,), section=section, path=source)[key] or ""
        for key, plug in sorted(self.inventory.items(), key=lambda pair: (pair[0] not in ("vpmu", "nixie"), pair[0])):
            enabled = get("Plugin." + plug.id, "Enable")
            state = {"1": "On", "0": "Off"}.get(enabled, "Default") if plug.available else "Missing"
            origin = "Player" if plug.path.parent.parent == self.exe.parent else "Profile"
            self.tree.insert("", "end", iid=key, values=(plug.id, plug.version, state, origin))
        for key, var in self.fields.items():
            var.set(get("Player" if key.startswith("Playfield") else "ScoreView", key))
        self.initial = {k: v.get() for k, v in self.fields.items()}
        for box, name in ((self.mode, "ScoreViewOutput"), (self.rotation, "ScoreViewRotation")):
            value = get("ScoreView", name)
            box.current(int(value) if value in tuple(map(str, range(len(box["values"])))) else 0)
        self.folder.set(get("Plugin.Nixie", "LayoutFolder"))
        self.profile.configure(text=f"Source   {source}\nSave writes a private launch profile. Existing INI files stay in place.")

    def show_layout(self, *_):
        game = self.app.game
        path = st.layout(game.vpmu_table if game else "", self.folder.get())
        self.layout.configure(text="Layout   " + path)

    def toggle(self, value=None):
        if not self.tree.selection():
            return
        key = self.tree.selection()[0]
        item = self.inventory[key]
        if not item.available:
            return
        if value is None:
            value = "0" if self.tree.set(key, "state") == "On" else "1"
        self.changes["Plugin." + item.id] = {"Enable": value or None}
        self.tree.set(key, "state", {"1": "On", "0": "Off", "": "Default"}[value])

    def small(self):
        self.mode.current(1)
        self.rotation.current(0)
        for var, value in zip(self.fields.values(), (650, 40, 192, 108, 20, 40, 600, 960)):
            var.set(str(value))
        for key in ("vpmu", "nixie"):
            if self.tree.exists(key):
                self.tree.selection_set(key)
                self.toggle("1")
        self.changes["Player"] = {"PlayfieldFullScreen": 0}
        self.changes["ScoreView"] = {"ScoreViewFullScreen": 0}

    def pick_folder(self):
        path = filedialog.askdirectory(parent=self.win, title="Nixie layouts")
        if path:
            self.folder.set(path)

    def save(self):
        try:
            changes = {s: dict(v) for s, v in self.changes.items()}
            changes.setdefault("Plugin.Nixie", {})["LayoutFolder"] = self.folder.get().strip() or None
            changes.setdefault("ScoreView", {}).update(ScoreViewOutput=self.mode.current(),
                                                       ScoreViewRotation=self.rotation.current())
            for key, var in self.fields.items():
                value = var.get().strip()
                if value == self.initial[key]:
                    continue
                if value and (not value.isdecimal() or not 0 <= int(value) <= 16384):
                    raise ValueError(f"{key} must be blank or between 0 and 16384.")
                section = "Player" if key.startswith("Playfield") else "ScoreView"
                changes.setdefault(section, {})[key] = value or None
                if key.startswith("Playfield"):
                    changes[section]["PlayfieldFullScreen"] = 0
                elif self.mode.current() == 1:
                    changes[section]["ScoreViewFullScreen"] = 0
            if any(c in self.folder.get() for c in "\r\n\0"):
                raise ValueError("Select a layout directory.")
            path = st.save_profile(self.data, self.exe, self.source, changes)
            self.read(path)
            self.profile.configure(text=f"Saved for this player   {path}\nUsed at launch instead of a custom -Ini argument.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Launch profile", str(exc), parent=self.win)

    def import_ini(self):
        name = filedialog.askopenfilename(parent=self.win, title="Import a VPX launch profile", filetypes=[("INI", "*.ini")])
        if name:
            self.read(Path(name))

    def browse(self):
        import vpxsetup
        path = filedialog.askopenfilename(parent=self.win, title="Select VPX Standalone", filetypes=[("VPX BGFX", st.EXE)])
        if path:
            if not vpxsetup.native_player_supported(Path(path)):
                messagebox.showerror("VPX", "Choose Windows x64 VPX 10.9 BGFX build 7092 or later.", parent=self.win)
                return
            self.select(Path(path))

    def activate(self):
        exe = self.exe
        self.win.destroy()
        self.app.save_vpx_selection(exe)

    def run(self, work, done, heading):
        if self.app.busy:
            return
        self.win.grab_release()
        self.win.withdraw()
        def finish(value):
            self.win.deiconify()
            self.win.grab_set()
            self.app.summary.configure(text="Standalone check complete.")
            done(value)
        self.app.start(work, finish, heading, self.error)

    def error(self, error):
        self.win.deiconify()
        self.win.grab_set()
        self.app.summary.configure(text="Standalone operation failed.")
        messagebox.showerror("VPX Standalone", str(error), parent=self.win)

    def preferred(self):
        self.win.destroy()
        self.app.use_preferred_vpx()

    def check(self):
        def done(assets):
            self.assets = assets
            self.version_text("GitHub release ZIPs")
        self.run(st.latest, done, "Checking VPX and VPMU releases...")

    def download(self, keep):
        import vpxsetup
        player, plugin = self.assets
        source = self.exe if keep else player
        version = vpxsetup.dotted(vpxsetup.vpx_file_version(self.exe)) if keep else player.version
        warning = ""
        if not keep and self.exe and vpxsetup.vpx_file_version(self.exe) > tuple(map(int, version.split("."))):
            warning = "Your selected VPX is newer. Use Update VPMU in a copy to keep that build.\n\n"
        if not messagebox.askokcancel("Create a separate VPX folder",
                f"VPX {version} and VPMU {plugin.version}\n\n{warning}"
                f"Create a new copy in {self.data / 'standalone/players'}? VPMU will be enabled. "
                "Save profile edits before creating a copy. The active player stays selected.", parent=self.win):
            return
        ini = self.source if self.exe and self.source.is_file() else None
        screen = st.window_layout.work_area(self.win)
        self.run(lambda: st.prepare(self.data, source, plugin, self.app.report_activity, base_ini=ini, screen=screen),
                 self.select, "Preparing a separate VPX Standalone folder...")
