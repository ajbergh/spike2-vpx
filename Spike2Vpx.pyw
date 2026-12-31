"""SPIKE 2 VPX desktop player."""

import os
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import queue
import subprocess
import threading
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from spike2_vpx.player import STERN_IMAGES, Player, artwork_paths, folder_images, image_version
from spike2_vpx_setup import REQUIRED_ROWS, ROWS, Setup
from spike2_vpx import (add_table_ui, advice, auto_pov, backglass, batch_ui, cabinet, collection, community, dof,
                        dof_overlay, platforms, readiness, standalone, standalone_ui, support, versions, vpmu,
                        vpmu_display, vpmu_library, vpx)


LAUNCH_STAGES = ("Checking files", "Opening VPX with VPMU")
LAUNCH_NOTE = ("This window hides while you play and comes back when you close VPX. "
               "The first start of a game can take a while.")
BACKGROUND, SURFACE, TEXT, MUTED, ACCENT = "#11151c", "#1b2330", "#edf2f7", "#acbbcd", "#79ddc5"
BROWSE_VPX = "Browse for VPX…"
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


def parse_led_level(raw, label):
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Enter whole percentages between 0 and 100 for {label}.") from exc
    if not 0 <= value <= 100:
        raise ValueError(f"{label} must be between 0 and 100%.")
    return value


