# SPIKE 2 VPX user guide

Use this guide to install SPIKE 2 VPX, prepare your first game, and configure
desktop, cabinet, or VR play. This guide covers the current source. See the
[0.8.5 release notes](Release-Notes-0.8.5.md) for installation and upgrade details.

- [Set up](#set-up)
- [Prepare and play](#prepare-and-play)
- [Supported VPX tables](Supported-Tables.md)
- [Cabinet displays](#cabinet-displays)
- [DirectOutput (DOF) & VPX 10.9 migration](#cabinet-light-strips-through-dof)
- [VPX 10.9 DOF migration & architecture guide](DOF-Migration-Guide.md)
- [Play in VR](#play-in-vr)
- [Library, settings, and support](#library-settings-and-support)
- [Export a front-end launch script](#export-a-front-end-launch-script)
- [Uninstall](#uninstall)

## Windows-native development preview

On Windows x64, the 0.8.x source supports **VPX 10.8 DirectX 9 or OpenGL x64**
for desktop and cabinet play, and **VPX 10.9 BGFX x64** from build **7092**
onward in the 10.9 family. For [VR](#play-in-vr), use 10.8 OpenGL with
OpenVR or 10.9 BGFX with OpenXR.

**Upgrading from 0.8.4?** Run the 0.8.5 installer over your existing
installation. Use **Patch again** for TMNT LE Glider tables. Review the
Stern ROM mappings on the **DOF** tab if you previously used the defaults.
For VR, check the OpenGL player and runtime in [Play in VR](#play-in-vr).

**Upgrading from a WSL release?** Back up your saves and card files outside
the app's storage. Uninstall the old release with WSL enabled.
The old uninstaller removes its private `SPIKE2-VPX` distro, the saves and cards
stored inside it, and the app's library and settings. Import the local cards,
select VPX, and prepare the tables again after installing the native preview.
When Setup detects an older release, it offers to run the old uninstaller.

A native package is unsigned during the preview. Compare the installer hash
against the accompanying SHA-256 file. If Windows SmartScreen displays a warning
for that verified installer, choose **More info**, then **Run anyway**. Keep Defender
enabled during installation and play. During installation, select **Create a
desktop shortcut** (unchecked by default) if you want a desktop icon; the Start
menu shortcut is always created.

1. Open SPIKE 2 VPX. In **Setup**, choose your supported VPX x64 installation
   and complete the controller check.
2. In **Games**, select **Import image** and choose a local `.raw` card or a ZIP
   containing one `.raw` card. The app reads raw images in place and extracts
   ZIP imports into its Windows library.
3. Select **Choose table** and pick a matching VPX table release. A supported
   card revision plays with an **Untested card build** label until the project
   records a native run.
4. Select **Play** to launch the pairing. For a front end, select **Export launch
   script…** to save a Windows command that opens the same card and table.
   Re-export commands from an older installation to capture the new paths and
   settings. [Supported tables](Supported-Tables.md)

To remove the preview, close VPX and SPIKE 2 VPX, then uninstall
**SPIKE 2 VPX** from **Installed apps** in Windows Settings. This removes the
controller registration, app-owned storage, and native saves. Source cards
outside app-managed storage, VPX, and B2S and DOF installations are kept.

## Set up

Open **SPIKE 2 VPX** from the Start menu or **Start SPIKE 2 VPX.cmd** in
a portable copy. The player chooser appears once per new profile.

- **Use new** downloads VPX and VPMU into a separate folder, configures
  windowed play and opens Games. It leaves the installed VPX and controller
  registration alone. New profiles default to VPMU.
- **Use installed** lets you pick your player. S2V keeps the existing layout
  and can install its LCD plugin in the selected VPX 10.9 folder.
- **Set up later** opens the app without choosing a player.

Closing the chooser also dismisses it for future launches. If your player
moves or you need a different one, use **Setup > Use preferred VPX** or
**Choose existing**. Each separate portable profile has its own first launch.

**Windows 10 build 19044 or later (x64) and a supported Visual Pinball X
player are required.** No WSL or virtualization features are
needed. When the installer opens the app, setup checks the Windows-native
**SPIKE 2 runtime**, **Visual Pinball X**, and the per-user **Table controller**
registration. Select **Set up** to register the controller if needed, or
**Check again** to refresh the checklist after making a change. While the first
check runs, the game library shows **Checking…** on each game. A change on the
**DOF** tab refreshes the checklist but keeps the runtime result from the last
verification. **Check again** and **Set up** always verify every runtime file
again.

If **Table controller** points to a previous copy whose controller files are
missing, select **Repair table controller** to register this copy. If the
previous copy still has its controller files, select **Switch table controller…**,
review the old install path, and confirm the switch. Close VPX before switching.
If Setup finds a verifiable `Spike2Vpx.Controller` registration pointing to a
removed SPIKE 2 VPX installation, **Set up** removes only that stale
registration and registers this copy. Removing a machine-wide stale entry
requires administrator approval. Other or unrecognized COM registrations are
left unchanged; in particular, Setup does not remove the shared
`PAD.Controller` registration. The repair keeps your library, settings, and
saves.

![Completed Setup checklist with VPX 10.9 BGFX selected](../assets/screenshots/setup.png)

### Upgrade an existing native installation

Close SPIKE 2 VPX and Visual Pinball X before running a newer native installer
over an existing native installation. In-place native upgrades preserve your
game library, prepared table paths, display layout, DOF and backglass settings,
VPX launch arguments, and native saves.

### Choose your VPX version

The app checks `C:\vPinball\VisualPinbal` by default. Use **Choose VPX…** to pick
your executable. If the folder contains several supported players, use the
**VPX version** picker to switch between them. Settings and setup logs are
stored under `%LOCALAPPDATA%\Spike2Vpx`.

- For VPX 10.8, choose `VPinballX64.exe` (DirectX 9) or `VPinballX_GL64.exe`
  (OpenGL). Prefer DirectX 9 for flat play. VR uses OpenGL.
  Outside VR, the Stern LCD opens on the assigned cabinet LCD display or region.
  With neither assigned, it opens in the upper-right of the playfield monitor
  or primary display. App launches use borderless or windowed VPX so the LCD
  stays visible. A VPX table must be compatible with 10.8. Backglasses use
  registered 64-bit B2S Server. Cabinet outputs use the same DOF backend
  preference as VPX 10.9. The DOF migration tools require VPX 10.9 BGFX.
  [VPX 10.8.0 download](https://github.com/vpinball/vpinball/releases/tag/v10.8.0-2051-28dd6c3)
- For VPX 10.9, choose `VPinballX_BGFX64.exe` (build **7092** or later in the
  10.9 family). Setup installs and verifies the bundled `spike2lcd` plugin and
  checks for an active OpenXR runtime for [VR](#play-in-vr).

VPX 10.8 normally uses `%APPDATA%\VPinballX\VPinballX.ini`. The app uses a
session copy when it needs to disable B2S or set OpenGL to desktop or VR mode.

VPX 10.9 has its own preferences under `%APPDATA%\VPinballX\10.9`.
Configure your input bindings in VPX 10.9 after upgrading. For a latency
baseline, try **Frame Pacing** with **Max. Prerendered Frames** set to **1**.
HDR is available with BGFX's DirectX 11 backend on a compatible display.
SPIKE 2 VPX uses a temporary settings copy when a session overrides VR,
B2S, or the LCD plugin, and plays the Native Stern LCD on a temporary table
copy. Settings you change in VPX during the game, such as the view, the VR
table position or a table's options, are copied to your own preferences and
the table's INI when VPX closes; the session's overrides are not.
[VPX 10.9 upgrade notes](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Upgrading%20Table%2010.9.0.md)
· [Latency settings](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Latency.md)
· [BGFX build features](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Build%20Differences.md)

### VPX Standalone and plugins

On first launch choose **Use new**. Later, **Setup > Use preferred VPX** also reads
the newest [VPX release notes](https://github.com/vpinball/vpinball/releases),
including betas, and follows the Windows BGFX 64-bit standalone recommendation.
The link must match a supported asset and its published SHA-256. S2V reuses
an exact verified ZIP from its cache or your Downloads folder. Otherwise it
downloads the ZIP. It prepares and selects a new copy with VPMU and SPIKE 2 LCD.
If the recommendation cannot be verified, your selection stays in place.
**VPX & plugins > Get VPX + plugins** remains available for manual selection.

The desktop preset fits three windows into the primary monitor's work area.
For VPMU play, S2V estimates playfield proportions from VPX dimensions,
camera inclination, scale and rotation. ScoreView follows the machine's LCD
or DMD format. Narrow monitors can put the score and backglass above the
playfield. A missing backglass file can leave that output blank. Manual
geometry edits take precedence. The preset enables frame pacing and the
PinMAME, B2S, PUP and Nixie plugins. The VPX startup wizard is already complete. VR and the
VPX DOF plugin start off in this profile. Existing S2V VR and cabinet choices
still apply. VPMU games need the player and a paired table and ROM set.
They do not require switching the SPIKE 2 table controller.

In **Games**, pair your table and press **Play**. Use **5** for credit,
**1** to start, **Shift** for the flippers and **Enter** to launch.
Use **F12** during play for live settings, including input assignments.
VPX 10.9 changed input and nudging. Map cabinet buttons and calibrate your
devices on the actual cabinet. S2V keeps live edits for managed players on
normal exit. Use **Setup > VPX & plugins** to change the layout or go back
to a previous player.

For manual setup, open **Setup > VPX & plugins**. Choose a local Windows BGFX x64 executable
with **Browse VPX**, or use **Get VPX + plugins** for a separate copy.
No VPX installer or administrator access is needed.

- **Check releases** reads the official VPX and VPMU GitHub release lists.
  The dialog shows the versions it can download. The player selector shows
  the version on disk. Local builds can be newer than published ZIPs.
- **Get VPX + plugins** downloads the standalone ZIP, its bundled plugins
  including Nixie, and the VPMU ZIP. Files are checked by size and SHA-256.
  The app adds SPIKE 2 LCD from its own build. **Update VPMU in a copy**
  preserves the selected player version and bundled plugins while replacing
  the VPMU binaries and scripts in a new folder. Each copy starts with VPMU
  enabled. Previous copies stay available in the dropdown.
- **Use this player** changes the selected executable. Downloading a ZIP
  alone leaves the current selection unchanged. Close VPX before switching.
- The plugin list reads plugin.cfg versions. **Player** files take precedence
  over **Profile** files under the VPX preferences folder. Select a plugin
  and choose **On**, **Off** or **Default**. Double-click toggles On and Off.
  The launcher manages Spike2LCD and hardware-specific DOF overrides during
  play. VPMU games require VPMU enabled.
- **Import INI** reads an existing VPX profile. **Save launch profile** saves
  a private copy for this executable, preserving unrelated settings. This copy
  takes precedence over a custom -Ini in the app. The original INI is untouched.
  Save changes before switching players or building a copy.
- **Small desktop** enables VPMU and Nixie, sets a 600 by 960 playfield and
  a floating 192 by 108 ScoreView. Select Disabled, Floating or Embedded
  in playfield independently of the Nixie plugin. Adjust position, size and
  rotation and save. A table INI can override global display settings.
- Nixie checks a table-specific .nix, then a folder-named .nix, then the
  configured layout folder and bundled layouts. ScoreView is a VPX output,
  so its version follows the player. A .scv by itself is not a .nix layout.

Managed builds and profiles live under standalone in the app data folder.
The downloaded files come from [VPX](https://github.com/vpinball/vpinball/releases)
and [VPMU](https://github.com/VPMUnleashed/vpmu/releases). Keep trusted backups
of your tables and game software separately.

### Download VPX 10.9 BGFX for Windows x64

1. Download the Windows BGFX x64 standalone ZIP for build **7328** from the
   [official VPX 10.9 beta release](https://github.com/vpinball/vpinball/releases/tag/v10.9.0-7328-01908a0fb).
   The Windows BGFX x64 ZIP with the Windows editor is also supported. For
   other builds in the 10.9 family, the minimum supported build is **7092**.
2. Extract the entire ZIP to a folder such as `D:\VPX 10.9`. In SPIKE 2 VPX,
   open **Setup**, select **Choose VPX…**, and choose `VPinballX_BGFX64.exe`
   in the extracted folder.

## Add a single VPX table

Choose **Library > Add table** and select the .vpx file. No image is needed
to index it. The table stays in its current folder and appears under
**All local files**. The same-name .vbs takes precedence. You can also select
a .vpx through **Games > Import image**. Adding a table preserves existing
pairings and folder scans retain individually added files.

Select the matching saved game in Library to pair an UnSpike copy or choose
**Prepare VPMU**. For VPMU select **Automatic** to reuse a supported PAD or
UnSpike shadow bridge. When multiple maps match, choose the exact trusted map.
Custom controllers without a supported bridge need an original or VPMU-ready VPX.

## Migrate to VPMU

1. Choose **Games > Migrate to VPMU** or **Library > Migrate**. For an isolated
   setup, launch the portable copy and choose **Use new** first.
2. Choose a SPIKE 2 VPX or UnSpike folder and click **Scan**. You can also
   choose a VPX table for a saved card, launcher, setup.json, library backup or tables.ini via **File**.
   No version selection or intermediate upgrade is required. Scanning reads
   cards and scripts without running the source application or starting a game. Select a row for the card, table and map paths. Review **Scan issues**
   for unreadable files. **Community listings** shows leads for that game.
3. Resolve missing cards and ambiguous tables with **Locate card** or
   **Choose table**. Use trusted files only. The tool checks the active script,
   including any same-name VBS override. A matching original or a supported
   PAD or UnSpike shadow bridge can be converted. Custom controller scripts may
   require the original VPX or a VPMU-ready table. A filename alone is insufficient.
4. **Prepare selected** or **Prepare all compatible** builds and caches ROM sets,
   verifies VPX copies and selects VPMU for successful games. **Stop after game**
   finishes the current job. Rescan to retry failures. **Build ROMs only** lets
   you bring a card over while looking for a compatible table. This preserves
   existing pairings and engine choices.
5. Play through **Games** with VPX and VPMU enabled. Check displays, controls
   and gameplay. Prepared means the files passed checks. Existing SPIKE 2 VPX
   table pairings remain selectable with the engine picker. Standalone UnSpike
   tables stay in their original folder. Its NVRAM, key assignments and cabinet
   settings stay there too. VPMU uses its own machine state.

The scanner recognizes installed and portable profiles, backup folders, loose
cards, nested images and prepared tables. It uses UnSpike's tables.ini to find
originals when available. If an old path is missing after moving a library, the
scanner checks for a unique matching filename in the selected library. Review
these paths before preparing games. If an explicit backup contains additional
preferences, migration imports only recognized game fields. An unreadable
setup.json appears under **Scan issues** and folder scans still check loose cards.
For a specific older snapshot, choose its JSON directly.

Keep raw cards accessible. Cards with other extensions need space for an
additional raw copy. The active profile stores ROMs in `vpmu/pinmame/roms`
and table copies in `vpmu/tables`. **Open backups** shows the library JSON saved
before each batch. Use **Restore backup** with that file to recover previous
pairings. **Migration reports** contains local paths, map snapshots and results
per game. Keep those private. For help, **Support bundle > Copy for Discord**
previews the engine, versions, recognized set and active script fingerprint.
It copies only the preview to your clipboard.

## Library and local discovery

**Library** shares the selected image and engine with Games. Add your existing
SPIKE 2 VPX, VPX Tables and VPMU pack folders in **Scan folders**. Choose
**Scan now** to rebuild the local index. Scanning reads metadata and table
scripts without running them or modifying the folders. An unreadable file
is shown in **Scan errors**. Paths and results stay in the local discovery.json.
Removing a folder from the index leaves the files and pairings in place.

- **All local files** includes unpaired tables, RAW cards, card ZIPs, ROM sets
  and DIF patches. Select an image and choose **Verify and import**.
- **Related files** shows the selected game's files. A saved pairing, a
  script declaration, a ZIP directory match and a suggested filename have
  different meanings. A ZIP match still needs a full CRC check. A title
  alone cannot identify the correct edition or patch revision.
- **Catalog matches** ranks exact ROM sets and patcher maps ahead of edition
  and title matches. Other editions and conflicting sets are labeled. Use
  **Related files** on a matching set or **Show local file** on a unique
  filename match. Confirm the release before patching. A DIF filename that
  matches one recorded original can prefill Apply. No match changes a pairing.
  **All listings** includes links and **Refresh VPS**.

Choose **Platform catalog** from the Library view selector, even with an
empty library. Filter by manufacturer or generation and search by title,
table name or ROM set. **All listings** also has a platform filter.
VPMU rows identify specific ROM versions. PAD rows with **Possible sets**
are name matches only. Other PAD entries include standalone VPX releases,
map metadata and game references with no table download.

**Supported Tables** opens on all platforms. Filter by platform or search for
a game, release, map ID or ROM set. Select a row for the source and details.
**Possible sets** are name matches. **VPMU plugin** indicates a supported
VPX launch path. **ROM builder only** allows creating a set for use elsewhere.
**PAD catalog** identifies a listing.
Use **VPX compatibility** to compare mapped SPIKE 2 releases across VPX
players. Turn it off to return to the previous platform filter.

The catalog covers Stern SPIKE 1, 2 and 3, Chicago Gaming, Pedretti Gaming,
American Pinball, Barrels of Fun, Dutch Pinball, Jersey Jack, Multimorphic,
Pinball Brothers, Spooky and Turner Pinball. SPIKE 1 entries come from
VPMU's ROM builder. Other catalog entries remain available for discovery
and generic DIF patching.

### Chicago Gaming and FunHouse 2.0

1. Install VPX BGFX x64 and enable VPMU as described below. Use a compatible
   VPMU release with support for the selected machine.
2. Import your existing stored VPMU ZIP in **Games** or use **Verify and
   import** after scanning. To build one, select the specific VPMU set in
   **Supported Tables** and click **Build ROM set**. Select the original
   Chicago Gaming software or the FunHouse kit card, game package and update
   together. Choose a new ZIP filename. The app verifies the selected set
   before saving and offers to add it to Games. SPIKE 1 builds stop after saving.
3. Use **Choose table** or **Pair VPMU** with a ready-made VPX table for
   that set. Its effective script must declare the matching cGameName and
   create VPMU.Controller. Pulp Fiction requires cgc.vbs. Cactus Canyon,
   Attack From Mars, Medieval Madness, Monster Bash and FunHouse 2.0 use
   WPC.vbs. The SPIKE 2 patcher does not convert these tables.
4. Press **Play**. VPX uses a temporary INI and the verified ROM directory.
   Keep a backup of your saves. Verification checks ROM metadata, ZIP integrity
   and script declarations. It cannot confirm gameplay or optional sound assets.

Select an original table for **Prepare UnSpike** or **Prepare VPMU**.
The Library makes copies under app data. A map requiring an author's
additional base table may need the existing **Choose table** workflow.
Choose a VPMU-ready release to pair it directly. A ROM ZIP requires VPMU.
Choose a paired table for **Create DIF** to fill in its original when known.
Check all suggested inputs before applying a patch.

**Pairing history** keeps the last 100 pairing changes across images and
offers previous pairings for the selected image. Restore checks that the
tables still work with the pairing. It does not roll back file edits.
Pairing history stays in local settings and is outside the portable library backup.

## Table listings and community patches

**Games / Table listings** opens a searchable catalog for the selected game.
Clear the search to browse all entries. Local rows show the actual paired
filenames. PAD rows come from bundled and imported maps, whose titles can
refer to a donor table. PAD data rows use the pinned release index. Patcher rows
come from the staged vpmu-patcher maps. VRRooms rows are a dated listing of names, folders,
sizes and modification times only. **Refresh VPS** retrieves the public
Virtual Pinball Spreadsheet index and caches it locally. No library paths
are sent. **Open listing** opens the selected catalog record. Similar
names, authors or years do not establish that a table will work.

### Community patches

In **Library**, choose **Community patches** to search both tabs of the
community workbook. Filter by **Tables** for SD-card editions, base VPX
releases, expression lighting and VR rooms. Use **Patches & Maps** for
patch types, filenames, required base tables, contributors and post dates.
**View details** includes notes and the original worksheet row. Click the
URL in the **Source URL** column to open it in your browser. Press Enter
on a selected linked row for the same action. Click the URL beside
**Open release page** at the bottom to copy it to the clipboard. Some links require access
to a Discord server or shared folder.

Community VPU file numbers are checked against the cached VPS index and
the Tables sheet. A separate VPU button opens a matching file alongside
the contributor link. **ID conflict** means the listed title disagrees
with the reference. Check the original source before choosing a table.

The UTC time shown is the date of the local snapshot. Community reports
do not count as local test results. Check the edition and base revision
before using a patch. The app does not automatically download linked files.

### Apply or create a VP Universe DIF

Open **DIF**. Both workflows run without selecting a game or starting VPX.
You can change the suggested filename with **Save as**. Existing files are protected.

**Apply patch** reads a VP Universe JojoDiff patch. With a game selected,
Apply fills in the saved original VPX for the active engine. **Use game original**
restores it after browsing or clearing. If no original was recorded, browse for
the exact release the author used. Only use the paired table as a base if it
matches that release. Choose the DIF and review the suggested output name. The app checks the original and rebuilt
VPX checksums and does not execute the table. These checks do not authenticate
scripts or guarantee compatibility. Use trusted files only. Pair a verified
output with **Choose table**. The DIF itself need not identify any ROM.

**Create patch** takes the exact original VPX first, then the edited VPX.
**Use paired table as edited** selects the current game's active table.
**Create and verify** checks both tables and rebuilds the edit from the
new patch for a byte-for-byte comparison. **Copy details** copies the
filenames and SHA-256 checksums without local paths. Include the original
release information with the patch. **Test in Apply** fills in the
original and patch so you can rebuild a separate VPX.

A DIF covers the VPX bytes only. External scripts, .nix displays, backglasses,
ROMs and settings are separate. A patch can contain entire changed assets.
Review distribution permissions before sharing.

### Build a folder of ROM sets

Open **Supported Tables > VPMU ROM Builder** for the bundled
[upstream builder](https://github.com/VPMUnleashed/vpmu-rom-builder).
Drop files or a folder onto its window. The output defaults to S2V's
vpmu/pinmame/roms folder. Folder mode scans subfolders, keeps existing
sets, and offers pause, stop and resume. To resume, select the same
source and output folders again. Some archives require 7-Zip. Import
finished playable ZIPs in Games. SPIKE 1 remains build-only. Keep ROMs private.

### Prepare a table for VPMU

Select a game in **Games**, choose VPMU and click **Patch for VPMU**.
Select an original or supported PAD / UnSpike shadow table. A matching .vbs
beside it takes precedence. The existing UnSpike pairing is preserved. For a ready-made VPMU
table, use **Choose table**.

**Automatic** uses [vpmu-patcher](https://github.com/stenou/vpmu-patcher).
Or pick a bundled or imported map for the game, or browse to a trusted JSON
file. Maps can insert executable code. S2V resolves base maps and checks
table detection markers, script version and ROM selection. It builds the
ROM set from a card when needed.

**Games > Port map to VPMU** exports a new JSON file. The vpmu section lists
translated switches, solenoids and lamp channels, driver cabinet assignments
and unresolved wiring. The source rules stay in the file for **Patch for VPMU**
to regenerate the script from the verified ROM. Wiring-only maps still need a
table-specific adapter. The patcher supports shadow maps and Godzilla LE
conversions. Verify mechanisms and gameplay on the actual table.

SPIKE checks the new table's integrity and ROM name before pairing it.
The copy, companion files and patcher.log stay together in a new directory
under %LOCALAPPDATA%/Spike2Vpx/vpmu/tables. Review mapping warnings and
test switches, lamps, display and gameplay locally. The original files and
UnSpike pairing stay in place. Use the DIF tab to create a patch from the original and its VPMU copy.

## Play a SPIKE 2 game with VPMU on Windows

1. Choose **Use new** or select an existing VPX BGFX x64 player with
   [VPMU](https://github.com/VPMUnleashed/vpmu/releases) enabled.
2. In Games, import a raw SD card or ZIP containing a raw card as usual.
   Select **VPMU** beside **Choose table**. You can also import a stored VPMU
   ROM set ZIP directly. The app checks its contents and locks that entry to VPMU.
3. Choose a VPMU-compatible VPX table for the same edition and code version.
   The app checks the effective script, including a matching external .vbs file.
   It reads the script's cGameName and looks for a call to load spike2.vbs.
   Existing UnSpike tables stay paired separately. See the supported
   experimental conversions above.
4. Press **Play**. The first launch builds or copies and verifies the ROM set.
   Allow space for the ZIP and, when a hard link is unavailable for a renamed
   card, a temporary copy of the card. A different version requires a matching
   table. The app leaves existing sets in place and reports verification failures.
5. Switch back to **UnSpike** to use your original pairing. **Automatic**
   uses an existing UnSpike table first, then a paired VPMU table. With neither
   paired it starts with UnSpike. **Settings / New cards** sets the starting
   preference for future imports. A known VPMU title without an UnSpike map
   starts with VPMU. Existing library entries keep their preference.

VPMU runs only through VPX in this app. The plugin controls displays, sound,
DOF and NVRAM. UnSpike save data and cabinet adjustments are separate.
VPX uses an existing pinmame/roms folder beside the table first. Otherwise
the app uses its own vpmu/pinmame/roms folder under the app data directory
and a temporary VPX settings file. Removing a pairing leaves the ROM ZIP
and VPMU saves in place. Exported scripts follow the engine selected for
a saved pairing. Re-export after replacing the source or table.

## Prepare and play

If you have a custom JSON map, use **Import Map** on **Supported Tables**.
The list uses the table name and release details from the map. When you later
choose the VPX file in **Games**, the app checks it against the imported map.

1. Open **Supported Tables** and find your Stern game and edition. Select its
   row and use **Open table page** to get the listed VPX version. The
   [supported tables reference](Supported-Tables.md) also lists editions and
   download links.
2. In **Games**, use **Get image from Stern** to open Stern's download page.
   Then select **Import image…** and choose the downloaded ZIP or an extracted
   `.raw` image.
3. Select **Choose table…** and open the compatible VPX table. The app creates
   a playable `(PAD).vpx` copy next to the original. If more than one map
   matches the file (such as `turtles_le` and `turtles_le_glider`), a picker
   asks which variant to prepare; `builds_on` variants require the author's
   `(PAD)` table and the base download in the same folder. You can also select
   an existing prepared table. Keep the prepared table and `PADSPIKE2.vbs`
   together, and avoid leaving a separate `<table_name>.vbs` sidecar beside a
   prepared table unless intended (VPX runs that sidecar script instead of the
   script inside the `.vpx`).
4. Select the pairing in **Game library** and click **Play**. Closing VPX stops
   the run and returns you to the library.

To pick up a new table map, use **Choose table…** with the original `.vpx` to
prepare a fresh copy. Do this for the beta's Deadpool Hell House or Foo Fighters
Pro shaker changes. Re-export any front-end launch script that points to the
previous copy.

### Prepare The Mandalorian LE

1. In **Games**, import your Stern **The Mandalorian LE** SD-card image.
   The map author used version `1.45.0`. The pairing appears as **Mando LE**.
2. Use **Choose table…** to open the original `The Mandalorian.vpx` from
   marty02 and JP Salas. VPUniverse labels the download **3.0**. The map
   notes specify embedded script **v4.0**.
   [VPUniverse table page](https://vpuniverse.com/files/file/16087-the-mandalorian/)
3. Select the prepared pairing and choose **Play**. If you used an earlier
   copy of the community map, choose the original `.vpx` again to prepare a
   fresh copy with the bundled map.

The VPX upper playfield stays stationary. The map reports its up and down
switches from the Stern motor outputs. The VPX table lacks the real machine's
up-posts and center ramp gate, so those mechanisms are absent from play.

### Image imports

When you select a `.raw` file directly (or pick one with **Choose folder…**),
the native runtime reads it in place. When you import a `.zip` containing one
`.raw` image, the app extracts the image into `%LOCALAPPDATA%\Spike2Vpx\images`
as a compact **sparse** file: unused and all-zero blocks take no disk space on
NTFS, so a cached card is roughly half the size of the source image. Importing
the same unchanged ZIP from the same location reuses its verified local image
while that copy is available. Newly extracted files use a readable name with
the game edition and detected card version, such as
`godzilla_le-1.12.0-<unique-id>.raw`; the version is `unknown` if it cannot be
detected. The unique suffix lets separate imports coexist. After import,
SPIKE 2 VPX reads the card checksum
in the background to label the pairing as a **Tested card build** or **Untested
card build**.

When a newer imported image replaces an existing pairing, the app updates that
pairing and removes the superseded app-managed copy if nothing else uses it.
Separately saved versions can coexist. Any exported launch script that points to
a retired image needs to be exported again.

### What happens when you play

VPX opens directly in play mode with the editor hidden. The native runtime
derives the card profile, opens the source image read-only, and keeps per-title
high scores and machine settings under `%LOCALAPPDATA%\Spike2Vpx\native\saves`.
EEPROM updates are committed during play with a recoverable previous generation.
The pinned engine does not yet provide a cooperative guest save acknowledgement
on exit, so state a game has not written before shutdown cannot be guaranteed.
Play updates a prepared table copy as needed so the Stern LCD flasher is ready
without altering your original `.vpx` file. Cached prepared tables are stored
under `%LOCALAPPDATA%\Spike2Vpx\native-tables`; superseded, outdated, and
removed table caches are pruned automatically, and you can clear them on
demand from **Settings → Clear table cache**. Their filenames include the game
edition, source table name, and play mode. See
[PowerShell launches](Development.md#launch-from-powershell) for command-line
use.

## Cabinet displays

Open **Cabinet** and select **Identify screens**. Assign the VPX playfield,
B2S backglass, and Stern LCD to separate screens, or start with the
**Single-screen preset**. Select **Test layout** to preview the assignments
before saving. Use VPX windowed mode for app-managed playfield placement.
Under **Stern LCD mode**, choose **Borderless fullscreen**, **Borderless
region**, or **In-table (VPX)**, then select **Save display layout**.
Borderless fullscreen fills the screen selected under **Stern LCD screen**.
**In-table (VPX)** hides the external LCD window and renders the Stern LCD
inside the table through the VPX plugin. The **Automatic (spare screen)**
default uses a spare secondary screen when available and renders in-table
otherwise.

![Cabinet tab with three screens assigned and a borderless Stern LCD region](../assets/screenshots/cabinet.png)

### Position the Stern LCD

For a DMD cutout, choose **Borderless region** and select the DMD monitor.
Enter the width and height in pixels and the X and Y offsets from the top-left
of that monitor. For a centered 1024 × 576 cutout on a 1024 × 768 display, set
X to 0 and Y to 96. **Test layout** previews the region before you save it.

If B2S already has your DMD coordinates, choose **Import ScreenRes…** in
**Cabinet** and open `ScreenRes.txt` or a table's `.res` file. The import
uses the file's backglass placement to find the DMD monitor and fill the
Stern LCD region. Review it with **Test layout**, then select
**Save display layout**.

When the cabinet and Windows display numbers differ, Cabinet shows both.
The single-screen preset uses VPX and B2S defaults and renders the Stern LCD
inside the VPX table. For a screen-filling playfield on one monitor, use VPX's
borderless windowed mode at your desktop resolution.

### Set up the backglass

A managed backglass needs 64-bit B2S Server and a matching `.directb2s`
file. The app carries over a matching file when it patches a table. Use
**Attach backglass** if you downloaded it separately. A custom table
`.res` file takes precedence over the app's backglass placement.
Choose **Disabled** under **B2S backglass** and save the layout to play
without B2S. Select a screen or **B2S default** to turn it back on.

## Cabinet light strips through DOF

The **DOF** tab and backend preference apply to both VPX versions. Leave the
backend on **Automatic** to use a compatible standalone libdof configuration
from your VPX 10.9 installation or an existing legacy DirectOutput setup.
Once you have selected VPX 10.9 in Setup, the app remembers where to find its
libdof library and configuration when you switch to VPX 10.8. VPX 10.8 can
also use a working legacy DirectOutput installation on its own. Switch
players in **Setup** without reimporting the cabinet profile.

### Automated VPX 10.9 DOF setup and legacy cabinet migration

DOF is optional for desktop users. On a virtual pinball cabinet running VPX
10.8 with an existing legacy DirectOutput R3/R3++ setup:

1. Extract VPX 10.9 BGFX x64 (build 7092 or later) into its own folder.
2. Install SPIKE 2 VPX and open **Setup**.
3. Select **Choose VPX…** and pick `VPinballX_BGFX64.exe` from the VPX 10.9
   folder.
4. When **DirectOutput (DOF)** reports **Legacy DOF detected**, click
   **Import existing configuration…** (or open the **DOF** tab).
5. Review the migration plan and click **Apply migration**.
6. Verify **Ready — native DOF**, then launch a prepared SPIKE 2 table.

SPIKE 2 VPX copies your cabinet XML, controller INI files, table mappings, and
shape assets into an isolated `%APPDATA%\VPinballX\10.9\directoutputconfig\`
directory, configures `[Plugin.DOF]` in VPX 10.9's INI for conventional VPX
10.9 tables, and keeps your VPX 10.8 installation and legacy DirectOutput files
unchanged. During SPIKE 2 play, SPIKE 2 VPX uses a session-only VPX INI copy
with `[Plugin.DOF] Enable = 0` for VPX 10.9. SPIKE 2 normally drives cabinet
output through its standalone DOF host. B2S continues to display the
backglass, while a temporary per-session
`B2STableSettings.xml` disables B2S Server plugins so classic
`DirectOutput.dll` cannot compete for the same hardware. The permanent B2S
settings are unchanged.

Use the **DOF** tab to switch backends (**Automatic**, **Native libdof**,
**Legacy DirectOutput**, or **Disabled**), **Repair / Refresh…** after updating
legacy DOF Config Tool files (preserving SPIKE 2 Expression Lighting rows),
**Roll back migration…**, or **View diagnostics…**. See the
[VPX 10.9 DOF Migration & Architecture Guide](DOF-Migration-Guide.md) for
controller compatibility details, rollback, and troubleshooting.

### Expression lighting

SPIKE 2 VPX sends the game's Expression Lighting blade colors to DirectOutput
Framework (DOF), supporting both isolated VPX 10.9 `libdof` (`[Plugin.DOF]`)
and legacy DirectOutput (`C:\DirectOutput` / COM) setups. If the game has
speaker lights in place of blades, both strips follow the speaker colors.
With Native DOF, a game with neither can use a single identified RGB dome chain
or the RGB channels of its Stern Expression topper.
Games without a recognized RGB source still use their regular DOF rules.
DOF owns the strip controllers and controls their output from your cabinet
configuration.

**Automatic (recommended)** is enabled by default. SPIKE 2 VPX identifies
outputs from `Cabinet.xml` and the controller's `directoutputconfig*.ini`
files. It chooses up to 24 segments per side for addressable side strips and
allocates a conflict-free block of `E` events.

With **Native DOF** active, a game with recognized RGB lighting can drive the
configured strips even if the DOF Config Tool export has no entry for that
game. SPIKE 2 VPX creates the entry in a temporary copy when the game starts.
Expression Lighting takes priority on the mapped strips. The matrix, undercab,
and separate topper retain their regular rules. A recognized physical RGB
speaker output follows the game at the configured speaker brightness (25% by
default). If the speaker and topper share an output, both use that brightness.
See the [Native DOF configuration requirements](DOF-Migration-Guide.md#expression-lighting-isolation).

When Native DOF is active, supported Stern ROM cabinet, button, and matrix
mappings are enabled by default. **Stern ROM matrix award captions** remain a
separate experimental, off-by-default option. **Preserve existing speaker &
matrix rules** controls speaker-rule preservation while syncing Expression
Lighting. **Disable B2S backglass during Native DOF play** is a fallback for an
unusual B2S installation that ignores the automatic per-session plugin setting;
normal VPX 10.8 setups should leave it off so the backglass remains visible.
Side-strip and speaker brightness can be set independently in **LED brightness
(%)**.

If an earlier beta replaced matrix, undercab, or topper rules with Expression
colors, SPIKE 2 VPX uses a matching backup to restore them. Without one,
refresh from the original DOF Config Tool export. Shared Legacy DirectOutput
configs still require approval before automatic writes.

The **DOF** tab's cabinet preview shows the DirectOutput DLL, configuration
path, and configured toys it found. Select a toy to highlight its position
on the cabinet diagram when its name identifies one. **Browse…** lets you
inspect another `Cabinet.xml`.

To configure strip events yourself or generate lines for the DOF Config Tool:

1. Open **DOF** and switch **DOF light strips** to **Manual** (or **Off** to
   disable cabinet strip events).
2. Enter the first unused E event in a consecutive block (for example `200`)
   and set **Parts per side** (1–24), then select **Save DOF settings**.
3. Select **DOF lines…** and paste each line into the game's corresponding
   left or right addressable strip column in the DOF Config Tool.

With 24 parts, the two strips use 384 consecutive events. If you change the
number of parts later, generate and apply new lines for both strips.

The old fixture assignments do not map to DOF event numbers. Configure the
two strip columns once for each DOF game entry you use. On a native SPIKE 2
launch using VPX 10.9 libdof, the prepared table can start DOF with B2S off.
If an older prepared table cannot send cabinet events, prepare it again from
the original VPX table.

This uses upstream's strip mapping and whole-strip area fix.
[Upstream strip support](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ed04ed54dfa72956afdffaaee44d15a1bafa7548)
· [Whole-strip fix](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/0c1ac371d12343c9b17ee07baf0aa79afef2634d)

## Play in VR

SPIKE 2 tables can be played in a VR headset with the live Stern LCD in the
table's VR backbox. Use a table with a VR room compatible with your player.

### 1. Requirements

- **VPX 10.8 OpenGL x64** (`VPinballX_GL64.exe`) uses SteamVR or
  OpenComposite with an active OpenXR runtime. You can keep DirectX 9
  selected if the 10.8 OpenGL player is in the same folder. The app switches
  to OpenGL for VR sessions only.
- **VPX 10.9 BGFX x64** (`VPinballX_BGFX64.exe`, build 7092 or newer) uses
  an active OpenXR runtime such as Quest Link, VDXR or SteamVR OpenXR.
  Setup installs and verifies the bundled `spike2lcd` plugin automatically.

### 2. Verify VR in Setup

Open the **Setup** tab and check the **Visual Pinball X** row:

- Look for `VR ready` and your runtime name. VPX 10.9 also shows `Native LCD ready`.
- If it reports `VR unavailable`, check the player and runtime listed above.

### 3. Launch in VR

Start your VR runtime / headset connection, then:

- **In the app:** Tick **Enable VR** next to **Play** on the **Games** tab.
  The button changes to **Play in VR**, and your choice is saved for future
  sessions. Exported front-end scripts use the current VR setting at launch.
- **From PowerShell:** Pass `-Vr` to `Play-Spike2Vpx.ps1`:

  ```powershell
  .\Play-Spike2Vpx.ps1 -Card "C:\Images\godzilla_le.sdcard.raw" -Table "C:\Tables\Godzilla limited edition (PAD).vpx" -Vr
  ```

### VPX 10.8 LCD capture

The launcher fits the VR backbox on a temporary table copy and turns on
external DMD and PUP capture for the session. The Stern LCD stays visible
over a window titled `Virtual DMD` on the assigned LCD monitor or the
primary monitor. VPX copies that area of the desktop into the headset.
Keep it uncovered and close any competing Virtual DMD window before play.
This path does not require the 10.9 plugin.

### VPX 10.9 native LCD

The launcher configures the LCD flasher (`ctrl://spike2lcd/display`) on a
disposable table copy in a temporary session folder and stages the table's
companions, including `PADSPIKE2.vbs` when the table uses it. It preserves an
existing native LCD flasher, leaves the original table alone, and can reuse a
cached preparation on later launches. During VR playback, the external native
engine window stays hidden and the plugin streams live 640 × 360 frames over
localhost TCP (with an atomic file fallback) directly into the VPX backbox.

For a standalone display test, enable **SPIKE 2 LCD** in VPX's plugin
settings, set `$env:PAD_NATIVE_LCD = 'test'` in PowerShell, and launch a
table with a Display flasher sourced from `ctrl://spike2lcd/display`. The
plugin draws an RGB grid. Remove the environment variable after testing.

## Library, settings, and support

In **Games**, use the library cards to see which editions are ready and which
need an image, table, or setup. The detail view shows the matched VPX release
and an SD image version when its filename has one. **Show details** reveals
paths and logs. Add favorites and optional local PNG or GIF artwork, and use
**Recently played** to find games you launched.

Use **Remove pairing…** to remove an entry from the library. An unused SD-card
image and its prepared VPX cache are deleted; source images and original table
files outside the cache, and cached files still used by another pairing, are
kept. If another program has the cached image open, the pairing is still
removed and the status line shows the image's path so you can delete it later.

The app can use the main image from the matching `.directb2s` file as its
preview. You can override it using **Choose artwork…** or reset it with
**Remove artwork** under **Show details**.

### Cabinet mode and display profiles

Press **F11** for the fullscreen cabinet library. Use Up/Down or cabinet
flippers mapped to the left/right Shift keys, Enter or Space to select, and
Esc to leave. In **Cabinet**, choose **Desktop** or **Cabinet** and save your
screen assignments to that profile. **Load profile** applies a saved layout.
**Test layout** outlines the assigned screens. **Test speakers** plays a tone
using the current volume and the Windows default output.

### Game volume

Open **Settings** to change **Game volume** (0–100), then select **Save settings**.

### VPX launch arguments

To pass extra options to VPX for all games, enter them under **Settings → VPX
launch arguments** and select **Save settings**. Use double quotes around an
argument that contains spaces, for example `-c1 "Cabinet A"`. Clear the field
and save to remove the extra options. SPIKE 2 VPX supplies the table and play
mode automatically.
[Visual Pinball X command-line options](https://github.com/vpinball/vpinball/blob/master/docs/CommandLineParameters.txt)

![Settings tab with a quoted example in VPX launch arguments](../assets/screenshots/settings.png)

### Native video, diagnostics, and troubleshooting playback

If playback fails or a log reports a frame-rate or video issue, the launch
screen shows the last stage reached along with actionable findings from the
latest native log.

In **Settings → Native video and diagnostics**:

- **Hardware video decoding (DXVA)** decodes game video clips on the GPU
  (enabled by default, with automatic software fallback on decode errors).
  Uncheck it to force software decoding if a GPU driver causes video issues.
- **Record performance log (.jsonl)** writes 1 Hz engine telemetry (frame
  times, hitches, guest wait share, per-thread CPU, syscalls, GPU usage, and
  JIT activity) beside the native runtime log.

Use **Open logs** in **Games**, **Setup**, or **Settings** to open the log
folder, **Check last log…** to run a quick health summary on the newest native
log, and **Perf report…** to summarize the newest `.jsonl` performance log.
Open **Support bundle** in **Setup** or **Settings**. Review **settings.json**
for app preferences and the selected engine, and **vpx.json** for player
and plugin versions, plugin switches and display settings. The default ZIP
excludes raw configuration files, paths, command lines, logs, tables and images.
For troubleshooting, optionally include **support-report.txt** with setup checks,
recent launches and log excerpts. Review that tab for identifying details before
sharing. Choose **Save ZIP** and send the saved file yourself. No upload occurs.

Under **Settings → Library and support**, **Clear table cache** shows the size
of `%LOCALAPPDATA%\Spike2Vpx\native-tables` and removes cached prepared copies.

### Back up or restore the library

In **Settings**, **Back up library** stores your pairings, artwork paths,
favorites, play history, display profiles, and preferences as JSON. Copy your
image, table, and artwork files separately when moving to another PC. Use
**Restore backup…** to load the saved JSON. After restoring, use **Locate
image…** or **Locate table…** for files that moved and verify the display
assignments on the new PC.

## Export a front-end launch script

In **Games**, select a prepared game and choose **Export launch script…**.
For LaunchBox, use the exported `.bat` as the game's **Application Path**
and leave emulator selection off. The script stays running until VPX closes.

New launch scripts capture the [saved VPX arguments](#vpx-launch-arguments)
when you export them.
Export again after changing those arguments or moving the app, table, or image.

## Uninstall

Uninstall from Windows **Installed apps** under the same Windows account that
installed the app. Uninstall closes the bundled SPIKE 2 VPX processes and
removes the controller registration, app settings, logs, extracted ZIP images,
cached table preparations, and native saves (`%LOCALAPPDATA%\Spike2Vpx\native`).
User files outside app-owned storage, original SD-card downloads, VPX tables,
and B2S/DOF installations are kept.

### Native DOF cabinet rules during SPIKE 2 play

When a prepared table starts through the Native DOF backend, the controller
builds a temporary copy of the active DOF configuration. The copy is private
to that session and is removed when the DOF helper exits. The original
DirectOutput INIs, cabinet XML, and shape files are read in place. Exporting a
new DOF configuration takes effect the next time the game starts.

The session copy contains the generated [Expression Lighting](#expression-lighting)
rules when **DOF light strips** is set to **Automatic** and a recognized source
and cabinet output mapping are available.

For supported cards, the session copy adds cabinet output rules for the Stern
shaker, playfield mechanisms, buttons, and letter inserts by default. Clear
**Enable Stern ROM cabinet, button, and matrix mappings** in the DOF tab to
disable these supported mappings. The rules use output labels from DOF Config
Tool or unambiguous cabinet wiring. **Enable Stern ROM matrix award captions**
is a separate experimental option, also off by default. Metallica's nine
letters and Iron Maiden's MUMMY inserts use the configured matrix size and
separate pixel areas. Ambiguous targets, matrices too small for the word, and
conflicting event numbers skip the affected automatic rule. These rules use
the `libdof` library bundled with VPX 10.9 and require hardware it supports.

The options affect the temporary per-session copy. To persist enabled mappings
and Expression Lighting changes in your active Native DOF configuration, use
**Apply to Native DOF INIs…** on the DOF tab; the app creates and reports a
backup before writing. During VPX 10.8 play, SPIKE 2 also creates a staged
`B2STableSettings.xml` with B2S plugins off. This keeps the B2S backglass while
making SPIKE 2 the only DOF hardware owner. If that file cannot be changed (for
example, the tables folder's `B2STableSettings.xml` is malformed), the player log
says so and SPIKE 2 leaves DOF to the classic B2S `DirectOutput.dll` instead of
starting a second host. **Disable B2S backglass during Native DOF play** is only
a fallback for B2S installations that ignore that per-session setting.
