"""Interactive preparation queue for local card images and ROM ZIPs."""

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
    def __init__(self, app):
        self.app = app
        self.queue = batch.Queue()
        self.rows = {}
        self.running = False
        self.win = win = tk.Toplevel(app.root)
        win.title("VPMU preparation")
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
        button(top, "Add folder…", self.folder)
        button(top, "Add files…", self.files)
        button(top, "Select all", lambda: self.tree.selection_set(*self.rows))
        self.hint = ttk.Label(pane, wraplength=720, style="Hint.TLabel")
        self.hint.pack(anchor="w", pady=8)
        area = ttk.Frame(pane)
        area.pack(fill="both", expand=True)
        self.tree = tree = ttk.Treeview(area, columns=("name", "status"), show="headings", height=10)
        for name, label, width in (("name", "File", 440), ("status", "Result", 220)):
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
        button(bottom, "Prepare", self.start)
        button(bottom, "Pause", self.pause)
        button(bottom, "Resume", self.resume)
        button(bottom, "Cancel queue", self.cancel)
        button(bottom, "Close", self.close)
        drop = accept_files(win, self.discover)
        self.hint.configure(text=("Drop files or folders here. " if drop else "") +
            "Select cards or ZIPs to prepare ROMs. Pause and cancel take effect after the current file.")
        self.controls()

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

    def add(self, entries):
        known = {row.source: key for key, row in self.rows.items()}
        added = []
        for row in entries:
            if row.source in known:
                added.append(known[row.source])
            else:
                key = self.tree.insert("", "end")
                self.rows[key] = row
                self.draw(key)
                added.append(key)
        self.tree.selection_set(*added)
        if added:
            self.tree.focus(added[0])
            self.tree.see(added[0])
        self.hint.configure(text=f"Added {len(added)} entries. Prepare imports cards and ZIPs.")
        self.selection()

    def draw(self, key):
        row = self.rows[key]
        self.tree.item(key, values=(row.source.name, row.status))

    def selection(self, event=None):
        if key := self.tree.focus():
            row = self.rows[key]
            self.report.configure(state="normal")
            self.report.delete("1.0", "end")
            self.report.insert("end", f"{row.source}\n{row.detail or row.status}")
            self.report.configure(state="disabled")
        self.controls()

    def selected(self):
        return [self.rows[k] for k in self.tree.selection() if not self.rows[k].complete]

    def controls(self):
        active = self.running or bool(self.queue.pending)
        for name, button in self.buttons.items():
            enabled = not active
            if name == "Prepare":
                enabled = enabled and bool(self.selected())
            if name in ("Pause", "Resume", "Cancel queue"):
                enabled = bool(self.queue.pending) and (name == "Cancel queue" or
                          (name == "Resume") == self.queue.paused)
            button.state(["!disabled" if enabled else "disabled"])

    def start(self):
        rows = self.selected()
        if not rows:
            return
        self.queue.start(rows)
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
        current = next((game for game in app.player.library() if app.same_game(game, app.game)), None)
        app.reload_library(current)

    def advance(self):
        row = self.queue.next()
        if not row:
            if not self.queue.pending:
                self.refresh_library()
                self.hint.configure(text="Queue stopped. Select a row to review its result or retry an issue.")
                self.app.summary.configure(text="VPMU preparation finished.")
            self.controls()
            return
        self.running = True
        key = next(k for k, item in self.rows.items() if item is row)
        self.tree.focus(key)
        self.tree.see(key)
        self.hint.configure(text=f"Prepare · {row.source.name} · {len(self.queue.pending)} remaining")
        self.controls()
        def finished(error=None):
            self.running = False
            if error is not None:
                row.failed(error)
            self.draw(key)
            self.selection()
            self.advance()
        self.app.start(lambda: row.perform(self.app.player, self.app.report_activity),
                       finished, f"Prepare · {row.source.name}", finished)