def configure_style(root):
    root.configure(background=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=BACKGROUND, foreground=TEXT,
                    bordercolor="#46556a", lightcolor=SURFACE, darkcolor=SURFACE,
                    fieldbackground=SURFACE, selectbackground="#334a60", selectforeground=TEXT,
                    arrowcolor=TEXT, insertcolor=TEXT, troughcolor=BACKGROUND)
    style.configure("Heading.TLabel", font=("Segoe UI", 26, "bold"))
    style.configure("Corner.TButton", padding=(6, 3), width=0)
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
              foreground=[("selected", ACCENT)], padding=[("selected", (10, 7))],
              expand=[("selected", (1, 3, 1, 0))])
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, rowheight=30)
    style.configure("Treeview.Heading", background=SURFACE, foreground=TEXT)
    style.map("Treeview", background=[("selected", "#355570")], foreground=[("selected", TEXT)])
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE)],
              selectbackground=[("readonly", SURFACE)], selectforeground=[("readonly", TEXT)])
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*Text.background", SURFACE)
    root.option_add("*Text.foreground", TEXT)
    root.option_add("*Text.insertBackground", TEXT)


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
    def __init__(self, root, setup):
        self.root = root
        self.setup = setup
        self.player = Player(setup)
        self.results = queue.Queue()
        self.saved = []
        self.installed = []  # ROM sets found by the last setup check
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
        self.tabs.add(self.tables_page, text="Supported Tables")
        self.tabs.add(self.setup_page, text="Setup")
        self.tabs.add(self.cabinet_page, text="Cabinet")
        self.tabs.add(self.dof_page, text="DOF")
        self.tabs.add(self.settings_page, text="Settings")

        corner = ttk.Frame(page)  # beside the tabs, so they cost no height
        corner.place(in_=self.tabs, relx=1.0, y=0, anchor="ne")
        self.help_button = ttk.Button(corner, text="Help", style="Corner.TButton",
                                      command=lambda: webbrowser.open(advice.GUIDE))
        self.help_button.pack(side="left")
        ttk.Button(corner, text="Credits…", style="Corner.TButton", command=self.show_credits).pack(
            side="left", padx=4)
        ttk.Button(corner, text="Cabinet · F11", style="Corner.TButton", command=self.toggle_cabinet).pack(side="left")

        self.build_games()
        self.build_supported_tables()
        self.build_setup()
        self.build_cabinet()
        self.dof = dof.DofPage(
            self.root,
            self.dof_page,
            setup=self.setup,
            on_changed=self.recheck_after_dof,
        )
        self.build_settings()
        self.build_cabinet_mode()

        status = ttk.Frame(page)
        status.pack(side="bottom", fill="x", pady=(12, 0), before=self.tabs)
        self.setup_button = ttk.Button(status, text="Open Setup", style="Fix.TButton",
                                       command=lambda: self.open_tab(self.setup_page))
        self.summary = ttk.Label(status, wraplength=650, justify="left")
        self.summary.pack(fill="x")
        self.build_activity(status)
        self.tabs.select(self.setup_page)
        # Start the check first: while it runs, cards say "Checking…" instead of
        # reading every image and table on the UI thread before the window appears.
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
        self.add_button = ttk.Button(header, text="Add game…", command=lambda: add_table_ui.Wizard(self))
        self.add_button.pack(side="right")
        shelf = ttk.Frame(library)
        shelf.pack(fill="both", expand=True)
        self.library_filter = tk.StringVar(value="All games")
        filters = ttk.Combobox(library, textvariable=self.library_filter,
                               values=("All games", "Favorites", "Recently played"),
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
        manage = ttk.Frame(library)
        manage.pack(fill="x", pady=(10, 0))
        self.batch_button = ttk.Button(manage, text="Add many games…", command=lambda: batch_ui.Dialog(self))
        self.batch_button.pack(side="left")
        self.remove_button = ttk.Button(manage, text="Remove game…", command=self.remove_game)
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
        image = self.image_frame = ttk.LabelFrame(detail, text="Game software", padding=10)
        image.pack(fill="x", pady=(0, 8))
        images = ttk.Frame(image)
        images.pack(fill="x", pady=(8, 0))
        self.image_button = ttk.Button(images, text="Import game software…", command=self.choose_image)
        self.image_button.pack(side="left", padx=(0, 8))
        self.folder_button = ttk.Button(images, text="Choose folder…", command=self.choose_folder)
        self.folder_button.pack(side="left", padx=(0, 8))
        ttk.Button(images, text="Get from Stern", command=self.get_image).pack(side="left")

        table = self.table_frame = ttk.LabelFrame(detail, text="Prepare table", padding=10)
        table.pack(fill="x", pady=(0, 8))
        pairing = ttk.Frame(table)
        pairing.pack(fill="x", pady=(8, 0))
        self.table_button = ttk.Button(pairing, text="Choose table…", command=self.choose_table)
        self.table_button.pack(side="left")
        self.backglass_button = ttk.Button(pairing, text="Attach backglass…", command=self.attach_backglass)
        self.backglass_button.pack(side="left", padx=(8, 0))
        pov = ttk.Frame(table)
        pov.pack(fill="x", pady=(8, 0))
        self.auto_pov_button = ttk.Button(pov, text="Auto POV…", command=self.auto_pov)
        self.auto_pov_button.pack(side="left")
        self.revert_pov_button = ttk.Button(pov, text="Revert POV", command=self.revert_pov)
        self.revert_pov_button.pack(side="left", padx=(8, 0))
        self.pov_hint = ttk.Label(table, style="Hint.TLabel", wraplength=420, justify="left")
        self.pov_hint.pack(anchor="w", pady=(6, 0))
        lighting = ttk.Frame(table)
        lighting.pack(fill="x", pady=(8, 0))
        self.light_levels_button = ttk.Button(lighting, text="LED light levels…", command=self.edit_light_levels)
        self.light_levels_button.pack(side="left")
        self.light_levels_hint = ttk.Label(lighting, style="Hint.TLabel")
        self.light_levels_hint.pack(side="left", padx=(8, 0))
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
        tools = self.tools_frame = ttk.Frame(detail)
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
        self.launch_label = ttk.Label(detail, textvariable=self.launch_text, style="Hint.TLabel",
                                      wraplength=460, justify="left")
        self.launch_label.pack(anchor="w", pady=(5, 0))
        self.launch_fix = ttk.Button(detail)  # shown under a failed start
        # shown in place of the panels above while no game is selected
        self.guide = ttk.Frame(detail)
        self.guide_steps = ttk.Label(self.guide, wraplength=440, justify="left")
        self.guide_steps.pack(anchor="w", pady=(8, 16))
        self.guide_import = ttk.Button(self.guide, text="Import game software only…", command=self.choose_image)
        self.guide_import.pack(anchor="w")

    def build_supported_tables(self):
        page = self.tables_page
        header = ttk.Frame(page)
        header.pack(fill="x")
        ttk.Label(header, text="Supported Tables", style="Section.TLabel").pack(side="left")
        self.catalog_add = ttk.Button(header, text="Add game…", command=self.add_selected_table)
        self.catalog_add.pack(side="right")
        ttk.Label(page, text="The ROM sets VPMU supports. Choose your game, then Add game.",
                  style="Hint.TLabel").pack(anchor="w", pady=(4, 10))
        search = ttk.Frame(page)
        search.pack(fill="x", pady=(0, 8))
        self.table_filter = tk.StringVar()
        self.table_platform = ttk.Combobox(search, values=platforms.manufacturers(), state="readonly", width=20)
        self.table_platform.current(0)
        self.table_platform.pack(side="left")
        self.table_platform.bind("<<ComboboxSelected>>", self.filter_supported_tables)
        ttk.Label(search, text="Search").pack(side="left", padx=(10, 0))
        ttk.Entry(search, textvariable=self.table_filter).pack(side="left", fill="x", expand=True,
                                                               padx=(10, 0))
        results = ttk.Frame(page)
        results.pack(fill="both", expand=True)
        self.machines = community.platform_listings()
        self.availability = readiness.Library((), {}, self.releases.profile, file_exists)
        columns = ("maker", "table", "identifier")
        self.catalog = ttk.Treeview(results, columns=columns, show="headings", selectmode="browse")
        for key, label, width in (("maker", "Manufacturer", 190), ("table", "Game", 420),
                                  ("identifier", "ROM set", 160)):
            self.catalog.heading(key, text=label)
            self.catalog.column(key, width=width, stretch=key == "table")
        scroll = ttk.Scrollbar(results, orient="vertical", command=self.catalog.yview)
        self.catalog.configure(yscrollcommand=scroll.set)
        self.catalog.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        footer = ttk.Frame(page)
        footer.pack(fill="x", pady=(10, 0))
        self.catalog_detail = ttk.Label(footer, style="Hint.TLabel", wraplength=530)
        self.catalog_detail.pack(side="left", fill="x", expand=True)
        self.table_page_button = ttk.Button(footer, text="Open source", command=self.open_table_page)
        self.table_page_button.pack(side="right", padx=(12, 0))
        self.build_rom = ttk.Button(footer, text="Build ROM set...", command=self.build_selected_rom)
        self.catalog_rows = {}
        self.catalog.bind("<<TreeviewSelect>>", self.show_supported_table)
        self.table_filter.trace_add("write", self.filter_supported_tables)
        self.filter_supported_tables()

    def filter_supported_tables(self, *_):
        terms = self.table_filter.get().replace("_", " ").casefold().split()
        chosen = self.table_platform.get()
        selected = self.catalog.selection()
        self.catalog_rows = {}
        self.catalog.delete(*self.catalog.get_children())
        for key, row, maker, title, identifier in community.table_catalog(self.machines):
            if chosen not in (platforms.ALL_MAKERS, maker):
                continue
            description = f"{maker} {row.platform} {title} {identifier} {row.detail}"
            if not all(term in description.replace("_", " ").casefold() for term in terms):
                continue
            self.catalog_rows[key] = row
            self.catalog.insert("", "end", iid=key, values=(maker, title, identifier))
        if selected and selected[0] in self.catalog_rows:
            self.catalog.selection_set(selected[0])
        self.show_supported_table()

    def selected_catalog_table(self):
        selected = self.catalog.selection()
        return self.catalog_rows.get(selected[0]) if selected else None

    def add_selected_table(self):
        row = self.selected_catalog_table()
        if not row:
            add_table_ui.Wizard(self)
        elif platforms.machine(row.rom).get("platform") == "spike1":
            self.build_selected_rom()
        else:
            add_table_ui.Wizard(self, expected=row.rom)

    def show_supported_table(self, _event=None):
        row = self.selected_catalog_table()
        build_only = bool(row) and platforms.machine(row.rom).get("platform") == "spike1"
        self.catalog_add.state(["disabled" if self.busy or build_only else "!disabled"])
        self.build_rom.pack_forget()
        if row:
            if row.platform != platforms.SPIKE2 and not platforms.built_in_vpmu(row.rom):
                self.build_rom.pack(side="right", before=self.table_page_button)
                self.build_rom.state(["disabled" if self.busy else "!disabled"])
            details = [f"{row.title}  |  {row.platform}", row.detail]
            if row.rom and not build_only:
                details.append(self.availability.action(row.rom))
            if row.rom and platforms.built_in_vpmu(row.rom):
                details.append("Make the ROM set with Add a game in VPMU, then import its ZIP.")
            self.catalog_detail.configure(text="\n".join(details))
        else:
            count = len(self.catalog.get_children())
            self.catalog_detail.configure(text=f"{count} entries" if count else "No entries match this search.")
        self.table_page_button.state(["!disabled"] if row and row.link else ["disabled"])

    def build_selected_rom(self):
        row = self.selected_catalog_table()
        if self.busy or not row:
            return
        key = row.rom
        if platforms.machine(key).get("platform") == "pedretti":
            paths = filedialog.askopenfilenames(parent=self.root, title="Select the kit card, game and updates")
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
        if row and row.link:
            webbrowser.open(row.link)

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
        ttk.Label(requirements, text=f"Windows x64 with {vpx.PLAYER_REQUIREMENT}.",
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
        self.refresh = ttk.Button(actions, text="Check again", command=self.check_again)
        self.refresh.pack(side="left", padx=8)
        ttk.Button(actions, text="Open logs", command=self.open_logs).pack(side="right")
        version_row = ttk.Frame(self.setup_page)
        version_row.pack(fill="x", pady=(10, 0), before=actions)
        ttk.Label(version_row, text="Visual Pinball X").pack(side="left", padx=(8, 0))
        self.vpx_choice = tk.StringVar()
        self.vpx_choices = {}
        self.vpx_picker = ttk.Combobox(version_row, textvariable=self.vpx_choice, width=45, state="readonly",
                                       values=(BROWSE_VPX,))
        self.vpx_picker.pack(side="left", padx=8)
        self.vpx_picker.bind("<<ComboboxSelected>>", self.choose_vpx_version)
        self.standalone_button = ttk.Button(version_row, text="VPX & plugins…", command=self.open_plugins)
        self.standalone_button.pack(side="left")
        ttk.Label(self.setup_page, textvariable=self.releases.status, style="Hint.TLabel",
                  wraplength=700).pack(anchor="w", pady=(4, 0))

    def refresh_vpx_choices(self):
        self.vpx_choices = {}
        for exe in self.setup.vpx_choices():
            version = vpx.dotted(vpx.vpx_file_version(exe)) or "version unavailable"
            self.vpx_choices[f"VPX {version} · {Path(exe).name}"] = exe
        selected = self.setup.vpx_executable()
        self.vpx_choice.set(next((label for label, exe in self.vpx_choices.items() if exe == selected),
                                 "Choose a player…"))
        self.vpx_picker.configure(values=(*self.vpx_choices, BROWSE_VPX))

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
        ttk.Label(page, text="Identify your screens, choose where the Stern LCD and backglass appear, then test and save.",
                  wraplength=620).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 14))
        self.screen_vars = {}
        self.reserved_screens = {}
        self.screen_boxes = {}
        self.screens = vpx.monitors()
        ttk.Label(page, text="Stern LCD mode").grid(row=2, column=0, sticky="w", pady=7)
        self.lcd_mode = tk.StringVar()
        mode = ttk.Combobox(page, textvariable=self.lcd_mode, state="readonly", width=42,
                            values=(LCD_FULLSCREEN_MODE, LCD_REGION_MODE, LCD_IN_TABLE_MODE))
        mode.grid(row=2, column=1, sticky="w", padx=16)
        mode.bind("<<ComboboxSelected>>", lambda _: self.check_layout())
        for row, role in enumerate(cabinet.ROLES, start=3):
            ttk.Label(page, text=f"{cabinet.ROLES[role]} screen").grid(row=row, column=0, sticky="w", pady=7)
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
        profile_tools = ttk.Frame(page)
        profile_tools.grid(row=12, column=0, columnspan=2, sticky="w", pady=(10, 0))
        active = self.setup.settings.get("display_profile")
        self.profile = tk.StringVar(value=active if active in support.PROFILES else "Desktop")
        ttk.Label(profile_tools, text="Display profile").pack(side="left")
        ttk.Combobox(profile_tools, textvariable=self.profile, values=support.PROFILES,
                     width=12, state="readonly").pack(side="left", padx=8)
        self.load_profile_button = ttk.Button(profile_tools, text="Load profile", command=self.load_profile)
        self.load_profile_button.pack(side="left", padx=(0, 8))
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
        self.apply_vpmu_button = ttk.Button(page, text="Apply VPMU display to paired tables",
                                            command=self.apply_vpmu_displays)
        self.apply_vpmu_button.grid(row=14, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.overlays = []
        self.overlay_timer = None
        # The Cabinet page is not visible at startup. Its preview launches a VPX/SDL
        # helper process, so fill the controls now and draw it when the tab opens.
        self.set_screen_choices(self.player.layout(self.screens), draw=False)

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
        layout.update(self.reserved_screens)
        return {role: key for role, key in layout.items() if key}

    def set_screen_choices(self, layout, *, draw=True):
        self.reserved_screens = {role: layout[role] for role in cabinet.RESERVED if role in layout}
        windowed = layout.get("lcd") == cabinet.WINDOWED_LCD
        rect = layout.get(cabinet.LCD_RECT)
        self.lcd_mode.set(LCD_IN_TABLE_MODE if windowed else LCD_REGION_MODE if rect is not None
                          else LCD_FULLSCREEN_MODE)
        defaults = {"rx": 0, "ry": 0, "w": 1024, "h": 576}
        for key, value in self.lcd_pixels.items():
            value.set((rect or {}).get(key, defaults[key]))
        embedded = layout.get(cabinet.EMBED_RECT)
        if not isinstance(embedded, dict):
            embedded = vpmu_display.DEFAULT_EMBEDDED
        for key, value in self.embedded_pixels.items():
            value.set(embedded.get(key, vpmu_display.DEFAULT_EMBEDDED[key]))
        self.screen_choices = {}
        for role, variable in self.screen_vars.items():
            choices = {cabinet.DEFAULTS[role]: ""}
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
        if draw:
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
            self.vpmu_editor.grid()  # the values at fault may be its own
            self.vpmu_geometry = None
            self.vpmu_preview.delete("all")
            self.vpmu_preview_note.configure(text="Enter a valid layout to show the VPMU preview.")
        else:
            lcd = roles.get("lcd")
            if lcd:
                self.vpmu_editor.grid_remove()
            else:
                self.vpmu_editor.grid()
                self.draw_vpmu_preview(embedded)
            if lcd:
                mode = "in a borderless region" if rect is not None else "borderless fullscreen"
                text = f"The Stern LCD will run {mode} on {cabinet.screen_name(lcd)}."
                if lcd["primary"]:
                    text += " It can cover VPX if the playfield is also on that screen."
            elif windowed:
                text = "VPX will render the Stern LCD inside the table."
            else:
                text = "No spare screen is available. VPX will render the Stern LCD inside the table."
            if "backglass" in roles:
                text += (f" Each table's .directb2s will be shown on "
                         f"{cabinet.screen_name(roles['backglass'])} by VPX's B2S plugin and B2S Server.")
            self.cabinet_hint.configure(text=text)

    def vpmu_playfield_size(self):
        primary = next((screen for screen in self.screens if screen["primary"]), None)
        if not primary:
            raise ValueError("No primary playfield screen is available. Refresh screens.")
        exe = self.setup.vpx_executable()
        if not exe:
            return (primary["w"], primary["h"]), "primary screen; choose VPX to read its window size"
        ini = standalone.source_ini(self.setup.data, exe, self.player.vpx_arguments())
        keys = ("PlayfieldDisplay", "PlayfieldFullScreen", "PlayfieldWidth", "PlayfieldHeight")
        settings = vpx.vpx_ini_get(keys, path=ini)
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
        if self.busy:
            return
        if self.layout_unsaved():
            messagebox.showerror("Apply VPMU display", "Save the display layout before applying it.",
                                 parent=self.root)
            return
        try:
            changes = []
            seen = set()
            for game in self.player.library():
                if not game.vpmu_table:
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
            def action(change):
                if change.replaces:
                    return "replace; backup created"
                if change.after is None:
                    return "remove"
                return "create" if change.before is None else "edit"

            listing = "\n".join(f"{change.path} ({action(change)})" for change in changes)
            if not messagebox.askokcancel("Apply VPMU display",
                                          "Apply the saved layout to these files? Other settings in an .ini "
                                          f"file are kept.\n\n{listing}",
                                          parent=self.root):
                return
            backups = vpmu_display.apply(changes, replace_existing=True)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("Apply VPMU display", str(exc), parent=self.root)
            return
        saved = f" Backed up {len(backups)} replaced files." if backups else ""
        self.summary.configure(text=f"Updated {len(changes)} display files.{saved}")

    def load_profile(self):
        profile = self.profile.get()
        defaults = {"lcd": cabinet.WINDOWED_LCD} if profile == "Desktop" else {}
        layout = self.player.profiles().get(profile, defaults)
        self.set_screen_choices(layout)
        self.save_layout()

    def refresh_screens(self):
        layout = self.selected_layout()
        self.screens = vpx.monitors()
        self.set_screen_choices(layout)

    def single_screen(self):
        self.set_screen_choices({"lcd": cabinet.WINDOWED_LCD})

    def import_screenres(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a ScreenRes file",
                                          filetypes=[("ScreenRes files", ("*.txt", "*.res")),
                                                     ("All files", "*")])
        if not path:
            return
        screens = vpx.monitors()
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
        rect = layout.get(cabinet.LCD_RECT)
        lcd = roles.get("lcd")
        if lcd:
            mode = "borderless region" if rect is not None else "fullscreen"
            bounds = cabinet.lcd_bounds(lcd, rect) if rect is not None else lcd
            preview = [(bounds, f"{cabinet.ROLES['lcd']} · {mode}")]
        else:
            primary = next((monitor for monitor in self.screens if monitor["primary"]), self.screens[0])
            preview = [(primary, f"{cabinet.ROLES['lcd']} · In-table (VPX)")]
        if "backglass" in roles:
            preview.insert(0, (roles["backglass"], cabinet.ROLES["backglass"]))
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
        self.vpx_arguments = tk.StringVar(value=self.player.vpx_arguments())
        self.auto_pov_vpxtool = tk.StringVar(
            value=str(self.setup.settings.get(auto_pov.VPXTOOL_SETTING, "") or ""))
        ttk.Label(page, text="VPX launch arguments", style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=10)
        ttk.Entry(page, textvariable=self.vpx_arguments).grid(row=0, column=1, sticky="ew", padx=16)
        ttk.Label(page, style="Hint.TLabel", wraplength=500, justify="left",
                  text='Optional extra options passed to VPX for every game, such as -c1 "Cabinet A". '
                       "Leave empty unless a table or your setup needs one.").grid(
                           row=1, column=1, sticky="w", padx=16)
        ttk.Label(page, text="Auto POV vpxtool.exe", style="Section.TLabel").grid(
            row=2, column=0, sticky="w", pady=10)
        tool_row = ttk.Frame(page)
        tool_row.grid(row=2, column=1, sticky="ew", padx=16)
        tool_row.columnconfigure(0, weight=1)
        ttk.Entry(tool_row, textvariable=self.auto_pov_vpxtool).grid(row=0, column=0, sticky="ew")
        ttk.Button(tool_row, text="Browse…", command=self.choose_vpxtool).grid(row=0, column=1, padx=(8, 0))
        ttk.Label(page, style="Hint.TLabel", wraplength=500, justify="left",
                  text="Optional helper for Auto POV. Leave empty to detect it automatically. "
                       "Choose vpxtool.exe v0.40.x or compatible.").grid(
                           row=3, column=1, sticky="w", padx=16)
        self.save_options = ttk.Button(page, text="Save settings", command=self.save_settings)
        self.save_options.grid(row=4, column=0, sticky="w", pady=(12, 20))
        self.settings_unsaved = UnsavedNote(page, self.revert_settings)
        self.settings_unsaved.frame.grid(row=4, column=1, sticky="w", padx=16, pady=(12, 20))
        self.vpx_arguments.trace_add("write", lambda *_: self.check_settings())
        self.auto_pov_vpxtool.trace_add("write", lambda *_: self.check_settings())
        ttk.Separator(page).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        ttk.Button(page, text="Open logs", command=self.open_logs).grid(row=6, column=0, sticky="w")
        ttk.Separator(page).grid(row=7, column=0, columnspan=2, sticky="ew", pady=(16, 12))
        ttk.Label(page, text="Library and support", style="Section.TLabel").grid(row=8, column=0, sticky="w")
        actions = ttk.Frame(page)
        actions.grid(row=9, column=0, columnspan=2, sticky="w", pady=8)
        self.backup_button = ttk.Button(actions, text="Back up library…", command=self.backup_library)
        self.backup_button.pack(side="left")
        self.restore_button = ttk.Button(actions, text="Restore backup…", command=self.restore_library)
        self.restore_button.pack(side="left", padx=8)
        ttk.Button(actions, text="Preview support report…", command=self.preview_support).pack(side="left")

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
        self.vpx_arguments.set(self.player.vpx_arguments())
        self.auto_pov_vpxtool.set(str(self.setup.settings.get(auto_pov.VPXTOOL_SETTING, "") or ""))
        self.profile.set(self.setup.settings.get("display_profile", "Desktop"))
        self.set_screen_choices(self.player.layout(self.screens))
        self.library_filter.set("All games")
        self.reload_library()
        self.summary.configure(text="Backup restored. Use Locate on any game whose files moved.")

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
            "VPMU by VPMUnleashed and contributors\n"
            "Visual Pinball X by the Visual Pinball contributors\n"
            "VPX file and display code derived from Pinball Asset Decryptor by David Vanderburgh"
        ), justify="left", wraplength=430).pack(anchor="w", pady=(4, 12))
        ttk.Label(body, text="See the LICENSE file in the installation folder.",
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
        image = vpmu.BUILDER.is_file()
        has_table = self.game and self.game.vpmu_table and Path(self.game.vpmu_table).is_file()
        states = (
            (self.add_button, True), (self.guide_import, True),
            (self.batch_button, True),
            (self.image_button, True), (self.folder_button, image),
            (self.table_button, self.game is not None),
            (self.remove_button, self.game is not None and self.game in self.saved),
            (self.play_button, True),
            (self.apply_vpmu_button, True),
            (self.backglass_button, has_table and not Path(self.game.vpmu_table).with_suffix(".directb2s").is_file()),
            (self.auto_pov_button, has_table and Path(self.game.vpmu_table).suffix.casefold() == ".vpx"),
            (self.light_levels_button, has_table),
            (self.revert_pov_button, has_table and auto_pov.has_backup(self.setup.data, self.game.vpmu_table)),
            (self.export_button, has_table and self.vpmu_player_ready and Path(self.game.image).is_file()),
            (self.refresh, True),
            (self.standalone_button, True), (self.save_options, True), (self.save_cabinet, True),
            (self.load_profile_button, True), (self.cabinet_play, True),
            (self.backup_button, True), (self.restore_button, True),
            (self.favorite_button, self.game is not None and self.game in self.saved),
            (self.art_button, self.game is not None and self.game in self.saved),
            (self.clear_art, self.game is not None and bool(self.game.artwork)),
        )
        for button, enabled in states:
            button.state(["!disabled"] if enabled and not self.busy else ["disabled"])
        self.show_supported_table()
        self.vpx_picker.configure(state="disabled" if self.busy else "readonly")
        for _, _, fix in self.labels.values():
            fix.state(["!disabled"] if not self.busy else ["disabled"])
        label, self.game_action, hint = self.game_step()
        missing_file = label in ("Locate image…", "Locate table…")
        self.play_button.configure(text="Click to fix" if missing_file else label)
        self.cabinet_play.configure(text="Click to fix" if missing_file else label)
        placement = "after" if missing_file else "before"
        self.game_actions.pack_configure(**{placement: self.play_hint})
        self.cabinet_play.pack_configure(**{placement: self.cabinet_status})
        self.show_empty_games(not self.game)
        setup_needed = bool(self.checks) and not self.ready(*REQUIRED_ROWS)
        # not where the page already offers it: Setup itself, or Games with nothing selected
        offered = (str(self.setup_page), *(() if self.game else (str(self.games_page),)))
        if setup_needed and self.tabs.select() not in offered:
            self.setup_button.pack(anchor="w", pady=(4, 0), after=self.summary)
        else:
            self.setup_button.pack_forget()
        if label in ("Choose table…", "Locate table…"):
            self.table_button.pack_forget()
        else:
            self.table_button.pack(side="left", before=self.backglass_button)
        self.play_hint.configure(text=hint)
        self.cabinet_status.configure(text=hint)
        vpx_check = self.checks.get("vpx")
        runtime, why = self.setup.vr
        has_vr_player = self.vpmu_player_ready
        # only beside Play: not while a game is being added, located or set up
        if self.game_action == self.play and (has_vr_player or self.vr_var.get()):
            self.vr_check.pack(side="left", padx=(12, 0), after=self.export_button)
        else:
            self.vr_check.pack_forget()
        # off is always allowed, so a broken VR setup never blocks play
        self.vr_check.state(["!disabled"] if (runtime or self.vr_var.get()) and not self.busy else ["disabled"])
        lines = [vpx_check.detail.split(" · ", 1)[0] if vpx_check and vpx_check.state == "Ready"
                 else f"Requires {vpx.PLAYER_REQUIREMENT}"]
        if self.vr_var.get() or (has_vr_player and not runtime):
            lines.append(f"VR: {runtime}" if runtime else f"VR unavailable. {why}")
        self.vpx_hint.configure(text="\n".join(lines))

    def show_empty_games(self, empty):
        """With no game selected, show what to do instead of panels of greyed buttons."""
        panels = (self.image_frame, self.table_frame, self.vpx_hint, self.tools_frame)
        if empty:
            if self.details_open:
                self.toggle_details()
            for panel in (*panels, self.export_button):
                panel.pack_forget()
            setup = ("✓  VPX and VPMU are set up" if self.ready(*REQUIRED_ROWS)
                     else "1.  Set up VPX and VPMU")
            self.guide_steps.configure(text="\n\n".join((
                setup,
                "2.  Add your game: your own game software and a ready-made VPMU table",
                "3.  Press Play")))
            self.guide.pack(fill="x", before=self.launch_label)
            return
        self.guide.pack_forget()
        self.export_button.pack(side="left", padx=(8, 0), after=self.play_button)
        for panel, options in zip(panels, (dict(fill="x", pady=(0, 8)), dict(fill="x", pady=(0, 8)),
                                           dict(anchor="w", pady=(8, 0)), dict(fill="x", pady=(8, 0)))):
            panel.pack(before=self.launch_label, **options)
        if self.details_open:
            self.detail_panel.pack(fill="x", pady=(8, 0), before=self.launch_label)

    def game_step(self):
        if not self.game:
            if self.checks and not self.ready(*REQUIRED_ROWS):
                return "Open Setup", lambda: self.open_tab(self.setup_page), "Finish setup before adding a game."
            return "Add game…", lambda: add_table_ui.Wizard(self), ""
        if not Path(self.game.image).is_file():
            repair = lambda: self.choose_image(expected=self.game)
            return "Locate game software…", repair, "The saved game software is missing. Locate it to restore this pairing."
        if not self.game.vpmu_table:
            hint = f"Choose a ready-made VPMU table for {self.game.imported_set or self.game.name}."
            return "Choose table…", self.choose_table, hint
        if not Path(self.game.vpmu_table).is_file():
            return "Locate table…", self.choose_table, "The saved VPX table is missing. Choose it again."
        if issue := self.availability.issues.get(self.game):
            return "Open Setup", lambda: self.open_tab(self.setup_page), issue
        if not self.vpmu_player_ready:
            return "Open Setup", lambda: self.open_tab(self.setup_page), "Complete the remaining setup checks."
        play = "Play in VR" if self.vr_var.get() else "Play"
        return (("Try again" if self.same_game(self.game, self.launch_error_game) else play), self.play,
                self.releases.play_hint())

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
        if self.tabs.select() == str(self.cabinet_page):
            self.refresh_screens()
        if self.tabs.select() == str(self.dof_page):
            self.dof.refresh_async()
        if self.tabs.select() == str(self.tables_page):
            self.filter_supported_tables()
        self.update_buttons()

    def reload_library(self, select=None):
        self.saved = self.player.library()
        # A worker that just ran (a setup check or a game) already checked these files.
        snapshot, self.file_snapshot = self.file_snapshot, None
        cached_sets, self.set_snapshot = self.set_snapshot, None
        self.presence = dict(snapshot or {})
        try:
            self.availability = readiness.Library(self.saved, self.setup.settings,
                                                  self.releases.profile, self.file_present, cached_sets,
                                                  self.installed)
            self.visible_games = self.games_in_view()
            self.update_cards()
            self.library_hint.configure(text="" if self.visible_games else "No games in this view.")
            self.show_game(select)
        finally:
            self.presence = None
        self.reload_cabinet(select)
        if self.tabs.select() == str(self.tables_page):
            self.filter_supported_tables()

    def games_in_view(self):
        mode = self.library_filter.get()
        if mode == "Favorites":
            return [game for game in self.saved if game.favorite]
        if mode == "Recently played":
            return sorted((game for game in self.saved if game.last_played),
                          key=lambda game: game.last_played, reverse=True)
        return sorted([*self.saved, *self.availability.unpaired],
                      key=lambda game: (not game.favorite, game.name.casefold()))

    def update_cards(self):
        """Reuse the existing card buttons. Tk widgets are slow to destroy and recreate."""
        cards = [card for _, card in self.card_buttons]
        for card in cards[len(self.visible_games):]:
            card.destroy()
        self.card_buttons = []
        for index, game in enumerate(self.visible_games):
            title = ("★ " if game.favorite else "") + game.name
            text = f"{title}\n{self.library_status(game)}"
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
        if not game.vpmu_table or not self.file_present(game.vpmu_table):
            if game in self.availability.unpaired:
                return f"Installed {game.imported_set}  ·  Needs table"
            return "Needs table"
        if self.vpmu_player_ready and self.availability.issues.get(game):
            return "Check VPMU setup"
        return "Ready" if self.vpmu_player_ready else "Needs VPX"

    def scroll_library(self, event):
        self.library_canvas.yview_scroll(-int(event.delta / 120), "units")
        return "break"

    def select_game(self, game):
        if not self.busy and game != self.game:
            self.show_game(game)

    def remove_game(self):
        if not messagebox.askyesno("Remove game", f"Remove {self.game.name} from the library? "
                                   "An unused cached image will be deleted; source image and table files stay in place.",
                                   parent=self.root):
            return
        try:
            kept_image = self.player.remove(self.game)
        except OSError as exc:
            self.reload_library()
            messagebox.showerror("Remove game", str(exc), parent=self.root)
            return
        self.reload_library()
        if kept_image:
            self.summary.configure(text="Game removed. The cached image is in use and was kept; "
                                        f"delete it later if you no longer need it: {kept_image}")
        else:
            self.summary.configure(text="Game removed.")

    @staticmethod
    def same_game(left, right):
        return bool(left and right and (left.title, left.image) == (right.title, right.image))

    def show_game(self, game):
        if game != self.game and not self.same_game(game, self.game):
            self.launch_text.set("")
            self.launch_fix.pack_forget()
        self.game = game
        for item, card in self.card_buttons:
            card.configure(style="SelectedCard.TButton" if game == item else "GameCard.TButton")
        self.game_title.configure(text=game.name if game else "Add a game")
        self.cabinet_title.configure(text=self.game_title["text"])
        self.favorite_button.configure(text="Remove favorite" if game and game.favorite else "Add favorite")
        facts, paths = [], []
        if game:
            version = game.image_version or image_version(Path(game.image).name)
            pair = f"VPX   {Path(game.vpmu_table).name if game.vpmu_table else 'Choose a table'}"
            platform = platforms.machine(game.imported_set).get("platform", "spike2")
            image = f"{platforms.data()[0].get(platform, 'Stern')}   {Path(game.image).name}"
            facts = [self.library_status(game)]
            if version:
                facts.append(f"Code {version}")
            if key := self.availability.sets.get(game, game.imported_set):
                facts.append(key)
            if game.last_played:
                try:
                    local = datetime.fromisoformat(game.last_played).astimezone()
                    facts.append(f"Last played {local:%b %d, %Y}")
                except ValueError:
                    pass
            paths.insert(0, f"Image  {game.image}")
            if game.vpmu_table:
                paths.append(f"Table  {game.vpmu_table}")
            if game.artwork:
                paths.append(f"Artwork  {game.artwork}")
        if game:
            facts = [pair + "\n" + image + "\n" + "  /  ".join(facts)]
        self.game_facts.configure(text="  ·  ".join(facts))
        self.cabinet_facts.configure(text="\n".join(facts))
        self.file_details.configure(text="\n".join(paths))
        has_pov = game and game.vpmu_table and auto_pov.has_backup(self.setup.data, game.vpmu_table)
        self.pov_hint.configure(text=(
            "Auto POV changed this table's view; Revert POV restores the saved settings."
            if has_pov else
            "Auto POV is optional and only runs when you click it. Revert POV restores a saved view."
            if game and game.vpmu_table else "Choose a table to use Auto POV."))
        if game and game.vpmu_table:
            self.light_levels_hint.configure(
                text=f"Rails {game.rail_led_level}% · speakers {game.speaker_led_level}%")
        else:
            self.light_levels_hint.configure(text="Choose a table to set its LED levels.")
        self.show_preview(game)
        self.update_buttons()

    def preview_labels(self):
        return ((self.game_art, 130, 96), (self.cabinet_art, 440, 300))

    def show_preview(self, game):
        key = backglass.preview_key(game.vpmu_table) if game else None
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

    def auto_pov(self):
        if self.busy:
            return
        try:
            if not self.game or not self.game.vpmu_table:
                raise ValueError("Choose a table first.")
            table = Path(self.game.vpmu_table)
            if not table.is_file() or table.suffix.casefold() != ".vpx":
                raise ValueError("Choose an existing .vpx table first.")
            ini_path = auto_pov.profile_ini(self.setup, self.player.vpx_arguments())
            playfield, _ = self.vpmu_playfield_size()
            vpxtool = auto_pov.find_vpxtool(self.setup.settings)
            if vpxtool is None:
                chosen = filedialog.askopenfilename(
                    parent=self.root, title="Select vpxtool.exe",
                    filetypes=[("vpxtool", "vpxtool.exe"), ("Programs", "*.exe")])
                if not chosen:
                    return
                vpxtool = Path(chosen)
                if not vpxtool.is_file() or vpxtool.name.casefold() != "vpxtool.exe":
                    raise ValueError("Choose vpxtool.exe for Auto POV.")
                self.setup.update_settings(
                    lambda settings: settings.__setitem__(auto_pov.VPXTOOL_SETTING, str(vpxtool)) or True)
                if hasattr(self, "auto_pov_vpxtool"):
                    self.auto_pov_vpxtool.set(str(vpxtool))
            if not messagebox.askokcancel(
                    "Auto POV",
                    f"Fit this table's cabinet view from your VPX cabinet profile?\n\n{table.name}\n\n"
                    "This changes the table's .ini POV settings. Your previous POV is saved and Revert POV restores it.",
                    parent=self.root, default="cancel"):
                return
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("Auto POV", str(exc), parent=self.root)
            return

        def work():
            return auto_pov.apply(self.setup.data, table, ini_path, vpxtool,
                                  playfield_size=playfield, log=self.setup.log)

        def done(summary):
            self.summary.configure(text="Auto POV applied. " + summary["summary"])
            self.show_game(self.game)

        def failed(error):
            self.summary.configure(text=str(error))
            messagebox.showerror("Auto POV", str(error), parent=self.root)

        self.start(work, done, f"Fitting the view for {table.name}…", failed=failed)

    def revert_pov(self):
        if self.busy:
            return
        try:
            if not self.game or not self.game.vpmu_table:
                raise ValueError("Choose a table first.")
            table = Path(self.game.vpmu_table)
            if not auto_pov.has_backup(self.setup.data, table):
                raise ValueError("There is no saved Auto POV backup for this table.")
            if not messagebox.askokcancel(
                    "Revert POV",
                    f"Restore the POV settings saved before Auto POV changed {table.name}?",
                    parent=self.root, default="cancel"):
                return
        except (OSError, ValueError) as exc:
            messagebox.showerror("Revert POV", str(exc), parent=self.root)
            return

        def work():
            return auto_pov.revert(self.setup.data, table, log=self.setup.log)

        def done(summary):
            self.summary.configure(text=f"Revert POV restored the previous settings for {table.name}.")
            self.show_game(self.game)

        def failed(error):
            self.summary.configure(text=str(error))
            messagebox.showerror("Revert POV", str(error), parent=self.root)

        self.start(work, done, f"Restoring the saved view for {table.name}…", failed=failed)

    def edit_light_levels(self):
        if self.busy:
            return
        if not self.game or not self.game.vpmu_table:
            messagebox.showerror("LED light levels", "Choose a table first.", parent=self.root)
            return
        game = self.game
        dialog = tk.Toplevel(self.root)
        dialog.title("LED light levels")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=game.name, style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(
            body,
            text=(f"Brightness for this table's cabinet lighting ({Path(game.vpmu_table).name}). "
                  "Defaults are rails 100% and speakers 25%. 0 turns a light off."),
            style="Hint.TLabel", wraplength=380, justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 12))
        rail = tk.StringVar(value=str(game.rail_led_level))
        speaker = tk.StringVar(value=str(game.speaker_led_level))
        ttk.Label(body, text="Rail lights (%)").grid(row=2, column=0, sticky="w", pady=4)
        rail_spin = ttk.Spinbox(body, from_=0, to=100, increment=5, textvariable=rail, width=6)
        rail_spin.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=4)
        ttk.Label(body, text="Speaker lights (%)").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Spinbox(body, from_=0, to=100, increment=5, textvariable=speaker, width=6).grid(
            row=3, column=1, sticky="w", padx=(12, 0), pady=4)
        error = ttk.Label(body, style="Unsaved.TLabel", wraplength=380, justify="left")
        error.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))
        actions = ttk.Frame(body)
        actions.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(14, 0))

        def reset():
            rail.set(str(dof_overlay.RAIL_PERCENT))
            speaker.set(str(dof_overlay.SPEAKER_PERCENT))
            error.configure(text="")

        def save(_event=None):
            try:
                rail_value = parse_led_level(rail.get(), "Rail lights")
                speaker_value = parse_led_level(speaker.get(), "Speaker lights")
                updated = self.player.update_game(game, rail_led_level=rail_value,
                                                  speaker_led_level=speaker_value)
            except (OSError, ValueError) as exc:
                error.configure(text=str(exc))
                return
            dialog.destroy()
            self.reload_library(updated)
            self.summary.configure(text=f"LED light levels saved for {updated.name}: "
                                        f"rails {rail_value}%, speakers {speaker_value}%.")

        ttk.Button(actions, text="Reset defaults", command=reset).pack(side="left")
        ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(actions, text="Save", command=save).pack(side="right")
        dialog.bind("<Return>", save)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.resizable(False, False)
        dialog.grab_set()
        rail_spin.focus_set()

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
        self.launch_text.set(f"{stages}\n\n{LAUNCH_NOTE}")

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
                messagebox.showerror("SPIKE 2 VPX", advice.explain(value)[0], parent=self.root)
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
        self.start(self.with_library_snapshot(self.setup.checks), self.show_checks, "Checking this PC…")

    def with_library_snapshot(self, work):
        """Wrap setup work for a worker thread.

        After the work, it looks for installed ROM sets and checks which saved images and tables
        exist, so the UI thread does not.
        """
        def run():
            try:
                try:
                    vpmu_library.refresh(self.setup)
                except (OSError, ValueError, RuntimeError):
                    self.setup.log.warning("Could not refresh the VPMU library catalog.", exc_info=True)
                return work()
            finally:
                self.installed = self.player.installed_games()
                self.file_snapshot = self.library_files()
        return run

    def library_files(self):
        """Check each saved image and table once. Returns path -> exists."""
        games = self.player.library()
        self.set_snapshot = {game: collection.cached(game, self.setup.settings) for game in games}
        paths = {path for game in games for path in (game.image, game.vpmu_table) if path}
        return {path: file_exists(path) for path in paths}

    def refresh_catalog_ui(self):
        if hasattr(self, "table_platform") and hasattr(self, "catalog"):
            self.machines = community.platform_listings()
            values = platforms.manufacturers()
            current = self.table_platform.get()
            self.table_platform.configure(values=values)
            if current not in values:
                self.table_platform.current(0)
            self.filter_supported_tables()

    def refresh_vpmu(self):
        if getattr(self, "busy", False):
            if not getattr(self, "refresh_vpmu_pending", False):
                self.refresh_vpmu_pending = True

                def retry():
                    self.refresh_vpmu_pending = False
                    self.refresh_vpmu()

                self.root.after(120, retry)
            return
        previous = self.summary.cget("text")
        message = "Refreshing the VPMU library…"

        def work():
            try:
                vpmu_library.refresh(self.setup)
            except (OSError, ValueError, RuntimeError):
                self.setup.log.warning("Could not refresh the VPMU library catalog.", exc_info=True)
            return True

        def done(_):
            self.releases.selected_player()
            self.refresh_catalog_ui()
            self.reload_library(self.game)
            self.update_buttons()
            if self.summary.cget("text") == message:
                self.summary.configure(text=previous)

        self.start(work, done, message)

    def show_checks(self, checks, *, prompt_vpx=True, stay_on_setup=False):
        self.checks = checks
        self.refresh_catalog_ui()
        self.vpmu_player_ready = vpx.native_player_supported(self.setup.vpx_executable())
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
            action = {"vpx": "Click to fix", "vpmu": "Install VPMU…", "roms": "Open VPX"}.get(key)
            if check.state == "Missing" and action:
                fix.configure(text=action)
                fix.grid()
            else:
                fix.grid_remove()
        required_states = {checks[k].state for k in REQUIRED_ROWS if k in checks}
        if self.ready(*REQUIRED_ROWS):
            summary = "Setup complete."
            if not stay_on_setup and (self.first_check or self.tabs.select() == str(self.setup_page)):
                self.tabs.select(self.games_page)
        elif "Check failed" in required_states:
            summary = "Review the setup logs, then check again."
        else:
            missing = ", ".join(ROWS[k] for k in REQUIRED_ROWS if k in checks and checks[k].state != "Ready")
            summary = f"Setup needed: {missing}."
        self.first_check = False
        self.reload_library(self.game)
        self.summary.configure(text=summary)
        if prompt_vpx and not self.vpx_prompted and checks["vpx"].state == "Missing" and not self.vpx_choices:
            self.root.after_idle(self.prompt_for_vpx)
    def prompt_for_vpx(self):
        if self.vpx_prompted or self.busy or self.checks["vpx"].state != "Missing":
            return
        self.choose_vpx()

    def fix_setup_item(self, key):
        check = self.checks[key]
        if key == "vpx":
            self.choose_vpx()
        elif key == "vpmu":
            self.open_plugins()
        elif key == "roms":
            try:
                subprocess.Popen([str(self.setup.vpx_executable())])
            except OSError as exc:
                messagebox.showerror("Open VPX", str(exc), parent=self.root)
        elif key == "dof":
            self.open_tab(self.dof_page)
            if check.action == "import_dof":
                self.dof.open_migration_dialog(mode="import")
            elif check.action == "repair_dof":
                self.dof.open_migration_dialog(mode="repair")

    def open_plugins(self):
        manager = standalone_ui.Manager(self)
        self.root.wait_window(manager.win)
        if not self.busy:
            self.check_again()  # the dialog may have installed or changed VPMU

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
        if self.vpx_choice.get() == BROWSE_VPX:
            self.refresh_vpx_choices()  # keep showing the player in use if the dialog is cancelled
            if not self.busy:
                self.choose_vpx()
            return
        exe = self.vpx_choices.get(self.vpx_choice.get())
        if exe and exe != self.setup.vpx_executable() and not self.busy:
            self.save_vpx_selection(exe)

    def save_vpx_selection(self, path):
        def work():
            self.setup.choose_vpx(path)
            return self.setup.checks()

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
            matches = [path for path in candidates if path.name.casefold().startswith(self.game.title + "-")]
            if len(matches) == 1:
                self.load_image(matches[0])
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

        message = "Opening the ZIP archive…" if Path(path).suffix.casefold() == ".zip" else (
            "Inspecting the SD-card image…")
        self.start(work, done, message)

    def choose_table(self):
        game = self.game
        old = Path(game.vpmu_table) if game.vpmu_table else None
        if not old or old.is_file():
            self.browse_table(game)
            return

        def offer(found):
            if found and messagebox.askyesno(
                    "Table not found", f"{old.name} is no longer there.\n\nUse {found.name} from the same folder?",
                    parent=self.root):
                self.pair_table(game, found)
            else:
                self.browse_table(game)

        self.start(lambda: self.player.replacement_table(game), offer, "Looking for the table…")

    def browse_table(self, game):
        folder = Path(game.vpmu_table).parent if game.vpmu_table else None
        path = filedialog.askopenfilename(parent=self.root, title=f"Choose a VPX table for {game.name}",
                                          filetypes=[("Visual Pinball X table", "*.vpx")],
                                          **({"initialdir": str(folder)} if folder and folder.is_dir() else {}))
        if path:
            self.pair_table(game, path)

    def pair_table(self, game, path):
        def work():
            if mismatch := self.player.version_offer(game, path):
                return mismatch, self.player.game_for_set(mismatch.requested)
            prepared = self.player.prepare_table(game, path)
            self.player.save(prepared)
            return prepared

        def done(result):
            if isinstance(result, tuple):
                self.offer_version(game, path, *result)
            else:
                self.paired(result)

        self.start(work, done, "Checking table compatibility…")

    def paired(self, prepared, note=""):
        self.reload_library(prepared)
        side_vbs = Path(prepared.vpmu_table).with_suffix(".vbs")
        if note:
            self.summary.configure(text=f"Saved {prepared.name}. {note}")
        elif side_vbs.is_file():
            self.summary.configure(
                text=f"Saved {prepared.name}. Note: {side_vbs.name} is beside it and VPX runs that script instead."
            )
        else:
            self.summary.configure(text=f"Saved {prepared.name} to the game library.")

    def offer_version(self, game, path, mismatch, available):
        """A table for another version: switch to its set, get it, or run the set we have."""
        dialog = tk.Toplevel(self.root)
        dialog.title("Different game version")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        pane = ttk.Frame(dialog, padding=16)
        pane.pack(fill="both", expand=True)
        needed = versions.label(mismatch.requested)
        supported = bool(platforms.machine(mismatch.requested))
        if available:
            advice = "You have that ROM set too. Switch to it to play this table."
        elif supported:
            advice = f"Add the {needed} ROM set, then choose the table again."
        else:
            advice = f"VPMU does not support {needed}."
        if not mismatch.can_run:
            advice += " The editions differ, so this table cannot run the set you have."
        ttk.Label(pane, text=f"{mismatch}\n\n{advice}", wraplength=440).pack(anchor="w")
        buttons = ttk.Frame(pane)
        buttons.pack(fill="x", pady=(16, 0))

        def button(text, command):
            def chosen():
                dialog.destroy()
                command()

            ttk.Button(buttons, text=text, command=chosen).pack(side="right", padx=(6, 0))

        button("Cancel", lambda: self.summary.configure(text=str(mismatch)))
        if mismatch.can_run:
            button(f"Run with {versions.label(mismatch.wanted)}…", lambda: self.run_anyway(game, path, mismatch))
        if available:
            button(f"Switch to {needed}", lambda: self.start(
                lambda: self.player.switch_table(path, mismatch.requested), self.paired, "Switching the pairing…"))
        elif supported:
            spike2 = platforms.machine(mismatch.requested)["platform"] == "spike2"
            button(f"Get {needed}" if spike2 else "Import ROM set…", self.get_image if spike2 else self.choose_image)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()

    def run_anyway(self, game, path, mismatch):
        table = Path(path)
        side = table.with_suffix(".vbs")
        backup = side.with_name(side.name + versions.BACKUP)
        if (side.is_file() and not versions.is_override(side)) or backup.is_file():
            undo = (f"Your own {side.name} is kept as {backup.name}. To undo, delete the new file "
                    "and rename that one back.")
        else:
            undo = "Delete that file to undo it."
        if not messagebox.askyesno(
                "Run with another version",
                f"This table was made for {versions.label(mismatch.requested)}. It usually works with a close "
                "version, but some lamps, coils or modes can be wrong.\n\n"
                f"A file named {table.stem}.vbs will be written beside the table, naming "
                f"{mismatch.wanted}. The table itself is not changed. {undo}\n\nContinue?",
                icon="warning", default="no", parent=self.root):
            return

        def done(result):
            prepared, backup = result
            note = (f"{side.name} now runs {mismatch.wanted}." if versions.is_override(side)
                    else f"The table already runs {mismatch.wanted}. The earlier override was set aside.")
            if backup:
                note += f" Your earlier script was kept as {backup.name}."
            self.paired(prepared, note)

        self.start(lambda: self.player.run_anyway(game, path), done, "Setting up the table…")

    def play(self):
        game = self.game
        try:
            warnings = self.player.preflight(game)
            self.player.prepare_table(game, game.vpmu_table)
        except versions.VersionMismatch:
            self.pair_table(game, game.vpmu_table)
            return
        except (OSError, ValueError) as exc:
            messagebox.showerror("Before playing", advice.explain(exc)[0], parent=self.root)
            self.update_buttons()
            return
        if warnings and not messagebox.askokcancel("VPMU script", "\n".join(warnings) + "\n\nContinue playing?",
                                                   parent=self.root):
            return
        try:
            display_changes = self.player.vpmu_display_plan(game)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("VPMU display", str(exc), parent=self.root)
            return
        existing = [change.path for change in display_changes if change.replaces]
        if existing and not messagebox.askokcancel(
                "VPMU display", "Replace these display files? They were not written by this app. "
                "Backups will be created first.\n\n" + "\n".join(map(str, existing)), parent=self.root):
            return

        self.launching = True
        self.launch_error_game = None
        self.last_stage = "Checking files"
        self.launch_fix.pack_forget()
        self.show_launch_progress()

        def done(code):
            self.launch_text.set("")
            if code:
                failed(RuntimeError(f"VPX closed with an error (code {code}). The logs show why."))
            else:
                self.summary.configure(text="Game ended.")
            updated = next((row for row in self.player.library() if row.title == game.title
                            and row.image == game.image), game)
            self.reload_library(updated)

        def failed(error):
            text, action = advice.explain(error)
            self.launch_error_game = game
            self.summary.configure(text=str(error))
            self.launch_text.set(f"Stopped at {self.last_stage.lower()}\n{text}")
            self.reload_library(self.game)
            self.show_launch_fix(action)

        self.start(self.with_library_snapshot(lambda: self.player.play(game, self.report,
                                                                       display_changes=display_changes)),
                   done, f"Starting {game.name}…", failed)

    def show_launch_fix(self, action):
        label, command = {
            "setup": ("Open Setup", lambda: self.open_tab(self.setup_page)),
            "software": ("Import game software…", lambda: self.choose_image(expected=self.game)),
            "table": ("Choose table…", self.choose_table),
            "logs": ("Open logs", self.open_logs),
        }[action]
        self.launch_fix.configure(text=label, command=command)
        self.launch_fix.pack(anchor="w", after=self.launch_label, pady=(6, 0))

    def attach_backglass(self):
        game = self.game
        path = filedialog.askopenfilename(parent=self.root, title="Choose a backglass for this table",
                                          filetypes=[("B2S backglass", "*.directb2s")])
        if path:
            def done(_):
                self.show_preview(game)
                self.summary.configure(text="Backglass attached to the paired table.")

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
            layout = self.selected_layout()
            roles = cabinet.resolve(layout, self.screens)
            if "lcd" not in roles and cabinet.EMBED_RECT in layout:
                rect = cabinet.lcd_rectangle(layout[cabinet.EMBED_RECT])
                if self.vpmu_geometry is not None:
                    width, height = self.vpmu_geometry[:2]
                else:
                    (width, height), _ = self.vpmu_playfield_size()
                if rect["rx"] + rect["w"] > width or rect["ry"] + rect["h"] > height:
                    raise ValueError(
                        f"The embedded LCD ({rect['w']} × {rect['h']} at {rect['rx']}, {rect['ry']}) "
                        f"must fit inside the {width} × {height} playfield.")
            self.player.save_layout(layout, self.screens, self.profile.get())
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("Save display layout", str(exc), parent=self.root)
            self.cabinet_unsaved.show(self.layout_unsaved())
        else:
            self.summary.configure(text=f"{self.profile.get()} display profile saved and active.")
            self.check_layout()
        self.update_buttons()

    def choose_vpxtool(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Select vpxtool.exe",
            filetypes=[("vpxtool", "vpxtool.exe"), ("Programs", "*.exe")])
        if not path:
            return
        chosen = Path(path)
        if not chosen.is_file() or chosen.name.casefold() != "vpxtool.exe":
            messagebox.showerror("Auto POV", "Choose vpxtool.exe.", parent=self.root)
        else:
            self.auto_pov_vpxtool.set(str(chosen))

    def save_settings(self):
        tool = self.auto_pov_vpxtool.get().strip()
        if tool and (Path(tool).name.casefold() != "vpxtool.exe" or not Path(tool).is_file()):
            messagebox.showerror("Save settings", "Choose a valid vpxtool.exe or leave the Auto POV path empty.",
                                 parent=self.root)
            return
        try:
            self.player.save_preferences(self.vpx_arguments.get())

            def save_tool(settings):
                if tool:
                    if settings.get(auto_pov.VPXTOOL_SETTING) == tool:
                        return False
                    settings[auto_pov.VPXTOOL_SETTING] = tool
                elif auto_pov.VPXTOOL_SETTING in settings:
                    settings.pop(auto_pov.VPXTOOL_SETTING)
                else:
                    return False
                return True

            self.setup.update_settings(save_tool)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Save settings", str(exc), parent=self.root)
            self.check_settings()
        else:
            self.summary.configure(text="Settings saved.")
            self.check_settings()
            self.refresh_vpmu()

    def check_settings(self):
        tool_changed = False
        variable = getattr(self, "auto_pov_vpxtool", None)
        if isinstance(variable, tk.StringVar):
            stored = str(self.setup.settings.get(auto_pov.VPXTOOL_SETTING, "") or "").strip()
            tool_changed = variable.get().strip() != stored
        self.settings_unsaved.show(
            self.vpx_arguments.get() != self.player.vpx_arguments() or tool_changed)

    def revert_settings(self):
        self.vpx_arguments.set(self.player.vpx_arguments())
        self.auto_pov_vpxtool.set(
            str(self.setup.settings.get(auto_pov.VPXTOOL_SETTING, "") or ""))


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
            PlayerWindow(root, setup)
            root.deiconify()
            root.mainloop()
    except OSError as exc:
        messagebox.showerror("SPIKE 2 VPX", f"SPIKE 2 VPX could not open.\n\n{exc}", parent=root)


if __name__ == "__main__":
    main()
