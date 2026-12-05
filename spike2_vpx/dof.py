"""Configure the game's cabinet light strips through DirectOutput."""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from xml.etree.ElementTree import ParseError

import padcabinet
import padcontroller
import padlaunch

from spike2_vpx import dof_config

_MODE_LABELS = {
    "auto": "Automatic (recommended)",
    "manual": "Manual",
    "off": "Off",
}
_LABEL_TO_MODE = {label: mode for mode, label in _MODE_LABELS.items()}


class DofPage:
    def __init__(self, root, page, table_file=lambda: "", library_tables=lambda: ()):
        self.root = root
        self.table_file = table_file
        self.library_tables = library_tables
        self._rom_cache = {}
        self.mode_label = tk.StringVar()
        self.event = tk.StringVar()
        self.parts = tk.StringVar()
        self.status = tk.StringVar()

        ttk.Label(page, text="Expression lighting", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(page, text="Sends Stern's Expression Lighting (or speaker colors for games without blades) "
                  "to your cabinet's DOF light strips.",
                  wraplength=650, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 12))

        mode_row = ttk.Frame(page)
        mode_row.grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(mode_row, text="DOF light strips").pack(side="left")
        mode_box = ttk.Combobox(mode_row, textvariable=self.mode_label, values=tuple(_MODE_LABELS.values()),
                                width=25, state="readonly")
        mode_box.pack(side="left", padx=(12, 8))
        mode_box.bind("<<ComboboxSelected>>", self.mode_changed)
        self.replace_button = ttk.Button(mode_row, text="Replace existing strip rules", command=self.replace_existing)

        self.manual_frame = ttk.Frame(page, padding=(0, 10, 0, 0))
        self.manual_frame.grid(row=3, column=0, columnspan=2, sticky="w")
        ttk.Label(self.manual_frame, text="First strip E event (blank to turn off)").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.manual_frame, textvariable=self.event, width=12).grid(row=0, column=1, sticky="w", padx=12)
        ttk.Label(self.manual_frame, text="Parts per side").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(self.manual_frame, textvariable=self.parts, values=tuple(range(1, padcabinet.STRIP_PARTS_MAX + 1)),
                     width=9, state="readonly").grid(row=1, column=1, sticky="w", padx=12, pady=(8, 0))
        actions = ttk.Frame(self.manual_frame)
        actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Button(actions, text="Save DOF settings", command=self.save).pack(side="left")
        ttk.Button(actions, text="DOF lines…", command=self.show_lines).pack(side="left", padx=8)
        ttk.Label(self.manual_frame, text="Use an unused block of E events and paste the generated lines into "
                  "your DOF Config Tool strip columns.", style="Hint.TLabel", wraplength=650,
                  justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))

        ttk.Label(page, textvariable=self.status, style="Hint.TLabel", wraplength=650,
                  justify="left").grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.build_preview(page)
        self.refresh(scan=False)

    def _current_mode(self):
        return _LABEL_TO_MODE.get(self.mode_label.get(), "auto")

    def _update_mode_layout(self, mode, *, needs_replace=False):
        if mode == "manual":
            self.manual_frame.grid()
        else:
            self.manual_frame.grid_remove()
        if needs_replace and mode != "off":
            self.replace_button.pack(side="left")
        else:
            self.replace_button.pack_forget()

    def _collect_roms(self):
        from pathlib import Path
        tables = []
        active = self.table_file()
        if active:
            tables.append(active)
        for path in self.library_tables() or ():
            if path and path not in tables:
                tables.append(path)
        roms = []
        seen = set()

        def add(name):
            clean = (name or "").strip()
            if clean and clean.casefold() not in seen:
                seen.add(clean.casefold())
                roms.append(clean)

        for path in tables:
            p = Path(path)
            try:
                stat = p.stat()
            except OSError:
                continue
            key = (str(p), stat.st_mtime_ns, stat.st_size)
            rom = self._rom_cache.get(key)
            if rom is None and key not in self._rom_cache:
                rom = padcabinet.rom_name(str(p)) or ""
                self._rom_cache[key] = rom
            add(rom)
            if rom:
                add(padcontroller.dof_rom_for(rom, str(p)))
        return roms

    def refresh(self, scan=True):
        kit = padlaunch.kit_load()
        settings = padcabinet.settings(kit)
        mode = padcabinet.strip_mode(kit)
        self.mode_label.set(_MODE_LABELS[mode])
        self.event.set(settings["dof_strips"] or "")
        self.parts.set(settings["strip_parts"])
        self._update_mode_layout(mode, needs_replace=False)
        if scan:
            self.scan(self.browsed_path)
        elif mode == "auto":
            self.status.set("Automatic mode is active. Select the DOF tab or launch a game to sync your DOF config.")
        elif mode == "off":
            self.status.set("Expression lighting strip events are turned off.")
        else:
            self.status.set(f"Manual mode: E{settings['dof_strips'] or padcabinet.SUGGESTED_DOF['strips']} "
                            f"({settings['strip_parts']} parts/side).")

    def mode_changed(self, _event=None):
        mode = self._current_mode()
        kit = padlaunch.kit_load()
        if mode == "manual":
            settings = padcabinet.settings(kit)
            if not settings["dof_strips"]:
                self.event.set(str(getattr(self, "_suggested_base", padcabinet.SUGGESTED_DOF["strips"])))
                self.parts.set(str(getattr(self, "_recommended_parts", padcabinet.STRIP_PARTS_MAX)))
            padlaunch.kit_save(padcabinet.set_strip_mode(kit, "manual"))
            self._update_mode_layout("manual", needs_replace=False)
            self.scan(self.browsed_path)
            return
        if mode == "off":
            padlaunch.kit_save(padcabinet.set_strip_mode(kit, "off"))
            self._update_mode_layout("off", needs_replace=False)
            self.status.set("Expression lighting strip events are turned off.")
            return
        padlaunch.kit_save(padcabinet.set_strip_mode(kit, "auto"))
        self._update_mode_layout("auto", needs_replace=False)
        self.scan(self.browsed_path)

    def replace_existing(self):
        self.scan(self.browsed_path, replace_existing=True)

    def build_preview(self, page):
        self.toys = []
        self.controllers = set()
        self.browsed_path = ""
        self.cabinet_summary = "Select Detect to preview your cabinet configuration."
        self.cabinet_path = tk.StringVar()
        self.cabinet_status = tk.StringVar(value=self.cabinet_summary)
        panel = ttk.LabelFrame(page, text="Detected DOF cabinet", padding=8)
        panel.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 0))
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

    def scan(self, path="", *, replace_existing=False):
        self.browsed_path = path
        self.toys = []
        self.controllers = set()
        self.inventory.delete(*self.inventory.get_children())
        self.cabinet_path.set("")
        mode = self._current_mode()
        try:
            directories = padcontroller._dof_dirs()
            com_dlls = padcontroller.dof_dll_candidates(directories)
            libdof_dlls = padcontroller.libdof_dll_candidates(directories)
            if com_dlls and libdof_dlls:
                dll_status = "DirectOutput COM & VPX 10.9 libdof ready"
            elif com_dlls:
                dll_status = "DirectOutput COM DLL found"
            elif libdof_dlls:
                dll_status = "VPX 10.9 DOF (libdof) found"
            else:
                dll_status = "DirectOutput runtime unavailable"
            plan = dof_config.auto_configure(
                directories,
                padlaunch.kit_load(),
                table_file=self.table_file(),
                roms=self._collect_roms(),
                cabinet_path=path,
                replace_existing=replace_existing,
                sync=not path,
            )
            self._suggested_base = plan.suggested_base
            self._recommended_parts = plan.parts
            self._update_mode_layout(plan.mode, needs_replace=plan.needs_replace)
            self.status.set(plan.status)
            if plan.cabinet_info is not None:
                self.cabinet_path.set(str(plan.cabinet_info.path))
                self.controllers = set(plan.cabinet_info.controllers)
                self.toys = list(plan.cabinet_info.toys)
                for index, toy in enumerate(self.toys):
                    self.inventory.insert("", "end", iid=str(index), text=toy.name,
                                          values=(toy.kind, toy.pixels or "—"))
                ini_note = f" · {len(plan.ini_files)} INI file(s)" if plan.ini_files else ""
                self.cabinet_summary = (f"{dll_status} · {len(self.controllers)} configured controllers · "
                                        f"{len(self.toys)} configured toys{ini_note}.")
            else:
                self.cabinet_summary = f"{dll_status} · No Cabinet.xml detected. Use Browse… to inspect one."
        except (OSError, ValueError, ParseError) as exc:
            self._update_mode_layout(mode, needs_replace=False)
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
        canvas.create_line(center - half + 12, back + 11, center + half - 12, back + 11, fill=color("back"), width=3)
        canvas.create_line(center - half - 4, bottom + 5, center + half + 4, bottom + 5, fill=color("undercab"), width=4)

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
            mode = "manual" if event else "off"
            padlaunch.kit_save(padcabinet.set_strip_mode(kit, mode, dof_strips=event, strip_parts=parts))
            self.mode_label.set(_MODE_LABELS[mode])
            self._update_mode_layout(mode, needs_replace=False)
        except (OSError, ValueError) as exc:
            messagebox.showerror("DOF settings", str(exc), parent=self.root)
        else:
            if event:
                self.scan(self.browsed_path)
            else:
                self.status.set("Expression lighting strip events are turned off.")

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
