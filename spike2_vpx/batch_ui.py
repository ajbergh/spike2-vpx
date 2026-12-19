"""Interactive preparation queue for local downloads and saved UnSpike pairings."""

from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import batch


def accept_files(win, receive):
    """Handle Explorer drops on this dialog only, leaving Tk's window procedure intact."""
    if sys.platform != "win32":
        return False
    import ctypes as c
    import win32api
    import win32con
    import win32gui

    common = c.WinDLL("comctl32")
    ptr, uint, word, signed = c.c_void_p, c.c_uint, c.c_size_t, c.c_ssize_t
    signature = c.WINFUNCTYPE(signed, ptr, uint, word, signed, word, word)
    common.SetWindowSubclass.argtypes = [ptr, signature, word, word]
    common.RemoveWindowSubclass.argtypes = [ptr, signature, word]
    common.DefSubclassProc.argtypes = [ptr, uint, word, signed]
    common.DefSubclassProc.restype = signed

    @signature
    def handler(hwnd, msg, wparam, lparam, token, data):
        if msg == win32con.WM_DROPFILES:
            try:
                count = win32api.DragQueryFile(wparam, -1)
                paths = [win32api.DragQueryFile(wparam, i) for i in range(count)]
                win.after_idle(receive, paths)
            finally:
                win32api.DragFinish(wparam)
            return 0
        if msg == win32con.WM_NCDESTROY:
            common.RemoveWindowSubclass(hwnd, handler, token)
            win._drop_handler = None
        return common.DefSubclassProc(hwnd, msg, wparam, lparam)

    win.update_idletasks()
    hwnd = int(str(win.tk.call("wm", "frame", win._w)), 0)
    if not common.SetWindowSubclass(hwnd, handler, 1, 0):
        return False
    win._drop_handler = handler
    win32gui.DragAcceptFiles(hwnd, True)
    return True


