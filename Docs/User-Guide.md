# SPIKE 2 VPX user guide

Use this guide to install SPIKE 2 VPX, prepare your first game, and configure
desktop, cabinet, or VR play. This guide covers the current source. See the
[0.9.2 release notes](Release-Notes-0.9.2.md) for installation and upgrade details.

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

## Windows-native public release

On Windows x64, SPIKE 2 VPX 0.9.2 supports **VPX 10.8 DirectX 9 or OpenGL x64**
for desktop and cabinet play, and **VPX 10.9 BGFX x64** from build **7092**
onward in the 10.9 family. For [VR](#play-in-vr), use 10.8 OpenGL with
OpenVR or 10.9 BGFX with OpenXR.

**Upgrading from 0.8.x?** Back up your library, saves and original cards.
Close VPX and run the 0.9.2 installer over your native installation.
Existing games keep their selected engine. On VPX 10.9, open **Setup → VPX
& plugins** to check VPMU before trying a conversion. On VPX 10.8, keep
using UnSpike. [Shared ROM storage](#share-a-rom-between-vpx-108-and-109)
is automatic for new supported cards. Migration of existing cards is optional.

**Upgrading from a WSL release?** Back up your saves and card files outside
the app's storage. Uninstall the old release with WSL enabled.
The old uninstaller removes its private `SPIKE2-VPX` distro, the saves and cards
stored inside it, and the app's library and settings. Import the local cards,
select VPX, and prepare the tables again after installing the public native release.
When Setup detects an older release, it offers to run the old uninstaller.

A native package is unsigned. Compare the installer hash
against the accompanying SHA-256 file. If Windows SmartScreen displays a warning
for that verified installer, choose **More info**, then **Run anyway**. Keep Defender
enabled during installation and play. During installation, select **Create a
desktop shortcut** (unchecked by default) if you want a desktop icon; the Start
menu shortcut is always created.

1. Open SPIKE 2 VPX. In **Setup**, choose your supported VPX x64 installation
   and complete the controller check.
2. In VPX 10.9, open the **PinMAME** plugin settings and set **PinMAME Folder**
   to the existing VPinMAME directory that contains `roms`. Save and close VPX.
   In **Games**, select **Import image** and choose a local `.raw` card, a ZIP
   containing one card or a prepared VPMU set. The app reads the folder setting
   on each import and saves a verified `roms/<set>.zip`. If the folder is missing,
   configure it in VPX and retry. The app leaves your source file unchanged.
3. Select **Choose table** and pick a matching VPX table release. A supported
   card revision plays with an **Untested card build** label until the project
   records a native run.
4. Select **Play** to launch the pairing. For a front end, select **Export launch
   script…** to save a Windows command that opens the same card and table.
   Re-export commands from an older installation to capture the new paths and
   settings. [Supported tables](Supported-Tables.md)

To remove the public release, close VPX and SPIKE 2 VPX, then uninstall
**SPIKE 2 VPX** from **Installed apps** in Windows Settings. This removes the
controller registration, app-owned storage, and native saves. Source cards
outside app-managed storage, VPX, and B2S and DOF installations are kept.

## Set up

Open **SPIKE 2 VPX** from the Start menu.

**Windows 10 version 1809 (build 17763) or later (x64) and a supported Visual
Pinball X player are required.** Windows 10 Enterprise LTSC 2019 meets this
minimum. No WSL or virtualization features are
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

### Convert existing RAW cards

When the app starts, it checks saved games, legacy table registrations,
the managed image folder and configured SPIKE 2 library folders for RAW
cards. It skips cards already used as backups for shared ROMs.

1. In **Convert existing RAW cards**, select the games you want. Use Ctrl
   or Shift to select multiple cards. Select **Ask later** to postpone, or
   **Don’t ask again** to skip the remaining paths on future launches.
2. Select **Convert selected…** and review the files and destination. If
   prompted, set **PinMAME Folder** in VPX 10.9, save and close VPX, then
   click **Convert selected…** again in the same wizard. The app rereads
   VPX’s settings each time. If you use `-Ini` or `-PrefPath`, check the
   settings file shown in the prompt.
3. Confirm to build each ZIP and its private UnSpike companion. You can
   pause or cancel between cards. Select any row to see its result.

Successful conversions update the saved pairing and its history. Direct
table launches and previously exported app launchers follow the new ROM.
Table files and map wiring stay unchanged. Each game keeps its engine and
saves. After the ZIP and UnSpike companion are verified and the pairing is
updated, the wizard removes that converted RAW file. Failed conversions leave
the original RAW and previous pairing available. Keep a separate backup if
you may need to restore or rebuild from the original card.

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

Open **Setup > VPX & plugins**. Choose a local Windows BGFX x64 executable
with **Browse VPX**, or use **Get VPX + plugins** for a separate copy.
Creating a separate copy requires no VPX installer or administrator access.
Changing an existing installation requires write access to the listed folders.

- **Check VPMU on startup** is on by default for supported VPX 10.9 players.
  It requests public release metadata from GitHub in the background. It sends
  no game files, library entries or settings. Setup shows the installed version
  and last successful check in local time. Games and cabinet mode show available
  updates beside Play. A successful check is reused for 24 hours. If GitHub is
  unavailable, the last known version remains visible and you can still play
  with a working local installation. Turn this option off in **VPX & plugins**
  to skip the background request and suspend automatic installation.
- **Auto-install…** is off by default. Enable it for one active player in
  **VPX & plugins**. First review any existing differences using **Install
  or repair VPMU**. Starting next launch, this player checks GitHub even
  within the 24-hour window and can install a verified stable release with
  VPX closed. It backs up changes and leaves plugin enablement and saves
  alone. Offline checks, shared or duplicate plugins and local edits require
  manual review. Use **Disable auto-install** to revoke consent. After restoring
  a backup, review the files before opting in again.
- **Check releases** refreshes both VPX and VPMU directly from GitHub, even
  within the 24-hour window. The dialog labels each download as pinned or
  from GitHub. Only the version and time are cached between sessions. If the
  cached release is newer than the pinned ZIP, refresh before downloading
  or verifying it to retrieve its SHA-256. Local builds can be newer than
  published ZIPs. The version comparison alone cannot verify file contents.
- **Verify VPMU** downloads or reuses that verified release ZIP and compares
  SHA-256 hashes for the selected player's plugin configuration, DLLs and
  SPIKE 2 and CGC scripts and the ANGLE notice when supplied. It reports
  duplicate player and profile installations
  and previews the files a repair would add, replace or keep. This leaves
  the selected installation unchanged. Use **Check releases**
  first to compare against upstream. When you press Play, the app warns if
  a system script beside the table differs from the installed script or
  there is no installed copy to compare. Review custom scripts before running
  them. Launch also checks the plugin configuration and enable setting.
- **Install or repair VPMU** updates the selected player in place. Close all
  VPX windows and use **Check releases** for the latest stable download.
  Review the version and paths before confirming. A profile folder may be
  shared by several players. The app backs up changed files, installs the
  verified files and checks their hashes again. It leaves your INI, saves,
  ROMs and other plugins alone. If you cannot write to the player folder, use **Update
  VPMU in a copy**.
- **Restore VPMU** undoes the most recent change for the selected player
  without a download. Use the same preferences folder and close VPX first.
  Review which files will be restored or removed. Restore removes files added
  by that update only if they still match the installed hashes. It stops if
  a backup fails verification or a file has since been edited.
  A failed update attempts to restore the previous files automatically.
  After an interruption use **Restore VPMU** before playing again. Backups
  live in the app data folder under `standalone/backups`.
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
  play. Setup checks, table review and launch automatically enable a valid
  VPMU installation in the selected player's private launch profile. This
  overrides **Off** or **Default** for VPMU only. The original VPX INI stays
  unchanged. Missing or damaged plugin files still require installation or repair.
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

1. Download the Windows BGFX x64 standalone ZIP for build **7267** from the
   [official VPX 10.9 beta release](https://github.com/vpinball/vpinball/releases/tag/v10.9.0-7267-6a54969e2).
   The Windows BGFX x64 ZIP with the Windows editor is also supported. For
   other builds in the 10.9 family, the minimum supported build is **7092**.
2. Extract the entire ZIP to a folder such as `D:\VPX 10.9`. In SPIKE 2 VPX,
   open **Setup**, select **Choose VPX…**, and choose `VPinballX_BGFX64.exe`
   in the extracted folder.

## Add a table

Choose **Add table** in **Games** or **Supported Tables**. Starting from a
VPMU or patcher listing with a set ID checks that exact set. An UnSpike map
row checks the game edition. Other catalog suggestions are for discovery
only. SPIKE 1 rows offer **Build ROM set** without playback.

1. Choose your VPX table and your game software in either order. Use a
   `.raw` card, a ZIP containing one raw card or a prepared VPMU ROM ZIP.
   For Chicago Gaming and FunHouse 2.0, build or import the set first.
2. Choose **Pair a ready-made table** for a table already configured for
   VPMU. Choose **Convert an original table** for an unmodified SPIKE 2
   release supported by the bundled patcher or a listed WPC revision.
   **Custom map** accepts a trusted PAD shadow map. **UnSpike** accepts a card
   and a compatible original or prepared UnSpike table.
3. Use **VPX & plugins** to install or repair VPMU if needed. Choose
   **Check files**. VPMU checks the player, prepares the ROM and checks
   the table script or previews conversion. For UnSpike the table map is
   checked when saving. A matching external `.vbs` can override the table
   script. Only use files you trust.
4. Review the game, set and warnings. **Back** keeps the selected files.
   **Cancel** leaves the library pairing unchanged. Verified ROMs and
   companions may remain on disk. **Save** adds or updates the pairing
   and **Save and play** continues to the normal launch checks. An existing
   pairing for the other engine stays available.

When UnSpike is unavailable, the app shows VPMU builder progress while
identifying the card. It retains the detected code version and can reuse the
verified ROM. Changing the source, ROM or builder invalidates that cached
verification.

### Share a ROM between VPX 10.8 and 10.9

New SPIKE 2 card imports automatically prepare a shared ROM when the UnSpike
runtime and a matching map are available. Keep the original card or download.
Importing a zipped card may need temporary space for the extracted RAW and
the new ROM. The app releases the temporary RAW when preparation finishes,
including after an error. For new imports, original downloads and
user-supplied RAW files stay in place. If only VPMU is available, import the
card again after setting up UnSpike to add its companion.

For existing raw entries, open **Games → VPMU batch → Load library cards**.
Select the games to migrate and click **Share ROMs**.

Each successful entry points to one verified, standard VPMU ZIP. UnSpike
also needs a small local companion under the app's native/rom-packs folder.
It contains the original launch profile, video plugins and system libraries
omitted from the ZIP. Keep this private companion with your local data. A standalone
VPMU ZIP still requires VPMU. The app cannot derive the companion from it.

On 10.8, keep **UnSpike** and its existing table. On 10.9, choose the
engine and compatible table in Games. Sharing the ROM preserves the active
engine, both table paths and separate saves. It does not convert the table.
The updated Windows UnSpike engine reads both verified ZIPs directly.
Each launch creates a small temporary index of filenames and byte ranges.
It does not extract a second ROM. Save files and normal session data still
use space. **Share ROMs** keeps previously managed RAW cards until you
choose **Clean up**.

Check the result for each game. Unsupported cards keep their original pairing.
Test startup, sound, controls and saves before retiring any card. To revert,
select the shared game in **Load library cards → Restore cards**. Restoring
from a ZIP download creates a managed RAW again and needs space for it.
If UnSpike reports missing video plugins after an earlier conversion, open
**Games → VPMU batch → Load library cards**, select the shared games and
choose **Share ROMs** again. This rebuilds their companions from the
original sources and leaves the ROM ZIPs, tables and saves in place. A
zipped source needs temporary space for extraction. If the managed RAW
has already been cleaned up, use **Restore cards** first.
If a ZIP or companion changes, restore the original card and share it again.

**Clean up** permanently removes only eligible app-managed raw copies after
confirmation. First play the shared UnSpike table and exit successfully.
Keep the original ZIP download in place. The app compares its raw member
byte for byte with the extracted card and rechecks the shared files before
removal. Restoring after cleanup extracts the download again. External
cards and the original download are never cleanup targets.

### Prepare multiple games

In **Games → VPMU batch**, add a folder, choose files or drop them onto
the dialog from Explorer. Folder discovery includes subfolders and skips
directory links. Select the desired raw cards and ZIPs, then choose
**Prepare**. Each successful item gets a verified ROM and a Games entry.
Existing pairings and older cards stay in place. With UnSpike installed,
batch imports temporarily extract zipped cards to prepare the companion. Without
UnSpike, a Stern `.sdcard.raw.zip` download builds directly to a VPMU set.
Use **Supported Tables → Build ROM set** for multi-file machine software.

**Review UnSpike library** lists saved UnSpike entries without a VPMU copy.
Select entries with Ctrl or Shift and choose **Preview**. Read each result
and its warnings before choosing **Convert**. This creates separate copies
and selects VPMU for successful entries. A missing original, mismatch or
failed conversion leaves that pairing alone. Use individual conversion in
Games to locate a different original, try a custom map or test before switching.

**Pause** waits for the current entry to finish. **Resume** continues the
remaining list while this dialog is open. **Cancel queue** drops pending
work. After closing the dialog, add the files again to retry unfinished work.
Verified ROMs remain cached.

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
Use **Show** to narrow the list to UnSpike maps, VPMU playback, conversion
maps or build-only sets. **Paired VPMU sets** requires a saved VPMU table
and an existing image with an imported or cached set ID. **Missing requirements**
lists playable sets without a complete local pairing or with a player, plugin
or script problem. A paired set can appear in both views. Select it to see
the next step. Run **Check again** in Setup after changing files outside the app.
Play checks the actual ROM and table script before launch.

Use **VPX compatibility** to compare mapped SPIKE 2 releases across VPX
players. Turn it off to restore the previous platform and Show filters.

The catalog covers Stern SPIKE 1, 2 and 3, Chicago Gaming, Pedretti Gaming,
American Pinball, Barrels of Fun, Dutch Pinball, Jersey Jack, Multimorphic,
Pinball Brothers, Spooky and Turner Pinball. SPIKE 1 entries come from
VPMU's ROM builder. Other catalog entries remain available for discovery
and generic DIF patching.

### Chicago Gaming and FunHouse 2.0

1. Install VPX BGFX x64 and VPMU as described below. Use a compatible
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
   WPC.vbs. Experimental conversion accepts the following original WPC
   script IDs only. They have been tested with synthetic scripts, and actual
   tables still need gameplay validation.

   | Original cGameName | VPMU set |
   | --- | --- |
   | afm_113b | afmr_100 |
   | cc_13 | ccr_115 |
   | mm_109 | mmr_300 |
   | mb_106 | mbr_103 |
   | fh_905 | fh2_11 |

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

### Patch an original table for VPMU

In **Games**, choose **Review UnSpike conversions** to find UnSpike pairings
without an existing VPMU table. Cards group entries by the next step.
**Verify ROM in preview** means the exact set is still unknown. A bundled
map for a set is only a lead until the patcher checks the original release.
Select one entry and click **Convert to VPMU**.
Use its saved original if available or browse for another original.
If VPMU is already selected, click **Patch for VPMU**.
Select an original VPX table. A matching .vbs beside it takes precedence.
Keep already patched PAD tables paired with UnSpike. For a ready-made VPMU
table, use **Choose table**.

For a community patch, select **Find VPMU patches on Discord** in the
wizard or the **DIF** tab to open the [Discord invite](https://discord.gg/7p3n6wugn).
Check the required table release, edition and ROM set before downloading.
Use **DIF → Apply patch** with the exact original VPX and a trusted .dif file.
Choose **Apply and verify**, then pair the new VPX as a ready-made VPMU table.
Keep any required companion files with it. **Custom map** accepts PAD maps only.

When automatic detection finds no system script, the wizard can offer a
single bundled PAD map matching the game and script. Compare the script
version with the map's target before accepting this experimental preview.
If the releases differ or lights are missing, look for a patch made for your
release. Cancelling keeps the current pairing. Batch conversion leaves
these entries for individual review.

The wizard defaults to [vpmu-patcher](https://github.com/stenou/vpmu-patcher)'s
built-in detection. **Custom map** lets you select a trusted PAD .shadow.json
for the exact SPIKE 2 table revision and edition. **Auto** clears that selection.
Maps can insert executable code. **Review script** includes the generated
script in the preview. **Lamp fades** sets UseVPMModSol to 2 and **Link DMD**
connects unlinked DMD flashers. These two options apply only to direct script
patches. Leave them off for map conversions. The patcher
uses the selected game's cached ROM set and builds it on demand from a card.
Review the ROM name and patcher preview before creating a copy. Cancelling
here keeps the prepared ROM and leaves the pairing unchanged. An unsupported
release or mismatched ROM can prevent conversion.

Choose **Test before switching** to play the copy with the current pairing
still intact. After a successful exit, choose whether to save and switch.
Declining leaves the test copy on disk. Later, **Back to UnSpike** selects
the previous table and keeps the VPMU copy. Saves remain separate.

SPIKE checks the new table's integrity and ROM name before pairing it.
The copy, companion files and patcher.log stay together in a new directory
under %LOCALAPPDATA%/Spike2Vpx/vpmu/tables. Review mapping warnings and
test switches, lamps, display and gameplay locally. The original files and
UnSpike pairing stay in place. Use the DIF tab to create a patch from the original and its VPMU copy.

If an earlier converted copy reports **Can't open "vpmkeys.vbs"**, check
that VPX has scripts/VPMKeys.vbs. If present, try converting again from the
original with the updated patcher integration. The SPIKE 2 loader already
loads the key definitions, and older conversions could load them twice.

## Play a SPIKE 2 game with VPMU on Windows

1. Install [VPMU](https://github.com/VPMUnleashed/vpmu/releases) for the same VPX
   10.9 BGFX x64 player (build 7092 or later) you select in Setup.
   The app enables VPMU automatically in its private launch profile.
   Keep the plugin, emulator and system scripts from the same release.
2. Configure **PinMAME Folder** in VPX 10.9 as described above. In Games,
   import a raw SD card or a ZIP containing one raw card. Allow space for
   the ROM and temporary files. Select **VPMU** beside **Choose table** if
   needed. A standalone stored VPMU ZIP without a companion requires VPMU.
3. Choose a VPMU-compatible VPX table for the same edition and code version.
   The app checks the effective script, including a matching external .vbs file.
   Standard tables identify the set with cGameName and load spike2.vbs.
   Direct VPMU controllers can also use a cGameName constant in a
   same-line controller assignment.
   For PAD-VPMU conversions, the app checks the controller wrapper and
   matches PadVpmuSet to the ROM. Pair these tables directly without
   patching them again.
   Existing UnSpike tables stay paired separately. See the supported
   experimental conversions above.
4. Press **Play**. The app verifies the prepared set and builds legacy sets as needed.
   Allow space for the ZIP and, when a hard link is unavailable for a renamed
   card, a temporary copy of the card. A different version requires a matching
   table. The app leaves existing sets in place and reports verification failures.
5. Switch back to **UnSpike** to use your original pairing. **Settings / New cards**
   defaults to **Automatic**. With both engines installed it selects VPMU for
   catalog-matched titles on a supported 10.9 player and UnSpike on 10.8.
   Exact revision compatibility is checked during ROM preparation. VPMU-only
   titles require a compatible 10.9 player to play. Existing library entries
   keep their preference. **Automatic** on an existing pairing still prefers
   its UnSpike table when both tables are present.

VPMU runs only through VPX in this app. The plugin controls displays, sound,
DOF and NVRAM. UnSpike save data and cabinet adjustments are separate.
VPX uses an existing pinmame/roms folder beside the table first. In that
case the app verifies existing sets. If the local set is missing, the app
creates a hard link to the prepared ZIP. The two names share the same bytes,
so editing either changes both. Hard links require the same drive and a
filesystem that supports them. Otherwise, use a table folder without a local
pinmame/roms directory. VPX then uses the configured VPinMAME folder through
a temporary settings file. Existing library paths and legacy app-data sets
remain available. Removing a pairing leaves the ROM ZIP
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
   an existing prepared table. When its `PADSPIKE2.vbs` companion is missing,
   the app adds the bundled helper beside the table without replacing an
   existing one. Keep them together, and avoid leaving a separate
   `<table_name>.vbs` sidecar beside a prepared table unless intended (VPX
   runs that sidecar script instead of the script inside the `.vpx`).
4. Select the pairing in **Game library** and click **Play**. Closing VPX stops
   the run and returns you to the library.

Ready game cards identify the selected engine as **Ready with VPMU** or
**Ready with UnSpike**. VPMU still checks the table and ROM when launched.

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

### Batman ’66 ball size and plunge

Batman 66 1.1.0 uses a heavier mass to model the Batmobile spinner. The
prepared table uses standard 1-1/16 inch balls for play, as specified in
[Stern’s manual, page 32](https://www.sternpinball.com/wp-content/uploads/2023/01/Batman_SLE_web.pdf#page=32).
This corrects the slow plunge and keeps the spinner, crane and plunger
settings intact. Custom ball sizes and masses are preserved.
Use **Choose table…** on the original file to update an older copy.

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

For SPIKE 2 VPMU tables, the embedded LCD controls set its X, Y, width and
height in playfield pixels. The preview uses the selected VPX launch profile's
playfield window size. Table-specific VPX settings can change that size.
If VPX has not been selected, the preview identifies its primary-screen
fallback. An unavailable configured display or exclusive fullscreen mode
must be resolved before previewing.
Drag the LCD to move it, or drag its lower-right handle to resize it while
preserving the chosen 1360 × 768 or 800 × 480 LCD aspect ratio. The aspect
selector affects resizing only; existing numeric values remain editable.
Save the layout, then select **Apply VPMU
display to paired tables** to review and update their `.ini` and `.nix`
files, or let the app prepare them when launching. Existing files are
replaced only after confirmation and backed up beside the table with a
`.spike2-backup-` suffix. Replacement does not retain other settings in
those files. Equivalent INI settings do not prompt just because VPX has
reformatted the file, and unrelated settings remain untouched when no
replacement is needed. Noninteractive launches stop on conflicts; apply
the layout in the app first. VR launches do not update these files, but may
still use files left by desktop launches. Other VPMU platforms are unchanged.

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

On the **DOF** tab, **Open VPX 10.9 config** opens the configured `directoutputconfig`
folder, even while the legacy backend is active. **Open legacy config** opens
the detected or selected legacy DirectOutput configuration folder.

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

### Aerosmith Pro in VPX 10.9 VR

Prepare a fresh (PAD) copy from the original table to pick up this change.
Check for a same-name external .vbs file if VPX still runs the older script.

With a controller that supports batched updates, the table normally polls once
per rendered frame. Pressing or releasing either flipper temporarily polls on
every pass until its coil catches up, for up to 40 ms. If rendering stalls,
the next timer pass after 16 ms still polls the controller. Desktop, cabinet,
VPX 10.8 and older controllers keep the usual PinMAME timer.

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
Choose **UnSpike audio output…** to send game audio to a particular Windows
output on the next UnSpike launch. **Windows default** uses the system output.
If the saved output is disconnected, UnSpike uses the Windows default.
VPMU playback follows the audio routing of the VPX player that hosts it.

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
In **Settings**, **Preview support report** shows the exact text you can save
as a diagnostic ZIP using **Save ZIP…**. The report includes setup checks,
VPX display settings, the last three app launches, log-health findings, and
excerpts from the controller and native engine logs. The preview removes user
profile paths and email addresses.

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
ROM and table folders can be Windows junctions or symbolic links. The script
stores their resolved paths, so export again if you point a link at a new folder.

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
