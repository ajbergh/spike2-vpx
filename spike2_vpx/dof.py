"""Configure DirectOutput (DOF) runtime, VPX 10.9 migration, and cabinet Expression Lighting."""

import os
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from xml.etree.ElementTree import ParseError

import padcabinet
import padcontroller
import padlaunch
import vpxsetup

from spike2_vpx import dof_config, dof_install, dof_migration
from spike2_vpx.native_dof_overlay import (
    CAPTIONS_SETTING,
    DISABLE_B2S_SETTING,
    PORTABLE_SETTING,
    PRESERVE_SPEAKERS_SETTING,
)

_MODE_LABELS = {
    "auto": "Automatic (recommended)",
    "manual": "Manual",
    "off": "Off",
}
_LABEL_TO_MODE = {label: mode for mode, label in _MODE_LABELS.items()}
_BACKEND_LABELS = dict(dof_migration.DOF_BACKEND_LABELS)
_LABEL_TO_BACKEND = {label: key for key, label in _BACKEND_LABELS.items()}


class DofPage:
    def __init__(
        self,
        root,
        page,
        table_file=lambda: "",
        library_tables=lambda: (),
        *,
        setup=None,
        on_changed=None,
    ):
        self.root = root
        self.setup = setup
        self.on_changed = on_changed
        self.table_file = table_file
        self.library_tables = library_tables
        self._rom_cache = {}
        self._busy = False
        self.assessment = None
        self._active_is_shared_legacy = False

        # Scrollable container so runtime status, migration controls, and Expression Lighting
        # all fit cleanly at 840x660 and larger window sizes.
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

        self.backend_label = tk.StringVar()
        self.runtime_summary = tk.StringVar(value="Inspecting DirectOutput configuration…")
        self.runtime_details = tk.StringVar()
        self.runtime_warnings = tk.StringVar()

        self.stern_dof_var = tk.BooleanVar(value=False)
        self.stern_captions_var = tk.BooleanVar(value=False)
        self.preserve_speaker_var = tk.BooleanVar(value=False)
        self.disable_b2s_native_var = tk.BooleanVar(value=False)
        self.native_b2s_hint_var = tk.StringVar()

        self.mode_label = tk.StringVar()
        self.event = tk.StringVar()
        self.parts = tk.StringVar()
        self.strip_brightness_var = tk.StringVar(value=str(padcabinet.STRIP_BRIGHTNESS_DEFAULT))
        self.speaker_brightness_var = tk.StringVar(value=str(padcabinet.SPEAKER_BRIGHTNESS_DEFAULT))
        self.status = tk.StringVar()

        self._build_runtime_section(body)
        ttk.Separator(body).grid(row=1, column=0, sticky="ew", pady=(12, 10))
        self._build_expression_section(body)
        self.refresh(scan=False)

    def _on_mousewheel(self, event):
        if event.delta:
            self._canvas.yview_scroll(int(-event.delta / 120), "units")

    def _build_runtime_section(self, parent):
        section = ttk.Frame(parent)
        section.grid(row=0, column=0, sticky="ew")
        section.columnconfigure(0, weight=1)

        ttk.Label(section, text="DirectOutput (DOF)",
                  style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            section,
            text=(
                "Choose a cabinet feedback backend for both VPX versions. "
                "Select VPX 10.9 in Setup to import an existing DirectOutput configuration."
            ),
            wraplength=700,
            justify="left",
            style="Hint.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(4, 8))

        backend_row = ttk.Frame(section)
        backend_row.grid(row=2, column=0, sticky="w", pady=(0, 8))
        ttk.Label(backend_row, text="DOF backend").pack(side="left")
        self.backend_box = ttk.Combobox(
            backend_row,
            textvariable=self.backend_label,
            values=tuple(_BACKEND_LABELS.values()),
            width=28,
            state="readonly",
        )
        self.backend_box.pack(side="left", padx=(12, 10))
        self.backend_box.bind("<<ComboboxSelected>>", self.backend_changed)
        ttk.Label(
            backend_row,
            text="Separate from Expression Lighting strip settings below.",
            style="Hint.TLabel",
        ).pack(side="left")

        status_panel = ttk.LabelFrame(section, text="Configuration & runtime status", padding=8)
        status_panel.grid(row=3, column=0, sticky="ew")
        status_panel.columnconfigure(0, weight=1)
        ttk.Label(status_panel, textvariable=self.runtime_summary, wraplength=680,
                  justify="left").grid(row=0, column=0, sticky="w")
        ttk.Label(status_panel, textvariable=self.runtime_details, style="Hint.TLabel",
                  wraplength=680, justify="left").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Label(status_panel, textvariable=self.runtime_warnings, style="Unsaved.TLabel",
                  wraplength=680, justify="left").grid(row=2, column=0, sticky="w", pady=(4, 0))

        actions = ttk.Frame(section)
        actions.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.runtime_actions_row = actions
        self.import_button = ttk.Button(
            actions, text="Import existing configuration…",
            command=lambda: self.open_migration_dialog(mode="import"),
        )
        self.import_button.pack(side="left")
        self.use_native_button = ttk.Button(
            actions, text="Use existing native", command=self.use_existing_native,
        )
        self.use_native_button.pack(side="left", padx=(6, 0))
        self.browse_source_button = ttk.Button(
            actions, text="Browse import source…", command=self.browse_legacy_source,
        )
        self.browse_source_button.pack(side="left", padx=(6, 0))
        self.repair_button = ttk.Button(
            actions, text="Repair / Refresh…", command=self.open_repair_or_refresh_dialog,
        )
        self.repair_button.pack(side="left", padx=(6, 0))

        actions_row2 = ttk.Frame(section)
        actions_row2.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        self.runtime_actions_row2 = actions_row2
        self.rollback_button = ttk.Button(
            actions_row2, text="Roll back migration…", command=self.rollback_migration_action,
        )
        self.rollback_button.pack(side="left")
        self.open_folder_button = ttk.Button(
            actions_row2, text="Open VPX 10.9 config", command=self.open_config_folder,
        )
        self.open_folder_button.pack(side="left", padx=(6, 0))
        self.open_legacy_folder_button = ttk.Button(
            actions_row2, text="Open legacy config", command=lambda: self.open_config_folder(legacy=True),
        )
        self.open_legacy_folder_button.pack(side="left", padx=(6, 0))
        self.diagnostics_button = ttk.Button(
            actions_row2, text="View diagnostics…", command=self.show_diagnostics,
        )
        self.diagnostics_button.pack(side="left", padx=(6, 0))
        self.refresh_status_button = ttk.Button(
            actions_row2, text="Re-check DOF", command=lambda: self.refresh_async(scan=True),
        )
        self.refresh_status_button.pack(side="left", padx=(6, 0))

        self.native_options_frame = ttk.LabelFrame(section, text="Native DOF cabinet options", padding=8)
        self.native_options_frame.grid(row=6, column=0, sticky="ew", pady=(8, 0))
        self.native_options_frame.columnconfigure(0, weight=1)
        self.stern_dof_check = ttk.Checkbutton(
            self.native_options_frame,
            text="Enable Stern ROM cabinet, button, and matrix mappings",
            variable=self.stern_dof_var,
            command=self._save_native_options,
        )
        self.stern_dof_check.grid(row=0, column=0, sticky="w")
        self.stern_captions_check = ttk.Checkbutton(
            self.native_options_frame,
            text="Enable Stern ROM matrix award captions (experimental)",
            variable=self.stern_captions_var,
            command=self._save_native_options,
        )
        self.stern_captions_check.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.preserve_speaker_check = ttk.Checkbutton(
            self.native_options_frame,
            text="Preserve existing speaker & matrix rules when syncing Expression Lighting",
            variable=self.preserve_speaker_var,
            command=self._save_native_options,
        )
        self.preserve_speaker_check.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.disable_b2s_native_check = ttk.Checkbutton(
            self.native_options_frame,
            text="Disable B2S backglass during Native DOF play",
            variable=self.disable_b2s_native_var,
            command=self._save_native_options,
        )
        self.disable_b2s_native_check.grid(row=3, column=0, sticky="w", pady=(4, 0))
        ttk.Label(
            self.native_options_frame,
            textvariable=self.native_b2s_hint_var,
            style="Hint.TLabel",
            wraplength=680,
            justify="left",
        ).grid(row=4, column=0, sticky="w", padx=(22, 0), pady=(2, 0))
        self.native_options_frame.grid_remove()

    def _build_expression_section(self, parent):
        expr = ttk.Frame(parent)
        expr.grid(row=2, column=0, sticky="ew")
        expr.columnconfigure(0, weight=1)

        ttk.Label(expr, text="Expression lighting", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(
            expr,
            text=(
                "Sends Stern's Expression Lighting (or speaker colors for games without blades) "
                "to your cabinet's DOF light strips."
            ),
            wraplength=680,
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 10))

        mode_row = ttk.Frame(expr)
        mode_row.grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(mode_row, text="DOF light strips").pack(side="left")
        mode_box = ttk.Combobox(
            mode_row,
            textvariable=self.mode_label,
            values=tuple(_MODE_LABELS.values()),
            width=25,
            state="readonly",
        )
        mode_box.pack(side="left", padx=(12, 8))
        mode_box.bind("<<ComboboxSelected>>", self.mode_changed)
        self.replace_button = ttk.Button(
            mode_row, text="Replace existing strip rules", command=self.replace_existing,
        )
        self.approve_legacy_button = ttk.Button(
            mode_row, text="Allow shared legacy INI sync…", command=self.approve_legacy_sync,
        )

        self.brightness_frame = ttk.Frame(expr, padding=(0, 8, 0, 0))
        self.brightness_frame.grid(row=3, column=0, columnspan=2, sticky="w")
        ttk.Label(self.brightness_frame, text="LED brightness (%)").pack(side="left")
        ttk.Label(self.brightness_frame, text="Side strips", style="Hint.TLabel").pack(side="left", padx=(12, 4))
        self.strip_brightness_spin = ttk.Spinbox(
            self.brightness_frame,
            from_=1,
            to=100,
            textvariable=self.strip_brightness_var,
            width=5,
        )
        self.strip_brightness_spin.pack(side="left")
        self.strip_brightness_spin.bind("<Return>", lambda _e: self.save_brightness())
        ttk.Label(self.brightness_frame, text="Speaker lights", style="Hint.TLabel").pack(side="left", padx=(12, 4))
        self.speaker_brightness_spin = ttk.Spinbox(
            self.brightness_frame,
            from_=1,
            to=100,
            textvariable=self.speaker_brightness_var,
            width=5,
        )
        self.speaker_brightness_spin.pack(side="left")
        self.speaker_brightness_spin.bind("<Return>", lambda _e: self.save_brightness())
        self.brightness_apply_button = ttk.Button(
            self.brightness_frame, text="Apply", command=self.save_brightness,
        )
        self.brightness_apply_button.pack(side="left", padx=(10, 0))

        self.manual_frame = ttk.Frame(expr, padding=(0, 10, 0, 0))
        self.manual_frame.grid(row=4, column=0, columnspan=2, sticky="w")
        ttk.Label(self.manual_frame, text="First strip E event (blank to turn off)").grid(
            row=0, column=0, sticky="w")
        ttk.Entry(self.manual_frame, textvariable=self.event, width=12).grid(
            row=0, column=1, sticky="w", padx=12)
        ttk.Label(self.manual_frame, text="Parts per side").grid(
            row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(
            self.manual_frame,
            textvariable=self.parts,
            values=tuple(range(1, padcabinet.STRIP_PARTS_MAX + 1)),
            width=9,
            state="readonly",
        ).grid(row=1, column=1, sticky="w", padx=12, pady=(8, 0))
        actions = ttk.Frame(self.manual_frame)
        actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Button(actions, text="Save DOF settings", command=self.save).pack(side="left")
        ttk.Button(actions, text="DOF lines…", command=self.show_lines).pack(side="left", padx=8)
        ttk.Label(
            self.manual_frame,
            text=(
                "Use an unused block of E events and paste the generated lines into "
                "your DOF Config Tool strip columns."
            ),
            style="Hint.TLabel",
            wraplength=680,
            justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))

        ttk.Label(expr, textvariable=self.status, style="Hint.TLabel", wraplength=680,
                  justify="left").grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.build_preview(expr)

    # ------------------------------------------------------- backend & state --

    def _current_mode(self):
        return _LABEL_TO_MODE.get(self.mode_label.get(), "auto")

    def _current_backend(self):
        return _LABEL_TO_BACKEND.get(self.backend_label.get(), "auto")

    def _saved_backend(self):
        if self.setup is not None:
            return self.setup.dof_backend()
        return dof_migration.normalize_backend(padlaunch.kit_load().get("dof_backend"))

    def _allow_legacy_writes(self):
        if self.setup is not None:
            return self.setup.dof_allow_legacy_writes()
        return bool(padlaunch.kit_load().get("dof_allow_legacy_writes", False))

    def _set_busy(self, busy):
        self._busy = busy
        state = ["disabled"] if busy else ["!disabled"]
        for button in (
            self.import_button,
            self.use_native_button,
            self.browse_source_button,
            self.repair_button,
            self.rollback_button,
            self.open_folder_button,
            self.diagnostics_button,
            self.refresh_status_button,
            self.replace_button,
            self.brightness_apply_button,
            self.strip_brightness_spin,
            self.speaker_brightness_spin,
            self.stern_dof_check,
            self.stern_captions_check,
            self.preserve_speaker_check,
            self.disable_b2s_native_check,
        ):
            button.state(state)
        self.backend_box.configure(state="disabled" if busy else "readonly")
        if not busy:
            self._update_runtime_buttons()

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
        settings = self.setup.settings if self.setup is not None else {}
        vpx_exe = self.setup.vpx_executable() if self.setup is not None else None
        vpx_args = settings.get("vpx_arguments", "") if isinstance(settings, dict) else ""
        return dof_migration.assess_dof_setup(
            settings,
            vpx_exe=vpx_exe,
            vpx_arguments=vpx_args if isinstance(vpx_args, str) else "",
        )

    def _apply_assessment(self, assessment):
        self.assessment = assessment
        if self.setup is not None:
            self.setup.dof_assessment = assessment
        ctx = assessment.vpx_context
        rt = assessment.runtime
        self._active_is_shared_legacy = rt.is_shared_legacy
        version = vpxsetup.dotted(ctx.vpx_version) if ctx.vpx_version else "unknown"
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
        last_init = dof_migration.last_dof_init_from_log()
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
        player_lines = [f"VPX executable: {vpx_line}"]
        if assessment.legacy_player:
            player_lines = [f"VPX executable: {assessment.legacy_player}"]
            if rt.effective_backend == "native_libdof":
                player_lines.append(f"VPX 10.9 installation supplying libdof: {vpx_line}")
        detail_lines = list(player_lines)
        if not assessment.legacy_player or rt.effective_backend == "native_libdof":
            detail_lines.extend((
                f"VPX 10.9 DOF preferences: {ctx.ini_path} ({ctx.ini_source})",
                f"Native DOF plugin & libdof: {plugin_line}",
                f"Native config destination: {ctx.effective_config_dir} ({ctx.native_config_state})",
            ))
        detail_lines.extend((
            f"Legacy DirectOutput source: {legacy_line}",
            f"Effective backend / hardware owner: {rt.effective_backend} · {rt.hardware_owner}",
            f"Configured controllers (static XML): {controllers_text}",
            f"Last runtime initialization: {last_init}",
        ))
        self.runtime_details.set("\n".join(detail_lines))
        warn_lines = list(assessment.warnings)
        if rt.direct_vpx_conflict:
            warn_lines.append(
                "Both [Plugin.DOF] and [Plugin.B2S] are enabled in VPinballX.ini. "
                "Launch SPIKE 2 tables through SPIKE 2 VPX or an exported script so session-scoped "
                "INI isolation prevents hardware contention."
            )
        if (assessment.legacy_player and rt.effective_backend == "native_libdof"
                and any("b2s" in src.origin.casefold() for src in assessment.legacy_sources)
                and not padlaunch.kit_load().get(DISABLE_B2S_SETTING)):
            warn_lines.append(
                "Classic B2S Server has a DirectOutput plugin configured. SPIKE 2 VPX "
                "disables B2S plugins in the staged table settings while keeping the "
                "backglass visible."
            )
        self.runtime_warnings.set("\n".join(dict.fromkeys(warn_lines)))
        self._update_runtime_buttons()

    def _sync_native_options(self, kit=None):
        if kit is None:
            kit = padlaunch.kit_load()
        self.stern_dof_var.set(bool(kit.get(PORTABLE_SETTING, True)))
        self.stern_captions_var.set(bool(kit.get(CAPTIONS_SETTING, False)))
        self.preserve_speaker_var.set(bool(kit.get(PRESERVE_SPEAKERS_SETTING, False)))
        self.disable_b2s_native_var.set(bool(kit.get(DISABLE_B2S_SETTING, False)))

    def _save_native_options(self):
        kit = padlaunch.kit_load()
        kit[PORTABLE_SETTING] = bool(self.stern_dof_var.get())
        kit[CAPTIONS_SETTING] = bool(self.stern_captions_var.get())
        kit[PRESERVE_SPEAKERS_SETTING] = bool(self.preserve_speaker_var.get())
        kit[DISABLE_B2S_SETTING] = bool(self.disable_b2s_native_var.get())
        padlaunch.kit_save(kit)
        if self.on_changed:
            self.on_changed()
        if self.assessment is not None:
            self._apply_assessment(self.assessment)
        self.scan(self.browsed_path)

    def _update_runtime_buttons(self):
        if self.assessment is None:
            self.native_options_frame.grid_remove()
            return
        ctx = self.assessment.vpx_context
        rt = self.assessment.runtime
        has_legacy = bool(self.assessment.legacy_sources)
        migrate = not self.assessment.legacy_player
        native_valid = ctx.native_config_state == "valid"
        native_ready = native_valid and ctx.libdof_available
        is_native_active = rt.effective_backend == "native_libdof"
        has_manifest = ctx.previously_migrated and ctx.manifest_path is not None

        for widget in (self.import_button, self.use_native_button, self.browse_source_button, self.repair_button):
            widget.pack_forget()
        if migrate:
            self.runtime_actions_row.grid()
            self.import_button.pack(side="left")
            self.use_native_button.pack(side="left", padx=(6, 0))
            self.browse_source_button.pack(side="left", padx=(6, 0))
            self.repair_button.pack(side="left", padx=(6, 0))
            self.import_button.state(["!disabled"] if has_legacy else ["disabled"])
            self.browse_source_button.state(["!disabled"])
            self.use_native_button.state(["!disabled"] if native_ready else ["disabled"])
            self.repair_button.state(
                ["!disabled"] if (has_legacy and (ctx.native_config_state == "incomplete" or has_manifest)) else ["disabled"]
            )
            self.rollback_button.pack(side="left", before=self.open_folder_button)
            self.open_folder_button.pack_configure(padx=(6, 0))
            self.rollback_button.state(["!disabled"] if has_manifest else ["disabled"])
        else:
            self.rollback_button.pack_forget()
            self.open_folder_button.pack_configure(padx=0)
            if native_ready and not is_native_active:
                self.runtime_actions_row.grid()
                self.use_native_button.pack(side="left")
                self.use_native_button.state(["!disabled"])
            else:
                self.runtime_actions_row.grid_remove()

        self.open_folder_button.state(["!disabled"] if ctx.effective_config_dir.is_dir() else ["disabled"])
        self.open_legacy_folder_button.state(["!disabled"] if has_legacy else ["disabled"])
        if is_native_active:
            self._sync_native_options()
            self.native_b2s_hint_var.set(
                "VPX 10.8: B2S stays visible while SPIKE 2 disables B2S plugins for the session. "
                "Use this fallback only if that B2S installation ignores the session setting."
                if self.assessment.legacy_player else
                "VPX 10.9: B2S backglasses normally work alongside Native DOF; enable only if "
                "your B2S setup also drives DOF."
            )
            self.native_options_frame.grid()
        else:
            self.native_options_frame.grid_remove()

    def backend_changed(self, _event=None):
        backend = self._current_backend()
        try:
            if self.setup is not None:
                self.setup.set_dof_backend(backend)
            else:
                kit = padlaunch.kit_load()
                kit["dof_backend"] = backend
                padlaunch.kit_save(kit)
        except OSError as exc:
            messagebox.showerror("DOF backend", str(exc), parent=self.root)
            return
        if self.on_changed:
            self.on_changed()
        self.refresh_async(scan=True)

    def use_existing_native(self):
        self.backend_label.set(_BACKEND_LABELS["auto"])
        self.backend_changed()

    def browse_legacy_source(self):
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Choose existing DirectOutput or Config folder",
        )
        if not folder:
            return
        if self.setup is not None:
            self.setup.set_dof_legacy_source(folder)
        if self.on_changed:
            self.on_changed()
        self.refresh_async(scan=True)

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
        def prepare():
            assessment = self._assess_now()
            return assessment

        def show_dialog(assessment):
            self._apply_assessment(assessment)
            if assessment.legacy_player:
                return
            sources = list(assessment.legacy_sources)
            if not sources:
                messagebox.showinfo(
                    "Import DOF configuration",
                    "No existing legacy DirectOutput configuration was detected automatically. "
                    "Use 'Browse for configuration…' to select your DirectOutput or Config folder.",
                    parent=self.root,
                )
                return

            dialog = tk.Toplevel(self.root)
            title_map = {
                "import": "Import existing DOF configuration into VPX 10.9",
                "repair": "Repair VPX 10.9 DOF configuration",
                "refresh": "Refresh VPX 10.9 DOF configuration from legacy DOF",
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
                    "Review the migration plan before applying. Your existing VPX 10.8 DirectOutput "
                    "files, COM registration, and VPX 10.8 INI will NOT be modified."
                ),
                wraplength=710,
                justify="left",
            ).grid(row=0, column=0, sticky="w", pady=(0, 8))

            source_row = ttk.Frame(panel)
            source_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            ttk.Label(source_row, text="Legacy source").pack(side="left")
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
                    if op.preserved_spike2_roms:
                        extra += f" (preserves SPIKE 2 lighting for: {', '.join(op.preserved_spike2_roms)})"
                    lines.append(f"  [{op.action.upper()}] {op.relative_name}{extra}")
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
                    if self.setup is not None:
                        self.setup.set_dof_legacy_source(str(plan.source.root_dir))
                    return result

                def after_execute(result):
                    if self.on_changed:
                        self.on_changed()
                    self.refresh(scan=True)
                    summary_msg = result.message
                    if result.preserved_spike2_roms:
                        summary_msg += "\nPreserved SPIKE 2 lighting rules for: " + ", ".join(result.preserved_spike2_roms)
                    if result.warnings:
                        summary_msg += "\n\nNotes:\n- " + "\n- ".join(result.warnings)
                    messagebox.showinfo("DOF migration complete", summary_msg, parent=self.root)

                self._run_async(execute, after_execute, status_text="Migrating DOF configuration into VPX 10.9…")

            apply_btn.configure(command=apply_plan)
            source_combo.bind("<<ComboboxSelected>>", rebuild_preview)
            rebuild_preview()

        self._run_async(prepare, show_dialog, status_text="Analyzing legacy DOF configuration…")

    def rollback_migration_action(self):
        if (self.assessment is None or self.assessment.legacy_player
                or not self.assessment.vpx_context.previously_migrated):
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
            self.refresh(scan=True)
            messagebox.showinfo("DOF rollback complete", result.message, parent=self.root)

        self._run_async(work, done, status_text="Rolling back DOF migration…")

    def approve_legacy_sync(self):
        if not messagebox.askyesno(
            "Modify shared legacy DOF configuration?",
            "Your active DOF backend points to a shared legacy DirectOutput folder (used by VPX 10.8).\n\n"
            "Allow SPIKE 2 VPX to update Expression Lighting rows in that legacy INI? "
            "(Recommended alternative: import an isolated copy into VPX 10.9 instead.)",
            parent=self.root,
        ):
            return
        if self.setup is not None:
            self.setup.set_dof_allow_legacy_writes(True)
        else:
            kit = padlaunch.kit_load()
            kit["dof_allow_legacy_writes"] = True
            padlaunch.kit_save(kit)
        self.scan(self.browsed_path)

    # ---------------------------------------------------- Expression Lighting --

    def _update_mode_layout(self, mode, *, needs_replace=False, needs_legacy_approval=False):
        if mode == "off":
            self.brightness_frame.grid_remove()
        else:
            self.brightness_frame.grid()
        if mode == "manual":
            self.manual_frame.grid()
        else:
            self.manual_frame.grid_remove()
        native = self.assessment is not None and self.assessment.runtime.effective_backend == "native_libdof"
        if native:
            self.replace_button.configure(text="Apply to Native DOF INIs…")
            if mode != "off":
                self.replace_button.pack(side="left")
            else:
                self.replace_button.pack_forget()
            self.approve_legacy_button.pack_forget()
            return
        self.replace_button.configure(text="Replace existing strip rules")
        if needs_replace and mode != "off":
            self.replace_button.pack(side="left")
        else:
            self.replace_button.pack_forget()
        if needs_legacy_approval and mode != "off":
            self.approve_legacy_button.pack(side="left", padx=(6, 0))
        else:
            self.approve_legacy_button.pack_forget()

    def _collect_roms(self):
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
        strip_pct, speaker_pct = padcabinet.expression_brightness(kit)
        self.backend_label.set(_BACKEND_LABELS[self._saved_backend()])
        self.mode_label.set(_MODE_LABELS[mode])
        self.event.set(settings["dof_strips"] or "")
        self.parts.set(settings["strip_parts"])
        self.strip_brightness_var.set(str(strip_pct))
        self.speaker_brightness_var.set(str(speaker_pct))
        self._update_mode_layout(mode, needs_replace=False)
        if scan:
            if self.setup is not None:
                self._apply_assessment(self._assess_now())
            self.scan(self.browsed_path)
        elif mode == "auto":
            self.status.set("Automatic mode is active. Select the DOF tab or launch a game to sync your DOF config.")
        elif mode == "off":
            self.status.set("Expression lighting strip events are turned off.")
        else:
            self.status.set(
                f"Manual mode: E{settings['dof_strips'] or padcabinet.SUGGESTED_DOF['strips']} "
                f"({settings['strip_parts']} parts/side)."
            )

    def refresh_async(self, *, scan=True):
        kit = padlaunch.kit_load()
        settings = padcabinet.settings(kit)
        mode = padcabinet.strip_mode(kit)
        strip_pct, speaker_pct = padcabinet.expression_brightness(kit)
        self.backend_label.set(_BACKEND_LABELS[self._saved_backend()])
        self.mode_label.set(_MODE_LABELS[mode])
        self.event.set(settings["dof_strips"] or "")
        self.parts.set(settings["strip_parts"])
        self.strip_brightness_var.set(str(strip_pct))
        self.speaker_brightness_var.set(str(speaker_pct))

        def work():
            return self._assess_now()

        def done(assessment):
            self._apply_assessment(assessment)
            if scan:
                self.scan(self.browsed_path)

        self._run_async(work, done, status_text="Checking DirectOutput status…")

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
            status_text = "Expression lighting strip events are turned off."
            if self.assessment is not None and self.assessment.runtime.effective_backend == "native_libdof":
                dirs = list(self.assessment.runtime.active_config_dirs)
                base = self.assessment.vpx_context.effective_base_dir
                if dirs and Path(dirs[0]).resolve() == Path(base).resolve():
                    try:
                        plan = dof_config.auto_configure(
                            dirs,
                            kit,
                            table_file=self.table_file(),
                            roms=self._collect_roms(),
                            sync=True,
                            allowed_write_root=base,
                        )
                        status_text = plan.status
                    except (OSError, ValueError):
                        pass
            self.status.set(status_text)
            return
        padlaunch.kit_save(padcabinet.set_strip_mode(kit, "auto"))
        self._update_mode_layout("auto", needs_replace=False)
        self.scan(self.browsed_path)

    def replace_existing(self):
        if self._busy:
            return
        if self.assessment is not None and self.assessment.runtime.effective_backend == "native_libdof":
            directories = self.assessment.runtime.active_config_dirs
            if not directories:
                self.status.set("Could not find the active Native DOF configuration folder.")
                return
            table = self.table_file()
            roms = self._collect_roms()
            games = self.setup.settings.get("games", ()) if self.setup is not None else ()
            library = {}
            for game in games if isinstance(games, (list, tuple)) else ():
                if not isinstance(game, dict) or not game.get("table") or not game.get("title"):
                    continue
                rom = padcabinet.rom_name(game["table"])
                title = padlaunch.game_for(game["title"])
                if rom and title in dof_install.ALIASES:
                    library.setdefault(rom.casefold(), title)

            def apply():
                kit = padcabinet.set_strip_mode(padlaunch.kit_load(), "auto")
                kit[PORTABLE_SETTING] = True
                result = dof_install.apply(directories[0], kit, table_file=table, roms=roms, library=library)
                padlaunch.kit_save(kit)
                return result

            def done(result):
                self.mode_label.set(_MODE_LABELS["auto"])
                self._sync_native_options()
                self.scan(self.browsed_path)
                if result.files:
                    files = ", ".join(result.files)
                    self.status.set(f"Updated {files} for {result.profiles} profiles "
                                    f"({result.matrix_profiles} with Stern captions). Backup: {result.backup}")
                elif not result.profiles:
                    self.status.set("Native DOF session rules enabled. Launch a supported SPIKE2 table.")
                else:
                    self.status.set(f"{result.profiles} profiles are already configured in {result.directory}.")

            self._run_async(apply, done, status_text="Applying Stern and Expression Lighting to the Native DOF INIs…")
            return
        self.scan(self.browsed_path, replace_existing=True)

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
        ttk.Button(actions, text="Detect", command=lambda: self.scan(self.browsed_path)).pack(side="right")

        inventory = ttk.Frame(panel)
        inventory.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        self.inventory = ttk.Treeview(
            inventory,
            columns=("kind", "pixels"),
            show="tree headings",
            height=5,
            selectmode="browse",
        )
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
        ttk.Label(panel, textvariable=self.cabinet_status, style="Hint.TLabel", wraplength=660,
                  justify="left").grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def browse(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose DOF Cabinet.xml",
            filetypes=[("Cabinet XML", "*.xml")],
        )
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
            write_root = None
            allow_sync = not path
            needs_legacy_approval = False
            if self.assessment is not None and not path:
                rt = self.assessment.runtime
                if rt.effective_backend == "native_libdof":
                    directories = list(rt.active_config_dirs)
                    # Native configuration is applied to a per-game copy.
                    allow_sync = False
                elif rt.effective_backend == "disabled":
                    directories = []
                    allow_sync = False
                elif rt.effective_backend == "unavailable":
                    # Never fall back to legacy VPX 10.8 directories or write when DOF is unavailable.
                    directories = list(rt.active_config_dirs)
                    allow_sync = False
                elif rt.is_shared_legacy:
                    directories = list(rt.active_config_dirs) or padcontroller._dof_dirs()
                    if not self._allow_legacy_writes():
                        allow_sync = False
                        needs_legacy_approval = True
                else:
                    directories = list(rt.active_config_dirs)
                    allow_sync = False
            elif self.setup is not None and not path:
                # Read-only preview until assessment completes so shared legacy INIs are never modified silently.
                directories = []
                allow_sync = False
            else:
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
            kit = padlaunch.kit_load()
            plan = dof_config.auto_configure(
                directories,
                kit,
                table_file=self.table_file(),
                roms=self._collect_roms(),
                cabinet_path=path,
                replace_existing=replace_existing,
                sync=allow_sync,
                allowed_write_root=write_root,
                preserve_speaker_rules=bool(kit.get(PRESERVE_SPEAKERS_SETTING)),
            )
            self._suggested_base = plan.suggested_base
            self._recommended_parts = plan.parts
            self._update_mode_layout(
                plan.mode,
                needs_replace=plan.needs_replace,
                needs_legacy_approval=needs_legacy_approval and bool(plan.columns),
            )
            status_text = plan.status
            if (self.assessment is not None and self.assessment.runtime.effective_backend == "native_libdof"
                    and plan.mode != "off" and kit.get(PORTABLE_SETTING, True)):
                status_text += " · Stern ROM mappings enabled (use Apply to Native DOF INIs… to update INIs)."
            if needs_legacy_approval and plan.columns and plan.mode != "off":
                status_text += " (Shared legacy VPX 10.8 INI left unmodified; import to VPX 10.9 or approve legacy sync.)"
            self.status.set(status_text)
            if plan.cabinet_info is not None:
                self.cabinet_path.set(str(plan.cabinet_info.path))
                self.controllers = set(plan.cabinet_info.controllers)
                self.toys = list(plan.cabinet_info.toys)
                for index, toy in enumerate(self.toys):
                    self.inventory.insert("", "end", iid=str(index), text=toy.name,
                                          values=(toy.kind, toy.pixels or "—"))
                ini_note = f" · {len(plan.ini_files)} INI file(s)" if plan.ini_files else ""
                self.cabinet_summary = (
                    f"{dll_status} · {len(self.controllers)} configured controllers · "
                    f"{len(self.toys)} configured toys{ini_note}."
                )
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
        self.draw_cabinet(
            toy.position if toy and (not toy.controller or toy.controller in self.controllers) else ""
        )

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
        canvas.create_polygon(
            center - half, back + 6, center + half, back + 6,
            center + half + 10, bottom, center - half - 10, bottom,
            fill="", outline=outline, width=2,
        )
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

    def _brightness_values(self):
        try:
            strip_pct = int(self.strip_brightness_var.get().strip())
            speaker_pct = int(self.speaker_brightness_var.get().strip())
        except ValueError as exc:
            raise ValueError("Enter whole percentages between 1 and 100 for LED brightness.") from exc
        if not (1 <= strip_pct <= 100 and 1 <= speaker_pct <= 100):
            raise ValueError("LED brightness percentages must be between 1 and 100.")
        return strip_pct, speaker_pct

    def save_brightness(self):
        try:
            strip_pct, speaker_pct = self._brightness_values()
            kit = padlaunch.kit_load()
            padlaunch.kit_save(
                padcabinet.set_expression_brightness(kit, strip=strip_pct, speaker=speaker_pct)
            )
            self.strip_brightness_var.set(str(strip_pct))
            self.speaker_brightness_var.set(str(speaker_pct))
            if self.on_changed:
                self.on_changed()
            self.status.set(
                f"Expression lighting brightness saved: side strips {strip_pct}%, speaker lights {speaker_pct}%."
            )
        except (OSError, ValueError) as exc:
            messagebox.showerror("LED brightness", str(exc), parent=self.root)

    def save(self):
        try:
            kit = padlaunch.kit_load()
            event, parts = self.values(kit)
            strip_pct, speaker_pct = self._brightness_values()
            mode = "manual" if event else "off"
            updated = padcabinet.set_strip_mode(kit, mode, dof_strips=event, strip_parts=parts)
            updated = padcabinet.set_expression_brightness(updated, strip=strip_pct, speaker=speaker_pct)
            padlaunch.kit_save(updated)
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
        ttk.Label(
            panel,
            text=(
                "Paste each line into the table's matching strip column in the DOF Config Tool. "
                "Save the same starting event and parts per side here."
            ),
            wraplength=600,
            justify="left",
        ).pack(anchor="w")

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

