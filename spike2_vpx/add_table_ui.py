"""File selection and review for adding a table to Games."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
import webbrowser

from spike2_vpx import add_table, advice, standalone_ui, versions
from spike2_vpx_setup import REQUIRED_ROWS, ROWS


class Wizard:
    def __init__(self, app, *, expected="", expected_game=""):
        self.app = app
        self.expected = expected
        self.expected_game = expected_game
        self.win = win = tk.Toplevel(app.root)
        win.title("Add game")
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
                ("Game software · Card image, card ZIP or VPMU ROM set", self.image, "*.raw *.zip"),
                ("Visual Pinball X table", self.table, "*.vpx"))):
            row = index * 2
            ttk.Label(form, text=label).grid(row=row, columnspan=2, sticky="w", pady=(12, 4))
            ttk.Entry(form, textvariable=var, width=60).grid(row=row + 1, column=0, sticky="ew")
            ttk.Button(form, text="Browse…", command=lambda v=var, p=pattern: self.browse(v, p)).grid(
                row=row + 1, column=1, padx=(8, 0))
        self.wanted = f"You need a VPMU table for {expected}." if expected else expected_game
        self.needs = ttk.Label(form, text=self.wanted, wraplength=510)
        self.needs.grid(row=4, columnspan=2, sticky="w", pady=(14, 0))
        self.image.trace_add("write", lambda *_: self.needs.configure(
            text=advice.describe(self.image.get().strip()) or self.wanted))
        patches = ttk.Frame(form)
        patches.grid(row=5, columnspan=2, sticky="w", pady=(10, 0))
        self.discord = ttk.Button(patches, text="Where do I get a table? ↗",
                                  command=lambda: webbrowser.open(advice.DISCORD))
        self.discord.pack(side="left")
        ttk.Label(patches, text="VPMU patches are shared on Discord. Patch your table first, then choose it here.",
                  wraplength=245, style="Hint.TLabel").pack(side="left", padx=(8, 0))
        ttk.Label(form, wraplength=510, style="Hint.TLabel",
                  text="Choose a ready-made VPMU table. Checking a new card saves its ROM set in the VPX "
                       "PinMAME folder, which can take a few minutes.").grid(
                           row=6, columnspan=2, sticky="w", pady=(12, 0))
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
        self.fix = ttk.Button(pane)
        self.actions = ttk.Frame(pane)
        self.actions.pack(fill="x")
        self.edit()
        win.bind("<Escape>", lambda _: win.destroy())

    def browse(self, var, pattern):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("Supported files", pattern)])
        if path:
            var.set(path)

    def page(self, title, body):
        self.heading.configure(text=title)
        self.form.pack_forget()
        self.results.pack_forget()
        body.pack(fill="x", before=self.error, pady=(8, 0))
        self.error.configure(text="")
        self.fix.pack_forget()
        for child in self.actions.winfo_children():
            child.destroy()
        ttk.Button(self.actions, text="Cancel", command=self.win.destroy).pack(side="right", padx=(6, 0))

    def edit(self):
        self.page("1 of 2   Choose your files", self.form)
        ttk.Button(self.actions, text="VPX & plugins…", command=self.plugins).pack(side="left")
        self.check_button = ttk.Button(self.actions, text="Check files", style="Primary.TButton",
                                       command=self.check)
        self.check_button.pack(side="right")
        self.require_setup()

    def require_setup(self):
        """Say what Setup still needs before the player spends time choosing and importing."""
        missing = [ROWS[key] for key in REQUIRED_ROWS
                   if key in self.app.checks and self.app.checks[key].state != "Ready"]
        if not missing:
            return
        self.check_button.state(["disabled"])
        self.show_error(f"Finish setup first. Not ready: {', '.join(missing)}.", "setup")

    def show_error(self, text, action):
        self.error.configure(text=text)
        label, command = {
            "setup": ("Open Setup", self.open_setup),
            "software": ("Choose another file…", lambda: self.browse(self.image, "*.raw *.zip")),
            "table": ("Choose another table…", lambda: self.browse(self.table, "*.vpx")),
            "logs": ("Open logs", self.app.open_logs),
        }[action]
        self.fix.configure(text=label, command=command)
        self.fix.pack(anchor="w", after=self.error, pady=(0, 8))

    def open_setup(self):
        app = self.app
        self.win.destroy()
        app.open_tab(app.setup_page)

    def plugins(self):
        manager = standalone_ui.Manager(self.app)
        self.win.wait_window(manager.win)
        if not self.win.winfo_exists():
            return
        self.win.grab_set()

        def checked(checks):
            self.app.show_checks(checks)
            self.edit()  # the dialog may have installed or changed VPMU
            self.win.deiconify()
            self.win.grab_set()

        if not self.app.busy:
            self.run(self.app.setup.checks, checked, "Checking this PC…")
            self.edit()

    def run(self, work, done, heading):
        if self.app.busy:
            self.error.configure(text="Wait for the current setup check to finish.")
            return
        self.win.grab_release()
        self.win.withdraw()
        def failed(error):
            if isinstance(error, versions.VersionMismatch) and hasattr(error, "game"):
                app, table = self.app, self.table.get().strip()
                self.win.destroy()
                app.offer_version(error.game, table, error, app.player.game_for_set(error.requested))
                return
            self.edit()
            self.show_error(*advice.explain(error))
            self.app.summary.configure(text="Review the selected files and player.")
            self.win.deiconify()
            self.win.grab_set()
        self.app.start(work, done, heading, failed)

    def check(self):
        image, table = self.image.get().strip(), self.table.get().strip()
        if not image or not table:
            self.error.configure(text="Choose both the game software and the VPX table.")
            self.fix.pack_forget()
            return
        self.run(lambda: add_table.review(self.app.player, image, table, self.app.report_activity,
                                          self.expected, self.expected_game), self.show_review,
                 "Checking game software and table…")

    def show_review(self, plan):
        self.page("2 of 2   Review and save", self.results)
        info = [plan.game.name, f"Table · {plan.table.name}",
                f"Game software · {Path(plan.game.image).name}"]
        if plan.rom:
            info.append(f"Verified ROM · {plan.rom}")
        if plan.game.image_version:
            info.append(f"Code version · {plan.game.image_version}")
        if plan.existing:
            info.append("Saving updates this library entry.")
        self.review.configure(state="normal")
        self.review.delete("1.0", "end")
        self.review.insert("end", "\n".join(info) + "\n\n" + plan.report)
        self.review.configure(state="disabled")
        ttk.Button(self.actions, text="Back", command=self.edit).pack(side="left")
        ttk.Button(self.actions, text="Save and play", command=lambda: self.save(plan, True),
                   style="Primary.TButton").pack(side="right")
        ttk.Button(self.actions, text="Save", command=lambda: self.save(plan, False)).pack(side="right", padx=6)
        self.app.summary.configure(text="Review the table before saving.")
        self.win.deiconify()
        self.win.grab_set()

    def save(self, plan, play):
        app = self.app
        def work():
            prepared = add_table.finish(app.player, plan)
            return prepared, f"ROM: {prepared.image}"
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
