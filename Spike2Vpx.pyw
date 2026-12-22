"""SPIKE 2 VPX desktop player."""

import os
from base64 import b64encode
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from spike2_vpx.player import (STERN_IMAGES, TABLE_TEST_LABELS, Player, artwork_paths, folder_images, image_version,
                               supported_tables)
from spike2_vpx_setup import REQUIRED_ROWS, ROWS, Setup
from native_card import card_label, hash_image
import native_session
from spike2_vpx import (add_table, add_table_ui, backglass, batch, batch_ui, cabinet, collection, community, dif_page, dof,
                        library_page, log_health, platforms, readiness, standalone, standalone_ui, support, vpmu, vpmu_display,
                        vpmu_patch)
import padisplay
import padvpx
import play_spike2
import vpxsetup


LAUNCH_STAGES = ("Checking files", "Preparing table", "Starting Stern", "Opening VPX")
BACKGROUND, SURFACE, TEXT, MUTED, ACCENT = "#11151c", "#1b2330", "#edf2f7", "#acbbcd", "#79ddc5"
LCD_FULLSCREEN_MODE = "Borderless fullscreen"
LCD_REGION_MODE = "Borderless region"
LCD_IN_TABLE_MODE = "In-table (VPX)"


def file_exists(path):
    try:
        return Path(path).is_file()
    except (OSError, ValueError):
        return False


def window_title():
    version = support.app_version()
    return "SPIKE 2 VPX" if version == "Source checkout" else f"SPIKE 2 VPX {version}"


def configure_style(root):
    root.configure(background=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=BACKGROUND, foreground=TEXT,
                    bordercolor="#46556a", lightcolor=SURFACE, darkcolor=SURFACE,
                    fieldbackground=SURFACE, selectbackground="#334a60", selectforeground=TEXT,
                    arrowcolor=TEXT, insertcolor=TEXT, troughcolor=BACKGROUND)
    style.configure("Heading.TLabel", font=("Segoe UI", 26, "bold"))
    style.configure("Game.TLabel", font=("Segoe UI", 23, "bold"))
    style.configure("CabinetTitle.TLabel", font=("Segoe UI", 38, "bold"))
    style.configure("CabinetText.TLabel", font=("Segoe UI", 17))
    style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"))
    style.configure("Hint.TLabel", foreground=MUTED)
    style.configure("CopyLink.TLabel", foreground=ACCENT, font=("Segoe UI", 10, "underline"))
    style.map("CopyLink.TLabel", background=[("focus", SURFACE)], foreground=[("disabled", MUTED)])
    style.configure("Unsaved.TLabel", foreground=ACCENT, font=("Segoe UI", 10, "bold"))
    style.configure("Activity.TFrame", background=SURFACE)
    style.configure("Activity.TLabel", background=SURFACE, foreground=TEXT)
    style.configure("ActivityDetail.TLabel", background=SURFACE, foreground=MUTED)
    style.configure("Activity.Horizontal.TProgressbar", background=ACCENT, bordercolor=SURFACE,
                    lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)
    style.configure("TButton", background=SURFACE, padding=(10, 5))
    style.map("TButton", background=[("active", "#35475d")], foreground=[("disabled", "#8595a8")])
    style.configure("Fix.TButton", padding=(6, 2), foreground=ACCENT)
    style.configure("Primary.TButton", background=ACCENT, foreground=BACKGROUND, padding=(18, 9),
                    font=("Segoe UI", 12, "bold"))
    style.map("Primary.TButton", background=[("disabled", SURFACE), ("active", "#acf1e1")],
              bordercolor=[("focus", TEXT)])
    # clam lights a checkbox's background when it is disabled or hovered: a pale box on the dark window
    style.map("TCheckbutton", background=[("disabled", BACKGROUND), ("active", BACKGROUND)],
              foreground=[("disabled", "#8595a8")])
    style.configure("GameCard.TButton", anchor="w", justify="left", padding=(12, 10),
                    background=SURFACE, font=("Segoe UI", 11))
    style.map("GameCard.TButton", background=[("active", "#35475d")], bordercolor=[("focus", ACCENT)])
    style.configure("SelectedCard.TButton", anchor="w", justify="left", padding=(12, 10),
                    background="#324c61", bordercolor=ACCENT, font=("Segoe UI", 11, "bold"))
    style.configure("TNotebook.Tab", background=SURFACE, padding=(10, 7))
    style.map("TNotebook.Tab", background=[("selected", "#32465d")],
              foreground=[("selected", TEXT)])
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, rowheight=30)
    style.configure("Treeview.Heading", background=SURFACE, foreground=TEXT)
    style.map("Treeview", background=[("selected", "#355570")], foreground=[("selected", TEXT)])
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE)],
              selectbackground=[("readonly", SURFACE)], selectforeground=[("readonly", TEXT)])
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)


def artwork_preview(root, path, width, height):
    if not path:
        return None
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(12_000_001)
    except (OSError, ValueError):
        return None
    return photo_preview(root, data, width, height)


