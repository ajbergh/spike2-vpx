"""File selection and review for adding a table to Games."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import add_table, dif_page, platforms, standalone_ui, vpmu_patch


class Wizard:
    def __init__(self, app, *, expected="", expected_game="", convert=False):
        self.app = app
        self.expected = expected
        self.expected_game = expected_game
        self.win = win = tk.Toplevel(app.root)
        win.title("Add table")
        win.transient(app.root)
        win.resizable(True, False)
        win.grab_set()
        pane = ttk.Frame(win, padding=18)
        pane.pack(fill="both", expand=True)
        self.heading = ttk.Label(pane, style="Section.TLabel")
        self.heading.pack(anchor="w")
        self.form = form = ttk.Frame(pane)
        form.columnconfigure(0, weight=1)
        self.image, self.table = tk.StringVar(win), tk.StringVar(win)
        for index, (label, var, pattern) in enumerate((
                ("Game software · Card image, card ZIP or prepared VPMU ZIP", self.image, "*.raw *.zip"),
                ("Visual Pinball X table", self.table, "*.vpx"))):
            row = index * 2
            ttk.Label(form, text=label).grid(row=row, columnspan=2, sticky="w", pady=(12, 4))
            ttk.Entry(form, textvariable=var, width=60).grid(row=row + 1, column=0, sticky="ew")
            ttk.Button(form, text="Browse…", command=lambda v=var, p=pattern: self.browse(v, p)).grid(
                row=row + 1, column=1, padx=(8, 0))
        modes = [add_table.READY]
        if not platforms.external(expected) or expected in vpmu_patch.WPC:
            modes.append(add_table.CONVERT)
        if not expected:
            modes.append(add_table.UNSPIKE)
        method = add_table.READY
        if convert and add_table.CONVERT in modes:
            method = add_table.CONVERT
        elif not expected and (app.setup.settings.get("default_engine") == "unspike"
                               or app.setup.legacy_vpx_selected()):
            method = add_table.UNSPIKE
        self.method = tk.StringVar(win, value=method)
        label = f"Required set {expected}" if expected else expected_game
        ttk.Label(form, text="Preparation method" + (f" · {label}" if label else "")).grid(
            row=4, columnspan=2, sticky="w", pady=(14, 4))
        for row, mode in enumerate(modes, 5):
            ttk.Radiobutton(form, text=mode, variable=self.method, value=mode).grid(
                row=row, columnspan=2, sticky="w", pady=2)
        self.fades, self.link, self.script = (tk.BooleanVar(win) for _ in range(3))
        self.mapping = tk.StringVar(win)
        advanced = ttk.Frame(form)
        advanced.grid(row=8, columnspan=2, sticky="ew")
        for label, var in (("Review script", self.script), ("Lamp fades", self.fades), ("Link DMD", self.link)):
            ttk.Checkbutton(advanced, text=label, variable=var).pack(side="left", padx=(0, 8))
        if not platforms.external(expected):
            ttk.Button(advanced, text="Custom map…", command=self.pick_map).pack(side="left")
            ttk.Button(advanced, text="Auto", command=lambda: self.mapping.set("")).pack(side="left")
        map_label = ttk.Label(form, textvariable=self.mapping, wraplength=510)
        map_label.grid(row=9, columnspan=2, sticky="w")
        patches = ttk.Frame(form)
        patches.grid(row=10, columnspan=2, sticky="w", pady=(6, 0))
        self.discord = dif_page.discord_button(patches)
        self.discord.pack(side="left")
        ttk.Label(patches, text="Apply a matching .dif in the DIF tab, then pair the new VPX.",
                  wraplength=245, style="Hint.TLabel").pack(side="left", padx=(8, 0))
        def options(*_):
            patches.grid_remove() if self.method.get() == add_table.UNSPIKE else patches.grid()
            for widget in (advanced, map_label):
                widget.grid() if self.method.get() == add_table.CONVERT else widget.grid_remove()
        self.method.trace_add("write", options)
        options()
        ttk.Label(form, wraplength=510, style="Hint.TLabel",
                  text="Checking may cache an extracted card and verified ROM. Conversion uses automatic detection by default "
                       "and creates a separate copy only after review.").grid(
                           row=10, columnspan=2, sticky="w", pady=(12, 0))
        self.results = ttk.Frame(pane)
        style = ttk.Style(win)
        self.review = tk.Text(self.results, width=68, height=15, wrap="word", padx=10, pady=10,
                              relief="flat", font="TkDefaultFont",
                              background=style.lookup("TEntry", "fieldbackground") or "white",
                              foreground=style.lookup("TLabel", "foreground") or "black")
        scroll = ttk.Scrollbar(self.results, orient="vertical", command=self.review.yview)
        self.review.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.review.pack(fill="both", expand=True)
        self.error = ttk.Label(pane, wraplength=510, style="Unsaved.TLabel")
        self.error.pack(anchor="w", pady=8)
        self.actions = ttk.Frame(pane)
        self.actions.pack(fill="x")
        self.edit()
        win.bind("<Escape>", lambda _: win.destroy())

    def browse(self, var, pattern):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Supported files", pattern)])
        if path:
            var.set(path)

    def pick_map(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("PAD shadow map", "*.shadow.json")])
        if path and messagebox.askokcancel("Trust this map?",
                f"{path}\n\nMaps can add executable code to the table. Only use a map from a source you trust.",
                parent=self.win, default="cancel"):
            self.mapping.set(path)

    def page(self, title, body):
        self.heading.configure(text=title)
        self.form.pack_forget()
        self.results.pack_forget()
        body.pack(fill="x", before=self.error, pady=(8, 0))
        self.error.configure(text="")
        for child in self.actions.winfo_children():
            child.destroy()
        ttk.Button(self.actions, text="Cancel", command=self.win.destroy).pack(side="right", padx=(6, 0))

    def edit(self):
        self.page("1 of 2   Choose your files", self.form)
        ttk.Button(self.actions, text="VPX & plugins…", command=self.plugins).pack(side="left")
        ttk.Button(self.actions, text="Check files", style="Primary.TButton", command=self.check).pack(side="right")

    def plugins(self):
        manager = standalone_ui.Manager(self.app)
        self.win.wait_window(manager.win)
        if self.win.winfo_exists():
            self.win.grab_set()

    def run(self, work, done, heading):
        if self.app.busy:
            self.error.configure(text="Wait for the current setup check to finish.")
            return
        self.win.grab_release()
        self.win.withdraw()
        def failed(error):
            self.edit()
            self.error.configure(text=str(error))
            self.app.summary.configure(text="Review the selected files and player.")
            self.win.deiconify()
            self.win.grab_set()
            if isinstance(error, add_table.MapAvailable) and messagebox.askokcancel(
                    "Preview with bundled map?", f"{error}\n\nTry a preview without lamp fades or DMD linking? "
                    "No pairing will be saved.", parent=self.win, default="cancel"):
                self.check(bundled=error.suggestion)
        self.app.start(work, done, heading, failed)

    def check(self, *, bundled=None):
        image, table, mode = self.image.get().strip(), self.table.get().strip(), self.method.get()
        if not image or not table:
            self.error.configure(text="Choose both the game software and the VPX table.")
            return
        if bundled:
            options = add_table.Options(script=self.script.get(), bundled=bundled)
        else:
            options = add_table.Options(self.fades.get(), self.link.get(), self.script.get(),
                                        Path(self.mapping.get()) if self.mapping.get() else None)
        self.run(lambda: add_table.review(self.app.player, image, table, mode, self.app.report_activity,
                                          self.expected, self.expected_game, options), self.show_review,
                 "Checking game software and table…")

    def show_review(self, plan):
        self.page("2 of 2   Review and save", self.results)
        info = [plan.game.name, plan.mode, f"Table · {plan.table.name}",
                f"Game software · {Path(plan.game.image).name}"]
        if plan.rom:
            info.append(f"Verified ROM · {plan.rom}")
        if plan.game.image_version:
            info.append(f"Code version · {plan.game.image_version}")
        if plan.existing:
            info.append("Saving updates this library entry. The other engine’s pairing stays available.")
        self.review.configure(state="normal")
        self.review.delete("1.0", "end")
        self.review.insert("end", "\n".join(info) + "\n\n" + plan.report)
        self.review.configure(state="disabled")
        ttk.Button(self.actions, text="Back", command=self.edit).pack(side="left")
        if plan.existing and not plan.existing.uses_vpmu and plan.game.uses_vpmu:
            ttk.Button(self.actions, text="Test before switching", command=lambda: self.trial(plan)).pack(side="left")
        ttk.Button(self.actions, text="Save and play", command=lambda: self.save(plan, True),
                   style="Primary.TButton").pack(side="right")
        ttk.Button(self.actions, text="Save", command=lambda: self.save(plan, False)).pack(side="right", padx=6)
        self.app.summary.configure(text="Review the table before saving.")
        self.win.deiconify()
        self.win.grab_set()

    def trial(self, plan):
        app = self.app
        def done(game):
            self.win.destroy()
            app.open_tab(app.games_page)
            app.play(trial=game)
        self.run(lambda: add_table.finish(app.player, plan, app.report, save=False), done,
                 "Preparing a test copy without changing the pairing…")

    def save(self, plan, play):
        app = self.app
        def work():
            from spike2_vpx import shared_rom
            prepared = add_table.finish(app.player, plan, app.report, app.choose_map_variant)
            return shared_rom.automatic(app.player, prepared, app.report_activity)
        def done(result):
            prepared, note = result
            self.win.destroy()
            app.library_filter.set("All games")
            app.open_tab(app.games_page)
            app.reload_library(prepared)
            app.summary.configure(text=f"Saved {prepared.name} to Games. {note}".strip())
            if play:
                app.next_game_step()
        self.run(work, done, "Preparing and saving the pairing…")
