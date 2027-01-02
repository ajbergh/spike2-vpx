# SPIKE 2 VPX user guide

Use this guide to install SPIKE 2 VPX, prepare your first game, and configure
desktop, cabinet or VR play.

This guide describes **SPIKE 2 VPX 1.2.0**, which is VPMU-only. See the
[1.2.0 release notes](Release-Notes-1.2.0.md) and, for earlier releases, the
[1.1.0 release notes](Release-Notes-1.1.0.md) and
[1.0.1 release notes](Release-Notes-1.0.1.md). For the earlier beta, see the
[1.0.0-beta2 release notes](Release-Notes-1.0.0-beta2.md); for the earlier
dual-engine release, see the [0.9.2 release notes](Release-Notes-0.9.2.md).

- [What you need](#what-you-need)
- [Set up](#set-up)
- [Upgrade from an earlier release](#upgrade-from-an-earlier-release)
- [Prepare and play](#prepare-and-play)
- [Installed ROMs](#installed-roms)
- [Add a game](#add-a-game)
- [Prepare multiple games](#prepare-multiple-games)
- [Supported tables](Supported-Tables.md)
- [VPX and plugins](#vpx-and-plugins)
- [Other machines](#other-machines)
- [Cabinet displays](#cabinet-displays)
- [DirectOutput (DOF)](#cabinet-light-strips-through-dof)
- [Play in VR](#play-in-vr)
- [Settings and support](#library-settings-and-support)
- [Export a front-end launch script](#export-a-front-end-launch-script)
- [Uninstall](#uninstall)

## What you need

- **Windows 10 version 1809 (build 17763) or later, x64.** Windows 10
  Enterprise LTSC 2019 meets this minimum. No WSL or virtualization features
  are needed.
- **Visual Pinball X 10.9 BGFX x64, build 7092 or later** in the 10.9 family
  (`VPinballX_BGFX64.exe`). VPX 10.8 is not supported.
- **The VPMU plugin** in that player, 1.4.7 or later recommended. VPMU runs
  the game, its display, sound and saves.
- **Your own game software**: a Stern SD-card image (`.raw`, or a ZIP holding
  one card) or a prepared VPMU ROM ZIP.
- **A ready-made VPMU table** for the same game, edition and code version.

SPIKE 2 VPX does not convert or patch tables. If a VPMU table is published as a
patch, apply it with the patch author's tool first.

## Set up

1. Download the installer from the
   [releases page](https://github.com/ajbergh/spike2-vpx/releases), then install
   and open **SPIKE 2 VPX**. The installer is unsigned, so verify it against its
   SHA-256 file first. Select **Create a desktop shortcut** (unchecked
   by default) if you want a desktop icon; the Start menu shortcut is always
   created. The installer also asks where to keep the SD-card cache, which
   needs room for an extracted card.
2. In **Setup**, open the **Visual Pinball X** list, select
   **Browse for VPX…** and pick `VPinballX_BGFX64.exe`. The
   app looks in `C:\vPinball\VisualPinball` by default. To get VPX, download the
   Windows BGFX x64 ZIP from the
   [VPX releases page](https://github.com/vpinball/vpinball/releases) and
   extract the whole ZIP, or use [Get VPX + plugins](#vpx-and-plugins).
3. On the **VPMU plugin** row, select **Install VPMU…**, then the **Install
   VPMU** button in the [VPX and plugins](#vpx-and-plugins) window.
4. On the **ROM folder** row, select **Open VPX**. Open the **PinMAME** plugin settings and set **PinMAME Folder** to
   your existing VPinMAME directory (the one that holds `roms`). Save and close
   VPX. The app reads this setting on every new import and saves ROM sets in
   its `roms` subfolder.
5. Return to **Setup** and select **Check again**.

The **Setup checklist** has four rows. The first three must be **Ready**:

- **Visual Pinball X**. It also reports whether VR is available.
- **VPMU plugin**, installed for that player.
- **ROM folder**, the PinMAME Folder's `roms` folder.
- **DirectOutput (DOF)** is optional for desktop play. See
  [DOF](#cabinet-light-strips-through-dof).

When the three required rows are ready the app switches to **Games**. Until
then the bottom of the window names what is missing, with **Open Setup**. **Open logs**
opens the log folder. Settings and logs are stored under
`%LOCALAPPDATA%\Spike2Vpx`.

## Upgrade from an earlier release

Back up your library, saves and original cards first. Close SPIKE 2 VPX and
VPX, then run the newer installer over your native installation. You do not need
to uninstall first. Uninstalling deletes your library, settings, app-stored card
images and saves.

If the installation still has UnSpike, Setup lists what the upgrade removes
before it changes anything. Select **Cancel** to keep your current version.
Silent installs upgrade without asking.

- Your library, cabinet layout, DOF settings and VPX launch arguments are kept.
- The installer removes the UnSpike engine, the older table tools and the
  `Spike2Vpx.Controller` registration.
- Games that were paired only with UnSpike stay in the library and show
  **Needs table**. [Pair a VPMU table](#prepare-and-play) with each. Their old
  UnSpike fields remain in `setup.json`.
- UnSpike saves are not carried into VPMU. VPMU keeps its own saves.
- Tables that Pinball Asset Decryptor (PAD) already converted to VPMU can be
  paired as they are.
- VPX 10.8 users need a VPX 10.9 BGFX player.
- Export your [launch scripts](#export-a-front-end-launch-script) again.

**Upgrading from a WSL release (0.7.x or earlier)?** Back up your saves and
card files outside the app's storage, then uninstall the old release with WSL
enabled. Its uninstaller removes the private `SPIKE2-VPX` distro, the saves and
cards stored inside it, and the app's library and settings. Setup offers to run
the old uninstaller when it detects one.

## Prepare and play

1. Open **Supported Tables** to find the ROM set for your game, then get a
   VPMU table for the same edition and code version.
2. In **Games**, select **Add game…** and choose your game software and the
   VPMU table. The app checks the table's script and pairs it. It does not
   modify or copy the table. See [Add a game](#add-a-game).
3. To start from the game software alone, select **Import game software
   only…**, then **Choose table…**. **Get from Stern** opens Stern's
   download page. **Choose folder…** lists the `.raw` images in a folder.
4. Select the game in **Game library** and click **Play**. Closing VPX returns
   you to the library. The app window hides while you play.

If a start fails, the message says what happened, and the button under it opens
the place to fix it or the logs. **Help**, at the top of the window, opens this
guide.

The script VPX would run must identify the ROM set in one of these ways:

- it loads `spike2.vbs` and sets `cGameName` to the set;
- it creates `VPMU.Controller` itself and assigns the set as its `GameName`; or
- it is a PAD-VPMU conversion whose `PadVpmuSet` names the set.

A `.vbs` file with the same name beside the table replaces the embedded script,
and the app checks that file instead. If a `spike2.vbs` (or `cgc.vbs` or
`WPC.vbs`) beside the table differs from the player's copy, the app asks before
playing. Only run scripts you trust.

The button next to the game shows the next step: **Add game…**, **Choose
table…**, **Click to fix** for a moved file, **Open Setup**, **Play**, **Play in
VR** or **Try again**. Library cards show **Ready**, **Needs table**, **Needs
attention**, **Needs VPX** or **Check VPMU setup**.

### Image imports

Each new import saves a verified `roms/<set>.zip` in your PinMAME Folder. Your
source file is left unchanged. A card inside a ZIP is extracted to the SD-card
cache while the ROM set is built. Leave enough free space for the extracted card
and the new ROM set.

A prepared VPMU ROM ZIP is identified by its contents, checked and copied to
the PinMAME Folder if that set is not already there. An existing set is verified
and never replaced. Importing an image for a different ROM set than the saved
pairing is rejected.

Game entries that point at a `.raw` card from an earlier release still work. The
app builds their ROM set when you play.

### What happens when you play

The app checks the player, VPMU, the table script and the ROM set, then starts
VPX directly in play mode with a temporary copy of your VPX settings. That copy
points VPMU at the ROM folder. VPMU keeps the game's saves. If the table's folder
has its own `pinmame/roms` directory, VPX uses it first, so the app verifies the
set there or hard-links the imported ZIP into it. A hard link needs both on the
same drive.

### Per-table LED light levels

For a paired table, **LED light levels…** under **Prepare table** sets the
brightness of that table's Expression Lighting rail strips and speaker lights
from 0 to 100%. The defaults are rails 100% and speakers 25%; 0 turns a light
off. Other addressable strips stay at full brightness. The setting is saved
with the game in the library, included in library backups, and used by
exported launch scripts.

The levels scale the light output from
[Expression lighting and toys from the game](#expression-lighting-and-toys-from-the-game).
They do not change the game's own lamp values or your DirectOutput files.

### Tables made for another version

A ROM set name includes its code version, so `godzilla_116` and `godzilla_117`
are different sets. When you choose a table, or play one that now asks for
another version, the app says which set the table needs and which you have:

- **Switch to** appears if you already have the set it needs. It pairs the table
  with that set and leaves your other game in the library.
- **Get** (Stern SPIKE 2) or **Import ROM set...** (other machines) appears if
  VPMU supports that version but you do not have it.
- **Run with** your version is offered for the same game and edition only, never
  Pro in place of LE. It usually works between close versions, but lamps, coils
  or modes can be wrong. The app asks before doing anything.

**Run with** writes a `.vbs` file beside the table, which VPX runs instead of the
table's own script. The `.vpx` is not changed. A `.vbs` file that was already
there is kept as `<table>.vbs.before-version-change`. To undo, delete the new
`.vbs` file and give the old one back its name. PuP or other media looked up by
the table's game name may follow the new name.

The `.vbs` file holds a copy of the script. If you update the table, the app
stops and asks you to use **Choose table…** again. The app also sets an
override aside when you pair or play the table with a set that the table itself
asks for. A file set aside is renamed to `.vbs.old`, then `.vbs.old2` and so on.
Choosing a table that does not pass, or cancelling, changes nothing. Starting
the table outside the app still runs the old copy, so delete it after an update. Uninstalling the app leaves these files in place.

## Installed ROMs

The app looks for ROM sets VPMU can play in the `roms` folder under VPX's
**PinMAME Folder** (PinMAME plugin settings, VPX 10.9). SPIKE 2, Chicago Gaming
and Pedretti sets appear in **Games** as **Installed … · Needs table**. Select
the game and **Choose table…** to add it to your library.

Detection reads ZIP directories only and changes nothing. A set must be stored
(uncompressed), complete and named after the set, such as `dpool_116.zip`.
SPIKE 1 and ordinary PinMAME ROMs are not listed. Select **Check again** in
**Setup** after installing ROMs or changing the PinMAME Folder. An installed set
stays listed after **Remove game…**.

## Add a game

Choose **Add game…** in **Games** or **Supported Tables**. From a
**Supported Tables** row, the wizard requires that row's ROM set.

1. **Choose your files.** Select **Game software** (card image, card ZIP or
   VPMU ROM set ZIP) and the **Visual Pinball X table**. **VPX & plugins…**
   opens player setup. **Where do I get a table?** opens a community
   invite. Once you choose game software, the window says which table it needs.
   For a card image that comes from the file name. Select **Check files**.
   Checking a new card saves its ROM set in the PinMAME Folder.

   If Setup is not finished, the window says what is missing and **Open Setup**
   takes you there. When a check fails, a button beside the message offers
   another file, Setup or the logs.
2. **Review and save.** Read the report. **Back** keeps the selected files.
   **Cancel** leaves the library unchanged, although a verified ROM set may
   remain on disk. **Save** adds or updates the pairing. **Save and play** also
   starts the game.

## Prepare multiple games

In **Games**, select **Add many games…**. Use **Add folder…**, **Add files…** or
drop files from Explorer. Folders are searched with their subfolders; directory
links and folders starting with a dot are skipped. Select cards or ZIPs and
choose **Prepare**.

Each successful item gets a verified ROM set and a **Games** entry. Existing
pairings are kept. A Stern `.sdcard.raw.zip` download builds directly to a ROM
set. Tables are not paired in this dialog; use **Choose table…** afterwards.

**Pause** waits for the current file to finish and **Resume** continues.
**Cancel queue** drops the pending files. Select a row to read its result.

For machines that need several original files, use **Build ROM set...** in
**Supported Tables**.

## VPX and plugins

Select **VPX & plugins...** in **Setup**. The large button does the next thing
the chosen player needs: **Download VPX and VPMU**, **Use this player**,
**Install VPMU** or **Update VPMU**. Choose a Windows BGFX x64 executable with
**Browse VPX...** if you already have one. A download is a separate copy, which
needs no VPX installer or administrator access. Changing an existing
installation needs write access to the listed folders.

**Show advanced options** shows everything below.

- **Check releases** refreshes VPX and VPMU release information from GitHub and
  labels each download as pinned or from GitHub.
- **Verify VPMU** downloads or reuses the release ZIP and compares SHA-256
  hashes with the selected player's plugin files and scripts. It previews what
  a repair would add, replace or keep, and changes nothing.
- **Install or repair VPMU…** updates the selected player in place, including
  VPMU's helper programs and nested runtime folders such as `mpf`. Close all
  VPX windows first. The app shows the version and paths before you confirm,
  backs up changed files with their folder layout, and checks the installed
  hashes. It leaves your INI, saves, ROMs and other plugins alone. If you
  cannot write to the player folder, use **Update VPMU in a copy**.
- **Restore VPMU…** undoes the most recent change for the selected player. It
  stops if a backup fails verification or a file has since been edited. Use it
  before playing again if an update was interrupted.
- **Get VPX + plugins** downloads the standalone ZIP, its bundled plugins and
  VPMU, and checks file size and SHA-256. **Update VPMU in a copy** keeps the
  selected player version and bundled plugins and replaces VPMU in a new
  folder. Each copy starts with VPMU enabled. A copy created without an
  existing VPX profile starts with VPX's DOF plugin turned off.
- **Use this player** changes the selected executable. Close VPX first.
- **Plugins** lists plugin versions. Select one and choose **On**, **Off** or
  **Default**. Missing or damaged plugin files still require installation or
  repair. If VPMU is present but not enabled, the app enables it in its private
  launch profile and leaves your VPX INI unchanged.
- **Import INI...** reads an existing VPX profile. **Save launch profile**
  saves a private copy for this executable, used instead of a custom `-Ini`
  argument. Your original INI is untouched.
- **ScoreView and playfield** sets display position, size and rotation.
  **Small desktop** enables VPMU and Nixie with a 600 by 960 playfield and a
  floating 192 by 108 ScoreView. **Nixie layout folder** is optional.
- **Check VPMU on startup** is on by default. It requests public release
  information from GitHub and sends no game files, library entries or
  settings. A successful check is reused for 24 hours.
- **Auto-install…** is off by default. You can enable it for one player after
  reviewing that installation with **Install or repair VPMU…**. It installs a
  verified stable release with VPX closed and backs up what it changes.
  **Disable auto-install** turns it off.

Copies and profiles live under `standalone` in the app data folder. Downloads
come from [VPX](https://github.com/vpinball/vpinball/releases) and
[VPMU](https://github.com/VPMUnleashed/vpmu/releases).

## Other machines

**Supported Tables** also lists sets reported by your installed VPMU plugin.
At startup and after VPMU changes, the app queries `vpmu64.dll` for its game
and ROM definitions and caches the answer by the plugin file's hash. A VPMU
update can therefore add support for a new ROM set automatically while the
bundled catalog stays available offline. For sets reported by the installed
VPMU library, the app trusts VPMU's support and ROM validation instead of
rechecking the older bundled file inventory; VPMU validates the set when the
game starts.

Besides SPIKE 2, VPMU runs Chicago Gaming, Pedretti Gaming, Spooky Pinball,
American Pinball, Dutch Pinball, Barrels of Fun, Pinball Brothers, Haggis Pinball,
Heighway Pinball and HEXA Pinball machines. See [Supported tables](Supported-Tables.md).

1. Install VPMU as described above. Use VPMU 1.4.7 or later.
2. Get the ROM set:
   - **Chicago Gaming and Pedretti Gaming:** import an existing VPMU ZIP in
     **Games**, or select the set in **Supported Tables** and click
     **Build ROM set...**. Select the original software, or a Pedretti kit's
     card, game package and updates together, and choose a new ZIP filename.
   - **Spooky, American, Dutch, Barrels of Fun, Pinball Brothers, Haggis Pinball,
     Heighway Pinball and HEXA Pinball:** make the set with **Add a game** in VPMU,
     which handles their players, Python, updates and passwords. Some games ask to
     download a part VPMU does not ship, such as Godot, Python, MPF or Debian
     packages; VPMU 1.4.7 makes Fathom Revisited, The 3 Musketeers and Space Hunt
     sets on Windows only. Then import the ZIP in **Games**.
3. Use **Choose table…** with a ready-made table for that set. Its script must
   create `VPMU.Controller` and name the set, or load the machine's system
   script with a matching `cGameName`.
4. Click **Play**. Verification covers ROM metadata, ZIP integrity and script
   declarations. It cannot confirm gameplay.

## Cabinet displays

Open **Cabinet** and select **Identify screens**. These settings place the
Stern LCD for SPIKE 2 games and the B2S backglass. Set up the playfield screen
in VPX.

Choose a **Stern LCD mode**, then select **Save display layout**:

- **Borderless fullscreen** fills the **Stern LCD screen**.
- **Borderless region** uses part of that screen.
- **In-table (VPX)** draws the LCD inside the playfield window.

The **Automatic (spare screen)** choice uses a secondary screen when one is
available and otherwise draws in-table. It does not use the backglass screen.
**Single-screen preset** selects in-table and **B2S default**. **Test layout**
outlines the result before you save.

The app writes the layout beside the table. Use **Apply VPMU display to paired
tables** to review and apply it, or let the app do it when you play.

- `<table>.ini`: only the Stern LCD and table-local B2S backglass screen
  settings are changed during normal play. Everything else in the file, such as
  your point of view, is kept, and no backup copy is made. The optional **Auto
  POV…** action changes the point of view only when you run it (see below).
- `<table>.nix`: the LCD layout. A `.nix` the app did not write is replaced only
  after you confirm, and is backed up beside the table with a `.spike2-backup-`
  suffix.
- `<table>.res`: the backglass position. See [Backglass](#backglass).

VR launches do not update these files, but may still use files left by desktop
launches. Chicago Gaming and FunHouse tables get the backglass position only.

### Fit a table's view with Auto POV

Select a game with a `.vpx` table, then choose **Auto POV…** under **Prepare
table**. This is optional: no POV settings change during launch or normal play.
The action uses the table geometry via `vpxtool.exe` (v0.40.x or compatible)
and the active VPX profile's `ScreenWidth`, `ScreenHeight`, `ScreenInclination`
and `ScreenPlayerX/Y/Z` cabinet settings, plus the active playfield monitor
resolution (including fullscreen). If no `vpxtool.exe` is found, the app asks
you to select it once and remembers the path. Portrait/vertical cabinet monitors
are supported; the active resolution is normalized to its long and short edges.
A square playfield resolution is not supported. The fit frames the playfield's
back toys, side walls and apron or lockdown target so the view fills the cabinet
screen across playfield aspect ratios; empty borders can still show where a
table hides its cabinet geometry.

Review the confirmation, then apply the fit. The app updates only the POV and
cabinet screen keys in `<table>.ini` and keeps other settings in that file.
Your previous POV values are saved in the app data folder before the change.
**Revert POV** restores those saved values; it is available for that table until
you revert it. If Auto POV cannot read the table or solve a fit, the existing view is kept and
the reason is shown. The solver is prediction, not a guarantee of every table's
physical framing, so check the view after applying it.

Auto POV never runs automatically, so launching a game, playing in VR or
starting VPX outside the app does not trigger it. Because it changes the
table's `.ini`, VPX uses the fitted view whenever it opens that table until you
click **Revert POV**. It does not hide table frame objects.

### Position the Stern LCD

For a DMD cutout, choose **Borderless region**, select the DMD monitor and enter
**X offset**, **Y offset**, **Width** and **Height** in pixels from that
monitor's top-left corner. For a centred 1024 by 576 cutout on a 1024 by 768
display, set X to 0 and Y to 96.

If B2S already has your DMD coordinates, use **Import ScreenRes…** to open
`ScreenRes.txt` or a table's `.res` file, review with **Test layout**, then save.

When the LCD is drawn in the table (**In-table (VPX)**, or no spare screen),
**SPIKE 2 VPMU embedded LCD** appears. There the in-table position and size are
in playfield pixels. Drag the LCD in the preview to move it, or drag its lower
right corner to resize it at the chosen 1360 × 768 or 800 × 480 aspect ratio.
The preview uses the launch profile's playfield window size; table-specific VPX
settings can change it.

When cabinet and Windows display numbers differ, **Cabinet** shows both.
**Display profile** saves a **Desktop** or **Cabinet** layout, and **Load
profile** applies it.

### Backglass

To show the backglass on a cabinet screen:

1. Install 64-bit B2S Backglass Server.
2. Put the table's `.directb2s` file beside it. If you downloaded it
   separately, use **Attach backglass…** in **Games**, which does not replace an
   existing backglass.
3. In **Cabinet**, choose a screen under **B2S backglass screen** and select
   **Save display layout**.

When you play or apply the layout, the app writes two table-local files:
- `<table>.ini` gets a `[Backglass]` override so the B2S/B2S Pro plugin built
  into VPX shows that table's `.directb2s` on the chosen screen. Your global VPX
  backglass settings are not changed, so tables outside SPIKE 2 VPX keep the
  global default.
- `<table>.res` tells B2S Server to fill the same screen with the backglass.
  Other values come from the `ScreenRes.txt` in the table folder, or else from
  the one in the B2S Server folder.

Choose **B2S default** to have the app remove the backglass overrides it wrote.
A `.res` you made yourself is never changed.

## Cabinet light strips through DOF

DOF is optional. VPX 10.9's own DOF plugin drives cabinet hardware, using your
DirectOutput configuration. SPIKE 2 VPX helps set that up on the **DOF** tab and
leaves the plugin setting in place when it launches a game.

For a cabinet with an existing DirectOutput setup:

1. In **Setup**, choose your VPX 10.9 BGFX player.
2. If the **DirectOutput (DOF)** row offers **Import existing
   configuration…**, select it, or open the **DOF** tab.
3. Review the plan and select **Apply migration**.
4. Select **Check again**, then play a table.

The import copies your configuration into
`%APPDATA%\VPinballX\10.9\directoutputconfig\` and leaves the original
DirectOutput files unchanged. The **Detected DOF cabinet** panel on the DOF tab
lists the configured toys and shows the detected left/right strips, speaker
rings, topper, backboard and undercab lighting on a simple cabinet diagram;
select a toy to highlight its position and controller. See the
[DOF setup and migration guide](DOF-Migration-Guide.md) for backups, rollback
and troubleshooting.

### Where VPX looks for DOF configuration

With VPX 10.9 build 7339 or later, `DOFPath` can point at an existing
DirectOutput folder, its `Config` folder, or a folder that holds
`GlobalConfig_B2SServer.xml` itself. Under that base folder, VPX reads the first
of `directoutputconfig\`, `Config\` and the base folder that contains
`GlobalConfig_B2SServer.xml`, and SPIKE 2 VPX follows the same order for setup
checks and launch-time lighting.

Before VPX build 7339, VPX reads only `directoutputconfig\` under `DOFPath`, so
a custom `DOFPath` must be its parent. If your configuration is in `Config\`
or in the `DOFPath` folder itself on an older or unidentified VPX build, the
DOF row reports **VPX update required**; update VPX instead of importing a
duplicate.

Import, repair and refresh write only to `directoutputconfig\`. When VPX
already reads its configuration from `Config\` or from the `DOFPath` folder
itself, the app shows that configuration but does not replace it with an import
or repair; edit that configuration in place or change `DOFPath` first.

### Expression lighting and toys from the game

For SPIKE 2 games, when the VPX DOF plugin is enabled, each launch builds a
temporary copy of your DirectOutput configuration with a row for the game. Your
tables, VPX settings and DOF files are not changed. It needs a `Cabinet.xml` and
`directoutputconfig*.ini` files in the DOF configuration folder VPX reads.

- **Side strips** follow the game's Expression Lighting blades, in up to 24
  parts a side. Continuous numbered blade chains (such as 96 pixels numbered
  1–96) are split into left and right 48-pixel halves. A game without blades
  uses its speaker lights. A game with neither keeps your own strip rules. The
  speaker ring follows the speaker lights, at 25% intensity by default (see
  [Per-table LED light levels](#per-table-led-light-levels)); an addressable ring
  is split into zones like the side strips.
- **Other addressable strips** named undercab, topper, backboard, rear, apron
  or any other strip name follow the same show on every SPIKE 2 table. Left or
  right names follow that side's lighting; the other strips use the combined
  playfield show. On tables without Expression Lighting or speaker lights, the
  side strips keep your rules while undercab/topper/backboard strips still
  follow the table's playfield RGB lights and named lamps. Matrix and flasher
  outputs keep their own rules.
- **Smooth strip brightness and fades** use the **SPIKE 2 VPX cabinet strips**
  plugin, which reads the game's lamp levels and sends brightness-scaled DOF
  events with a quick attack, a slower fall-off, and a short fade when the
  selected hue changes. If the plugin cannot be installed, direct Native DOF
  rules use VPMU lamp (`L`) conditions as a fallback with a short 120 ms fade.
- **Classic tables without Expression Lighting lamps** derive temporary
  cabinet and speaker lighting from the game's own playfield LED codes. For
  Batman 66, Aerosmith, Guardians of the Galaxy, Iron Maiden, The Beatles, The
  Munsters, Black Knight: Sword of Rage, Stranger Things, Teenage Mutant Ninja
  Turtles, Avengers: Infinity Quest and The Mandalorian, playfield RGB lights
  on the left and right drive the side strips. Named speaker lamps are preferred
  for the speaker ring; otherwise center/playfield RGB lights or center lamps are
  used. If a table has no playfield RGB groups, named left/right lamps are used
  with their color words (or a rotating palette). Any leftover playfield RGB
  groups and named lamps feed the ambient undercab/topper/backboard strips, so
  all of the table's addressable outputs share the show. Parenthesized letter
  inserts such as `BEAT(L)EMANIA` are not mistaken for left/right cues. Games
  with real Expression Lighting or speaker lights use those first; other games
  keep their own strip rules.
- **Flippers, slingshots, pop bumpers, shaker, knocker, gear, fan and cabinet
  buttons** follow the game's own coils and button lamps, for outputs named that
  way in your configuration. Power and timing come from your existing rule,
  including DOF variables; condition polarity is kept, and an explicit `0` in
  an existing row keeps that output disabled. A supported output with no
  authored row gets a default rule.
- **Matrix words and captions** use the ROM's own lamp states with your
  installed DOF letter shapes. For example, Metallica's nine letter inserts
  draw **METALLICA** on the matrix; parenthesized letter inserts and named
  `EXTRA BALL`/`SHOOT AGAIN`-style lamps drive supported words and captions.
  The temporary profile copies `DirectOutputShapes.xml` and its bitmap and
  points the private global configuration at them.
- Rules in your files for those outputs and strips are replaced in the copy only.
  All other rules are kept by default. On the **DOF** tab, **Generate ROM-only
  DOF rules for SPIKE 2 games** makes a fresh row from the ROM instead, dropping
  table aliases, authored effects and table XML patterns from the temporary
  profile.

The app copies the **SPIKE 2 VPX cabinet strips** plugin into
`plugins\spike2lights` in your VPX preference folder when needed and enables it
only for games started through the app. Uninstalling the app removes it.

Blade lighting needs VPMU 1.2.13 or later; with an older VPMU the side strips follow
the next source in that list. The log in **Settings** records what
each launch drives, or why nothing was added.

### Strip lighting on other machines

These games also drive strips from their own RGB lights, with the same plugin
and colors. Only the strips change: toys keep your own rules, taken from the
original machine's row for Tales of the Arabian Nights (`totan`) and Cactus
Canyon (`cc`).

| Game | Side strips | Speaker ring |
| --- | --- | --- |
| Tales of the Arabian Nights (Pedretti) | The machine's two side strips | The speaker lights |
| Pulp Fiction | Left and right playfield GI | Your own rule |
| Cactus Canyon (remake) | Left and right GI | Your own rule |
| Rick and Morty | Your own rule | The speaker lights |

VPMU reports one color for each of these, so a strip shows one color along its
whole length. The table has to take lamp levels (`UseVPMModSol = 2`) for
brightness and fades. Without that, Pulp Fiction and Cactus Canyon colors are
shown at full brightness or off, and the Tales of the Arabian Nights strips stay
dark.

Other games keep your own strip rules. VPMU reports no RGB lights for the
Medieval Madness, Attack From Mars and Monster Bash remakes, FunHouse 2.0 or
Whirlwind, and does not say where the lights of the other Spooky, American,
Dutch, Barrels of Fun, Pinball Brothers, Haggis Pinball, Heighway Pinball and HEXA
Pinball games are.

## Play in VR

VR needs a VPMU table with a VR room and an active OpenXR runtime, such as Quest
Link, VDXR or SteamVR OpenXR.

1. Start your headset connection.
2. In **Setup**, check that the **Visual Pinball X** row shows `VR ready` and
   your runtime name. If it shows `VR unavailable`, select an active OpenXR
   runtime.
3. In **Games**, tick **Enable VR** next to **Play**. The button changes to
   **Play in VR** and the choice is remembered. Exported scripts use the current
   setting at launch.

From PowerShell, add `-Vr`:

```powershell
.\Play-Spike2Vpx.ps1 -Card "D:\VPinMAME\roms\<set>.zip" -Table "C:\Tables\<table>.vpx" -Vr
```

How the display appears in the headset depends on the table.

## Library, settings, and support

In **Games**, filter by **All games**, **Favorites** or **Recently played**.
**Show details** reveals file paths and **Open logs**. **Choose artwork…** sets
a PNG or GIF for the game; otherwise the app uses the backglass image or a
bundled preview.

**Remove game…** removes an entry. An unused app-cached card image is
deleted. Your source files, tables and ROM sets are kept.

### Cabinet mode

Press **F11** for the fullscreen cabinet library. Use Up/Down or flippers mapped
to the left and right Shift keys to browse, Enter or Space to select, and Esc to
leave.

### VPX launch arguments

To pass extra options to VPX for all games, enter them under **Settings → VPX
launch arguments** and select **Save settings**. Use double quotes around an
argument that contains spaces, for example `-c1 "Cabinet A"`. SPIKE 2 VPX
supplies the table, play mode and settings file itself.
[VPX command-line options](https://github.com/vpinball/vpinball/blob/master/docs/CommandLineParameters.txt)

Audio routing and volume are set in VPX and the table.

### Support report

**Preview support report…** in **Settings** shows the text before you save it
with **Save ZIP…**. It includes setup checks, VPX display settings, your library
titles and table filenames, DOF diagnostics and recent launches. User profile
paths and email addresses are removed. Review it before sharing.

### Back up or restore the library

**Back up library…** stores pairings, favorites, play history, display profiles
and VPX arguments as JSON. It stores paths, so copy image, ROM, table and
artwork files separately when moving to another PC. After **Restore backup…**,
fix any moved files and check the screen assignments.

## Export a front-end launch script

In **Games**, select a paired game and choose **Export launch script…**. Save a
`.bat` or `.cmd` file. For LaunchBox, use it as the game's **Application Path**
and leave emulator selection off. The script stays running until VPX closes.

The script records the current [VPX arguments](#vpx-launch-arguments) and the
paired ROM and table. Export again after changing arguments or moving or
replacing the app, table or ROM. Junction and symbolic-link targets are stored
as resolved paths.

## Uninstall

Uninstall from Windows **Installed apps** under the account that installed the
app. It closes the app's own processes, removes any `Spike2Vpx.Controller`
registration and UnSpike files left by earlier releases, removes its cabinet
strip plugin from your VPX preference folders, and removes the app's
settings and library, logs, cached card images and native saves
(`%LOCALAPPDATA%\Spike2Vpx\native`). If Auto POV saved previous table POV
values, uninstall restores them before removing the Auto POV backups. It also
removes the installed VPMU library cache (`vpmu-library.json`). Back up
anything you want to keep.

Your source files, VPX tables, ROM sets and VPMU saves in your PinMAME Folder,
VPX, and B2S and DOF installations are kept. Other folders in the app data
directory, such as standalone VPX copies under `standalone`, are not removed.
