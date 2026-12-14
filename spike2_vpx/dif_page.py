"""VP Universe patch workflows, with optional game defaults."""

from hashlib import file_digest
import os
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk

from spike2_vpx import vpu_dif


def discord_button(parent):
    return ttk.Button(parent, text="Find VPMU patches on Discord ↗",
                      command=lambda: webbrowser.open("https://discord.gg/7p3n6wugn"))


def original_for(game):
    if not game:
        return None
    source = game.vpmu_original if game.uses_vpmu else game.original_table
    return Path(source) if source else None


def suggested(folder, stem, suffix):
    path = folder / (stem + suffix)
    number = 1
    while path.exists() or (suffix == ".vpx" and path.with_suffix(".vbs").exists()):
        number += 1
        path = folder / f"{stem} ({number}){suffix}"
    return path


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def companions(path):
    return [ext for ext in (".vbs", ".nix", ".directb2s", ".pov", ".ini")
            if path.with_suffix(ext).is_file()]


def size(path):
    return f"{path.stat().st_size / 1024**2:,.2f} MB" if path.stat().st_size >= 1024**2 else (
        f"{path.stat().st_size:,} bytes")


class DifPage:
    def __init__(self, window, page):
        self.window = window
        self.output_dir = None
        self.creating = False
        self.files = {False: [None] * 3, True: [None] * 3}
        self.results = {}
        self.custom = set()
        self.controls = []
        page.columnconfigure(0, weight=1)
        header = ttk.Frame(page)
        header.grid(row=0, sticky="ew")
        ttk.Label(header, text="VP Universe DIF", style="Section.TLabel").pack(side="left")
        self.button(header, "Clear", self.clear).pack(side="right")

        self.game_label = ttk.Label(header, style="Hint.TLabel", wraplength=440)
        self.game_label.pack(side="left", padx=14)
        self.game_key = None

        modes = ttk.Frame(page)
        modes.grid(row=1, sticky="ew", pady=(10, 6))
        modes.columnconfigure((0, 1), weight=1, uniform="choice")
        self.modes = []
        for index, label in enumerate(("Apply patch     .dif  →  .vpx", "Create patch     .vpx  →  .dif")):
            btn = self.button(modes, label, lambda i=index: self.select(bool(i)))
            btn.grid(row=0, column=index, sticky="ew", padx=(0, 4) if not index else (4, 0))
            self.modes.append(btn)
        self.guide = ttk.Label(page, style="Hint.TLabel", wraplength=700)
        self.guide.grid(row=2, sticky="w", pady=(0, 8))

        form = ttk.Frame(page)
        form.grid(row=3, sticky="ew")
        form.columnconfigure(1, weight=1)
        self.rows = []
        for index in range(3):
            label = ttk.Label(form)
            label.grid(row=index, column=0, sticky="w", padx=(0, 14))
            entry = ttk.Entry(form, state="readonly", width=18)
            entry.grid(row=index, column=1, sticky="ew", pady=7)
            browse = self.button(form, "Save as..." if index == 2 else "Browse...", lambda i=index: self.pick(i))
            browse.grid(row=index, column=2, padx=(8, 0), sticky="ew")
            self.rows.append((label, entry))

        actions = ttk.Frame(page)
        actions.grid(row=4, sticky="ew", pady=(10, 8))
        self.run = self.button(actions, "", self.submit)
        self.run.configure(style="Primary.TButton")
        self.run.pack(side="left")
        self.discord = discord_button(actions)
        self.paired = self.button(actions, "Use paired table as edited", self.use_paired)
        self.status = ttk.Label(page, wraplength=700, justify="left")
        self.status.grid(row=5, sticky="w", pady=(0, 6))
        self.after = ttk.Frame(page)
        self.after.grid(row=6, sticky="w")
        self.button(self.after, "Open folder", self.open_folder).pack(side="left")
        self.button(self.after, "Copy details", self.copy_details).pack(side="left", padx=8)
        self.test = self.button(self.after, "Test in Apply", self.test_patch)
        self.select(False)

    def button(self, frame, label, action):
        button = ttk.Button(frame, text=label, command=action)
        self.controls.append(button)
        return button

    @property
    def paths(self):
        return self.files[self.creating]

    def sync_game(self):
        game = self.window.game
        original = original_for(game)
        key = (game.title, game.image, game.uses_vpmu, game.active_table, original) if game else None
        if key != self.game_key:
            self.game_key = key
            self.files[False] = [original, None, None]
            self.files[True] = [None] * 3
            self.custom.clear()
            self.results.clear()
        details = ""
        if game:
            engine = "VPMU" if game.uses_vpmu else "UnSpike"
            details = f"{game.name}  |  {engine}  |  {game.image_version or Path(game.image).name}"
        self.game_label.configure(text=details)
        if self.creating:
            action = "Use paired table as edited"
        else:
            action = "Use game original" if original else "Use paired table as base"
        self.paired.configure(text=action)
        self.render()

    def select(self, creating):
        if creating:
            self.discord.pack_forget()
        else:
            self.discord.pack(side="right")
        self.creating = creating
        for index, button in enumerate(self.modes):
            button.configure(style="SelectedCard.TButton" if index == creating else "GameCard.TButton")
        if creating:
            self.guide.configure(text="Compare the original release with your edit. Only the VPX file is included. "
                                      "Share .vbs, .nix and other companion files separately if needed.")
            self.test.pack(side="left")
        else:
            self.guide.configure(text="Start with the exact original release required by the patch author. "
                                      "Only use trusted patches. Verification checks VPX checksums, not gameplay.")
            self.test.pack_forget()
        self.run.configure(text="Create and verify" if creating else "Apply and verify")
        self.paired.pack(side="right")
        self.sync_game()

    def clear(self):
        self.paths[:] = [None] * 3
        self.custom.discard(self.creating)
        self.changed()

    def pick(self, index):
        dif = index == (2 if self.creating else 1)
        suffix = ".dif" if dif else ".vpx"
        current = self.paths[index]
        options = dict(parent=self.window.root, title=self.rows[index][0].cget("text")[3:],
                       filetypes=[("VP Universe DIF" if dif else "VPX table", "*" + suffix)])
        if current:
            options.update(initialdir=str(current.parent), initialfile=current.name)
        elif self.creating and index == 1 and self.paths[0]:
            options["initialdir"] = str(self.paths[0].parent)
        if index == 2:
            path = filedialog.asksaveasfilename(**options, defaultextension=suffix, confirmoverwrite=False)
        else:
            path = filedialog.askopenfilename(**options)
        if path:
            self.paths[index] = Path(path)
            if index == 2:
                self.custom.add(self.creating)
            self.changed()

    def use_paired(self):
        game = self.window.game
        if self.creating:
            self.paths[1] = Path(game.active_table)
        else:
            self.paths[0] = original_for(game) or Path(game.active_table)
        self.changed()

    def changed(self):
        self.results.pop(self.creating, None)
        base, second, _ = self.paths
        if base and second and self.creating not in self.custom:
            folder = self.output_dir or (second.parent if self.creating else base.parent)
            stem = second.stem if self.creating else second.stem + " (patched)"
            self.paths[2] = suggested(folder, stem, ".dif" if self.creating else ".vpx")
        self.render()

    def problem(self):
        base, second, output = self.paths
        for index, path in enumerate(self.paths):
            if not path:
                return "Choose " + self.rows[index][0].cget("text")[3:].lower() + " to continue."
            extension = ".dif" if index == (2 if self.creating else 1) else ".vpx"
            if path.suffix.lower() != extension:
                return f"Step {index + 1} requires a {extension} file."
            if index < 2 and not path.is_file():
                return f"Cannot find {path.name}. Choose the file again."
        if base == second:
            return "Select two different VPX files."
        if output.exists() or (not self.creating and output.with_suffix(".vbs").exists()):
            return "Choose an unused output name. Existing files and script overrides are protected."
        if not output.parent.is_dir():
            return "Choose an existing output folder."
        return ""

    def render(self):
        labels = ("Original VPX", "Edited VPX" if self.creating else "DIF patch",
                  "New DIF patch" if self.creating else "New VPX table")
        for i, (label, entry) in enumerate(self.rows):
            label.configure(text=f"{i + 1}. {labels[i]}")
            entry.configure(state="normal")
            entry.delete(0, "end")
            entry.insert(0, str(self.paths[i] or ""))
            entry.configure(state="readonly")
            entry.xview_moveto(1)
        self.after.grid_remove()
        if self.creating in self.results:
            self.status.configure(text=self.results[self.creating][0], style="Unsaved.TLabel")
            self.after.grid()
        else:
            note = self.problem()
            if not note:
                extras = companions(self.paths[1]) if self.creating else []
                note = ("Separate files excluded from the DIF: " + ", ".join(extras) if extras else
                        "Ready. A new file will be saved after verification.")
            game = self.window.game
            if (not self.creating and game and game.active_table and not original_for(game)
                    and self.paths[0] in (None, Path(game.active_table))):
                note = "No original recorded. The paired table may already be modified. " + note
            self.status.configure(text=note, style="Hint.TLabel")
        self.update_buttons()

    def update_buttons(self):
        for control in self.controls:
            control.state(["disabled" if self.window.busy else "!disabled"])
        if not self.window.busy:
            if self.creating in self.results or not all(self.paths):
                self.run.state(["disabled"])
            game = self.window.game
            if not game or not (game.active_table or (not self.creating and original_for(game))):
                self.paired.state(["disabled"])

    def submit(self):
        if issue := self.problem():
            self.status.configure(text=issue, style="Unsaved.TLabel")
            return
        base, second, output = self.paths
        creating = self.creating
        self.status.configure(text="Verifying files…", style="Hint.TLabel")

        def work():
            original = digest(base)
            if creating:
                vpu_dif.create(base, second, output, self.window.report_activity)
            else:
                vpu_dif.patch(base, second, output)
            delta, rebuilt = (output, second) if creating else (second, output)
            details = (f"Original VPX: {base.name}\nSHA-256: {original}\n"
                       f"Patch: {delta.name}\nSHA-256: {digest(delta)}\n"
                       f"Result VPX: {rebuilt.name}\nSHA-256: {digest(rebuilt)}")
            note = ("Rebuilt VPX matches the edit byte for byte." if creating else
                    "VPX checksum passed. Use Choose table in Games to pair it.")
            if creating and (extras := companions(second)):
                excluded = "Separate files excluded: " + ", ".join(extras)
                details += "\n" + excluded
                note += " " + excluded
            return f"Saved {output.name}  ·  {size(output)}\n{note}", details

        def done(result):
            self.results[creating] = result
            self.window.summary.configure(text="DIF verification complete.")
            self.render()

        def failed(error):
            self.window.summary.configure(text="DIF operation failed.")
            self.status.configure(text=str(error), style="Unsaved.TLabel")

        self.window.start(work, done, "Checking the original VPX…", failed)

    def test_patch(self):
        self.files[False] = [self.paths[0], self.paths[2], None]
        self.custom.discard(False)
        self.select(False)
        self.changed()

    def open_folder(self):
        os.startfile(str(self.paths[2].parent))

    def copy_details(self):
        root = self.window.root
        root.clipboard_clear()
        root.clipboard_append(self.results[self.creating][1])
        self.window.summary.configure(text="Filenames and SHA-256 checksums copied.")
