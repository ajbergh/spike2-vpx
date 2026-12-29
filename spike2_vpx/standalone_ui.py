"""Manage standalone copies, confirmed VPMU repairs and private launch profiles."""

from pathlib import Path
from http.client import HTTPException
from queue import SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import standalone as st
from spike2_vpx import readiness, vpmu_install, vpx


class ReleaseMonitor:
    """Keep GitHub I/O independent of Setup and game launches."""

    def __init__(self, app):
        self.app = app
        self.check = st.ReleaseCheck.cached(app.setup.settings)
        self.started = False
        self.automatic_result = ""
        self.startup_player = None
        self.pending = None
        self.installed = None
        self.profile = readiness.Profile("Run the player checks in Setup.")
        self.status = tk.StringVar(app.root)

    def selected_player(self):
        app = self.app
        self.installed = None
        self.profile = readiness.Profile("Choose a VPX 10.9 BGFX x64 player, build 7092 or later, in Setup.")
        if app.vpmu_player_ready and (exe := app.setup.vpx_executable()):
            try:
                args = st.arguments(app.setup.data, exe, app.player.vpx_arguments())
                self.profile = readiness.inspect_profile(app.setup.data, exe, args)
                self.installed = st.plugins(exe, args).get("vpmu")
            except (OSError, ValueError) as exc:
                self.profile = readiness.Profile(str(exc))
                app.setup.log.warning("Could not inspect the VPMU profile.")
            if not self.started and app.setup.settings.get("check_vpmu_updates", True):
                self.started = True
                self.startup_player = exe
                if not self.check.fresh() or vpmu_install.automatic_policy(app.setup.settings, exe):
                    results = self.pending = SimpleQueue()
                    previous = self.check
                    def worker():
                        results.put(previous.refresh())
                    Thread(target=worker, daemon=True).start()
                    app.root.after(150, self.poll)
        self.display()

    def poll(self):
        if self.pending is None:
            return
        if self.pending.empty() or self.app.busy:
            self.app.root.after(250, self.poll)
            return
        self.accept(self.pending.get())
        self.app.update_buttons()
        app = self.app
        exe = app.setup.vpx_executable()
        policy = vpmu_install.automatic_policy(app.setup.settings, exe)
        if (self.check.asset and exe and exe == self.startup_player and policy
                and app.setup.settings.get("check_vpmu_updates", True)
                and not vpmu_install.LOCAL_SPIKE3_LOCK):
            if app.root.grab_current():
                self.automatic_result = "Automatic update deferred while a dialog is open."
                self.display()
                return
            self.install(exe, policy)

    def install(self, exe, policy):
        app, check = self.app, self.check

        def work():
            args = st.arguments(app.setup.data, exe, app.player.vpx_arguments())
            updated = vpmu_install.automatic_update(app.setup.data, exe, args, check, policy, app.report_activity)
            if updated != policy:
                def save(settings):
                    if settings.get("vpmu_automatic") != policy:
                        return False
                    settings["vpmu_automatic"] = updated
                    return True
                app.setup.update_settings(save)
            return f"Verified VPMU {check.version}."

        def finish(message):
            self.automatic_result = message
            app.refresh_vpmu()
            app.summary.configure(text=message)

        app.start(work, finish, "Checking VPMU installation…",
                  lambda exc: finish(f"Automatic VPMU check stopped. {exc}"))

    def accept(self, check):
        # A manual refresh supersedes any older, in-flight startup request.
        self.pending = None
        self.check = check
        if check.asset:
            def save(settings):
                settings["vpmu_release_check"] = dict(version=check.version, checked_at=check.checked_at)
                return True
            try:
                self.app.setup.update_settings(save)
            except OSError:
                self.app.setup.log.warning("Could not save VPMU release check.")
        self.display()

    def display(self):
        if not self.app.vpmu_player_ready:
            self.status.set("")
            return
        local = f"Installed {self.installed.version}" if self.installed else "Plugin missing or unreadable"
        if self.installed and not self.installed.available:
            local += " · Plugin DLL missing"
        elif vpmu_install.LOCAL_SPIKE3_LOCK:
            local += " · Updates disabled"
        elif self.check.update_available(self.installed):
            local += " · Update available"
        detail = "Checking GitHub…" if self.pending else self.check.summary()
        issue = self.profile.problem
        if self.profile.missing:
            issue = "Missing shared scripts " + ", ".join(sorted(self.profile.missing))
        auto = self.automatic_result if self.app.setup.vpx_executable() == self.startup_player else ""
        self.status.set(" · ".join(filter(None, ("VPMU", local, detail, issue, auto))))

    def play_hint(self):
        if not self.installed or not self.installed.available:
            return "Check the VPMU installation in Setup → VPX & plugins."
        if vpmu_install.LOCAL_SPIKE3_LOCK:
            return "VPX with VPMU (local Spike 3 plugin; VPMU updates are disabled)."
        if self.check.update_available(self.installed):
            if self.check.error:
                return f"{self.check.error}. Last known VPMU {self.check.version}. You can keep playing."
            return f"VPMU {self.check.version} available. Check releases in Setup → VPX & plugins."
        if self.check.error:
            return f"{self.check.error}. Play uses your local VPMU installation."
        return "VPX with VPMU. First launch verifies or builds the ROM set."


