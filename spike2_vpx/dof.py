"""The DOF tab: set up DirectOutput (DOF) for VPX 10.9."""

import os
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from spike2_vpx import dof_migration, vpx

OVERWRITE_WARNING = ("WARNING: an updated INI file replaces the whole file in VPX 10.9. Rows that exist only "
                     "there, including SPIKE 2 side-strip rows an earlier release kept and your own edits, are "
                     "not carried over. A backup is saved under .spike2vpx-dof-backup.")


class DofPage:
    def __init__(self, root, page, *, setup, on_changed=None):
        self.root = root
        self.setup = setup
        self.on_changed = on_changed
        self._busy = False
        self.assessment = None

        # Scrollable so status and actions fit at 840x660 and larger window sizes.
        container = ttk.Frame(page)
        container.pack(fill="both", expand=True)
        self._canvas = tk.Canvas(container, highlightthickness=0, background="#11151c")
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        body = ttk.Frame(self._canvas, padding=(0, 0, 8, 8))
        self._body_window = self._canvas.create_window(0, 0, anchor="nw", window=body)
        body.bind("<Configure>", lambda _: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._canvas.bind("<Configure>", lambda event: self._canvas.itemconfigure(
            self._body_window, width=event.width))
        self._canvas.bind("<MouseWheel>", self._on_mousewheel)
        body.columnconfigure(0, weight=1)

        self.runtime_summary = tk.StringVar(value="Inspecting DirectOutput configuration…")
        self.runtime_details = tk.StringVar()
        self.runtime_warnings = tk.StringVar()

        self._build(body)
        self._update_buttons()

    def _on_mousewheel(self, event):
        if event.delta:
            self._canvas.yview_scroll(int(-event.delta / 120), "units")

    def _build(self, parent):
        section = ttk.Frame(parent)
        section.grid(row=0, column=0, sticky="ew")
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="DirectOutput (DOF)",
                  style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            section,
            text=(
                "Set up cabinet feedback for VPX 10.9 BGFX x64. Import an existing DirectOutput "
                "configuration, repair or refresh it, or roll the change back."
            ),
            wraplength=700,
            justify="left",
            style="Hint.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 8))

        status_panel = ttk.LabelFrame(section, text="Configuration status", padding=8)
        status_panel.grid(row=2, column=0, sticky="ew")
        status_panel.columnconfigure(0, weight=1)
        ttk.Label(status_panel, textvariable=self.runtime_summary, wraplength=680,
                  justify="left").grid(row=0, column=0, sticky="w")
        ttk.Label(status_panel, textvariable=self.runtime_details, style="Hint.TLabel",
                  wraplength=680, justify="left").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Label(status_panel, textvariable=self.runtime_warnings, style="Unsaved.TLabel",
                  wraplength=680, justify="left").grid(row=2, column=0, sticky="w", pady=(4, 0))

        actions = ttk.Frame(section)
        actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.import_button = ttk.Button(
            actions, text="Import existing configuration…",
            command=lambda: self.open_migration_dialog(mode="import"),
        )
        self.import_button.pack(side="left")
        self.browse_source_button = ttk.Button(
            actions, text="Browse import source…", command=self.browse_legacy_source,
        )
        self.browse_source_button.pack(side="left", padx=(6, 0))
        self.repair_button = ttk.Button(
            actions, text="Repair / Refresh…", command=self.open_repair_or_refresh_dialog,
        )
        self.repair_button.pack(side="left", padx=(6, 0))

        actions_row2 = ttk.Frame(section)
        actions_row2.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self.rollback_button = ttk.Button(
            actions_row2, text="Roll back migration…", command=self.rollback_migration_action,
        )
        self.rollback_button.pack(side="left")
        self.open_folder_button = ttk.Button(
            actions_row2, text="Open VPX 10.9 config", command=self.open_config_folder,
        )
        self.open_folder_button.pack(side="left", padx=(6, 0))
        self.open_legacy_folder_button = ttk.Button(
            actions_row2, text="Open import source", command=lambda: self.open_config_folder(legacy=True),
        )
        self.open_legacy_folder_button.pack(side="left", padx=(6, 0))
        self.diagnostics_button = ttk.Button(
            actions_row2, text="View diagnostics…", command=self.show_diagnostics,
        )
        self.diagnostics_button.pack(side="left", padx=(6, 0))
        self.refresh_status_button = ttk.Button(
            actions_row2, text="Re-check DOF", command=self.refresh_async,
        )
        self.refresh_status_button.pack(side="left", padx=(6, 0))

    # ------------------------------------------------------------------ state --

    def _set_busy(self, busy):
        self._busy = busy
        if not busy:
            self._update_buttons()
            return
        for button in (
            self.import_button,
            self.browse_source_button,
            self.repair_button,
            self.rollback_button,
            self.open_folder_button,
            self.open_legacy_folder_button,
            self.diagnostics_button,
            self.refresh_status_button,
        ):
            button.state(["disabled"])

    def _update_buttons(self):
        assessment = self.assessment
        ctx = assessment.vpx_context if assessment is not None else None
        has_legacy = bool(assessment and assessment.legacy_sources)
        has_manifest = bool(ctx and ctx.previously_migrated and ctx.manifest_path is not None)
        repairable = bool(ctx and ctx.native_config_state == "incomplete")
        for button, enabled in (
            (self.import_button, has_legacy),
            (self.browse_source_button, True),
            (self.repair_button, has_legacy and (repairable or has_manifest)),
            (self.rollback_button, has_manifest),
            (self.open_folder_button, bool(ctx and ctx.effective_config_dir.is_dir())),
            (self.open_legacy_folder_button, has_legacy),
            (self.diagnostics_button, True),
            (self.refresh_status_button, True),
        ):
            button.state(["!disabled"] if enabled else ["disabled"])

    def _run_async(self, work, on_done, *, status_text=""):
        if self._busy:
            return
        self._set_busy(True)
        if status_text:
            self.runtime_summary.set(status_text)

        def runner():
            try:
                value = work()
            except Exception as exc:  # noqa: BLE001
                self.root.after(0, lambda err=exc: self._finish_async_error(err))
            else:
                self.root.after(0, lambda result=value: self._finish_async_ok(result, on_done))

        threading.Thread(target=runner, daemon=True, name="dof-ui-worker").start()

    def _finish_async_ok(self, value, on_done):
        self._set_busy(False)
        on_done(value)

    def _finish_async_error(self, exc):
        self._set_busy(False)
        messagebox.showerror("DOF configuration", str(exc), parent=self.root)

    def _assess_now(self):
        settings = self.setup.settings
        return dof_migration.assess_dof_setup(
            settings,
            vpx_exe=self.setup.vpx_executable(),
            vpx_arguments=self.setup.dof_arguments(),
        )

    def _apply_assessment(self, assessment):
        self.assessment = assessment
        self.setup.dof_assessment = assessment
        ctx = assessment.vpx_context
        version = vpx.dotted(ctx.vpx_version) if ctx.vpx_version else "unknown"
        vpx_line = f"{ctx.vpx_exe} (v{version})" if ctx.vpx_exe else "None selected in Setup"
        plugin_line = (
            "Ready" if (ctx.native_plugin_available and ctx.libdof_available)
            else f"Missing dependencies: {', '.join(ctx.missing_libdof_deps)}" if ctx.missing_libdof_deps
            else "Not found beside selected VPX"
        )
        legacy_line = (
            f"{assessment.legacy_sources[0].config_dir} ({len(assessment.legacy_sources)} detected)"
            if assessment.legacy_sources else "None detected"
        )
        compat = assessment.native_compatibility or (
            assessment.legacy_sources[0].compatibility if assessment.legacy_sources else None
        )
        if compat and compat.entries:
            controllers_text = ", ".join(
                f"{e.name} [{e.family}: {e.status.replace('_', ' ')}]" for e in compat.entries
            )
        else:
            controllers_text = "None parsed from Cabinet.xml"

        self.runtime_summary.set(f"{assessment.state} — {assessment.detail}")
        self.runtime_details.set("\n".join((
            f"VPX executable: {vpx_line}",
            f"VPX 10.9 DOF preferences: {ctx.ini_path} ({ctx.ini_source})",
            f"Native DOF plugin & libdof: {plugin_line}",
            f"DOF plugin enabled in VPX: {'yes' if ctx.plugin_dof_enable == '1' else 'no'}",
            f"Native config destination: {ctx.effective_config_dir} ({ctx.native_config_state})",
            f"Import source: {legacy_line}",
            f"Configured controllers (static XML): {controllers_text}",
        )))
        self.runtime_warnings.set("\n".join(assessment.warnings))
        self._update_buttons()

    def refresh(self):
        """Assess now, on the calling thread."""
        self._apply_assessment(self._assess_now())

    def refresh_async(self, *, scan=True):
        """Assess on a worker thread. An assessment always scans, whatever *scan* says."""
        self._run_async(self._assess_now, self._apply_assessment,
                        status_text="Checking DirectOutput status…")

    # ---------------------------------------------------------------- actions --

    def browse_legacy_source(self):
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Choose existing DirectOutput or Config folder",
        )
        if not folder:
            return
        self.setup.set_dof_legacy_source(folder)
        if self.on_changed:
            self.on_changed()
        self.refresh_async()

    def open_config_folder(self, *, legacy=False):
        if self.assessment is None:
            return
        target = self.assessment.vpx_context.effective_config_dir
        if legacy:
            if not self.assessment.legacy_sources:
                return
            target = self.assessment.legacy_sources[0].config_dir
        if not target.is_dir():
            messagebox.showinfo("DOF configuration", f"Folder does not exist yet:\n{target}", parent=self.root)
            return
        try:
            os.startfile(target)
        except OSError as exc:
            messagebox.showerror("Open config folder", str(exc), parent=self.root)

    def show_diagnostics(self):
        def build():
            assessment = self.assessment or self._assess_now()
            return assessment, dof_migration.build_dof_diagnostics(assessment)

        def show(result):
            assessment, text = result
            self._apply_assessment(assessment)
            dialog = tk.Toplevel(self.root)
            dialog.title("DOF Diagnostics")
            dialog.geometry("720x520")
            dialog.transient(self.root)
            frame = ttk.Frame(dialog, padding=14)
            frame.pack(fill="both", expand=True)
            ttk.Label(
                frame,
                text="Copy or save this summary when troubleshooting DOF setup or cabinet hardware.",
                style="Hint.TLabel",
            ).pack(anchor="w")
            box = tk.Text(frame, wrap="word", background="#1b2330", foreground="#edf2f7")
            box.insert("1.0", text)
            box.configure(state="disabled")
            box.pack(fill="both", expand=True, pady=10)

            buttons = ttk.Frame(frame)
            buttons.pack(fill="x")

            def copy():
                dialog.clipboard_clear()
                dialog.clipboard_append(text)

            def export():
                path = filedialog.asksaveasfilename(
                    parent=dialog,
                    title="Save DOF diagnostics",
                    defaultextension=".txt",
                    initialfile="SPIKE2-VPX-DOF-Diagnostics.txt",
                    filetypes=[("Text file", "*.txt")],
                )
                if path:
                    try:
                        Path(path).write_text(text + "\n", encoding="utf-8")
                    except OSError as exc:
                        messagebox.showerror("Save diagnostics", str(exc), parent=dialog)

            ttk.Button(buttons, text="Copy", command=copy).pack(side="left")
            ttk.Button(buttons, text="Save…", command=export).pack(side="left", padx=8)
            ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right")

        self._run_async(build, show, status_text="Gathering DOF diagnostics…")

    def open_repair_or_refresh_dialog(self):
        if self.assessment is None:
            return
        mode = "repair" if self.assessment.vpx_context.native_config_state == "incomplete" else "refresh"
        self.open_migration_dialog(mode=mode)

    def open_migration_dialog(self, *, mode="import"):
        def show_dialog(assessment):
            self._apply_assessment(assessment)
            sources = list(assessment.legacy_sources)
            if not sources:
                messagebox.showinfo(
                    "Import DOF configuration",
                    "No existing DirectOutput configuration was detected automatically. "
                    "Use 'Browse import source…' to select your DirectOutput or Config folder.",
                    parent=self.root,
                )
                return

            dialog = tk.Toplevel(self.root)
            title_map = {
                "import": "Import existing DOF configuration into VPX 10.9",
                "repair": "Repair VPX 10.9 DOF configuration",
                "refresh": "Refresh VPX 10.9 DOF configuration from its source",
            }
            dialog.title(title_map.get(mode, "Migrate DOF configuration"))
            dialog.geometry("760x560")
            dialog.transient(self.root)
            dialog.grab_set()

            panel = ttk.Frame(dialog, padding=14)
            panel.pack(fill="both", expand=True)
            panel.columnconfigure(0, weight=1)
            panel.rowconfigure(3, weight=1)

            ttk.Label(
                panel,
                text=(
                    "Review the migration plan before applying. Your source DirectOutput files, "
                    "COM registration, and VPX 10.8 INI will NOT be modified."
                ),
                wraplength=710,
                justify="left",
            ).grid(row=0, column=0, sticky="w", pady=(0, 8))

            source_row = ttk.Frame(panel)
            source_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            ttk.Label(source_row, text="Import source").pack(side="left")
            source_var = tk.StringVar(value=sources[0].label)
            source_map = {src.label: src for src in sources}
            source_combo = ttk.Combobox(
                source_row,
                textvariable=source_var,
                values=tuple(source_map.keys()),
                state="readonly",
                width=68,
            )
            source_combo.pack(side="left", padx=(8, 0), fill="x", expand=True)

            dest_var = tk.StringVar()
            ttk.Label(panel, textvariable=dest_var, style="Hint.TLabel", wraplength=710,
                      justify="left").grid(row=2, column=0, sticky="w", pady=(0, 6))

            preview = tk.Text(panel, wrap="word", background="#1b2330", foreground="#edf2f7", height=16)
            preview.grid(row=3, column=0, sticky="nsew", pady=(0, 8))

            overwrite_var = tk.BooleanVar(value=False)
            overwrite_check = ttk.Checkbutton(
                panel,
                text="Overwrite existing custom native configuration files (backups will be created)",
                variable=overwrite_var,
            )
            overwrite_check.grid(row=4, column=0, sticky="w", pady=(0, 8))
            overwrite_check.grid_remove()

            plan_holder = [None]
            buttons = ttk.Frame(panel)
            buttons.grid(row=5, column=0, sticky="ew")
            apply_btn = ttk.Button(buttons, text="Apply migration", style="Primary.TButton")
            apply_btn.pack(side="right")
            ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(0, 8))

            def rebuild_preview(_event=None):
                chosen = source_map[source_var.get()]
                plan = dof_migration.build_migration_plan(chosen, assessment.vpx_context, mode=mode)
                plan_holder[0] = plan
                dest_var.set(f"Destination: {plan.dest_config_dir}")
                lines = [
                    f"Mode: {plan.mode}",
                    f"Source: {plan.source.config_dir} ({plan.source.origin})",
                    f"Destination: {plan.dest_config_dir}",
                    "",
                    "Planned file operations:",
                ]
                for op in plan.operations:
                    extra = f" — {op.note}" if op.note else ""
                    lines.append(f"  [{op.action.upper()}] {op.relative_name}{extra}")
                if any(op.action == "update" and op.relative_name.casefold().endswith(".ini")
                       for op in plan.operations):
                    lines.extend(["", OVERWRITE_WARNING])
                lines.append("")
                if plan.ini_changes:
                    lines.append(f"VPX 10.9 INI updates ({plan.vpx_context.ini_path}):")
                    for sect, values in plan.ini_changes.items():
                        for k, v in values.items():
                            shown = v if v != "" else "(empty -> VPX 10.9 preference folder)"
                            lines.append(f"  [{sect}] {k} = {shown}")
                else:
                    lines.append(f"VPX 10.9 INI ({plan.vpx_context.ini_path}): no changes needed.")
                if plan.compatibility.entries:
                    lines.extend(["", "Detected cabinet controllers (static XML analysis):"])
                    for entry in plan.compatibility.entries:
                        note = f" — {entry.note}" if entry.note else ""
                        lines.append(f"  - {entry.name} ({entry.family}): {entry.status}{note}")
                if plan.warnings:
                    lines.extend(["", "Warnings:"])
                    lines.extend(f"  - {w}" for w in plan.warnings)
                if plan.blocking_errors:
                    lines.extend(["", "Blocking errors:"])
                    lines.extend(f"  - {e}" for e in plan.blocking_errors)

                preview.configure(state="normal")
                preview.delete("1.0", "end")
                preview.insert("1.0", "\n".join(lines))
                preview.configure(state="disabled")

                if plan.destination_has_custom_files and mode != "repair":
                    overwrite_check.grid()
                else:
                    overwrite_check.grid_remove()
                apply_btn.state(["!disabled"] if plan.can_apply else ["disabled"])

            def apply_plan():
                plan = plan_holder[0]
                if plan is None or not plan.can_apply:
                    return
                if plan.destination_has_custom_files and mode != "repair" and not overwrite_var.get():
                    messagebox.showwarning(
                        "Existing native configuration",
                        "Confirm overwriting existing custom native files before applying.",
                        parent=dialog,
                    )
                    return
                dialog.destroy()

                def execute():
                    result = dof_migration.execute_migration(plan, overwrite_custom=overwrite_var.get())
                    self.setup.set_dof_legacy_source(str(plan.source.root_dir))
                    return result

                def after_execute(result):
                    if self.on_changed:
                        self.on_changed()
                    self.refresh()
                    summary_msg = result.message
                    if result.warnings:
                        summary_msg += "\n\nNotes:\n- " + "\n- ".join(result.warnings)
                    messagebox.showinfo("DOF migration complete", summary_msg, parent=self.root)

                self._run_async(execute, after_execute, status_text="Migrating DOF configuration into VPX 10.9…")

            apply_btn.configure(command=apply_plan)
            source_combo.bind("<<ComboboxSelected>>", rebuild_preview)
            rebuild_preview()

        self._run_async(self._assess_now, show_dialog, status_text="Analyzing DOF configuration…")

    def rollback_migration_action(self):
        if self.assessment is None or not self.assessment.vpx_context.previously_migrated:
            return
        dest_cfg = self.assessment.vpx_context.effective_config_dir
        if not messagebox.askyesno(
            "Roll back DOF migration",
            f"Restore files and VPX 10.9 INI changes made by the previous SPIKE 2 VPX migration in:\n{dest_cfg}\n\n"
            "Unrelated files in that folder will not be touched.",
            parent=self.root,
        ):
            return

        def work():
            return dof_migration.rollback_migration(dest_cfg)

        def done(result):
            if self.on_changed:
                self.on_changed()
            self.refresh()
            messagebox.showinfo("DOF rollback complete", result.message, parent=self.root)

        self._run_async(work, done, status_text="Rolling back DOF migration…")
