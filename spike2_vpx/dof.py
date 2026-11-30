"""Configure the game's cabinet light strips through DirectOutput."""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from xml.etree.ElementTree import ParseError

import padcabinet
import padcontroller
import padlaunch

from spike2_vpx import dof_config


class DofPage:
    def __init__(self, root, page, table_file=lambda: ""):
        self.root = root
        self.table_file = table_file
        self.event = tk.StringVar()
        self.parts = tk.StringVar()
        self.status = tk.StringVar()
        ttk.Label(page, text="Cabinet light strips", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(page, text="DOF follows the game's Expression Lighting blades. "
                  "For games with speaker lighting only, it uses the speaker colors on both strips.",
                  wraplength=650, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 12))
        ttk.Label(page, text="First strip E event (blank to turn off)").grid(row=2, column=0, sticky="w")
        ttk.Entry(page, textvariable=self.event, width=12).grid(row=2, column=1, sticky="w", padx=12)
        ttk.Label(page, text="Parts per side").grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(page, textvariable=self.parts, values=tuple(range(1, padcabinet.STRIP_PARTS_MAX + 1)),
                     width=9, state="readonly").grid(row=3, column=1, sticky="w", padx=12, pady=(8, 0))
        actions = ttk.Frame(page)
        actions.grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 8))
        ttk.Button(actions, text="Save DOF settings", command=self.save).pack(side="left")
        ttk.Button(actions, text="DOF lines…", command=self.show_lines).pack(side="left", padx=8)
        ttk.Label(page, textvariable=self.status, style="Hint.TLabel", wraplength=650,
                  justify="left").grid(row=5, column=0, columnspan=2, sticky="w")
        self.build_preview(page)
        self.refresh(scan=False)

    def refresh(self, scan=True):
        settings = padcabinet.settings(padlaunch.kit_load())
        self.event.set(settings["dof_strips"] or "")
        self.parts.set(settings["strip_parts"])
        self.status.set("Use an unused block of events in your DOF configuration. "
                        f"E{padcabinet.SUGGESTED_DOF['strips']} is a suggested starting point.")
        if scan:
            self.scan(self.browsed_path)

    def build_preview(self, page):
        self.toys = []
        self.controllers = set()
        self.browsed_path = ""
        self.cabinet_summary = "Select Detect to preview your cabinet configuration."
        self.cabinet_path = tk.StringVar()
        self.cabinet_status = tk.StringVar(value=self.cabinet_summary)
        panel = ttk.LabelFrame(page, text="Detected DOF cabinet", padding=8)
        panel.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        panel.columnconfigure(0, weight=1)
        actions = ttk.Frame(panel)
        actions.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(actions, textvariable=self.cabinet_path, wraplength=450,
                  style="Hint.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(actions, text="Browse…", command=self.browse).pack(side="right", padx=(6, 0))
        ttk.Button(actions, text="Detect", command=self.scan).pack(side="right")

        inventory = ttk.Frame(panel)
        inventory.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        self.inventory = ttk.Treeview(inventory, columns=("kind", "pixels"), show="tree headings",
                                     height=5, selectmode="browse")
        for column, title, width in (("#0", "Configured toy", 171), ("kind", "Type", 114),
                                     ("pixels", "Pixels", 50)):
            self.inventory.heading(column, text=title)
            self.inventory.column(column, width=width, minwidth=40, stretch=column != "pixels")
        scroll = ttk.Scrollbar(inventory, orient="vertical", command=self.inventory.yview)
        self.inventory.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.inventory.pack(side="left", fill="both", expand=True)
        self.inventory.bind("<<TreeviewSelect>>", self.select_toy)
        self.diagram = tk.Canvas(panel, width=155, height=142, bg="#1b2330", highlightthickness=0)
        self.diagram.grid(row=1, column=1, sticky="nsew")
        self.diagram.bind("<Configure>", self.select_toy)
        ttk.Label(panel, textvariable=self.cabinet_status, style="Hint.TLabel", wraplength=620,
                  justify="left").grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def browse(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose DOF Cabinet.xml",
                                          filetypes=[("Cabinet XML", "*.xml")])
        if path:
            self.scan(path)

    def scan(self, path=""):
        self.browsed_path = path
        self.toys = []
        self.controllers = set()
        self.inventory.delete(*self.inventory.get_children())
        self.cabinet_path.set("")
        try:
            directories = padcontroller._dof_dirs()
            dll_found = bool(padcontroller.dof_dll_candidates(directories))
            dll_status = "DirectOutput COM DLL found" if dll_found else "DirectOutput COM DLL unavailable"
            cabinet = path or dof_config.find_cabinet(directories, self.table_file())
            if cabinet:
                self.cabinet_path.set(str(cabinet))
                self.controllers, self.toys = dof_config.read_cabinet(cabinet)
                for index, toy in enumerate(self.toys):
                    self.inventory.insert("", "end", iid=str(index), text=toy.name,
                                          values=(toy.kind, toy.pixels or "—"))
                self.cabinet_summary = (f"{dll_status} · {len(self.controllers)} configured controllers · "
                                        f"{len(self.toys)} configured toys. Configuration preview.")
            else:
                self.cabinet_summary = f"{dll_status} · No Cabinet.xml detected. Use Browse… to inspect one."
        except (OSError, ValueError, ParseError) as exc:
            self.cabinet_summary = f"Could not read the DOF cabinet configuration. {exc}"
        self.select_toy()

    def select_toy(self, _event=None):
        selection = self.inventory.selection()
        toy = self.toys[int(selection[0])] if selection and self.toys else None
        text = self.cabinet_summary
        if toy and toy.controller:
            controller = toy.controller
            if controller not in self.controllers:
                controller += " (absent from Cabinet.xml)"
            text += f" Controller for {toy.name}: {controller}."
        self.cabinet_status.set(text)
        self.draw_cabinet(toy.position if toy and (not toy.controller or toy.controller in self.controllers) else "")

    def draw_cabinet(self, selected=""):
        canvas = self.diagram
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if min(width, height) < 40:
            return
        center, top, bottom = width / 2, 17, height - 12
        half = min(49, width / 3)
        back = top + (bottom - top) * 0.27
        outline = "#677d95"
        canvas.create_rectangle(center - half, top, center + half, back, outline=outline, width=2)
        canvas.create_polygon(center - half, back + 6, center + half, back + 6,
                              center + half + 10, bottom, center - half - 10, bottom,
                              fill="", outline=outline, width=2)
        active = {toy.position for toy in self.toys if not toy.controller or toy.controller in self.controllers}

        def color(position):
            if position == selected:
                return "#79ddc5"
            return "#6ca6d8" if position in active else "#48566a"

        for side, position in ((-1, "left"), (1, "right")):
            for index in range(9):
                x = center + side * (half - 8 + index)
                y = back + 13 + index * (bottom - back - 24) / 8
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color(position), outline="")
            x, y = center + side * half * 0.56, (top + back) / 2
            canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline=color("speaker"), width=3)
        canvas.create_line(center - 20, top - 7, center + 20, top - 7, fill=color("topper"), width=4)

    def values(self, kit):
        try:
            event = int(self.event.get().strip() or "0")
        except ValueError as exc:
            raise ValueError("Enter a whole event number, such as 200, or leave it blank.") from exc
        parts = int(self.parts.get())
        last = event + 2 * parts * len(padcabinet.STRIP_COLOURS) - 1
        if event < 0 or last > 2**31 - 1:
            raise ValueError("The strip event range must fit in a positive DOF event number.")
        cabinet = padcabinet.settings(kit)
        if event and any(event <= cabinet[key] <= last for key in ("dof_start", "dof_lockdown", "dof_shaker")):
            raise ValueError("The strip event range overlaps the cabinet's start, lockdown, or shaker event.")
        return event, parts

    def save(self):
        try:
            kit = padlaunch.kit_load()
            event, parts = self.values(kit)
            padlaunch.kit_save(padcabinet.update(kit, dof_strips=event, strip_parts=parts))
        except (OSError, ValueError) as exc:
            messagebox.showerror("DOF settings", str(exc), parent=self.root)
        else:
            self.status.set("Saved for the next game." if event else "DOF strip events are off.")

    def show_lines(self):
        try:
            event, parts = self.values(padlaunch.kit_load())
            if not event:
                raise ValueError("Enter the first strip E event to generate the DOF lines.")
        except ValueError as exc:
            messagebox.showerror("DOF lines", str(exc), parent=self.root)
            return

        window = tk.Toplevel(self.root)
        window.title("Cabinet light strips")
        window.transient(self.root)
        panel = ttk.Frame(window, padding=16)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Paste each line into the table's matching strip column in the DOF Config Tool. "
                  "Save the same starting event and parts per side here.", wraplength=600,
                  justify="left").pack(anchor="w")

        def copy(text):
            window.clipboard_clear()
            window.clipboard_append(text)

        for side, line in padcabinet.strip_dof_lines(event, parts).items():
            group = ttk.LabelFrame(panel, text=f"{side.capitalize()} strip", padding=8)
            group.pack(fill="both", expand=True, pady=(10, 0))
            box = tk.Text(group, width=68, height=4, wrap="char")
            box.insert("1.0", line)
            box.configure(state="disabled")
            box.pack(fill="both", expand=True)
            ttk.Button(group, text="Copy", command=lambda text=line: copy(text)).pack(anchor="e", pady=(6, 0))
        ttk.Button(panel, text="Close", command=window.destroy).pack(anchor="e", pady=(8, 0))