class Manager:
    def __init__(self, app):
        self.app = app
        self.data = app.setup.data
        self.assets = st.VPX, app.releases.check.asset or st.VPMU
        self.vpx_checked = False
        self.win = win = tk.Toplevel(app.root)
        win.title("VPX Standalone & plugins")
        win.transient(app.root)
        win.grab_set()
        pane = ttk.Frame(win, padding=16)
        pane.pack(fill="both", expand=True)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(5, weight=1)
        self.players = []
        active = app.setup.vpx_executable()
        if active and vpx.vpx_is_bgfx(active):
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
        self.versions = ttk.Label(pane, style="Unsaved.TLabel", wraplength=730)
        self.versions.grid(row=2, sticky="w")
        self.next_button = ttk.Button(pane, style="Primary.TButton")
        self.next_button.grid(row=3, sticky="w", pady=12)
        downloads = ttk.Frame(pane)
        downloads.grid(row=4, sticky="ew", pady=8)
        ttk.Button(downloads, text="Check releases", command=self.check).pack(side="left")
        self.get_vpx = ttk.Button(downloads, text="Get VPX + plugins", command=lambda: self.download(False))
        self.get_vpx.pack(side="left", padx=6)
        self.update = ttk.Button(downloads, text="Update VPMU in a copy", command=lambda: self.download(True))
        self.update.pack(side="left")
        self.verify = ttk.Button(downloads, text="Verify VPMU", command=self.verify_plugin)
        self.verify.pack(side="left", padx=6)
        maintenance = ttk.Frame(pane)
        maintenance.grid(row=8, sticky="ew", pady=(8, 0))
        ttk.Label(maintenance, text="Selected installation").pack(side="left")
        self.repair = ttk.Button(maintenance, text="Install or repair VPMU…",
                                 command=lambda: self.verify_plugin(repair=True))
        self.repair.pack(side="left", padx=8)
        self.restore = ttk.Button(maintenance, text="Restore VPMU…", command=self.restore_plugin)
        self.restore.pack(side="left")
        self.automatic = ttk.Button(maintenance, command=self.toggle_automatic)
        self.automatic.pack(side="left", padx=6)
        area = ttk.Frame(pane)
        area.grid(row=5, sticky="nsew")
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
        self.profile.grid(row=6, sticky="w", pady=8)
        bottom = ttk.Frame(pane)
        bottom.grid(row=7, sticky="ew")
        self.load_ini = ttk.Button(bottom, text="Import INI...", command=self.import_ini)
        self.load_ini.pack(side="left")
        self.auto_check = tk.BooleanVar(win, value=app.setup.settings.get("check_vpmu_updates", True))
        ttk.Checkbutton(bottom, text="Check VPMU on startup", variable=self.auto_check,
                        command=self.toggle_checks).pack(side="left", padx=8)
        self.save_button = ttk.Button(bottom, text="Save launch profile", command=self.save, style="Primary.TButton")
        self.save_button.pack(side="right")
        foot = ttk.Frame(pane)
        foot.grid(row=9, sticky="ew", pady=(12, 0))
        self.advanced_frames = (downloads, area, self.profile, bottom, maintenance)
        self.advanced = False
        self.advanced_button = ttk.Button(foot, command=self.toggle_advanced)
        self.advanced_button.pack(side="left")
        ttk.Button(foot, text="Close", command=win.destroy).pack(side="right")
        self.show_advanced()
        self.select(self.players[0] if self.players else None)
        self.trace = app.releases.status.trace_add("write", lambda *_: self.version_text())
        self.win.bind("<Destroy>", self.closed)

    def toggle_advanced(self):
        self.advanced = not self.advanced
        self.show_advanced()

    def show_advanced(self):
        for frame in self.advanced_frames:
            frame.grid() if self.advanced else frame.grid_remove()
        self.advanced_button.configure(text="Hide advanced options" if self.advanced else "Show advanced options")

    def next_step(self):
        """(label, action) for the one thing this player needs next. No action: nothing to do."""
        if not self.exe:
            return "Download VPX and VPMU", lambda: self.download(False)
        if self.exe != self.app.setup.vpx_executable():
            return "Use this player", self.activate
        if vpmu_install.LOCAL_SPIKE3_LOCK:
            installed = self.inventory.get("vpmu")
            return ("VPMU is ready" if installed and installed.available else "Local Spike 3 plugin required"), None
        installed, offered = self.inventory.get("vpmu"), self.assets[1].version
        if not installed or not installed.available:
            return "Install VPMU", lambda: self.verify_plugin(repair=True)
        if st.version_number(installed.version) < st.version_number(offered):
            return f"Update VPMU to {offered}", lambda: self.verify_plugin(repair=True)
        return "VPMU is ready", None

    def closed(self, event):
        if event.widget == self.win:
            self.app.releases.status.trace_remove("write", self.trace)

    def toggle_checks(self):
        enabled = self.auto_check.get()
        def save(settings):
            settings["check_vpmu_updates"] = enabled
            return True
        try:
            self.app.setup.update_settings(save)
        except OSError as exc:
            self.auto_check.set(not enabled)
            messagebox.showerror("Startup checks", str(exc), parent=self.win)

    def toggle_automatic(self):
        setup, exe = self.app.setup, self.exe
        if vpmu_install.LOCAL_SPIKE3_LOCK and not vpmu_install.automatic_policy(setup.settings, exe):
            messagebox.showinfo("Automatic VPMU installation", vpmu_install.LOCK_MESSAGE, parent=self.win)
            return
        def persist(policy):
            def save(settings):
                if policy:
                    settings["vpmu_automatic"] = policy
                    settings["check_vpmu_updates"] = True
                else:
                    settings.pop("vpmu_automatic", None)
                return True
            try:
                setup.update_settings(save)
            except OSError as exc:
                messagebox.showerror("Automatic updates", str(exc), parent=self.win)
                return
            self.auto_check.set(setup.settings.get("check_vpmu_updates", True))
            self.app.releases.automatic_result = ""
            self.automatic.configure(text="Disable auto-install" if policy else "Auto-install…")
            self.app.releases.display()

        if vpmu_install.automatic_policy(setup.settings, exe):
            persist(None)
            return
        if not messagebox.askokcancel("Automatic VPMU installation",
                f"Enable startup checks and automatic stable VPMU installation for this player only?\n{exe}\n\n"
                "This replaces any previous automatic update selection. Starting next launch, the app can "
                "download and replace verified plugin files and scripts while VPX is closed. "
                "Changes are backed up. Local edits require manual review. INI settings stay unchanged.",
                parent=self.win, default="cancel"):
            return
        args, asset = self.args, self.assets[1]
        self.run(lambda: vpmu_install.authorize(self.data, exe, args, asset, self.app.report_activity),
                 persist, "Verifying the selected installation…")

    def version_text(self):
        check = self.app.releases.check
        self.assets = self.assets[0], check.asset or st.VPMU
        vpx, plugin = self.assets
        source = "GitHub" if self.vpx_checked else "pinned"
        origin = "GitHub" if check.asset else "pinned"
        status = st.plugin_status(self.inventory.get("vpmu"), plugin, bool(check.asset)) if self.exe else ""
        label, action = self.next_step()
        self.next_button.configure(text=label, command=action or "")
        self.next_button.state(["!disabled" if action else "disabled"])
        lock = "\nVPMU repair, restore and auto-update are disabled in this Spike 3 build; the local plugin is kept." \
            if vpmu_install.LOCAL_SPIKE3_LOCK else ""
        self.versions.configure(text=f"Downloads   |   VPX {vpx.version} ({source})   |   VPMU {plugin.version} ({origin})"
                                     f"\n{status}\n{check.summary()}{lock}")

    def select(self, exe):
        self.exe = exe
        if exe and exe not in self.players:
            self.players.insert(0, exe)
        active = self.app.setup.vpx_executable()
        authorized = vpmu_install.automatic_policy(self.app.setup.settings, exe)
        self.automatic.configure(text="Disable auto-install" if authorized else "Auto-install…",
                                 state="normal" if exe and (authorized or exe == active) else "disabled")
        if vpmu_install.LOCAL_SPIKE3_LOCK:
            if authorized:
                self.automatic.configure(text="Disable auto-install", state="normal")
            else:
                self.automatic.configure(text="Auto-install (disabled)", state="disabled")
        self.choice["values"] = [f"{'Active  |  ' if p == active else ''}VPX {vpx.dotted(vpx.vpx_file_version(p))}"
                                 f"  |  {p.parent.name}" for p in self.players]
        for button in (self.use, self.update, self.verify, self.repair, self.restore, self.load_ini, self.save_button):
            button.state(["!disabled" if exe else "disabled"])
        if vpmu_install.LOCAL_SPIKE3_LOCK:
            self.repair.state(["disabled"])
            self.update.state(["disabled"])
            self.get_vpx.state(["disabled"])
            self.restore.state(["!disabled" if exe and vpmu_install.has_pending_backup(self.data, exe)
                                else "disabled"])
        if not exe:
            self.version_text()
            self.location.configure(text="Choose a 10.9 BGFX player or download Standalone from the release ZIP.")
            return
        self.choice.current(self.players.index(exe))
        self.location.configure(text=str(exe))
        args = self.app.player.vpx_arguments() if exe == active else ""
        self.args = st.arguments(self.data, exe, args)
        self.inventory = st.plugins(exe, self.args)
        self.version_text()
        self.read(st.source_ini(self.data, exe, args))

    def refresh_plugins(self):
        self.tree.delete(*self.tree.get_children())
        for key, plug in sorted(self.inventory.items(), key=lambda pair: (pair[0] not in ("vpmu", "nixie"), pair[0])):
            section = "Plugin." + plug.id
            saved = vpx.vpx_ini_get(("Enable",), section=section, path=self.source)["Enable"]
            enabled = self.changes.get(section, {}).get("Enable", saved)
            state = {"1": "On", "0": "Off"}.get(enabled, "Default") if plug.available else "Missing"
            origin = "Player" if plug.path.parent.parent == self.exe.parent else "Profile"
            self.tree.insert("", "end", iid=key, values=(plug.id, plug.version, state, origin))

    def read(self, source):
        self.source = source
        self.changes = {}
        self.refresh_plugins()
        def get(section, key):
            return vpx.vpx_ini_get((key,), section=section, path=source)[key] or ""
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
            self.app.refresh_vpmu()
            self.read(path)
            self.profile.configure(text=f"Saved for this player   {path}\nUsed at launch instead of a custom -Ini argument.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Launch profile", str(exc), parent=self.win)

    def import_ini(self):
        name = filedialog.askopenfilename(parent=self.win, title="Import a VPX launch profile", filetypes=[("INI", "*.ini")])
        if name:
            self.read(Path(name))

    def browse(self):
        path = filedialog.askopenfilename(parent=self.win, title="Select VPX Standalone", filetypes=[("VPX BGFX", st.EXE)])
        if path:
            if not vpx.native_player_supported(Path(path)):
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

    def check(self):
        def work():
            check = self.app.releases.check.refresh()
            try:
                return check, st.latest_asset("VPX")
            except (OSError, HTTPException, ValueError):
                return check, None

        def done(result):
            check, player = result
            self.vpx_checked = bool(player)
            self.assets = player or st.VPX, check.asset or st.VPMU
            self.app.releases.accept(check)
            self.app.refresh_vpmu()
            if self.exe:
                self.inventory = st.plugins(self.exe, self.args)
                self.refresh_plugins()
            self.version_text()
            if not player:
                messagebox.showwarning("VPX releases", "VPX release check failed. Using the pinned VPX download.",
                                       parent=self.win)
        self.run(work, done, "Checking VPX and VPMU releases...")

    def verify_plugin(self, repair=False):
        if repair and vpmu_install.LOCAL_SPIKE3_LOCK:
            messagebox.showinfo("Install or repair VPMU", vpmu_install.LOCK_MESSAGE, parent=self.win)
            return
        if self.needs_refresh():
            return
        asset = self.assets[1]
        def work():
            if repair:
                vpmu_install.require_complete(self.data, self.exe)
            return st.verify_vpmu(self.data, self.exe, self.args, asset, self.app.report_activity)

        def done(preview):
            self.inventory = st.plugins(self.exe, self.args)
            self.refresh_plugins()
            self.version_text()
            title = f"Verify against VPMU {asset.version}"
            issues = preview.differences()
            if repair and any(item.action != "Keep" for item in preview.files):
                installed = self.inventory.get("vpmu")
                downgrade = installed and st.version_number(installed.version) > st.version_number(asset.version)
                text = f"Change the selected installation to VPMU {asset.version}?\n{self.exe}\n\n"
                if downgrade:
                    text += f"This downgrades VPMU from {installed.version}.\n\n"
                text += preview.summary() + "\n" + "\n".join(issues)
                if (self.exe.parent / st.MARKER).is_file():
                    text += "\nUpdate the managed player version record."
                text += ("\n\nClose all VPX players first. Profile files can be shared by other players. "
                         "Changed files will be backed up. INI settings and saves stay in place.")
                if messagebox.askokcancel("Install or repair VPMU", text, parent=self.win, default="cancel"):
                    self.run(lambda: vpmu_install.apply(self.data, self.exe, self.args, asset, preview,
                                                        self.app.report_activity),
                             self.maintenance_done, "Backing up and updating VPMU...")
                return
            if issues:
                lock = f"\n\n{vpmu_install.LOCK_MESSAGE}" if vpmu_install.LOCAL_SPIKE3_LOCK else ""
                messagebox.showwarning(title, f"Repair preview · {preview.summary()}\n\n" + "\n".join(issues)
                                       + "\n\nNo VPX files changed. Use Update VPMU in a copy for a separate player."
                                       + lock, parent=self.win)
            else:
                messagebox.showinfo(title, "Plugin, emulator, dependencies and player scripts match the release. "
                                    "Play compares table-local system scripts with the installed scripts.",
                                    parent=self.win)

        self.run(work, done, f"Checking installed files against {asset.filename}...")

    def restore_plugin(self):
        if vpmu_install.LOCAL_SPIKE3_LOCK and not vpmu_install.has_pending_backup(self.data, self.exe):
            messagebox.showinfo("Restore VPMU", vpmu_install.LOCK_MESSAGE, parent=self.win)
            return
        def done(record):
            lines = [("Restore " if row["before"] is not None else "Remove added file ") + row["path"]
                     for row in record["files"]]
            text = (f"Undo the last VPMU update for {self.exe}?\n\n" + "\n".join(lines)
                    + "\n\nClose VPX first. Restore stops if a file has since been edited.")
            if messagebox.askokcancel("Restore VPMU", text, parent=self.win, default="cancel"):
                self.run(lambda: vpmu_install.restore(self.data, self.exe, self.args, record),
                         self.maintenance_done, "Restoring previous VPMU files...")
        self.run(lambda: vpmu_install.restore_preview(self.data, self.exe, self.args), done, "Checking backup...")

    def maintenance_done(self, backup):
        self.app.releases.automatic_result = ""
        self.inventory = st.plugins(self.exe, self.args)
        self.version_text()
        self.refresh_plugins()
        self.app.refresh_vpmu()
        self.app.update_buttons()
        message = (f"VPMU files verified. Backup saved in {backup}.\n"
                   "Check that VPMU is On and save your launch profile before playing."
                   if backup else "Previous VPMU files restored.")
        messagebox.showinfo("VPMU", message, parent=self.win)

    def needs_refresh(self):
        check = self.app.releases.check
        if not check.asset and check.update_available(st.VPMU):
            if messagebox.askokcancel("Refresh VPMU download",
                    f"VPMU {check.version} is newer than the pinned ZIP. Check releases to get its verified "
                    "download details, then retry this action.", parent=self.win):
                self.check()
            return True
        return False

    def download(self, keep):
        if vpmu_install.LOCAL_SPIKE3_LOCK:
            messagebox.showinfo("VPMU update", vpmu_install.LOCK_MESSAGE, parent=self.win)
            return
        if self.needs_refresh():
            return
        player, plugin = self.assets
        source = self.exe if keep else player
        version = vpx.dotted(vpx.vpx_file_version(self.exe)) if keep else player.version
        warning = ""
        if (keep and (installed := self.inventory.get("vpmu"))
                and st.version_number(installed.version) > st.version_number(plugin.version)):
            warning = f"This copy would downgrade VPMU from {installed.version} to {plugin.version}.\n\n"
        if not keep and self.exe and vpx.vpx_file_version(self.exe) > tuple(map(int, version.split("."))):
            warning = "Your selected VPX is newer. Use Update VPMU in a copy to keep that build.\n\n"
        if not messagebox.askokcancel("Create a separate VPX folder",
                f"VPX {version} and VPMU {plugin.version}\n\n{warning}"
                f"Create a new copy in {self.data / 'standalone/players'}? VPMU will be enabled. "
                "Save profile edits before creating a copy. The active player stays selected.", parent=self.win):
            return
        ini = self.source if self.exe and self.source.is_file() else None
        self.run(lambda: st.prepare(self.data, source, plugin, self.app.report_activity, base_ini=ini),
                 self.select, "Preparing a separate VPX Standalone folder...")