def photo_preview(root, data, width, height):
    if len(data) > 12_000_000:
        return None
    header = data[:24]
    if header.startswith(backglass.PNG) and len(header) == 24:
        size = (int.from_bytes(header[16:20]), int.from_bytes(header[20:24]))
    elif header.startswith((b"GIF87a", b"GIF89a")) and len(header) >= 10:
        size = (int.from_bytes(header[6:8], "little"), int.from_bytes(header[8:10], "little"))
    else:
        return None
    if any(not 0 < side <= 6000 for side in size) or size[0] * size[1] > 16_000_000:
        return None
    try:
        image = tk.PhotoImage(master=root, data=b64encode(data))
        scale = max(1, (image.width() + width - 1) // width, (image.height() + height - 1) // height)
        return image.subsample(scale)
    except tk.TclError:
        return None


def game_preview(root, game, width, height):
    if game:
        for path in artwork_paths(game):
            preview = artwork_preview(root, path, width, height)
            if preview:
                return preview
    return None


class UnsavedNote:
    """Beside a tab's Save button: says when what the tab shows isn't saved,
    with a button that puts the saved values back."""

    def __init__(self, parent, revert):
        self.frame = ttk.Frame(parent)
        self.label = ttk.Label(self.frame, text="You have unsaved changes.", style="Unsaved.TLabel")
        self.button = ttk.Button(self.frame, text="Revert", command=revert)

    def show(self, unsaved):
        if unsaved:
            self.label.pack(side="left")
            self.button.pack(side="left", padx=(10, 0))
        else:
            self.label.pack_forget()
            self.button.pack_forget()


class PlayerWindow:
    def __init__(self, root, setup, *, auto_setup=False):
        self.root = root
        self.setup = setup
        # The prepared-table cache is pruned by the first setup check, off the UI thread.
        self.player = Player(setup, prune=False)
        self.prune_pending = True
        self.upgrade_rows = None
        self.results = queue.Queue()
        self.saved = []
        self.visible_games = []
        self.card_buttons = []
        self.file_snapshot = None
        self.set_snapshot = None
        self.presence = None
        self.preview_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="backglass-preview")
        self.preview_identity = None
        self.preview_job = None
        self.busy = False
        self.playing = False
        self.checks = {}
        self.vpmu_player_ready = False
        self.releases = standalone_ui.ReleaseMonitor(self)
        self.game = None
        self.first_check = True
        self.vpx_prompted = False
        self.cabinet_mode = False
        self.launch_error_game = None
        self.launching = False
        self.last_stage = ""
        self.details_open = False
        self.activity_phase = tk.StringVar()
        self.activity_detail = tk.StringVar()
        self.activity_started = 0.0
        self.activity_bytes = ""
        self.activity_widgets = []
        root.title(window_title())
        root.geometry("960x730")
        root.minsize(840, 660)
        root.protocol("WM_DELETE_WINDOW", self.close)

        configure_style(root)
        self.page = page = ttk.Frame(root, padding=(24, 18))
        page.pack(fill="both", expand=True)
        header = ttk.Frame(page)
        header.pack(fill="x", pady=(0, 14))
        ttk.Label(header, text=window_title(), style="Heading.TLabel").pack(side="left")
        ttk.Button(header, text="Cabinet mode  ·  F11", command=self.toggle_cabinet).pack(side="right")
        ttk.Button(header, text="Credits…", command=self.show_credits).pack(side="right", padx=(0, 8))
        root.bind("<F11>", lambda _: self.toggle_cabinet())
        self.tabs = ttk.Notebook(page)
        self.tabs.pack(fill="both", expand=True)
        self.games_page = ttk.Frame(self.tabs, padding=18)
        self.tables_page = ttk.Frame(self.tabs, padding=18)
        self.setup_page = ttk.Frame(self.tabs, padding=18)
        self.settings_page = ttk.Frame(self.tabs, padding=18)
        self.cabinet_page = ttk.Frame(self.tabs, padding=18)
        self.dof_page = ttk.Frame(self.tabs, padding=18)
        self.tabs.add(self.games_page, text="Games")
        self.library_page = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(self.library_page, text="Library")
        self.tabs.add(self.tables_page, text="Supported Tables")
        self.dif_page = ttk.Frame(self.tabs, padding=18)
        self.tabs.add(self.dif_page, text="DIF")
        self.tabs.add(self.setup_page, text="Setup")
        self.tabs.add(self.cabinet_page, text="Cabinet")
        self.tabs.add(self.dof_page, text="DOF")
        self.tabs.add(self.settings_page, text="Settings")

        self.build_games()
        self.build_supported_tables()
        self.dif = dif_page.DifPage(self, self.dif_page)
        self.collection = library_page.LibraryPage(self, self.library_page)
        self.build_setup()
        self.build_cabinet()
        self.dof = dof.DofPage(
            self.root,
            self.dof_page,
            lambda: getattr(self.game, "table", ""),
            lambda: [game.table for game in getattr(self, "saved", ()) if game.table],
            setup=self.setup,
            on_changed=self.recheck_after_dof,
        )
        self.build_settings()
        self.build_cabinet_mode()

        status = ttk.Frame(page)
        status.pack(side="bottom", fill="x", pady=(12, 0), before=self.tabs)
        self.summary = ttk.Label(status, wraplength=650, justify="left")
        self.summary.pack(fill="x")
        self.build_activity(status)
        self.tabs.select(self.setup_page)
        # Start the check first: while it runs, cards say "Checking…" instead of
        # reading every image and table on the UI thread before the window appears.
        if auto_setup:
            self.repair()
        else:
            self.check_again()
        self.reload_library()
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed, add="+")

    def build_activity(self, parent):
        panel = ttk.Frame(parent, style="Activity.TFrame", padding=(12, 8))
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, textvariable=self.activity_phase, style="Activity.TLabel",
                  wraplength=560).grid(row=0, column=0, sticky="w")
        ttk.Label(panel, textvariable=self.activity_detail, style="ActivityDetail.TLabel").grid(
            row=0, column=1, sticky="e", padx=(12, 0))
        bar = ttk.Progressbar(panel, style="Activity.Horizontal.TProgressbar")
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.activity_widgets.append((panel, bar))

    def build_games(self):
        page = self.games_page
        library = ttk.Frame(page, width=250)
        library.pack(side="left", fill="y", padx=(0, 20))
        header = ttk.Frame(library)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Game library", style="Section.TLabel").pack(side="left")
        self.add_button = ttk.Button(header, text="Add table…", command=lambda: add_table_ui.Wizard(self))
        self.add_button.pack(side="right")
        shelf = ttk.Frame(library)
        shelf.pack(fill="both", expand=True)
        self.library_filter = tk.StringVar(value="All games")
        filters = ttk.Combobox(library, textvariable=self.library_filter,
                               values=("All games", "Favorites", "Recently played", readiness.REVIEW),
                               state="readonly", width=24)
        filters.pack(fill="x", before=shelf, pady=(0, 8))
        filters.bind("<<ComboboxSelected>>", lambda _: self.reload_library())
        self.library_canvas = tk.Canvas(shelf, width=255, highlightthickness=0, background=BACKGROUND)
        scroll = ttk.Scrollbar(shelf, orient="vertical", command=self.library_canvas.yview)
        self.library_canvas.configure(yscrollcommand=scroll.set)
        self.library_canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.cards = ttk.Frame(self.library_canvas)
        cards_window = self.library_canvas.create_window(0, 0, anchor="nw", window=self.cards)
        self.cards.bind("<Configure>", lambda _: self.library_canvas.configure(
            scrollregion=self.library_canvas.bbox("all")))
        self.library_canvas.bind("<Configure>", lambda event: self.library_canvas.itemconfigure(
            cards_window, width=event.width))
        self.library_canvas.bind("<MouseWheel>", self.scroll_library)
        self.library_hint = ttk.Label(library, style="Hint.TLabel", wraplength=230)
        self.library_hint.pack(anchor="w", pady=(6, 0))
        catalog_tools = ttk.Frame(library)
        catalog_tools.pack(fill="x", pady=(8, 0))
        ttk.Button(catalog_tools, text="Table listings", command=lambda: community.browse(self)).pack(side="left")
        self.patch_button = ttk.Button(catalog_tools, text="Patch for VPMU...", command=self.patch_vpmu)
        self.patch_button.pack(side="left", padx=(6, 0))
        manage = ttk.Frame(library)
        manage.pack(fill="x", pady=(10, 0))
        self.batch_button = ttk.Button(manage, text="VPMU batch…", command=lambda: batch_ui.Dialog(self))
        self.batch_button.pack(side="left")
        self.remove_button = ttk.Button(manage, text="Remove pairing…", command=self.remove_game)
        self.remove_button.pack(side="left", padx=(6, 0))

        detail = ttk.Frame(page)
        detail.pack(side="left", fill="both", expand=True)
        hero = ttk.Frame(detail)
        hero.pack(fill="x", pady=(0, 10))
        self.game_art = ttk.Label(hero)
        self.game_art.pack(side="right", padx=(8, 0))
        self.game_title = ttk.Label(hero, style="Game.TLabel", wraplength=385)
        self.game_title.pack(anchor="w")
        self.game_facts = ttk.Label(hero, style="Hint.TLabel", wraplength=380, justify="left")
        self.game_facts.pack(anchor="w", pady=(4, 0))
        image = self.image_panel = ttk.LabelFrame(detail, text="Prepare image", padding=10)
        image.pack(fill="x", pady=(0, 8))
        images = ttk.Frame(image)
        images.pack(fill="x", pady=(8, 0))
        self.image_button = ttk.Button(images, text="Import image…", command=self.choose_image)
        self.image_button.pack(side="left")
        self.folder_button = ttk.Button(images, text="Choose folder…", command=self.choose_folder)
        self.folder_button.pack(side="left", padx=(0, 8))
        ttk.Button(images, text="Get image from Stern", command=self.get_image).pack(side="left")

        table = self.table_panel = ttk.LabelFrame(detail, text="Prepare table", padding=10)
        table.pack(fill="x", pady=(0, 8))
        pairing = ttk.Frame(table)
        pairing.pack(fill="x", pady=(8, 0))
        ttk.Label(pairing, text="Engine").pack(side="left")
        self.engine_picker = ttk.Combobox(pairing, state="readonly", width=11,
                                          values=("Automatic", "UnSpike", "VPMU"))
        self.engine_picker.pack(side="left", padx=(5, 10))
        self.engine_picker.bind("<<ComboboxSelected>>", self.select_engine)
        self.switch_back = ttk.Button(pairing, text="Back to UnSpike", command=self.restore_unspike)
        self.table_button = ttk.Button(pairing, text="Choose table…", command=self.choose_table)
        self.table_button.pack(side="left")
        self.backglass_button = ttk.Button(pairing, text="Attach backglass…", command=self.attach_backglass)
        self.backglass_button.pack(side="left", padx=(8, 0))

        self.game_actions = actions = ttk.Frame(detail)
        actions.pack(fill="x", pady=(4, 8), before=image)
        self.play_button = ttk.Button(actions, style="Primary.TButton", command=self.next_game_step)
        self.play_button.pack(side="left")
        self.export_button = ttk.Button(actions, text="Export launch script…", command=self.export_game)
        self.export_button.pack(side="left", padx=(8, 0))
        # VR is a play-time choice, remembered; shown once Setup finds a VR player
        self.vr_var = tk.BooleanVar(value=self.setup.vr_wanted())
        self.vr_check = ttk.Checkbutton(actions, text="Enable VR", variable=self.vr_var, command=self.toggle_vr)
        self.play_hint = ttk.Label(detail, style="Hint.TLabel", wraplength=440, justify="left")
        self.play_hint.pack(anchor="w", pady=(0, 8), before=image)
        self.vpx_hint = ttk.Label(detail, style="Hint.TLabel", wraplength=440, justify="left")
        self.vpx_hint.pack(anchor="w", pady=(8, 0))
        tools = ttk.Frame(detail)
        tools.pack(fill="x", pady=(8, 0))
        self.details_button = ttk.Button(tools, text="Show details", command=self.toggle_details)
        self.details_button.pack(side="left")
        self.favorite_button = ttk.Button(tools, text="Favorite", command=self.favorite)
        self.favorite_button.pack(side="left", padx=6)
        self.art_button = ttk.Button(tools, text="Choose artwork…", command=self.choose_artwork)
        self.art_button.pack(side="left")
        self.detail_panel = ttk.Frame(detail)
        self.file_details = ttk.Label(self.detail_panel, wraplength=460, justify="left", style="Hint.TLabel")
        self.file_details.pack(anchor="w")
        details_actions = ttk.Frame(self.detail_panel)
        details_actions.pack(anchor="w", pady=5)
        ttk.Button(details_actions, text="Open logs", command=self.open_logs).pack(side="left")
        self.clear_art = ttk.Button(details_actions, text="Remove artwork", command=lambda: self.edit_game(artwork=""))
        self.clear_art.pack(side="left", padx=6)
        self.launch_text = tk.StringVar()
        ttk.Label(detail, textvariable=self.launch_text, style="Hint.TLabel", wraplength=460,
                  justify="left").pack(anchor="w", pady=(5, 0))

    def build_supported_tables(self):
        page = self.tables_page
        header = ttk.Frame(page)
        header.pack(fill="x")
        ttk.Label(header, text="Supported Tables", style="Section.TLabel").pack(side="left")
        self.catalog_add = ttk.Button(header, text="Add table…", command=self.add_selected_table)
        self.catalog_add.pack(side="right")
        self.table_support = ttk.Combobox(header, values=readiness.FILTERS, state="readonly", width=23)
        self.table_support.current(0)
        self.table_support.pack(side="right", padx=10)
        self.table_support.bind("<<ComboboxSelected>>", self.filter_supported_tables)
        ttk.Label(header, text="Show").pack(side="right")
        ttk.Label(page, text="Browse VPX releases, maps and ROM sets. Play SPIKE 2, Chicago Gaming and FunHouse 2.0 with VPX.",
                  style="Hint.TLabel").pack(anchor="w", pady=(4, 10))
        search = ttk.Frame(page)
        search.pack(fill="x", pady=(0, 8))
        self.table_filter = tk.StringVar()
        self.table_platform = ttk.Combobox(search, values=platforms.options(), state="readonly", width=18)
        self.table_platform.current(0)
        self.table_platform.pack(side="left")
        self.table_platform.bind("<<ComboboxSelected>>", self.filter_supported_tables)
        self.compat_view = tk.BooleanVar()
        ttk.Checkbutton(search, text="VPX compatibility", variable=self.compat_view,
                        command=self.filter_supported_tables).pack(side="right", padx=(10, 0))
        ttk.Label(search, text="Search").pack(side="left", padx=(10, 0))
        ttk.Entry(search, textvariable=self.table_filter).pack(side="left", fill="x", expand=True,
                                                               padx=(10, 0))
        self.map_button = ttk.Button(search, text="Import Map", command=self.choose_table_map)
        self.map_button.pack(side="right", padx=(12, 0))
        results = ttk.Frame(page)
        results.pack(fill="both", expand=True)
        self.catalog_players = tuple(sorted(vpxsetup.VPX_EXES, key=lambda player: player["family"]))
        player_ids = tuple(player["id"] for player in self.catalog_players)
        self.machines, _ = community.platform_listings()
        self.availability = readiness.Library(self.machines, (), {}, self.releases.profile, file_exists)
        self.compat_columns = ("game", "table", *player_ids)
        self.overview_columns = ("platform", "table", "identifier", "support")
        self.catalog = ttk.Treeview(results, columns=(*self.compat_columns, "platform", "identifier", "support"),
                                    displaycolumns=self.overview_columns,
                                    show="headings", selectmode="browse")
        for key, label, width in (("platform", "Platform", 152), ("identifier", "Game / set", 152),
                                  ("support", "Support", 156)):
            self.catalog.heading(key, text=label)
            self.catalog.column(key, width=width, stretch=False)
        self.catalog.heading("game", text="SPIKE 2 game")
        self.catalog.heading("table", text="VPX table release")
        self.catalog.column("game", width=165, minwidth=120, stretch=False)
        self.catalog.column("table", width=290, minwidth=180)
        for player in self.catalog_players:
            self.catalog.heading(player["id"], text=vpxsetup.table_player_label(player).removeprefix("VPX "))
            self.catalog.column(player["id"], width=105, minwidth=92, stretch=False)
        scroll = ttk.Scrollbar(results, orient="vertical", command=self.catalog.yview)
        self.catalog.configure(yscrollcommand=scroll.set)
        self.catalog.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        footer = ttk.Frame(page)
        footer.pack(fill="x", pady=(10, 0))
        self.catalog_detail = ttk.Label(footer, style="Hint.TLabel", wraplength=530)
        self.catalog_detail.pack(side="left", fill="x", expand=True)
        self.table_page_button = ttk.Button(footer, text="Open table page", command=self.open_table_page)
        self.table_page_button.pack(side="right", padx=(12, 0))
        self.build_rom = ttk.Button(footer, text="Build ROM set...", command=self.build_selected_rom)
        test_bar = ttk.Frame(page)
        test_bar.pack(fill="x", pady=(8, 0))
        self.table_test_label = ttk.Label(test_bar, style="Hint.TLabel")
        self.table_test_label.pack(side="left")
        self.table_test_buttons = {}
        for result, label in (("working", "Mark working"), ("not_working", "Mark not working"),
                              (None, "Clear result")):
            button = ttk.Button(test_bar, text=label, command=lambda value=result: self.record_table_test(value))
            button.pack(side="left", padx=(6, 0))
            self.table_test_buttons[result] = button
        self.catalog_rows = {}
        self.catalog_build = None
        self.catalog.bind("<<TreeviewSelect>>", self.show_supported_table)
        self.table_filter.trace_add("write", self.filter_supported_tables)
        self.load_supported_tables()

    @property
    def table_rows(self):
        """Supported table rows. Waits for the startup load if it has not finished."""
        if self._table_rows is None:
            self._table_rows = self._table_rows_job.result()
        return self._table_rows

    @table_rows.setter
    def table_rows(self, rows):
        self._table_rows, self._table_rows_job = rows, None

    def load_supported_tables(self):
        """Read the bundled and imported maps off the UI thread, then fill the catalog."""
        job = Future()

        def work():
            try:
                job.set_result(supported_tables(self.setup.data / "maps"))
            except BaseException as exc:  # re-raised where table_rows is read
                job.set_exception(exc)

        self._table_rows, self._table_rows_job = None, job
        threading.Thread(target=work, daemon=True, name="supported-tables").start()
        self.root.after(50, self.show_loaded_tables, job)

    def show_loaded_tables(self, job):
        if job is not self._table_rows_job:
            return  # replaced by an imported map's rows
        if not job.done():
            self.root.after(50, self.show_loaded_tables, job)
            return
        self.filter_supported_tables()

    def filter_supported_tables(self, *_):
        terms = self.table_filter.get().replace("_", " ").casefold().split()
        compatibility = self.compat_view.get()
        if compatibility and not self.table_platform.instate(["disabled"]):
            self.previous_platform = self.table_platform.get()
            self.table_platform.set(platforms.SPIKE2)
        elif not compatibility and self.table_platform.instate(["disabled"]):
            self.table_platform.set(self.previous_platform)
        self.table_platform.configure(state="disabled" if compatibility else "readonly")
        self.table_support.configure(state="disabled" if compatibility else "readonly")
        choice = "UnSpike maps" if compatibility else self.table_support.get()
        self.catalog.configure(displaycolumns=self.compat_columns if compatibility else self.overview_columns)
        self.catalog.heading("table", text="VPX table release" if compatibility else "Game / VPX release")
        platform = platforms.ALL if compatibility else self.table_platform.get()
        selected = self.catalog.selection()
        self.catalog_build = self.player.table_test_build()
        self.catalog_rows = {}
        self.catalog.delete(*self.catalog.get_children())
        for key, row, system, title, identifier, label in community.table_catalog(
                self.table_rows, () if compatibility else self.machines):
            if platform not in (platforms.ALL, system):
                continue
            if not self.availability.matches(row, choice):
                continue
            mapped = not isinstance(row, community.Listing)
            extra = f"{row.map_id} {row.author}" if mapped else f"{row.context} {row.detail} {row.rom}"
            description = f"{system} {title} {identifier} {label} {extra}".replace("_", " ").casefold()
            if not all(term in description for term in terms):
                continue
            statuses = [""] * len(self.catalog_players)
            if mapped:
                statuses = []
                for player in self.catalog_players:
                    status, _ = row.player_compatibility(player["id"])
                    result = self.player.table_test_result(row, self.catalog_build) if (
                        status == "untested" and self.catalog_build and self.catalog_build.player_id == player["id"]
                    ) else None
                    statuses.append(TABLE_TEST_LABELS[result] if result else status.capitalize())
            self.catalog_rows[key] = row
            self.catalog.insert("", "end", iid=key, values=(
                row.game if mapped else "", title, *statuses, system, identifier, label))
        if selected and selected[0] in self.catalog_rows:
            self.catalog.selection_set(selected[0])
        self.show_supported_table()

    def selected_catalog_table(self):
        selected = self.catalog.selection()
        return self.catalog_rows.get(selected[0]) if selected else None

    def add_selected_table(self):
        row = self.selected_catalog_table()
        if isinstance(row, community.Listing) and row.source in ("VPMU", "Patcher"):
            if platforms.machine(row.rom).get("platform") == "spike1":
                return self.build_selected_rom()
            add_table_ui.Wizard(self, expected=row.rom, convert=row.source == "Patcher")
        elif row and not isinstance(row, community.Listing):
            add_table_ui.Wizard(self, expected_game=row.game)
        else:
            add_table_ui.Wizard(self)

    def show_supported_table(self, _event=None):
        row = self.selected_catalog_table()
        build_only = (isinstance(row, community.Listing) and row.source == "VPMU"
                      and platforms.machine(row.rom).get("platform") == "spike1")
        self.catalog_add.state(["disabled" if self.busy or build_only else "!disabled"])
        self.build_rom.pack_forget()
        if isinstance(row, community.Listing):
            if row.source == "VPMU" and row.platform != platforms.SPIKE2:
                self.build_rom.pack(side="right", before=self.table_page_button)
                self.build_rom.state(["disabled" if self.busy else "!disabled"])
            for button in self.table_test_buttons.values():
                button.state(["disabled"])
            self.table_test_label.configure(text="")
            details = [f"{row.title}  |  {row.platform}", row.detail]
            if row.source in ("VPMU", "Patcher") and row.rom and not build_only:
                if row.rom in self.availability.maps:
                    details.append("Conversion map available · Review the original before converting.")
                details.append(self.availability.action(row.rom))
            self.catalog_detail.configure(text="\n".join(details))
            self.table_page_button.configure(text="Open source")
            self.table_page_button.state(["!disabled"] if row.link else ["disabled"])
            return
        self.table_page_button.configure(text="Open table page")
        build = self.catalog_build
        result = self.player.table_test_result(row, build) if row and build else None
        can_mark = bool(row and build and row.player_compatibility(build.player_id)[0] == "untested")
        self.table_test_label.configure(text=f"Local test · {build.label}" if build else
                                        "Choose a VPX player in Setup to record a test.")
        for option, button in self.table_test_buttons.items():
            enabled = bool(result) if option is None else can_mark and option != result
            button.state(["!disabled"] if enabled and not self.busy else ["disabled"])
        if row:
            origin = "Imported map" if row.map_key.startswith("local:") else "Bundled map"
            details = [f"{row.table}  |  {origin} · {row.map_id}"]
            if result:
                details.append(f"Local result on {build.label} · {TABLE_TEST_LABELS[result]}")
            if row.author:
                details.append(f"Table by {row.author}.")
            if row.builds_on:
                details.append(row.builds_on)
            for player in self.catalog_players:
                _, note = row.player_compatibility(player["id"])
                if note:
                    details.append(f"{vpxsetup.table_player_label(player)} · {note}")
            if not self.compat_view.get():
                details.append("   ".join(f"{self.catalog.heading(p['id'], 'text')} {self.catalog.set(row.map_key, p['id'])}"
                                          for p in self.catalog_players))
            if not row.url:
                details.append("No table page is listed for this version.")
            self.catalog_detail.configure(text="\n".join(details))
        else:
            count = len(self.catalog.get_children())
            self.catalog_detail.configure(text=f"{count} entries" if count else "No entries match this search.")
        self.table_page_button.state(["!disabled"] if row and row.url else ["disabled"])

    def build_selected_rom(self):
        row = self.selected_catalog_table()
        if self.busy or not isinstance(row, community.Listing) or row.source != "VPMU":
            return
        key = row.rom
        if platforms.machine(key).get("platform") == "pedretti":
            paths = filedialog.askopenfilenames(parent=self.root, title="Select FunHouse kit card, game and update")
        else:
            source = filedialog.askopenfilename(parent=self.root, title=f"Original game software for {row.title}")
            paths = [source] if source else []
        if not paths:
            return
        output = filedialog.asksaveasfilename(parent=self.root, title="New VPMU ROM set", initialfile=key + ".zip",
                                              defaultextension=".zip", confirmoverwrite=False)
        if not output:
            return

        def done(path):
            self.summary.configure(text=f"Verified ROM set saved to {path}")
            if platforms.external(key) and messagebox.askyesno(
                    "Import ROM set", f"Add {row.title} to Games now?", parent=self.root):
                self.load_image(str(path))

        self.start(lambda: vpmu.build_machine(paths, Path(output), key, self.report_activity),
                   done, f"Building {key} with VPMU...")

    def open_table_page(self):
        row = self.selected_catalog_table()
        if row:
            link = row.link if isinstance(row, community.Listing) else row.url
            if link:
                webbrowser.open(link)

    def record_table_test(self, result):
        row = self.selected_catalog_table()
        if self.busy or row is None or isinstance(row, community.Listing):
            return
        build = self.player.table_test_build()
        if build is None or build != self.catalog_build:
            self.filter_supported_tables()
            return
        try:
            self.player.save_table_test_result(row, build, result)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Local table test", str(exc), parent=self.root)
            return
        self.filter_supported_tables()

    def build_cabinet_mode(self):
        self.cockpit = ttk.Frame(self.root, padding=36)
        header = ttk.Frame(self.cockpit)
        header.pack(fill="x", pady=(0, 20))
        ttk.Label(header, text=window_title(), style="Heading.TLabel").pack(side="left")
        ttk.Button(header, text="Exit cabinet mode", command=self.toggle_cabinet).pack(side="right")
        body = ttk.Frame(self.cockpit)
        body.pack(fill="both", expand=True)
        self.cabinet_list = tk.Listbox(body, width=28, font=("Segoe UI", 20, "bold"),
                                      background=SURFACE, foreground=TEXT, exportselection=False,
                                      selectbackground="#355570", selectforeground=TEXT,
                                      highlightbackground="#46556a", highlightcolor=ACCENT,
                                      highlightthickness=3, activestyle="none")
        self.cabinet_list.pack(side="left", fill="y", padx=(0, 28))
        self.cabinet_list.bind("<<ListboxSelect>>", self.select_cabinet_game)
        detail = ttk.Frame(body)
        detail.pack(side="left", fill="both", expand=True)
        self.cabinet_art = ttk.Label(detail)
        self.cabinet_art.pack(anchor="w")
        self.cabinet_title = ttk.Label(detail, style="CabinetTitle.TLabel", wraplength=650)
        self.cabinet_title.pack(anchor="w")
        self.cabinet_facts = ttk.Label(detail, style="CabinetText.TLabel", wraplength=630, justify="left")
        self.cabinet_facts.pack(anchor="w", pady=(6, 18))
        self.cabinet_play = ttk.Button(detail, style="Primary.TButton", command=self.next_game_step)
        self.cabinet_play.pack(anchor="w", pady=(0, 10))
        self.cabinet_status = ttk.Label(detail, style="CabinetText.TLabel", wraplength=630, justify="left")
        self.cabinet_status.pack(anchor="w")
        ttk.Label(detail, textvariable=self.launch_text, style="CabinetText.TLabel",
                  wraplength=630, justify="left").pack(anchor="w")
        self.build_activity(detail)
        ttk.Label(self.cockpit, text="Up / Down or Shift keys to browse  ·  Enter to select  ·  Esc to exit",
                  style="Hint.TLabel").pack(anchor="w", pady=(20, 0))
        self.cabinet_list.bind("<Return>", lambda _: self.cabinet_play.invoke())
        self.cabinet_list.bind("<space>", lambda _: self.cabinet_play.invoke())
        self.cabinet_list.bind("<Shift_L>", lambda _: self.move_cabinet(-1))
        self.cabinet_list.bind("<Shift_R>", lambda _: self.move_cabinet(1))
        self.root.bind("<Escape>", lambda _: self.toggle_cabinet() if self.cabinet_mode else None)

    def toggle_cabinet(self):
        if self.busy:
            return
        self.cabinet_mode = not self.cabinet_mode
        if self.cabinet_mode:
            self.page.pack_forget()
            self.cockpit.pack(fill="both", expand=True)
            self.root.attributes("-fullscreen", True)
            self.reload_cabinet(self.game, choose_first=True)
            self.cabinet_list.focus_set()
        else:
            self.root.attributes("-fullscreen", False)
            self.cockpit.pack_forget()
            self.page.pack(fill="both", expand=True)

    def reload_cabinet(self, selected, choose_first=False):
        self.cabinet_games = sorted(self.saved, key=lambda game: (not game.favorite, game.name.casefold()))
        self.cabinet_list.delete(0, "end")
        for game in self.cabinet_games:
            self.cabinet_list.insert("end", ("★  " if game.favorite else "     ") + game.name)
        if choose_first and not selected and self.cabinet_games:
            selected = self.cabinet_games[0]
            self.show_game(selected)
        if selected in self.cabinet_games:
            index = self.cabinet_games.index(selected)
            self.cabinet_list.selection_set(index)
            self.cabinet_list.activate(index)
            self.cabinet_list.see(index)

    def select_cabinet_game(self, _event=None):
        chosen = self.cabinet_list.curselection()
        if chosen and not self.busy:
            self.show_game(self.cabinet_games[chosen[0]])

    def move_cabinet(self, direction):
        chosen = self.cabinet_list.curselection()
        if self.cabinet_games and not self.busy:
            index = max(0, min(len(self.cabinet_games) - 1, (chosen[0] if chosen else 0) + direction))
            self.cabinet_list.selection_clear(0, "end")
            self.cabinet_list.selection_set(index)
            self.cabinet_list.activate(index)
            self.cabinet_list.see(index)
            self.select_cabinet_game()
        return "break"

    def build_setup(self):
        requirements = ttk.Frame(self.setup_page)
        requirements.pack(fill="x", pady=(0, 8))
        ttk.Label(requirements, text=f"Windows x64 with {vpxsetup.NATIVE_PLAYER_REQUIREMENT}.",
                  style="Hint.TLabel", wraplength=660, justify="left").pack(side="left")
        checklist = ttk.LabelFrame(self.setup_page, text="Setup checklist", padding=(12, 4, 12, 10))
        checklist.pack(fill="both", expand=True)
        checklist.columnconfigure(0, weight=1)
        self.labels = {}
        visible = list(ROWS.items())
        for index, (key, name) in enumerate(visible):
            row = index * 3
            ttk.Label(checklist, text=name, style="Section.TLabel").grid(
                row=row, column=0, sticky="w", pady=(6, 0))
            status = ttk.Label(checklist, text="Checking…")
            status.grid(row=row, column=1, sticky="e", pady=(6, 0))
            detail = ttk.Label(checklist, wraplength=680, justify="left")
            detail.grid(row=row + 1, column=0, sticky="w", pady=(2, 4))
            fix = ttk.Button(checklist, text="Click to fix", style="Fix.TButton",
                             command=lambda item=key: self.fix_setup_item(item))
            fix.grid(row=row + 1, column=1, sticky="ne", padx=(12, 0), pady=(2, 4))
            fix.grid_remove()
            self.labels[key] = status, detail, fix
            if index < len(visible) - 1:
                ttk.Separator(checklist).grid(row=row + 2, column=0, columnspan=2, sticky="ew")
        checklist.bind("<Configure>", self.wrap_details)
        actions = ttk.Frame(self.setup_page)
        actions.pack(fill="x", pady=(10, 0))
        self.primary = ttk.Button(actions, text="Set up", command=self.repair)
        self.primary.pack(side="left")
        self.refresh = ttk.Button(actions, text="Check again", command=self.check_again)
        self.refresh.pack(side="left", padx=8)
        self.browse = ttk.Button(actions, text="Choose VPX…", command=self.choose_vpx)
        self.browse.pack(side="left")
        self.standalone_button = ttk.Button(actions, text="VPX & plugins...", command=lambda: standalone_ui.Manager(self))
        self.standalone_button.pack(side="left", padx=8)
        ttk.Button(actions, text="Open logs", command=self.open_logs).pack(side="right")
        version_row = ttk.Frame(self.setup_page)
        version_row.pack(fill="x", pady=(8, 0))
        ttk.Label(version_row, text="VPX version").pack(side="left")
        self.vpx_choice = tk.StringVar()
        self.vpx_choices = {}
        self.vpx_picker = ttk.Combobox(version_row, textvariable=self.vpx_choice, width=45, state="disabled")
        self.vpx_picker.pack(side="left", padx=8)
        self.vpx_picker.bind("<<ComboboxSelected>>", self.choose_vpx_version)
        ttk.Label(self.setup_page, textvariable=self.releases.status, style="Hint.TLabel",
                  wraplength=700).pack(anchor="w", pady=(4, 0))

    def refresh_vpx_choices(self):
        self.vpx_choices = {}
        for exe in self.setup.vpx_choices():
            build = vpxsetup.vpx_player(exe)["build"]
            version = vpxsetup.dotted(vpxsetup.vpx_file_version(exe)) or "version unavailable"
            self.vpx_choices[f"VPX {version} · {build}"] = exe
        selected = self.setup.vpx_executable()
        self.vpx_choice.set(next((label for label, exe in self.vpx_choices.items() if exe == selected), ""))
        self.vpx_picker.configure(values=list(self.vpx_choices))

    def build_cabinet(self):
        canvas = tk.Canvas(self.cabinet_page, background=BACKGROUND, highlightthickness=0)
        scroll = ttk.Scrollbar(self.cabinet_page, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        page = ttk.Frame(canvas)
        window = canvas.create_window((0, 0), window=page, anchor="nw")
        page.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-int(event.delta / 120), "units"))
        page.columnconfigure(1, weight=1)
        ttk.Label(page, text="Cabinet display setup", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(page, text="Identify your screens, assign a role to each screen, then test and save.",
                  wraplength=620).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 14))
        self.screen_vars = {}
        self.screen_boxes = {}
        self.screens = padisplay.monitors()
        for row, (role, label) in enumerate(cabinet.ROLES.items(), start=2):
            if role == "lcd":
                ttk.Label(page, text="Stern LCD mode").grid(row=row, column=0, sticky="w", pady=7)
                self.lcd_mode = tk.StringVar()
                mode = ttk.Combobox(page, textvariable=self.lcd_mode, state="readonly", width=42,
                                    values=(LCD_FULLSCREEN_MODE, LCD_REGION_MODE, LCD_IN_TABLE_MODE))
                mode.grid(row=row, column=1, sticky="w", padx=16)
                mode.bind("<<ComboboxSelected>>", lambda _: self.check_layout())
                row += 1
                label = "Stern LCD screen"
            ttk.Label(page, text=label).grid(row=row, column=0, sticky="w", pady=7)
            self.screen_vars[role] = tk.StringVar()
            box = ttk.Combobox(page, textvariable=self.screen_vars[role], state="readonly", width=42)
            box.grid(row=row, column=1, sticky="w", padx=16)
            box.bind("<<ComboboxSelected>>", lambda _: self.check_layout())
            self.screen_boxes[role] = box
        self.lcd_region = ttk.Frame(page)
        self.lcd_region.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.lcd_pixels = {}
        for column, (key, label) in enumerate(cabinet.LCD_RECT_FIELDS.items()):
            ttk.Label(self.lcd_region, text=label).grid(row=0, column=column, sticky="w")
            value = self.lcd_pixels[key] = tk.StringVar()
            entry = ttk.Entry(self.lcd_region, textvariable=value, width=9)
            entry.grid(row=1, column=column, sticky="w", padx=(0, 12), pady=(3, 0))
            entry.bind("<KeyRelease>", lambda _: self.check_layout())
        ttk.Label(self.lcd_region, text="Pixels from the selected screen’s top-left corner.",
                  style="Hint.TLabel").grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
        buttons = ttk.Frame(page)
        buttons.grid(row=7, column=0, columnspan=2, sticky="w", pady=(16, 8))
        for label, action in (("Refresh screens", self.refresh_screens),
                              ("Identify screens", self.identify_screens),
                              ("Single-screen preset", self.single_screen),
                              ("Import ScreenRes…", self.import_screenres),
                              ("Test layout", self.test_layout)):
            ttk.Button(buttons, text=label, command=action).pack(side="left", padx=(0, 8))
        save = ttk.Frame(page)
        save.grid(row=8, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.save_cabinet = ttk.Button(save, text="Save display layout", command=self.save_layout)
        self.save_cabinet.pack(side="left")
        self.cabinet_unsaved = UnsavedNote(save, self.revert_layout)
        self.cabinet_unsaved.frame.pack(side="left", padx=12)
        self.cabinet_hint = ttk.Label(page, style="Hint.TLabel", wraplength=620, justify="left")
        self.cabinet_hint.grid(row=9, column=0, columnspan=2, sticky="w")
        ttk.Label(page, text="Use VPX windowed mode when assigning a playfield screen. "
                  "A backglass needs 64-bit B2S Server and a matching .directb2s file.",
                  style="Hint.TLabel", wraplength=620, justify="left").grid(
            row=10, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Button(page, text="Get B2S Server", command=lambda: webbrowser.open(
            "https://github.com/vpinball/b2s-backglass/releases")).grid(
            row=11, column=0, columnspan=2, sticky="w", pady=(8, 0))
        profile_tools = ttk.Frame(page)
        profile_tools.grid(row=12, column=0, columnspan=2, sticky="w", pady=(10, 0))
        active = self.setup.settings.get("display_profile")
        self.profile = tk.StringVar(value=active if active in support.PROFILES else "Desktop")
        ttk.Label(profile_tools, text="Display profile").pack(side="left")
        ttk.Combobox(profile_tools, textvariable=self.profile, values=support.PROFILES,
                     width=12, state="readonly").pack(side="left", padx=8)
        self.load_profile_button = ttk.Button(profile_tools, text="Load profile", command=self.load_profile)
        self.load_profile_button.pack(side="left", padx=(0, 8))
        self.tone_button = ttk.Button(profile_tools, text="Test speakers", command=self.test_speakers)
        self.tone_button.pack(side="left")
        self.vpmu_editor = ttk.LabelFrame(page, text="SPIKE 2 VPMU embedded LCD")
        self.vpmu_editor.grid(row=13, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.embedded_pixels = {}
        for column, (key, label) in enumerate(cabinet.LCD_RECT_FIELDS.items()):
            ttk.Label(self.vpmu_editor, text=label).grid(row=0, column=column, sticky="w")
            value = self.embedded_pixels[key] = tk.StringVar()
            entry = ttk.Entry(self.vpmu_editor, textvariable=value, width=9)
            entry.grid(row=1, column=column, sticky="w", padx=(0, 12))
            entry.bind("<KeyRelease>", lambda _: self.check_layout())
        self.vpmu_aspect = tk.StringVar(value="1360 × 768")
        aspect = ttk.Combobox(self.vpmu_editor, textvariable=self.vpmu_aspect, state="readonly",
                              values=("1360 × 768", "800 × 480"), width=14)
        aspect.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        aspect.bind("<<ComboboxSelected>>", self.resize_vpmu_aspect)
        self.vpmu_preview = tk.Canvas(self.vpmu_editor, width=440, height=220, highlightthickness=0,
                                      background="#11151c")
        self.vpmu_preview.grid(row=3, column=0, columnspan=4, sticky="w", pady=6)
        self.vpmu_preview.bind("<ButtonPress-1>", self.vpmu_preview_press)
        self.vpmu_preview.bind("<B1-Motion>", self.vpmu_preview_drag)
        self.vpmu_preview.bind("<ButtonRelease-1>", lambda _: setattr(self, "vpmu_drag", None))
        self.vpmu_drag = None
        self.vpmu_geometry = None
        self.vpmu_display_cache = {}
        self.vpmu_preview_note = ttk.Label(self.vpmu_editor, style="Hint.TLabel", wraplength=440)
        self.vpmu_preview_note.grid(row=4, column=0, columnspan=4, sticky="w")
        ttk.Button(page, text="Apply VPMU display to paired tables",
                   command=self.apply_vpmu_displays).grid(row=14, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.overlays = []
        self.overlay_timer = None
        self.set_screen_choices(self.player.layout(self.screens))

    def selected_layout(self):
        layout = {role: self.screen_choices[role][variable.get()]
                  for role, variable in self.screen_vars.items()}
        if self.lcd_mode.get() == LCD_IN_TABLE_MODE:
            layout["lcd"] = cabinet.WINDOWED_LCD
        elif self.lcd_mode.get() == LCD_REGION_MODE:
            layout[cabinet.LCD_RECT] = {key: value.get() for key, value in self.lcd_pixels.items()}
        embedded = {key: value.get() for key, value in self.embedded_pixels.items()}
        try:
            pixels = cabinet.lcd_rectangle(embedded)
        except ValueError:
            layout[cabinet.EMBED_RECT] = embedded
        else:
            if pixels != vpmu_display.DEFAULT_EMBEDDED:
                layout[cabinet.EMBED_RECT] = pixels
        return {role: key for role, key in layout.items() if key}

    def set_screen_choices(self, layout):
        windowed = layout.get("lcd") == cabinet.WINDOWED_LCD
        rect = layout.get(cabinet.LCD_RECT)
        self.lcd_mode.set(LCD_IN_TABLE_MODE if windowed else LCD_REGION_MODE if rect is not None
                          else LCD_FULLSCREEN_MODE)
        defaults = {"rx": 0, "ry": 0, "w": 1024, "h": 576}
        for key, value in self.lcd_pixels.items():
            value.set((rect or {}).get(key, defaults[key]))
        for key, value in self.embedded_pixels.items():
            value.set(layout.get(cabinet.EMBED_RECT, vpmu_display.DEFAULT_EMBEDDED)[key])
        self.screen_choices = {}
        for role, variable in self.screen_vars.items():
            choices = {cabinet.DEFAULTS[role]: ""}
            if role == "backglass":
                choices["Disabled"] = cabinet.DISABLED_B2S
            for monitor in self.screens:
                name = f"{cabinet.screen_name(monitor)} · {monitor['w']} × {monitor['h']}"
                if monitor["primary"]:
                    name += " · primary"
                choices[name] = cabinet.screen_key(monitor)
            key = "" if role == "lcd" and windowed else layout.get(role, "")
            selected = next((label for label, value in choices.items() if value == key), None)
            if selected is None:
                selected = "Saved screen · disconnected"
                choices[selected] = key
            self.screen_choices[role] = choices
            self.screen_boxes[role].configure(values=list(choices))
            variable.set(selected)
        self.check_layout()

    def layout_unsaved(self):
        layout, saved = self.selected_layout(), self.player.layout(self.screens)
        try:
            for shown in (layout, saved):
                for key in (cabinet.LCD_RECT, cabinet.EMBED_RECT):
                    if key in shown:
                        shown[key] = cabinet.lcd_rectangle(shown[key])
                if shown.get(cabinet.EMBED_RECT) == vpmu_display.DEFAULT_EMBEDDED:
                    shown.pop(cabinet.EMBED_RECT)
        except ValueError:
            return True
        return layout != saved

    def revert_layout(self):
        self.set_screen_choices(self.player.layout(self.screens))

    def check_layout(self):
        self.cabinet_unsaved.show(self.layout_unsaved())
        layout = self.selected_layout()
        windowed = layout.get("lcd") == cabinet.WINDOWED_LCD
        rect = layout.get(cabinet.LCD_RECT)
        if rect is None:
            self.lcd_region.grid_remove()
        else:
            self.lcd_region.grid()
        self.screen_boxes["lcd"].configure(state="disabled" if windowed else "readonly")
        try:
            embedded = cabinet.lcd_rectangle(layout.get(cabinet.EMBED_RECT, vpmu_display.DEFAULT_EMBEDDED))
            roles = cabinet.resolve(layout, self.screens)
        except ValueError as exc:
            self.cabinet_hint.configure(text=str(exc))
            self.vpmu_geometry = None
            self.vpmu_preview.delete("all")
            self.vpmu_preview_note.configure(text="Enter a valid layout to show the VPMU preview.")
        else:
            self.draw_vpmu_preview(embedded)
            lcd = roles.get("lcd")
            if lcd:
                mode = "in a borderless region" if rect is not None else "borderless fullscreen"
                text = f"The Stern LCD will run {mode} on {cabinet.screen_name(lcd)}."
                if lcd["primary"] and "playfield" not in roles:
                    text += " It can cover VPX if the playfield is also on that screen."
            elif windowed:
                text = "VPX will render the Stern LCD inside the table."
            else:
                text = "No spare screen is available. VPX will render the Stern LCD inside the table."
            if layout.get("backglass") == cabinet.DISABLED_B2S:
                text += " B2S will stay off on the next launch."
            self.cabinet_hint.configure(text=text)

    def vpmu_playfield_size(self):
        primary = next((screen for screen in self.screens if screen["primary"]), None)
        if not primary:
            raise ValueError("No primary playfield screen is available. Refresh screens.")
        exe = self.setup.vpx_executable(vr=False)
        if not exe:
            return (primary["w"], primary["h"]), "primary screen; choose VPX to read its window size"
        ini = standalone.source_ini(self.setup.data, exe, self.player.vpx_arguments())
        keys = ("PlayfieldDisplay", "PlayfieldFullScreen", "PlayfieldWidth", "PlayfieldHeight")
        settings = padvpx.vpx_ini_get(keys, path=ini)
        selected = settings["PlayfieldDisplay"]
        monitor = primary
        if selected:
            cache_key = (str(exe), tuple((m["x"], m["y"], m["w"], m["h"]) for m in self.screens))
            if cache_key not in self.vpmu_display_cache:
                self.vpmu_display_cache[cache_key] = {
                    vpmu_display.vpx_display(exe, m): m for m in self.screens}
            monitor = self.vpmu_display_cache[cache_key].get(selected)
            if monitor is None:
                raise ValueError("VPX's configured playfield screen is unavailable. Update its display setting.")
        return vpmu_display.playfield_size(settings, monitor), "VPX launch profile"

    def draw_vpmu_preview(self, rect):
        canvas = self.vpmu_preview
        canvas.delete("all")
        self.vpmu_geometry = None
        try:
            (width, height), source = self.vpmu_playfield_size()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.vpmu_preview_note.configure(text=str(exc))
            return
        scale = min(436 / width, 216 / height)
        left, top = (440 - width * scale) / 2, (220 - height * scale) / 2
        x, y = left + rect["rx"] * scale, top + rect["ry"] * scale
        right, bottom = x + rect["w"] * scale, y + rect["h"] * scale
        canvas.create_rectangle(left, top, left + width * scale, top + height * scale, outline="#acbbcd")
        canvas.create_rectangle(x, y, right, bottom, fill="#79ddc5", outline="#79ddc5")
        canvas.create_rectangle(right - 5, bottom - 5, right + 5, bottom + 5, fill="#edf2f7", outline="")
        self.vpmu_geometry = (width, height, scale, x, y, right, bottom)
        self.vpmu_preview_note.configure(
            text=f"{width} × {height} ({source}). Drag the LCD; drag its corner to resize. "
                 "Table-specific VPX settings may differ.")

    def resize_vpmu_aspect(self, _event=None):
        if self.vpmu_geometry is None:
            return
        try:
            rect = cabinet.lcd_rectangle({key: value.get() for key, value in self.embedded_pixels.items()})
            lcd = (1360, 768) if self.vpmu_aspect.get() == "1360 × 768" else (800, 480)
            resized = vpmu_display.resize_embedded(rect, rect["w"], self.vpmu_geometry[:2], lcd)
        except ValueError as exc:
            self.vpmu_preview_note.configure(text=str(exc))
            return
        for key, value in resized.items():
            self.embedded_pixels[key].set(value)
        self.check_layout()

    def vpmu_preview_press(self, event):
        if self.vpmu_geometry is None:
            return
        _, _, _, x, y, right, bottom = self.vpmu_geometry
        if abs(event.x - right) <= 8 and abs(event.y - bottom) <= 8:
            mode = "resize"
        elif x <= event.x <= right and y <= event.y <= bottom:
            mode = "move"
        else:
            return
        try:
            rect = cabinet.lcd_rectangle({key: value.get() for key, value in self.embedded_pixels.items()})
        except ValueError:
            return
        self.vpmu_drag = (mode, event.x, event.y, rect)

    def vpmu_preview_drag(self, event):
        if self.vpmu_drag is None or self.vpmu_geometry is None:
            return
        mode, start_x, start_y, rect = self.vpmu_drag
        width, height, scale, *_ = self.vpmu_geometry
        dx, dy = round((event.x - start_x) / scale), round((event.y - start_y) / scale)
        if mode == "move":
            updated = {**rect, "rx": max(0, min(rect["rx"] + dx, width - rect["w"])),
                       "ry": max(0, min(rect["ry"] + dy, height - rect["h"]))}
        else:
            lcd = (1360, 768) if self.vpmu_aspect.get() == "1360 × 768" else (800, 480)
            try:
                w, h = lcd
                delta = (dx * w + dy * h) * w / (w * w + h * h)
                updated = vpmu_display.resize_embedded(rect, rect["w"] + delta, (width, height), lcd)
            except ValueError as exc:
                self.vpmu_preview_note.configure(text=str(exc))
                return
        for key, value in updated.items():
            self.embedded_pixels[key].set(value)
        self.check_layout()

    def apply_vpmu_displays(self):
        if self.layout_unsaved():
            messagebox.showerror("Apply VPMU display", "Save the display layout before applying it.",
                                 parent=self.root)
            return
        try:
            changes = []
            seen = set()
            for game in self.player.library():
                if not game.vpmu_table or platforms.external(game.imported_set):
                    continue
                for change in self.player.vpmu_display_plan(game, vr=False):
                    if change.path in seen:
                        if change not in changes:
                            raise ValueError(f"Conflicting VPMU layouts for {change.path}.")
                        continue
                    seen.add(change.path)
                    changes.append(change)
            if not changes:
                messagebox.showinfo("Apply VPMU display", "Paired SPIKE 2 tables are already up to date.",
                                    parent=self.root)
                return
            listing = "\n".join(str(change.path) + (" (replace; backup created)" if change.before is not None
                                                   else " (create)") for change in changes)
            if not messagebox.askokcancel("Apply VPMU display",
                                          "Apply the saved layout to these files? Replaced files may contain "
                                          f"other table settings, which will not be retained.\n\n{listing}",
                                          parent=self.root):
                return
            backups = vpmu_display.apply(changes, replace_existing=True)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("Apply VPMU display", str(exc), parent=self.root)
            return
        self.summary.configure(text=f"Updated {len(changes)} VPMU display files; created {len(backups)} backups.")

    def load_profile(self):
        profile = self.profile.get()
        defaults = {"lcd": cabinet.WINDOWED_LCD} if profile == "Desktop" else {}
        layout = self.player.profiles().get(profile, defaults)
        self.set_screen_choices(layout)
        self.save_layout()

    def test_speakers(self):
        try:
            volume = self.volume.get()
            if not 1 <= volume <= 100:
                raise ValueError("Set game volume between 1 and 100 to hear the tone.")
        except (tk.TclError, ValueError) as exc:
            messagebox.showerror("Test speakers", str(exc), parent=self.root)
            return
        self.start(lambda: support.test_tone(volume),
                   lambda _: self.summary.configure(text="Played a test tone through the default Windows audio output."),
                   "Testing the default Windows audio output…")

    def refresh_screens(self):
        layout = self.selected_layout()
        self.screens = padisplay.monitors()
        self.set_screen_choices(layout)

    def single_screen(self):
        self.set_screen_choices({"lcd": cabinet.WINDOWED_LCD})

    def import_screenres(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a ScreenRes file",
                                          filetypes=[("ScreenRes files", ("*.txt", "*.res")),
                                                     ("All files", "*")])
        if not path:
            return
        screens = padisplay.monitors()
        try:
            imported = cabinet.import_screenres(path, screens)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Import ScreenRes", str(exc), parent=self.root)
            return
        self.screens = screens
        self.set_screen_choices({**self.selected_layout(), **imported})

    def identify_screens(self):
        self.refresh_screens()
        self.show_screens([(monitor, cabinet.screen_name(monitor)) for monitor in self.screens])

    def test_layout(self):
        self.refresh_screens()
        layout = self.selected_layout()
        try:
            roles = cabinet.resolve(layout, self.screens)
        except ValueError as exc:
            messagebox.showerror("Test layout", str(exc), parent=self.root)
            return
        primary = self.screens[0]
        preview = []
        rect = layout.get(cabinet.LCD_RECT)
        lcd_mode = "borderless region" if rect is not None else "fullscreen"
        for monitor in self.screens:
            labels = [cabinet.ROLES[role] + (f" · {lcd_mode}" if role == "lcd" else "")
                      for role, screen in roles.items() if screen == monitor]
            if monitor == primary:
                for role in ("playfield", "lcd"):
                    if role not in roles:
                        mode = "In-table (VPX)" if role == "lcd" else cabinet.DEFAULTS[role]
                        labels.append(f"{cabinet.ROLES[role]} · {mode}")
            if labels:
                bounds = cabinet.lcd_bounds(monitor, rect) if rect is not None and roles["lcd"] == monitor else monitor
                preview.append((bounds, "\n".join(labels)))
        self.show_screens(preview, full=True)

    def dismiss_screens(self, _event=None):
        if self.overlay_timer:
            self.root.after_cancel(self.overlay_timer)
            self.overlay_timer = None
        for overlay in self.overlays:
            overlay.destroy()
        self.overlays.clear()

    def show_screens(self, screens, full=False):
        self.dismiss_screens()
        for screen, label in screens:
            overlay = tk.Toplevel(self.root)
            overlay.withdraw()
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            overlay.configure(background=ACCENT)
            pane = tk.Frame(overlay, background="#142b46")
            pane.pack(fill="both", expand=True, padx=5, pady=5)
            tk.Label(pane, text=label, font=("Segoe UI", 23, "bold"),
                     foreground="white", background="#142b46").pack(expand=True)
            tk.Label(pane, text="Click to close", foreground="#d8e5f3",
                     background="#142b46").pack(pady=(0, 12))
            overlay.bind("<Button-1>", self.dismiss_screens)
            overlay.bind("<Escape>", self.dismiss_screens)
            width, height = ((screen["w"], screen["h"]) if full else
                             (min(430, screen["w"]), min(180, screen["h"])))
            overlay.geometry(f"{width}x{height}")
            overlay.deiconify()
            overlay.update_idletasks()
            x = screen["x"] + (screen["w"] - width) // 2
            y = screen["y"] + (screen["h"] - height) // 2
            self.position_preview(overlay, x, y, width, height)
            self.overlays.append(overlay)
        self.overlay_timer = self.root.after(6000, self.dismiss_screens)

    @staticmethod
    def position_preview(overlay, x, y, width, height):
        if os.name != "nt":
            overlay.geometry(f"+{x}+{y}")
            return
        import ctypes
        user32 = ctypes.windll.user32
        user32.GetAncestor.restype = ctypes.c_void_p
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        hwnd = user32.GetAncestor(ctypes.c_void_p(overlay.winfo_id()), 2)
        previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        try:
            user32.SetWindowPos(ctypes.c_void_p(hwnd), None, x, y, width, height, 0x0004 | 0x0010)
        finally:
            if previous:
                user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(previous))

    def build_settings(self):
        page = self.settings_page
        page.columnconfigure(1, weight=1)
        self.volume = tk.IntVar(value=self.saved_volume())
        self.vpx_arguments = tk.StringVar(value=self.player.vpx_arguments())
        ttk.Button(page, text="Cabinet display setup…",
                   command=lambda: self.tabs.select(self.cabinet_page)).grid(row=0, column=0, sticky="w", pady=10)
        ttk.Label(page, text="Game volume", style="Section.TLabel").grid(row=1, column=0, sticky="w", pady=10)
        audio = ttk.Frame(page)
        audio.grid(row=1, column=1, sticky="w", padx=16)
        ttk.Spinbox(audio, textvariable=self.volume, from_=0, to=100, width=6).pack(side="left")
        ttk.Button(audio, text="UnSpike audio output…", command=self.choose_audio_output).pack(side="left", padx=8)
        ttk.Label(page, text="VPX launch arguments", style="Section.TLabel").grid(
            row=2, column=0, sticky="w", pady=10)
        ttk.Entry(page, textvariable=self.vpx_arguments).grid(row=2, column=1, sticky="ew", padx=16)
        self.save_options = ttk.Button(page, text="Save settings", command=self.save_settings)
        self.save_options.grid(row=3, column=0, sticky="w", pady=(12, 20))
        self.settings_unsaved = UnsavedNote(page, self.revert_settings)
        self.settings_unsaved.frame.grid(row=3, column=1, sticky="w", padx=16, pady=(12, 20))
        for variable in (self.volume, self.vpx_arguments):
            variable.trace_add("write", lambda *_: self.check_settings())
        ttk.Separator(page).grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        ttk.Button(page, text="VPX and runtime setup…",
                   command=lambda: self.tabs.select(self.setup_page)).grid(row=5, column=0, sticky="w")
        log_actions = ttk.Frame(page)
        log_actions.grid(row=5, column=1, sticky="w", padx=16)
        ttk.Button(log_actions, text="Open logs", command=self.open_logs).pack(side="left")
        ttk.Button(log_actions, text="Check last log…", command=self.check_last_log).pack(side="left", padx=(8, 0))
        ttk.Button(log_actions, text="Perf report…", command=self.show_perf_report).pack(side="left", padx=(8, 0))
        ttk.Separator(page).grid(row=6, column=0, columnspan=2, sticky="ew", pady=(16, 12))
        ttk.Label(page, text="Native video and diagnostics", style="Section.TLabel").grid(
            row=7, column=0, sticky="w")
        diag = ttk.Frame(page)
        diag.grid(row=7, column=1, sticky="w", padx=16)
        engine = ttk.Frame(diag)
        engine.pack(anchor="w", pady=(0, 4))
        ttk.Label(engine, text="New cards").pack(side="left")
        self.default_engine = ttk.Combobox(engine, width=11, state="readonly",
                                           values=("Automatic", "UnSpike", "VPMU"))
        self.default_engine.pack(side="left", padx=6)
        self.default_engine.set(self.default_engine_label())
        self.default_engine.bind("<<ComboboxSelected>>", self.change_default_engine)
        self.hardware_video_var = tk.BooleanVar(value=self.setup.hardware_video_enabled())
        self.hardware_video_check = ttk.Checkbutton(
            diag, text="Hardware video decoding (DXVA)", variable=self.hardware_video_var,
            command=self.toggle_hardware_video)
        self.hardware_video_check.pack(anchor="w")
        self.perf_log_var = tk.BooleanVar(value=self.setup.perf_log_enabled())
        self.perf_log_check = ttk.Checkbutton(
            diag, text="Record performance log (.jsonl)", variable=self.perf_log_var,
            command=self.toggle_perf_log)
        self.perf_log_check.pack(anchor="w", pady=(4, 0))
        ttk.Separator(page).grid(row=8, column=0, columnspan=2, sticky="ew", pady=(16, 12))
        ttk.Label(page, text="Library and support", style="Section.TLabel").grid(row=9, column=0, sticky="w")
        actions = ttk.Frame(page)
        actions.grid(row=10, column=0, columnspan=2, sticky="w", pady=8)
        self.backup_button = ttk.Button(actions, text="Back up library…", command=self.backup_library)
        self.backup_button.pack(side="left")
        self.restore_button = ttk.Button(actions, text="Restore backup…", command=self.restore_library)
        self.restore_button.pack(side="left", padx=8)
        ttk.Button(actions, text="Preview support report…", command=self.preview_support).pack(side="left")
        cache_row = ttk.Frame(page)
        cache_row.grid(row=11, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.clear_cache_button = ttk.Button(cache_row, text="Clear table cache", command=self.clear_table_cache)
        self.clear_cache_button.pack(side="left")
        self.cache_summary = ttk.Label(cache_row, text="", style="Hint.TLabel")
        self.cache_summary.pack(side="left", padx=12)
        self.refresh_cache_summary()

    def backup_library(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Back up your SPIKE 2 VPX library",
                                            defaultextension=".json", initialfile="SPIKE2-VPX-Library.json",
                                            filetypes=[("Library backup", "*.json")])
        if not path:
            return
        data = support.backup(self.setup.settings)
        try:
            support.atomic_write(path, json.dumps(data, indent=2).encode("utf-8"))
        except OSError as exc:
            messagebox.showerror("Back up library", str(exc), parent=self.root)
        else:
            self.summary.configure(text="Library backup saved. It stores paths to your images, tables, and artwork.")

    def restore_library(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a library backup",
                                          filetypes=[("Library backup", "*.json")])
        if not path:
            return
        try:
            data = support.read_backup(path)
            count = len(data["preferences"].get("games", []))
            if not messagebox.askyesno("Restore backup", f"Replace the current library and preferences "
                                       f"with this backup containing {count} game pairings?", parent=self.root):
                return
            self.player.restore(data)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Restore backup", str(exc), parent=self.root)
            return
        self.volume.set(self.setup.settings.get("volume", 100))
        self.vpx_arguments.set(self.player.vpx_arguments())
        self.default_engine.set(self.default_engine_label())
        self.hardware_video_var.set(self.setup.hardware_video_enabled())
        self.perf_log_var.set(self.setup.perf_log_enabled())
        self.profile.set(self.setup.settings.get("display_profile", "Desktop"))
        self.set_screen_choices(self.player.layout(self.screens))
        self.library_filter.set("All games")
        self.reload_library()
        self.refresh_cache_summary()
        self.summary.configure(text="Backup restored. Use Locate on any game whose files moved.")

    def toggle_hardware_video(self):
        try:
            self.setup.set_hardware_video(self.hardware_video_var.get())
        except OSError as exc:
            self.hardware_video_var.set(self.setup.hardware_video_enabled())
            messagebox.showerror("Hardware video decoding", str(exc), parent=self.root)
        else:
            mode = "Hardware (DXVA)" if self.hardware_video_var.get() else "Software"
            self.summary.configure(text=f"Native video decoding set to {mode}.")

    def toggle_perf_log(self):
        try:
            self.setup.set_perf_log(self.perf_log_var.get())
        except OSError as exc:
            self.perf_log_var.set(self.setup.perf_log_enabled())
            messagebox.showerror("Performance log", str(exc), parent=self.root)
        else:
            state = "enabled" if self.perf_log_var.get() else "disabled"
            self.summary.configure(text=f"Engine performance logging {state} for the next launch.")

    def refresh_cache_summary(self):
        try:
            count, total_bytes = self.player.table_cache_usage()
        except OSError:
            count, total_bytes = 0, 0
        if count:
            mb = total_bytes / (1024 * 1024)
            noun = "table" if count == 1 else "tables"
            self.cache_summary.configure(text=f"Prepared table cache: {mb:.1f} MB ({count} {noun})")
        else:
            self.cache_summary.configure(text="Prepared table cache: empty")

    def clear_table_cache(self):
        count, _ = self.player.table_cache_usage()
        if not count:
            self.refresh_cache_summary()
            self.summary.configure(text="Prepared table cache is already empty.")
            return
        try:
            self.player.clear_table_cache()
        except OSError as exc:
            messagebox.showerror("Clear table cache", str(exc), parent=self.root)
        else:
            self.refresh_cache_summary()
            self.summary.configure(text="Cleared cached prepared tables.")

    def _show_text_dialog(self, title, subtitle, content):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("720x500")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=subtitle).pack(anchor="w")
        text = tk.Text(body, wrap="word", background=SURFACE, foreground=TEXT, takefocus=True)
        text.insert("1.0", content)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, pady=10)
        close = ttk.Button(body, text="Close", command=dialog.destroy)
        close.pack(side="right")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        close.focus_set()

    def _latest_native_file(self, suffix, exclude_suffix=None):
        native_dir = self.setup.log_path.parent / "native"
        if not native_dir.is_dir():
            return None
        candidates = [
            path for path in native_dir.iterdir()
            if path.is_file() and path.name.endswith(suffix)
            and (not exclude_suffix or not path.name.endswith(exclude_suffix))
        ]
        return max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None

    def _log_renderer_hint(self):
        exe = self.setup.vpx_executable(vr=self.setup.vr_wanted())
        return vpxsetup.renderer_advice(exe) if exe else ""

    def _recent_log_attention(self):
        if not getattr(self.player, "last_session_started", False):
            return None
        log_path = self.player.last_runtime_log
        if not log_path or not Path(log_path).is_file():
            return None
        try:
            tail = support._tail(Path(log_path), 2**20).decode("utf-8", errors="replace")
        except OSError:
            return None
        findings = log_health.summarize(tail, vr=self.setup.vr_wanted(),
                                        renderer_hint=self._log_renderer_hint())
        return next((item for item in findings if item.startswith("Attention:")), None)

    def check_last_log(self):
        log_path = self.player.last_runtime_log or self._latest_native_file(".log")
        if not log_path or not Path(log_path).is_file():
            messagebox.showinfo("Check last log", "No native runtime log has been recorded yet.", parent=self.root)
            return
        try:
            tail = support._tail(Path(log_path), 2**20).decode("utf-8", errors="replace")
        except OSError as exc:
            messagebox.showerror("Check last log", str(exc), parent=self.root)
            return
        findings = log_health.summarize(tail, vr=self.setup.vr_wanted(),
                                        renderer_hint=self._log_renderer_hint())
        controller_log = self.setup.log_path.parent / "play" / "controller.log"
        if controller_log.is_file():
            try:
                findings.extend(log_health.dof_hints(
                    support._tail(controller_log, 32768).decode("utf-8", errors="replace")))
            except OSError:
                pass
        body = "\n".join(findings) if findings else "No warnings or frame-rate drops found in this log."
        self._show_text_dialog("Last native log check", Path(log_path).name, body)

    def show_perf_report(self):
        perf_path = self.player.last_perf_log or self._latest_native_file(".jsonl", exclude_suffix="-vpx.jsonl")
        if not perf_path or not Path(perf_path).is_file():
            messagebox.showinfo(
                "Performance report",
                "No performance log (.jsonl) found yet. Enable Record performance log in Settings and play a game.",
                parent=self.root,
            )
            return
        script = Path(__file__).resolve().parent / "tools" / "native-engine" / "perf-report.py"
        try:
            spec = importlib.util.spec_from_file_location("perf_report", script)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _, vpx_path = module.pick_files(str(perf_path), None)
            try:
                report = module.format_report(str(perf_path), vpx_path, skip=20)
            except ValueError:
                report = module.format_report(str(perf_path), vpx_path, skip=0)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Performance report", str(exc), parent=self.root)
            return
        self._show_text_dialog("Performance report", Path(perf_path).name, report)

    def show_credits(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("SPIKE 2 VPX Credits")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)

        ttk.Label(body, text=window_title(), style="Heading.TLabel").pack(anchor="w")
        ttk.Label(body, text="Adam Bergh and the SPIKE 2 VPX contributors", wraplength=430,
                  justify="left").pack(anchor="w", pady=(4, 12))
        ttk.Label(body, text="Upstream projects", style="Section.TLabel").pack(anchor="w")
        ttk.Label(body, text=(
            "Pinball Asset Decryptor by David Vanderburgh\n"
            "UnSpike native engine by mGGk\n"
            "Visual Pinball X by the Visual Pinball contributors\n"
            "Dynarmic, Boost, and ANGLE"
        ), justify="left").pack(anchor="w", pady=(4, 12))
        ttk.Label(body, text="The installer includes third-party license notices under native-engine/licenses.",
                  style="Hint.TLabel", wraplength=430, justify="left").pack(anchor="w")

        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(16, 0))
        ttk.Button(actions, text="Project contributors", command=lambda: webbrowser.open(
            "https://github.com/ajbergh/spike2-vpx/graphs/contributors")).pack(side="left")
        close = ttk.Button(actions, text="Close", command=dialog.destroy)
        close.pack(side="right", padx=(12, 0))
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.resizable(False, False)
        dialog.grab_set()
        close.focus_set()

    def preview_support(self):
        report = support.report(self.setup, self.checks)
        dialog = tk.Toplevel(self.root)
        dialog.title("Preview support report")
        dialog.geometry("690x500")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Review what will be included before you save the ZIP.").pack(anchor="w")
        text = tk.Text(body, wrap="word", background=SURFACE, foreground=TEXT, takefocus=True)
        text.insert("1.0", report)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, pady=10)

        def export():
            path = filedialog.asksaveasfilename(parent=dialog, title="Save support report",
                                                defaultextension=".zip", initialfile="SPIKE2-VPX-Support.zip",
                                                filetypes=[("Support report", "*.zip")])
            if path:
                try:
                    support.write_report(path, report)
                except OSError as exc:
                    messagebox.showerror("Save support report", str(exc), parent=dialog)
                else:
                    dialog.destroy()
                    self.summary.configure(text="Support report saved.")

        ttk.Button(body, text="Save ZIP…", command=export).pack(side="right")
        ttk.Button(body, text="Close", command=dialog.destroy).pack(side="right", padx=8)

    def wrap_details(self, event):
        status_width = max(max(status.winfo_reqwidth(), fix.winfo_reqwidth() + 12)
                           for status, _, fix in self.labels.values())
        for _, detail, _ in self.labels.values():
            detail.configure(wraplength=max(240, event.width - status_width - 28))

    def open_logs(self):
        try:
            os.startfile(self.setup.log_path.parent)
        except OSError as exc:
            messagebox.showerror("Logs", str(exc), parent=self.root)

    def close(self):
        if self.busy:
            text = "Close Visual Pinball X to finish the game." if self.playing else "Wait for the current step to finish."
            messagebox.showinfo("SPIKE 2 VPX", text, parent=self.root)
            return
        self.preview_executor.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    def ready(self, *keys):
        return all(key in self.checks and self.checks[key].state == "Ready" for key in keys)

    def update_buttons(self):
        self.dif.update_buttons()
        self.collection.busy()
        self.default_engine.configure(state="disabled" if self.busy else "readonly")
        self.engine_picker.configure(state="readonly" if self.game and not self.busy
                                     and not self.game.vpmu_only else "disabled")
        image = self.ready("runtime") or vpmu.BUILDER.is_file()
        self.patch_button.configure(text="Convert to VPMU..." if self.game and not self.game.uses_vpmu
                                    else "Patch for VPMU...")
        if self.game and self.game.uses_vpmu and self.game.table and not self.game.vpmu_only:
            self.switch_back.pack(side="left", after=self.engine_picker, padx=(0, 8))
        else:
            self.switch_back.pack_forget()
        has_table = self.game and self.game.active_table and Path(self.game.active_table).is_file()
        states = (
            (self.add_button, True),
            (self.batch_button, True),
            (self.switch_back, True),
            (self.patch_button, bool(self.game and (not platforms.external(self.game.imported_set)
                                                    or self.game.imported_set in vpmu_patch.WPC))),
            (self.image_button, True), (self.folder_button, image),
            (self.table_button, self.game is not None),
            (self.map_button, True),
            (self.remove_button, self.game is not None and self.game in self.saved),
            (self.play_button, True),
            (self.backglass_button, has_table and not Path(self.game.active_table).with_suffix(".directb2s").is_file()),
            (self.export_button, has_table and self.engine_ready(self.game) and Path(self.game.image).is_file()),
            (self.primary, self.next_step(self.checks)), (self.refresh, True),
            (self.browse, True), (self.standalone_button, True), (self.save_options, True), (self.save_cabinet, True),
            (self.load_profile_button, True), (self.tone_button, True), (self.cabinet_play, True),
            (self.backup_button, True), (self.restore_button, True),
            (self.clear_cache_button, True),
            (self.favorite_button, self.game is not None and self.game in self.saved),
            (self.art_button, self.game is not None and self.game in self.saved),
            (self.clear_art, self.game is not None and bool(self.game.artwork)),
        )
        for button, enabled in states:
            button.state(["!disabled"] if enabled and not self.busy else ["disabled"])
        self.show_supported_table()
        self.vpx_picker.configure(state="readonly" if self.vpx_choices and not self.busy else "disabled")
        for _, _, fix in self.labels.values():
            fix.state(["!disabled"] if not self.busy else ["disabled"])
        label, self.game_action, hint = self.game_step()
        missing_file = label in ("Locate image…", "Locate table…")
        self.play_button.configure(text="Click to fix" if missing_file else label)
        self.cabinet_play.configure(text="Click to fix" if missing_file else label)
        placement = "after" if missing_file else "before"
        self.game_actions.pack_configure(**{placement: self.play_hint})
        self.cabinet_play.pack_configure(**{placement: self.cabinet_status})
        if label == "Import image…":
            self.image_button.pack_forget()
        else:
            self.image_button.pack(side="left", before=self.folder_button, padx=(0, 8))
        if label in ("Choose table…", "Locate table…"):
            self.table_button.pack_forget()
        else:
            self.table_button.pack(side="left", before=self.backglass_button)
        self.play_hint.configure(text=hint)
        self.cabinet_status.configure(text=hint)
        vpx = self.checks.get("vpx")
        runtime, why = self.setup.vr
        has_vr_player = self.setup.vpx_executable(vr=True) is not None
        # only beside Play: not while a game is being added, located or set up
        if self.game_action == self.play and (has_vr_player or self.vr_var.get()):
            self.vr_check.pack(side="left", padx=(12, 0), after=self.export_button)
        else:
            self.vr_check.pack_forget()
        # off is always allowed, so a broken VR setup never blocks play
        self.vr_check.state(["!disabled"] if (runtime or self.vr_var.get()) and not self.busy else ["disabled"])
        lines = [vpx.detail.split(" · ", 1)[0] if vpx and vpx.state == "Ready"
                 else f"Requires {vpxsetup.NATIVE_PLAYER_REQUIREMENT}"]
        if self.vr_var.get() or (has_vr_player and not runtime):
            lines.append(f"VR: {runtime}" if runtime else f"VR unavailable. {why}")
        self.vpx_hint.configure(text="\n".join(lines))

    def default_engine_label(self):
        return {"unspike": "UnSpike", "vpmu": "VPMU"}.get(self.setup.settings.get("default_engine"), "Automatic")

    def change_default_engine(self, _event):
        value = ("auto", "unspike", "vpmu")[self.default_engine.current()]

        def save(settings):
            settings["default_engine"] = value
            return True

        try:
            self.setup.update_settings(save)
        except OSError as exc:
            self.default_engine.set(self.default_engine_label())
            messagebox.showerror("Default engine", str(exc), parent=self.root)

    def select_engine(self, _event):
        if self.game and not self.game.vpmu_only:
            self.edit_game(preferred_engine=("auto", "unspike", "vpmu")[self.engine_picker.current()])

    def engine_ready(self, game):
        if game.uses_vpmu:
            return self.vpmu_player_ready
        return self.ready(*REQUIRED_ROWS)

    def game_step(self):
        if self.game and not self.game.uses_vpmu and not self.ready("runtime"):
            return "Open Setup", lambda: self.open_tab(self.setup_page), "Verify the SPIKE 2 runtime in Setup."
        if not self.game:
            return "Import image…", self.choose_image, "Import a Stern card or a VPMU ROM ZIP. Build other ROM sets in Supported Tables."
        if not Path(self.game.image).is_file():
            repair = lambda: self.choose_image(expected=self.game)
            return "Locate image…", repair, "The saved image is missing. Locate it to restore this pairing."
        if not self.game.active_table or not Path(self.game.active_table).is_file():
            if platforms.external(self.game.imported_set):
                return "Choose VPMU table...", self.choose_table, f"Choose a VPMU table for {self.game.imported_set}."
            if self.game.uses_vpmu:
                return "Choose VPMU table...", self.choose_table, "Choose a ready-made table or use Patch for VPMU on an original."
            hint = ("The saved VPX table is missing. Choose it again." if self.game.active_table else
                    "Use Supported Tables to find a compatible release for this edition.")
            return ("Locate table…" if self.game.active_table else "Choose table…"), self.choose_table, hint
        if self.game.uses_vpmu and (issue := self.availability.issues.get(self.game)):
            return "Open Setup", lambda: self.open_tab(self.setup_page), issue
        if not self.engine_ready(self.game):
            return "Open Setup", lambda: self.open_tab(self.setup_page), "Complete the remaining setup checks."
        if self.game.uses_vpmu:
            return "Play", self.play, self.releases.play_hint()
        try:
            warnings = self.player.preflight(self.game)
        except ValueError as exc:
            return "Review cabinet layout", lambda: self.open_tab(self.cabinet_page), str(exc)
        done = ("Playing in VR: put on your headset. Close VPX to end the game." if self.vr_var.get()
                else "Close VPX to end the game.")
        play = "Play in VR" if self.vr_var.get() else "Play"
        return ("Try again" if self.same_game(self.game, self.launch_error_game) else play), self.play, (
            "\n".join(warnings) or done)

    def next_game_step(self):
        self.game_action()

    def toggle_vr(self):
        try:
            self.setup.set_vr(self.vr_var.get())
        except OSError as exc:
            self.vr_var.set(self.setup.vr_wanted())
            messagebox.showerror("Enable VR", str(exc), parent=self.root)
        self.update_buttons()

    def open_tab(self, page):
        if self.cabinet_mode:
            self.toggle_cabinet()
        self.tabs.select(page)

    def tab_changed(self, _event):
        if self.tabs.select() == str(self.dif_page):
            self.dif.sync_game()
        if self.tabs.select() == str(self.library_page):
            self.collection.refresh()
        if self.tabs.select() == str(self.cabinet_page):
            self.refresh_screens()
        if self.tabs.select() == str(self.dof_page):
            self.dof.refresh_async(scan=True)
        if self.tabs.select() == str(self.tables_page):
            self.filter_supported_tables()
        if self.tabs.select() == str(self.settings_page):
            self.refresh_cache_summary()
        self.update_buttons()

    def reload_library(self, select=None):
        self.saved = self.player.library()
        mode = self.library_filter.get()
        if mode == "Favorites":
            self.visible_games = [game for game in self.saved if game.favorite]
        elif mode == "Recently played":
            self.visible_games = sorted((game for game in self.saved if game.last_played),
                                        key=lambda game: game.last_played, reverse=True)
        else:
            self.visible_games = sorted(self.saved, key=lambda game: (not game.favorite, game.name.casefold()))
        # A worker that just ran (a setup check or a game) already checked these files.
        snapshot, self.file_snapshot = self.file_snapshot, None
        cached_sets, self.set_snapshot = self.set_snapshot, None
        self.presence = dict(snapshot or {})
        try:
            self.availability = readiness.Library(self.machines, self.saved, self.setup.settings,
                                                  self.releases.profile, self.file_present, cached_sets)
            if mode == readiness.REVIEW:
                self.visible_games = sorted(self.availability.conversions,
                                            key=lambda game: (self.availability.conversions[game], game.name))
                if select not in self.visible_games:
                    select = next(iter(self.visible_games), None)
            self.update_cards()
            self.library_hint.configure(text="" if self.visible_games else "No games in this view.")
            self.show_game(select)
        finally:
            self.presence = None
        self.reload_cabinet(select)
        if self.tabs.select() == str(self.library_page):
            self.collection.refresh()
        elif self.tabs.select() == str(self.tables_page):
            self.filter_supported_tables()

    def update_cards(self):
        """Reuse the existing card buttons. Tk widgets are slow to destroy and recreate."""
        cards = [card for _, card in self.card_buttons]
        for card in cards[len(self.visible_games):]:
            card.destroy()
        self.card_buttons = []
        for index, game in enumerate(self.visible_games):
            title = ("★ " if game.favorite else "") + game.name
            status = (self.availability.conversions[game] if self.library_filter.get() == readiness.REVIEW
                      else self.library_status(game))
            text = f"{title}\n{status}"
            command = lambda item=game: self.select_game(item)
            if index < len(cards):
                card = cards[index]
                card.configure(text=text, style="GameCard.TButton", command=command)
            else:
                card = ttk.Button(self.cards, text=text, style="GameCard.TButton", command=command)
                card.pack(fill="x", pady=(0, 5), padx=(0, 4))
                card.bind("<MouseWheel>", self.scroll_library)
            self.card_buttons.append((game, card))

    def file_present(self, path):
        """Look up a file in the current reload's snapshot. Unknown files are checked now."""
        if self.presence is None:
            return file_exists(path)
        if path not in self.presence:
            self.presence[path] = file_exists(path)
        return self.presence[path]

    def library_status(self, game):
        if self.busy and not self.checks:
            return "Checking…"  # the first setup check is still running
        if not self.file_present(game.image):
            return "Needs attention"
        if not game.active_table or not self.file_present(game.active_table):
            return "Needs table"
        if game.uses_vpmu:
            if self.vpmu_player_ready and self.availability.issues.get(game):
                return "Check VPMU setup"
            return "Ready with VPMU" if self.engine_ready(game) else "Needs VPX"
        return "Ready with UnSpike" if self.ready(*REQUIRED_ROWS) else "Needs setup"

    def scroll_library(self, event):
        self.library_canvas.yview_scroll(-int(event.delta / 120), "units")
        return "break"

    def select_game(self, game):
        if not self.busy and game != self.game:
            self.show_game(game)

    def remove_game(self):
        if not messagebox.askyesno("Remove pairing", f"Remove {self.game.name} from the library? "
                                   "An unused cached image will be deleted; source image and table files stay in place.",
                                   parent=self.root):
            return
        try:
            kept_image = self.player.remove(self.game)
        except OSError as exc:
            self.reload_library()
            messagebox.showerror("Remove pairing", str(exc), parent=self.root)
            return
        self.reload_library()
        if kept_image:
            self.summary.configure(text="Pairing removed. The cached image is in use and was kept; "
                                        f"delete it later if you no longer need it: {kept_image}")
        else:
            self.summary.configure(text="Pairing removed.")

    @staticmethod
    def same_game(left, right):
        return bool(left and right and (left.title, left.image) == (right.title, right.image))

    def show_game(self, game):
        if game != self.game and not self.same_game(game, self.game):
            self.launch_text.set("")
        self.game = game
        self.engine_picker.set(("VPMU" if game.vpmu_only else
                                {"auto": "Automatic", "unspike": "UnSpike", "vpmu": "VPMU"}[game.preferred_engine])
                               if game else "")
        for item, card in self.card_buttons:
            card.configure(style="SelectedCard.TButton" if game == item else "GameCard.TButton")
        self.game_title.configure(text=game.name if game else "Add a game")
        self.cabinet_title.configure(text=self.game_title["text"])
        self.favorite_button.configure(text="Remove favorite" if game and game.favorite else "Add favorite")
        facts, paths = [], []
        if game:
            version = game.image_version or image_version(Path(game.image).name)
            pair = f"VPX   {Path(game.active_table).name if game.active_table else 'Choose a table'}"
            platform = platforms.machine(game.imported_set).get("platform", "spike2")
            image = f"{platforms.data()[0].get(platform, 'Stern')}   {Path(game.image).name}"
            facts = [self.library_status(game)]
            if self.library_filter.get() == readiness.REVIEW and game in self.availability.conversions:
                facts.append(self.availability.conversions[game])
            if version:
                facts.append(f"Code {version}")
            if key := self.availability.sets.get(game, game.imported_set):
                facts.append(key)
                if not game.uses_vpmu and key in self.availability.maps:
                    facts.append("Conversion map available")
            if game.native_pack:
                paths.append("Shared ROM · UnSpike and VPMU")
            elif not game.imported_set:
                paths.append(card_label(game.image, game.title, self.setup.data))
            if game.last_played:
                try:
                    local = datetime.fromisoformat(game.last_played).astimezone()
                    facts.append(f"Last played {local:%b %d, %Y}")
                except ValueError:
                    pass
            paths.insert(0, f"Image  {game.image}")
            if game.table_release:
                paths.append(f"PAD release  {game.table_release}")
            if game.uses_vpmu and game.table:
                paths.append(f"PAD table  {game.table}")
            if game.active_table:
                paths.append(f"Table  {game.active_table}")
            if game.artwork:
                paths.append(f"Artwork  {game.artwork}")
        if game:
            facts = [pair + "\n" + image + "\n" + "  /  ".join(facts)]
        self.game_facts.configure(text="  ·  ".join(facts))
        self.cabinet_facts.configure(text="\n".join(facts))
        self.file_details.configure(text="\n".join(paths))
        self.show_preview(game)
        self.update_buttons()

    def preview_labels(self):
        return ((self.game_art, 130, 96), (self.cabinet_art, 440, 300))

    def show_preview(self, game):
        key = backglass.preview_key(game.active_table) if game else None
        identity = (game.title, game.artwork, key) if game else None
        if identity == self.preview_identity:
            return
        self.preview_identity = identity
        if self.preview_job:
            self.preview_job.cancel()
            self.preview_job = None
        for label, width, height in self.preview_labels():
            label.image = game_preview(self.root, game, width, height)
            label.configure(image=label.image or "")
        if key and not artwork_preview(self.root, game.artwork, 130, 96):
            self.preview_job = self.preview_executor.submit(backglass.thumbnail, key)
            self.root.after(60, self.finish_preview, self.preview_job)

    def finish_preview(self, job):
        if job is not self.preview_job:
            return
        if not job.done():
            self.root.after(60, self.finish_preview, job)
            return
        try:
            data = job.result()
        except Exception:
            self.setup.log.exception("Backglass preview failed")
            return
        for label, width, height in self.preview_labels():
            if preview := photo_preview(self.root, data, width, height):
                label.image = preview
                label.configure(image=preview)

    def toggle_details(self):
        self.details_open = not self.details_open
        if self.details_open:
            self.detail_panel.pack(fill="x", pady=(8, 0))
        else:
            self.detail_panel.pack_forget()
        self.details_button.configure(text="Hide details" if self.details_open else "Show details")

    def favorite(self):
        if self.game:
            self.edit_game(favorite=not self.game.favorite)

    def choose_artwork(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose local game artwork",
                                          filetypes=[("Game artwork", "*.png *.gif")])
        if path and (Path(path).suffix.casefold() not in {".png", ".gif"}
                     or not artwork_preview(self.root, path, 130, 96)):
            messagebox.showerror("Game artwork", "Choose a valid PNG or GIF under 12 MB.", parent=self.root)
        elif path:
            self.edit_game(artwork=str(Path(path).resolve()))

    def edit_game(self, **changes):
        try:
            self.reload_library(self.player.update_game(self.game, **changes))
        except OSError as exc:
            messagebox.showerror("Game library", str(exc), parent=self.root)

    def start(self, work, done, message, failed=None):
        if self.busy:
            return
        self.busy = True
        self.summary.configure(text=message)
        self.summary.pack_forget()
        self.activity_started = monotonic()
        for panel, _ in self.activity_widgets:
            panel.pack(fill="x")
        self.show_activity(message)
        self.update_buttons()

        def worker():
            try:
                self.results.put(("done", work(), done))
            except Exception as exc:
                self.setup.log.exception("Desktop operation failed")
                self.results.put(("error", exc, failed))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(80, self.finish)

    def report(self, message, playing):
        self.results.put(("progress", message, playing))

    def report_activity(self, message, done=None, total=None):
        self.results.put(("activity", message, (done, total)))

    def update_activity_detail(self):
        elapsed = int(monotonic() - self.activity_started)
        hours, seconds = divmod(elapsed, 3600)
        minutes, seconds = divmod(seconds, 60)
        clock = f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
        text = f"{self.activity_bytes}  ·  Elapsed {clock}" if self.activity_bytes else f"Elapsed {clock}"
        if text != self.activity_detail.get():
            self.activity_detail.set(text)

    def show_activity(self, message, done=None, total=None):
        self.activity_phase.set(message)
        measured = done is not None and bool(total)
        percent = min(100, int(done * 100 / total)) if measured else 0
        self.activity_bytes = ""
        if measured:
            scale, unit = (2**30, "GiB") if total >= 2**30 else (2**20, "MiB")
            self.activity_bytes = f"{done / scale:,.2f} / {total / scale:,.2f} {unit} ({percent}%)"
        mode = "determinate" if measured else "indeterminate"
        for _, bar in self.activity_widgets:
            if str(bar.cget("mode")) != mode:
                bar.stop()
                bar.configure(mode=mode, value=0)
                if not measured:
                    bar.start(16)
            if measured:
                bar.configure(value=percent)
        self.update_activity_detail()

    def show_launch_progress(self):
        index = LAUNCH_STAGES.index(self.last_stage)
        stages = "\n".join(
            ("✓  " if step < index else "›  " if step == index else "     ") + stage
            for step, stage in enumerate(LAUNCH_STAGES))
        self.launch_text.set(stages)

    def finish(self):
        while True:
            try:
                kind, value, extra = self.results.get_nowait()
            except queue.Empty:
                if not self.playing:
                    self.update_activity_detail()
                self.root.after(80, self.finish)
                return
            if kind == "activity":
                self.show_activity(value, *extra)
                continue
            if kind == "progress":
                self.show_activity(value)
                if self.launching and value in LAUNCH_STAGES:
                    self.last_stage = value
                    self.show_launch_progress()
                if extra:
                    self.playing = True
                    self.launch_text.set("Playing in Visual Pinball X")
                    self.root.withdraw()
                continue
            self.busy = False
            for panel, bar in self.activity_widgets:
                bar.stop()
                bar.configure(mode="determinate", value=0)
                panel.pack_forget()
            self.summary.pack(fill="x")
            if self.playing:
                self.playing = False
                self.root.deiconify()
                if self.cabinet_mode:
                    self.cabinet_list.focus_set()
            self.launching = False
            if kind == "done":
                extra(value)
            elif extra:
                extra(value)
            else:
                self.summary.configure(text=str(value))
                messagebox.showerror("SPIKE 2 VPX", str(value), parent=self.root)
            if kind == "error" and not self.checks:
                self.reload_library(self.game)  # replace the "Checking…" cards
            self.file_snapshot = None  # only the reload right after its job may use it
            self.set_snapshot = None
            self.update_buttons()
            return

    def check_again(self):
        self.start(self.with_library_snapshot(self.setup.checks), self.show_checks, "Checking this PC…")

    def recheck_after_dof(self):
        """Recheck after a DOF change without hashing the verified runtime files again."""
        runtime = self.checks.get("runtime")
        self.start(self.with_library_snapshot(lambda: self.setup.checks(verified_runtime=runtime)),
                   self.show_checks, "Checking this PC…")

    def with_library_snapshot(self, work):
        """Wrap setup work for a worker thread.

        Before the work, it prunes stale prepared tables (once per session). After the
        work, it checks which saved images and tables exist. The UI thread does neither.
        """
        def run():
            if self.prune_pending:
                self.prune_pending = False
                try:
                    self.player.prune_table_cache()
                except Exception:
                    self.setup.log.exception("Could not prune the prepared table cache")
            try:
                return work()
            finally:
                self.file_snapshot = self.library_files()
                if self.upgrade_rows is None:
                    self.upgrade_rows = batch.legacy_cards(self.player)
        return run

    def library_files(self):
        """Check each saved image and table once. Returns path -> exists."""
        games = self.player.library()
        self.set_snapshot = {game: collection.cached(game, self.setup.settings) for game in games}
        paths = {path for game in games
                 for path in (game.image, game.active_table, game.vpmu_table, game.original_table) if path}
        return {path: file_exists(path) for path in paths}

    def refresh_vpmu(self):
        self.releases.selected_player()
        self.reload_library(self.game)
        self.update_buttons()

    def show_checks(self, checks, *, prompt_vpx=True, stay_on_setup=False):
        self.checks = checks
        self.vpmu_player_ready = vpxsetup.native_player_supported(self.setup.vpx_executable())
        self.releases.selected_player()
        self.refresh_vpx_choices()
        self.vr_var.set(self.setup.vr_wanted())
        self.dof.assessment = self.setup.dof_assessment
        dof_action_labels = {
            "import_dof": "Import existing configuration…",
            "repair_dof": "Repair configuration…",
            "configure_dof": "Configure DOF…",
        }
        for key, check in checks.items():
            if key not in self.labels:
                continue
            status, detail, fix = self.labels[key]
            status.configure(text=check.state)
            detail.configure(text=check.detail)
            if key == "dof":
                if check.action:
                    fix.configure(text=dof_action_labels.get(check.action, "Configure DOF…"))
                    fix.grid()
                else:
                    fix.grid_remove()
                continue
            if check.controller_install:
                fix.configure(text="Switch table controller…" if check.action == "switch_controller"
                              else "Repair table controller")
                fix.grid()
            elif check.state in ("Missing", "Repair needed") and (check.action or key == "vpx"):
                fix.configure(text="Click to fix")
                fix.grid()
            else:
                fix.grid_remove()
        required_states = {checks[k].state for k in REQUIRED_ROWS if k in checks}
        if self.ready(*REQUIRED_ROWS):
            summary = "Setup complete."
            if not stay_on_setup and (self.first_check or self.tabs.select() == str(self.setup_page)):
                self.tabs.select(self.games_page)
        elif required_states & {"Setup failed", "Check failed"}:
            summary = "Review the setup logs, then retry or check again."
        else:
            summary = "Follow the instructions beside each item that needs attention."
        self.first_check = False
        self.reload_library(self.game)
        self.summary.configure(text=summary)
        self.primary.configure(text="Retry setup" if "Setup failed" in required_states else
                               "Repair" if "Repair needed" in required_states else "Set up")
        if prompt_vpx and not self.vpx_prompted and checks["vpx"].state == "Missing" and not self.vpx_choices:
            self.root.after_idle(self.prompt_for_vpx)
        if self.upgrade_rows:
            self.root.after_idle(self.offer_rom_upgrade)

    def offer_rom_upgrade(self):
        if not self.upgrade_rows:
            return
        if self.busy or self.root.grab_current() is not None:
            self.root.after(500, self.offer_rom_upgrade)
            return
        rows, self.upgrade_rows = self.upgrade_rows, []
        batch_ui.Dialog(self, upgrade=rows)

    def prompt_for_vpx(self):
        if self.vpx_prompted or self.busy or self.checks["vpx"].state != "Missing":
            return
        self.choose_vpx()

    @staticmethod
    def next_step(checks):
        steps = {key: check for key, check in checks.items()
                 if key in REQUIRED_ROWS and check.action and not check.controller_install}
        for key, check in steps.items():
            if check.state == "Setup failed":
                return key, check.action
        return next(((key, check.action) for key, check in steps.items()), None)

    def run_setup_steps(self, checks):
        while (step := self.next_step(checks)):
            key, action = step
            checks = self.setup.repair(key, action, progress=self.report_activity)
            if checks[key].state == "Setup failed":
                break
        return checks

    def repair(self):
        self.start(self.with_library_snapshot(lambda: self.run_setup_steps(self.setup.checks())),
                   self.setup_finished, "Setting up this PC…")

    def setup_finished(self, checks):
        self.show_checks(checks, prompt_vpx=False)
        self.prompt_for_vpx()

    def fix_setup_item(self, key):
        check = self.checks[key]
        if key == "vpx":
            self.choose_vpx()
        elif key == "dof":
            self.open_tab(self.dof_page)
            if check.action == "import_dof":
                self.dof.open_migration_dialog(mode="import")
            elif check.action == "repair_dof":
                self.dof.open_migration_dialog(mode="repair")
        elif check.action:
            if check.action == "switch_controller" and not messagebox.askyesno(
                    "Switch table controller",
                    f"The table controller is registered to this copy:\n\n{check.controller_install}\n\n"
                    "Close Visual Pinball X and any game using that copy before switching. "
                    "Use the table controller bundled with this copy instead?",
                    parent=self.root, default=messagebox.NO):
                return
            self.start(self.with_library_snapshot(
                lambda: self.setup.repair(key, check.action, progress=self.report_activity,
                                          controller_install=check.controller_install)),
                self.show_checks, f"Setting up {ROWS[key]}…")

    def choose_vpx(self):
        self.vpx_prompted = True
        # A file dialog, so the players show: picking any file picks its folder.
        path = filedialog.askopenfilename(parent=self.root, title="Choose a Visual Pinball X player",
                                          filetypes=[("Visual Pinball X", "VPinballX*.exe"),
                                                     ("All files", "*.*")])
        if not path:
            return
        self.save_vpx_selection(path)

    def choose_vpx_version(self, _event):
        exe = self.vpx_choices.get(self.vpx_choice.get())
        if exe and exe != self.setup.vpx_executable() and not self.busy:
            self.save_vpx_selection(exe)

    def save_vpx_selection(self, path):
        def work():
            self.setup.choose_vpx(path)
            return {
                **self.checks,
                "vpx": self.setup.check_vpx(),
                "dof": self.setup.probe("dof", self.setup.check_dof),
            }

        self.start(self.with_library_snapshot(work), lambda checks: self.show_checks(checks, stay_on_setup=True),
                   "Checking the selected VPX installation and DOF configuration…")

    def choose_image(self, expected=None):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a Stern card or VPMU ROM ZIP",
                                          filetypes=[("SD-card images and ZIP archives", "*.raw *.zip"),
                                                     ("All files", "*.*")])
        if path:
            self.load_image(path, expected)

    def get_image(self):
        webbrowser.open(STERN_IMAGES)

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, title="Choose an SD-card image folder")
        if not folder:
            return
        try:
            candidates = folder_images(folder)
        except OSError as exc:
            messagebox.showerror("Choose folder", str(exc), parent=self.root)
            return
        if not candidates:
            messagebox.showinfo("Choose folder", "This folder contains no .raw images.", parent=self.root)
            return
        if len(candidates) == 1:
            self.load_image(candidates[0])
            return
        if self.game:
            try:
                match = play_spike2.card_in_folder(Path(folder), self.game.title)
            except ValueError:
                pass
            else:
                self.load_image(match)
                return
        self.pick_candidate(candidates)

    def pick_candidate(self, candidates):
        dialog = tk.Toplevel(self.root)
        dialog.title("Choose an image")
        dialog.geometry("580x320")
        dialog.transient(self.root)
        pane = ttk.Frame(dialog, padding=12)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text="This folder has several .raw images. Choose one to inspect.").pack(anchor="w")
        choices = tk.Listbox(pane, exportselection=False)
        choices.pack(fill="both", expand=True, pady=8)
        for path in candidates:
            choices.insert("end", path.name)

        def accept(_event=None):
            selected = choices.curselection()
            if selected:
                dialog.destroy()
                self.load_image(candidates[selected[0]])

        choices.bind("<Double-1>", accept)
        choices.bind("<Return>", accept)
        ttk.Button(pane, text="Choose image", command=accept).pack(side="right")
        ttk.Button(pane, text="Cancel", command=dialog.destroy).pack(side="right", padx=8)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        choices.selection_set(0)
        choices.focus_set()
        dialog.grab_set()

    def load_image(self, path, expected=None):
        def work():
            image, note = self.player.prepare_image(path, expected, progress=self.report_activity)
            self.report_activity("Saving the game to the library…")
            image, removed_version = self.player.install_image(image, expected)
            return image, removed_version, note

        def done(result):
            image, removed_version, note = result
            self.reload_library(image)
            summary = f"{image.name} · image verified."
            if image.imported_set:
                summary = f"{image.name} - VPMU set {image.imported_set} verified."
            elif Path(path).suffix.casefold() == ".zip":
                summary += " Cached a compact image."
            if removed_version:
                summary += f" Removed the older {removed_version} import."
            self.summary.configure(text=(summary + " " + note).strip())
            if not image.imported_set:
                self.identify_card_build(image)

        message = "Opening the ZIP archive…" if Path(path).suffix.casefold() == ".zip" else (
            "Inspecting the SD-card image…")
        self.start(work, done, message)

    def identify_card_build(self, game):
        dialog = tk.Toplevel(self.root)
        dialog.title("Identify card build")
        dialog.transient(self.root)
        pane = ttk.Frame(dialog, padding=12)
        pane.pack(fill="both", expand=True)
        ttk.Label(pane, text=f"Reading the card checksum for {game.name}.").pack(anchor="w")
        bar = ttk.Progressbar(pane, mode="determinate", length=320)
        bar.pack(fill="x", pady=8)
        cancelled = threading.Event()
        updates = queue.SimpleQueue()

        def cancel():
            cancelled.set()
            dialog.destroy()

        ttk.Button(pane, text="Cancel", command=cancel).pack(anchor="e")
        dialog.protocol("WM_DELETE_WINDOW", cancel)

        def worker():
            try:
                hash_image(game.image, self.setup.data, lambda done, total: updates.put((done, total)),
                           cancelled.is_set)
            except OSError as exc:
                self.setup.log.warning("Could not identify the card build: %s", exc)

        thread = threading.Thread(target=worker, name="card-checksum", daemon=True)
        thread.start()

        def refresh():
            if cancelled.is_set():
                return
            while not updates.empty():
                done, total = updates.get()
                bar.configure(maximum=max(1, total), value=done)
            if thread.is_alive():
                dialog.after(100, refresh)
            else:
                dialog.destroy()
                if self.same_game(self.game, game):
                    self.show_game(self.game)

        dialog.after(100, refresh)

    def choose_map_variant(self, matches):
        ready = threading.Event()
        result = [None]

        def prompt():
            dialog = tk.Toplevel(self.root)
            dialog.title("Choose table version")
            dialog.geometry("620x320")
            dialog.transient(self.root)
            pane = ttk.Frame(dialog, padding=12)
            pane.pack(fill="both", expand=True)
            ttk.Label(pane, text="More than one table map matches this VPX file. Choose one:").pack(anchor="w")
            choices = tk.Listbox(pane, exportselection=False)
            choices.pack(fill="both", expand=True, pady=8)
            for title, info in matches:
                name = (info.get("table") or {}).get("name") or title
                builds_on = info.get("builds_on") or padvpx.maps_json(info).get("builds_on")
                suffix = f" (builds on {info['output']})" if isinstance(builds_on, dict) and info.get("output") else ""
                choices.insert("end", f"{name} [{title}]{suffix}")

            def finish(choice):
                result[0] = choice
                dialog.destroy()
                ready.set()

            def accept(_event=None):
                selected = choices.curselection()
                if selected:
                    finish(matches[selected[0]])

            choices.bind("<Double-1>", accept)
            choices.bind("<Return>", accept)
            dialog.protocol("WM_DELETE_WINDOW", lambda: finish(None))
            ttk.Button(pane, text="Choose map", command=accept).pack(side="right")
            ttk.Button(pane, text="Cancel", command=lambda: finish(None)).pack(side="right", padx=8)
            dialog.bind("<Escape>", lambda _event: finish(None))
            choices.selection_set(0)
            choices.focus_set()
            dialog.grab_set()

        self.root.after(0, prompt)
        ready.wait()
        return result[0]

    def patch_vpmu(self, path=None):
        game = self.game
        wizard = add_table_ui.Wizard(self, expected=game.imported_set, expected_game=game.name, convert=True)
        wizard.image.set(game.image)
        wizard.table.set(path or game.original_table or game.vpmu_original or "")

    def restore_unspike(self):
        game = self.game
        if not game or game.vpmu_only or not game.table:
            return
        if not Path(game.table).is_file():
            messagebox.showerror("UnSpike", "The previous UnSpike table is missing. Locate it first.", parent=self.root)
            return
        self.edit_game(preferred_engine="unspike")

    def choose_table(self):
        game = self.game
        path = filedialog.askopenfilename(parent=self.root, title=f"Choose a VPX table for {game.name}",
                                          filetypes=[("Visual Pinball X table", "*.vpx")])
        if not path:
            return

        def work():
            prepared = self.player.prepare_table(game, path, self.report, choose_map=self.choose_map_variant)
            self.player.save(prepared)
            return prepared

        def done(prepared):
            self.reload_library(prepared)
            side_vbs = Path(prepared.active_table).with_suffix(".vbs")
            if side_vbs.is_file():
                self.summary.configure(
                    text=f"Saved {prepared.name}. Note: {side_vbs.name} is beside it and VPX runs that script instead."
                )
            else:
                self.summary.configure(text=f"Saved {prepared.name} to the game library.")

        self.start(work, done, "Checking table compatibility…")

    def choose_table_map(self):
        path = filedialog.askopenfilename(parent=self.root, title="Import a JSON table map",
                                          filetypes=[("Table map", "*.json")])
        if not path:
            return

        def work():
            self.player.import_table_map(path)
            return supported_tables(self.setup.data / "maps")

        def done(rows):
            self.table_rows = rows
            self.compat_view.set(False)
            self.previous_platform = platforms.ALL
            self.table_platform.current(0)
            if self.table_filter.get():
                self.table_filter.set("")
            else:
                self.filter_supported_tables()
            self.summary.configure(text="Map imported into Supported Tables.")

        self.start(work, done, "Checking the table map…")

    def play(self, trial=None):
        game = trial or self.game
        try:
            if trial:
                previous = add_table.existing_pairing(self.player, game)
                signatures = add_table.inputs(game, Path(game.vpmu_table))
            warnings = self.player.preflight(game)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Before playing", str(exc), parent=self.root)
            self.update_buttons()
            return
        if warnings and not messagebox.askokcancel("VPMU script" if game.uses_vpmu else "Backglass setup", "\n".join(warnings) +
                                                  "\n\nContinue playing?", parent=self.root):
            return
        display_changes = None
        if game.uses_vpmu:
            try:
                display_changes = self.player.vpmu_display_plan(game)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                messagebox.showerror("VPMU display", str(exc), parent=self.root)
                return
            existing = [change.path for change in display_changes if change.before is not None]
            if existing and not messagebox.askokcancel(
                    "VPMU display", "Replace these display files? Other settings in them will not be retained. "
                    "Backups will be created first.\n\n"
                    + "\n".join(map(str, existing)), parent=self.root):
                return

        self.launching = True
        self.launch_error_game = None
        self.last_stage = "Checking files"
        self.launch_text.set("›  Checking files")

        def done(code):
            self.launch_text.set("")
            self.refresh_cache_summary()
            attention = self._recent_log_attention()
            if code:
                text = f"VPX exited with code {code}. Open logs in Settings for details."
                if attention:
                    text = f"{text} {attention}"
                failed(RuntimeError(text))
            elif attention:
                self.summary.configure(text=f"Game ended. {attention}")
            else:
                self.summary.configure(text="Game ended. The runtime has stopped.")
            if trial:
                if not code and messagebox.askyesno("Test play finished",
                        "Switch this game to the tested VPMU copy? No keeps the current UnSpike pairing.",
                        parent=self.root, default="no"):
                    try:
                        add_table.save_trial(self.player, game, previous, signatures)
                        self.library_filter.set("All games")
                    except (OSError, ValueError) as exc:
                        messagebox.showerror("Save VPMU pairing", str(exc), parent=self.root)
                elif not code:
                    self.summary.configure(text=f"Pairing unchanged. Test copy at {game.vpmu_table}")
            updated = next((row for row in self.player.library() if row.title == game.title
                            and row.image == game.image), game)
            self.reload_library(updated)

        def failed(error):
            text = str(error)
            if getattr(self.player, "last_session_started", False):
                attention = self._recent_log_attention()
                if attention and attention not in text:
                    text = f"{text}\n{attention}"
            self.launch_error_game = game
            self.summary.configure(text=text)
            self.launch_text.set(f"Stopped at {self.last_stage.lower()}\n{text}")
            self.reload_library(self.game)

        self.start(self.with_library_snapshot(lambda: self.player.play(game, self.report,
                                                                       display_changes=display_changes)),
                   done, f"Starting {game.name}…", failed)

    def attach_backglass(self):
        game = self.game
        path = filedialog.askopenfilename(parent=self.root, title="Choose a backglass for this table",
                                          filetypes=[("B2S backglass", "*.directb2s")])
        if path:
            def done(_):
                self.show_preview(game)
                self.summary.configure(text="Backglass attached to the prepared table.")

            self.start(lambda: self.player.attach_backglass(game, path), done, "Checking the backglass file…")

    def export_game(self):
        game = self.game
        path = filedialog.asksaveasfilename(parent=self.root, title="Export a front-end launch script",
                                           defaultextension=".bat", initialfile=f"{game.name.replace(':', ' -')}.bat",
                                           filetypes=[("Windows launch script", "*.bat *.cmd")])
        if not path:
            return

        def done(warnings):
            text = "Set the game’s Application Path in LaunchBox to this script. It waits until VPX closes."
            if warnings:
                text += "\n\n" + "\n".join(warnings)
            self.summary.configure(text=f"Exported {Path(path).name}.")
            messagebox.showinfo("Launch script exported", text, parent=self.root)

        self.start(lambda: self.player.export(game, path), done, "Validating and exporting the pairing…")

    def save_layout(self):
        self.refresh_screens()
        try:
            self.player.save_layout(self.selected_layout(), self.screens, self.profile.get())
        except (OSError, ValueError) as exc:
            messagebox.showerror("Save display layout", str(exc), parent=self.root)
        else:
            self.summary.configure(text=f"{self.profile.get()} display profile saved and active.")
            self.check_layout()
        self.update_buttons()

    def choose_audio_output(self):
        self.start(native_session.audio_outputs, self._audio_output_dialog, "Reading Windows audio outputs…")

    def _audio_output_dialog(self, outputs):
        saved = native_session.audio_output_id(self.setup.settings)
        choices = {"": "Windows default"}
        choices.update(sorted(outputs.items(), key=lambda item: (item[1].casefold(), item[0])))
        if saved not in choices:
            choices[saved] = "Saved output (currently unavailable)"
        names = Counter(choices.values())
        labels = [f"{name} ({endpoint})" if names[name] > 1 else name for endpoint, name in choices.items()]
        endpoints = list(choices)

        dialog = tk.Toplevel(self.root)
        dialog.title("UnSpike audio output")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Use this output the next time an UnSpike game starts.").pack(anchor="w")
        selection = ttk.Combobox(body, state="readonly", values=labels, width=56)
        selection.pack(fill="x", pady=(8, 12))
        selection.current(endpoints.index(saved))

        def save():
            endpoint = endpoints[selection.current()]

            def change(settings):
                if endpoint:
                    settings[native_session.AUDIO_OUTPUT_SETTING] = endpoint
                else:
                    settings.pop(native_session.AUDIO_OUTPUT_SETTING, None)
                return True

            try:
                self.setup.update_settings(change)
            except OSError as exc:
                messagebox.showerror("UnSpike audio output", str(exc), parent=dialog)
                return
            self.summary.configure(text="UnSpike audio output saved.")
            dialog.destroy()

        actions = ttk.Frame(body)
        actions.pack(anchor="e")
        ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Save output", command=save).pack(side="left")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()
        selection.focus_set()

    def save_settings(self):
        try:
            volume = self.volume.get()
            if not 0 <= volume <= 100:
                raise ValueError("Enter a game volume from 0 to 100.")
            self.player.save_preferences(volume, self.vpx_arguments.get())
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showerror("Save settings", str(exc), parent=self.root)
        else:
            self.summary.configure(text="Settings saved.")
            self.check_settings()
            self.refresh_vpmu()

    def saved_volume(self):
        volume = self.setup.settings.get("volume", 100)
        return volume if isinstance(volume, int) and 0 <= volume <= 100 else 100

    def check_settings(self):
        try:
            shown = (self.volume.get(), self.vpx_arguments.get())
        except tk.TclError:          # a volume that isn't a number yet
            shown = None
        self.settings_unsaved.show(shown != self.saved_settings())

    def saved_settings(self):
        """(volume, VPX launch arguments) as saved, in the Settings tab's order."""
        return self.saved_volume(), self.player.vpx_arguments()

    def revert_settings(self):
        for variable, value in zip((self.volume, self.vpx_arguments), self.saved_settings()):
            variable.set(value)

def main():
    root = tk.Tk()
    root.withdraw()
    if os.name == "nt":
        root.iconbitmap(default=str(Path(__file__).resolve().parent / "assets" / "spike2_vpx.ico"))
    try:
        setup = Setup()
        # A second setup window must not share an active download or import.
        import msvcrt

        with setup.window_lock_path.open("a+b") as lock:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                messagebox.showinfo("SPIKE 2 VPX", "SPIKE 2 VPX is already open.", parent=root)
                return
            setup.settings = setup._read_settings()
            PlayerWindow(root, setup, auto_setup="--setup" in sys.argv[1:])
            root.deiconify()
            root.mainloop()
    except OSError as exc:
        messagebox.showerror("SPIKE 2 VPX", f"SPIKE 2 VPX could not open.\n\n{exc}", parent=root)


if __name__ == "__main__":
    main()