class Dialog:
    def __init__(self, app, *, upgrade=None):
        self.app = app
        self.upgrade = upgrade is not None
        self.destination = None
        self.queue = batch.Queue()
        self.rows = {}
        self.running = False
        self.win = win = tk.Toplevel(app.root)
        win.title("Convert existing RAW cards" if self.upgrade else "VPMU preparation")
        win.transient(app.root)
        win.grab_set()
        win.protocol("WM_DELETE_WINDOW", self.close)
        pane = ttk.Frame(win, padding=14)
        pane.pack(fill="both", expand=True)
        top = ttk.Frame(pane)
        top.pack(fill="x")
        self.buttons = {}
        def button(parent, name, callback):
            item = self.buttons[name] = ttk.Button(parent, text=name, command=callback)
            item.pack(side="left", padx=(0, 5))
        if self.upgrade:
            ttk.Label(top, text="Convert your RAW cards to shared ROMs?", style="Heading.TLabel").pack(side="left")
        else:
            button(top, "Add folder…", self.folder)
            button(top, "Add files…", self.files)
            button(top, "Review UnSpike library", self.migrations)
            storage = ttk.Frame(pane)
            storage.pack(fill="x", pady=(6, 0))
            button(storage, "Load library cards", self.cards)
            for name in ("Share ROMs", "Restore cards", "Clean up"):
                button(storage, name, lambda op=name: self.start(op))
        button(top, "Select all", lambda: self.tree.selection_set(*self.rows))
        self.hint = ttk.Label(pane, wraplength=720, style="Hint.TLabel")
        self.hint.pack(anchor="w", pady=8)
        area = ttk.Frame(pane)
        area.pack(fill="both", expand=True)
        self.tree = tree = ttk.Treeview(area, columns=("name", "kind", "status"), show="headings", height=10)
        for name, label, width in (("name", "File or game", 340), ("kind", "Source", 125), ("status", "Result", 220)):
            tree.heading(name, text=label)
            tree.column(name, width=width)
        scroll = ttk.Scrollbar(area, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.selection)
        self.report = tk.Text(pane, width=80, height=8, wrap="word", state="disabled")
        self.report.pack(fill="x", pady=8)
        bottom = ttk.Frame(pane)
        bottom.pack(fill="x")
        if self.upgrade:
            button(bottom, "Share ROMs", lambda: self.start("Share ROMs"))
            self.buttons["Share ROMs"].configure(text="Convert selected…")
            button(bottom, "Don’t ask again", self.keep_raw)
        else:
            for name in ("Prepare", "Preview", "Convert"):
                button(bottom, name, lambda op=name: self.start(op))
        button(bottom, "Pause", self.pause)
        button(bottom, "Resume", self.resume)
        button(bottom, "Cancel queue", self.cancel)
        button(bottom, "Close", self.close)
        if self.upgrade:
            self.buttons["Close"].configure(text="Ask later")
            self.add(upgrade)
            self.hint.configure(text="Select cards to convert, then review the destination. Both engines will use "
                                "one verified ZIP per game. UnSpike also needs a small local companion. "
                                "Your tables, maps and saves stay in place. Successfully converted RAW files "
                                "are removed; failed conversions keep their originals. "
                                "Use Ctrl or Shift to select multiple cards.")
            return
        drop = accept_files(win, self.discover)
        self.hint.configure(text=("Drop files or folders here. " if drop else "") +
            "Select cards or ZIPs to prepare ROMs. For UnSpike, preview selected originals before converting. "
            "Pause and cancel take effect after the current file.")
        self.controls()

    def keep_raw(self):
        if not messagebox.askokcancel("Keep RAW files", "Stop asking about all remaining cards in this list? "
                                     "You can still convert them in Games → VPMU batch.", parent=self.win):
            return
        try:
            batch.keep_raw(self.app.setup, self.rows.values())
        except OSError as error:
            messagebox.showerror("Could not save preference", str(error), parent=self.win)
            return
        self.close()

    def close(self):
        if not self.running and not self.queue.pending:
            self.win.destroy()
        else:
            self.hint.configure(text="Cancel the queue and wait for the current file to finish before closing.")

    def folder(self):
        if path := filedialog.askdirectory(parent=self.win):
            self.discover([path])

    def files(self):
        self.discover(filedialog.askopenfilenames(parent=self.win, filetypes=[("Cards and ZIPs", "*.raw *.zip")]))

    def discover(self, paths):
        if not paths or self.running or self.queue.pending or self.app.busy:
            return
        self.running = True
        self.controls()
        def done(result):
            self.running = False
            found, errors = result
            self.add([batch.Entry(path) for path in found])
            if errors:
                messagebox.showwarning("Skipped folders", "\n".join(errors[:6]), parent=self.win)
        self.app.start(lambda: batch.sources(paths), done, "Finding cards and ROMs…",
                       lambda error: done(([], [str(error)])))

    def cards(self):
        self.add([batch.Entry(Path(g.image), g, "Shared" if g.native_pack else "Raw card")
                  for g in self.app.player.library() if not g.vpmu_only])
        self.hint.configure(text="Share ROMs converts raw cards or rebuilds existing UnSpike companions. "
                            "Test shared games before cleaning up managed copies.")

    def migrations(self):
        self.add([batch.Entry(Path(game.image), game, reason)
                  for game, reason in self.app.availability.conversions.items()])

    def add(self, entries):
        known = {(row.source, row.game): key for key, row in self.rows.items()}
        added = []
        for row in entries:
            if (row.source, row.game) in known:
                added.append(known[row.source, row.game])
            else:
                key = self.tree.insert("", "end")
                self.rows[key] = row
                self.draw(key)
                added.append(key)
        self.tree.selection_set(*added)
        if added:
            self.tree.focus(added[0])
            self.tree.see(added[0])
        self.hint.configure(text=f"Added {len(added)} entries. Prepare imports cards and ZIPs. "
                            "Preview checks original tables. Convert saves only reviewed entries.")
        self.selection()

    def draw(self, key):
        row = self.rows[key]
        self.tree.item(key, values=(row.game.name if row.game else row.source.name,
                                    ("Shared" if row.game.native_pack else "Card") if row.game else "Image", row.status))

    def selection(self, event=None):
        if key := self.tree.focus():
            row = self.rows[key]
            self.report.configure(state="normal")
            self.report.delete("1.0", "end")
            self.report.insert("end", f"{row.source}\n{row.detail or row.status}")
            self.report.configure(state="disabled")
        self.controls()

    def selected(self, operation):
        if self.upgrade and operation == "Share ROMs":
            return [self.rows[k] for k in self.tree.selection() if self.rows[k].source.suffix.lower() == ".raw"]
        if operation in ("Share ROMs", "Restore cards", "Clean up"):
            return [r for k in self.tree.selection() if (r := self.rows[k]).game and not r.complete
                    and (operation == "Share ROMs" or r.game.native_pack)
                    and (operation != "Clean up" or Path(r.game.source_card).suffix.lower() == ".raw")]
        return [self.rows[k] for k in self.tree.selection() if not self.rows[k].complete and
                (bool(self.rows[k].game) == (operation != "Prepare")) and
                (operation != "Convert" or self.rows[k].plan)]

    def controls(self):
        active = self.running or bool(self.queue.pending)
        for name, button in self.buttons.items():
            enabled = not active
            if name in ("Prepare", "Preview", "Convert", "Share ROMs", "Restore cards", "Clean up"):
                enabled = enabled and bool(self.selected(name))
            if name in ("Pause", "Resume", "Cancel queue"):
                enabled = bool(self.queue.pending) and (name == "Cancel queue" or
                          (name == "Resume") == self.queue.paused)
            button.state(["!disabled" if enabled else "disabled"])

    def start(self, operation):
        rows = self.selected(operation)
        if not rows:
            return
        if operation == "Share ROMs":
            try:
                self.destination = self.app.player.import_home()
            except (OSError, ValueError) as error:
                messagebox.showerror("Configure VPX 10.9", str(error), parent=self.win)
                return
        if operation in ("Share ROMs", "Restore cards", "Clean up"):
            folder = self.destination / "roms" if self.destination else ""
            detail = {
                "Share ROMs": f"Save new VPMU ZIPs in {folder}? Existing shared games keep their ZIP "
                              "and rebuild only the UnSpike companion from the original source.\n\n"
                              "Update the selected game pairings and direct table launches after verification. "
                              f"{'The startup wizard removes each converted RAW after verification.' if self.upgrade else 'Original RAW files stay in place.'} "
                              "Games that fail keep their current pairing.",
                "Restore cards": "Switch these entries back to their original raw cards? ZIPs are kept.",
                "Clean up": "Permanently delete the selected managed raw copies? Only copies with a verified "
                            "original ZIP download and successful shared UnSpike playback qualify. "
                            "Restoring will require extracting the download again.",
            }[operation]
            for offset in range(0, len(rows) if operation == "Clean up" else 1, 8):
                group = rows[offset:offset + 8]
                paths = "\n".join(r.game.source_card if operation != "Share ROMs" else str(r.source) for r in group)
                if operation != "Clean up" and len(rows) > len(group):
                    paths += f"\n… and {len(rows) - len(group)} more"
                if not messagebox.askokcancel(f"{operation} · {len(rows)} games",
                                              f"{detail}\n\n{paths}", default="cancel", parent=self.win):
                    return
        if operation == "Convert":
            details = "\n".join(f"{r.game.name} · {r.plan.rom} · {r.status}" for r in rows[:10])
            if not messagebox.askokcancel("Convert reviewed tables",
                    f"Create copies and select VPMU for {len(rows)} reviewed entries?\n{details}\n\n"
                    "Check warnings in each report first. UnSpike pairings stay available. "
                    "Unreviewed entries are skipped.", default="cancel", parent=self.win):
                return
        self.queue.start(operation, rows)
        self.advance()

    def pause(self):
        self.queue.paused = True
        self.hint.configure(text="Pausing after the current entry. Resume continues with the next one.")
        self.controls()

    def resume(self):
        self.queue.paused = False
        if not self.running:
            self.advance()
        self.controls()

    def cancel(self):
        self.queue.cancel()
        self.hint.configure(text="Pending work cancelled. Completed entries are kept.")
        if not self.running:
            self.refresh_library()
        self.controls()

    def refresh_library(self):
        app = self.app
        current = next((game for game in app.player.library() if app.same_game(game, app.game)
                        or (app.game and game.title == app.game.title and
                            (game.image == app.game.source_card or game.source_card == app.game.image))), None)
        app.reload_library(current)

    def advance(self):
        row = self.queue.next()
        if not row:
            if not self.queue.pending:
                self.refresh_library()
                if self.upgrade:
                    converted = sum(r.status == "Shared" for r in self.rows.values())
                    self.hint.configure(text=f"Converted {converted} of {len(self.rows)} cards. "
                                        "Select a row for details. You can retry any remaining RAW cards.")
                    self.buttons["Close"].configure(text="Close")
                    if converted == len(self.rows):
                        self.buttons["Don’t ask again"].pack_forget()
                else:
                    self.hint.configure(text="Queue stopped. Select a row to review its result or retry an issue.")
                self.app.summary.configure(text="VPMU preparation finished.")
            self.controls()
            return
        self.running = True
        key = next(k for k, item in self.rows.items() if item is row)
        self.tree.focus(key)
        self.tree.see(key)
        self.hint.configure(text=f"{self.queue.operation} · {row.source.name} · {len(self.queue.pending)} remaining")
        self.controls()
        def finished(error=None):
            self.running = False
            if error is not None:
                row.failed(error)
            self.draw(key)
            self.selection()
            self.advance()
        self.app.start(lambda: row.perform(self.app.player, self.queue.operation, self.app.report_activity,
                                           destination=self.destination, remove_source=self.upgrade),
                       finished, f"{self.queue.operation} · {row.source.name}", finished)
