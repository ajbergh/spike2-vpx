# SPIKE 2 VPX user guide

Use this guide to install SPIKE 2 VPX, prepare your first game, and configure
desktop, cabinet, or VR play. This guide covers the current source. Select an
installer from the [download page](../README.md#download-for-windows).

- [Set up](#set-up)
- [Prepare and play](#prepare-and-play)
- [Supported VPX tables](Supported-Tables.md)
- [Cabinet displays](#cabinet-displays)
- [Cabinet light strips through DOF](#cabinet-light-strips-through-dof)
- [Play in VR](#play-in-vr)
- [Library, settings, and support](#library-settings-and-support)
- [Export a front-end launch script](#export-a-front-end-launch-script)
- [Uninstall](#uninstall)

## Windows-native development preview

The native preview built from this branch requires Windows x64 and **VPX 10.9 BGFX
x64** from build **7092** onward in the 10.9 family. Choose `VPinballX_BGFX64.exe`
in Setup. To use VR, select your headset's OpenXR runtime and prepare the table
with the Stern LCD flasher.

Before installing a native package over a WSL-based release, keep your own card
files outside the app's storage and uninstall the old release with WSL enabled.
The old uninstaller removes its private `SPIKE2-VPX` distro, the saves and cards
stored inside it, and the app's library and settings. Import the local cards,
select VPX, and prepare the tables again after installing the native preview.
When Setup detects an older release, it offers to run the old uninstaller.

A native package is unsigned during the preview. Compare the installer hash
against the accompanying SHA-256 file. If Windows SmartScreen displays a warning
for that verified installer, choose **More info**, then **Run anyway**. Keep Defender
enabled during installation and play.

1. Open SPIKE 2 VPX. In **Setup**, choose your VPX 10.9 BGFX x64 installation
   and complete the controller check.
2. In **Games**, select **Import image** and choose a local `.raw` card or a ZIP
   containing one `.raw` card. The app reads raw images in place and extracts
   ZIP imports into its Windows library.
3. Select **Choose table** and pick a matching VPX table release. A supported
   card revision plays with an **Untested card build** label until the project
   records a native run.
4. Select **Play** to launch the pairing. For a front end, select **Export** to
   save a Windows command that opens the same card and table. Re-export
   commands from an older installation to capture the new paths and settings.
   [Supported tables](Supported-Tables.md)

To remove the preview, close VPX and SPIKE 2 VPX, then uninstall
**SPIKE 2 VPX** from **Installed apps** in Windows Settings. This removes the
controller registration, app-owned storage, and native saves. Source cards
outside app-managed storage, VPX, and B2S and DOF installations are kept.

## Set up

The steps in this section apply to the WSL-based release.

Open **SPIKE 2 VPX** from the Start menu.

**WSL 2 (Windows Subsystem for Linux) and hardware virtualization are required.**
When the installer opens the app, setup starts automatically. Approve the
Windows administrator prompts so setup can enable Virtual Machine Platform,
install or update WSL, and register the controller as needed. Setup also imports
the app's private `SPIKE2-VPX` distribution when needed. If Windows requests a
restart, restart and reopen the app to continue setup. You can also run setup
from the app's **Setup** tab. Select **Check again** to refresh the checklist
after making a change.

![Completed Setup checklist with VPX 10.9 BGFX selected](../assets/screenshots/setup.png)

### Upgrade an existing installation

Close SPIKE 2 VPX and Visual Pinball X before running the new installer over
your existing installation. Setup keeps the registered `SPIKE2-VPX` runtime
in place. After installing 0.7.1, the Setup wizard and app title show
**SPIKE 2 VPX 0.7.1**. [Release notes](Release-Notes-0.7.1.md)

### Choose your VPX version

The checklist also covers WSLg display and audio, Visual Pinball X 10.8+ x64,
and the controller. The app checks `C:\vPinball\VisualPinbal` by default. If
VPX lives elsewhere, use **Choose VPX…** and select the player, such as
`VPinballX64.exe`; the app uses its folder. **Get VPX** opens the VPX 10.8 release page. For the 10.9 beta, follow
the [BGFX download steps](#download-vpx-109-bgfx-for-windows-x64). If the folder
contains multiple players, use **VPX version** in **Setup** to pick the installed
build. The selection follows the saved executable, including when you add BGFX
to an existing 10.8 folder.
When you choose a new folder, BGFX is the initial selection if present.
For [VR](#play-in-vr), 10.8 can use the matching OpenGL executable and 10.9 uses
the selected BGFX executable with Native Stern LCD and OpenXR. Settings and
setup logs are under `%LOCALAPPDATA%\Spike2Vpx`.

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

### Download VPX 10.9 BGFX for Windows x64

1. Sign in to GitHub and open the Visual Pinball repository's
   [Actions tab](https://github.com/vpinball/vpinball/actions).
2. Select the [vpinball workflow](https://github.com/vpinball/vpinball/actions/workflows/vpinball.yml)
   in the sidebar. Open a recent successful run on the `master` branch by
   clicking its title.
3. Scroll to **Artifacts** on the run summary. Download the ZIP that starts
   with `VPinballX_BGFX-10.9.0-` and ends with `-windows-x64-Release.zip`.
   For automatic Native Stern LCD setup, choose build **7092** or newer. The
   build number comes immediately after `10.9.0-` in the filename. If the
   artifact has expired, open a newer successful run.
   [Example run with build 7118](https://github.com/vpinball/vpinball/actions/runs/46398037207#artifacts).
4. Extract the entire ZIP to a folder such as `D:\VPX 10.9`. In SPIKE 2 VPX,
   open **Setup**, select **Choose VPX…**, and choose `VPinballX_BGFX64.exe`
   in the extracted folder.

### Choose storage locations

The Windows installer's **SPIKE 2 storage** page lets you choose separate
folders for a new WSL emulator runtime and for the SD-card cache. Use an empty
folder for a new runtime. An already registered runtime stays in place when
you rerun the installer.

A custom cache stores first-load SD-card copies under
`SPIKE2-VPX-cardcache` and compact ZIP imports under
`SPIKE2-VPX-cardcache\imports`. The selected drive must be accessible to WSL
for playback. A new selection applies to future cache writes. Setup
remembers previous Windows cache folders for uninstall.

Leave the storage fields blank to use `%LOCALAPPDATA%\Spike2Vpx\runtime`
for a new runtime and WSL storage for card imports and first-load copies.
Keeping card imports and first-load copies in WSL storage (the default) uses
native Linux filesystem I/O for the fastest game boot times. Choosing a custom
Windows cache folder keeps large card copies off the WSL virtual disk, but
trades native Linux I/O for cross-OS Windows drive reads. If you want to move
the WSL virtual disk itself off `C:`, choose a custom **Emulator runtime
folder** on another drive and leave the cache location blank.
Windows settings, app logs, and the runtime download archive are stored
under `%LOCALAPPDATA%\Spike2Vpx`.

WSL may stay running in the background after VPX closes so subsequent games
start faster. When you are done playing and want to return its memory to
Windows, run `wsl --terminate SPIKE2-VPX` in PowerShell. Users who want WSL 2
to gradually reclaim Linux page cache automatically across all distributions
can also opt into `[experimental] autoMemoryReclaim=gradual` in
`%UserProfile%\.wslconfig` (global to all WSL 2 distros; takes effect after
`wsl --shutdown`).

### Troubleshoot setup

If WSL still has the `SPIKE2-VPX` registration but its `ext4.vhdx` disk is
missing, setup offers **Reinstall runtime**. Restore the disk first if you have
a backup. Reinstalling requires your approval and replaces the WSL distribution
and any data inside it, including its internal cache. Your Windows SD-card
images and Windows cache folder are kept.

If setup reports a virtualization problem, open **Task Manager → Performance →
CPU** and check **Virtualization**. If disabled, consult your PC manufacturer's
instructions for entering BIOS/UEFI. Enable **Intel Virtualization Technology
(VT-x)** or **AMD-V / SVM Mode**, save the firmware settings, and boot back into
Windows. Reopen the app and select **Set up**. A Windows virtual machine needs
nested virtualization enabled on its host.
[Microsoft's guide to enabling virtualization](https://support.microsoft.com/en-us/windows/experience/enable-virtualization-on-windows)

If **WSLg display and audio** reports that a display or audio socket is
missing, close any active WSL sessions, run `wsl --shutdown`, and select
**Check again**. If the problem persists, check that GUI applications are
enabled in WSL settings.

Setup verifies that WSL can execute an ARM program inside a chroot. It
repairs a missing ARM handler in the app's distro, and the launcher checks
again before preparing a game in case WSL has restarted. This repair keeps
your existing distribution, card images, and cache.

## Prepare and play

1. Open **Supported Tables** and find your Stern game and edition. Select its
   row and use **Open table page** to get the listed VPX version. The
   [supported tables reference](Supported-Tables.md) also lists editions and
   download links.
2. In **Games**, use **Get image from Stern** to open Stern's download page.
   Then select **Import image…** and choose the downloaded ZIP or an extracted
   `.raw` image.
3. Select **Choose table…** and open the compatible VPX table. The app creates
   a playable `(PAD).vpx` copy next to the original. You can also select an
   existing prepared table. Keep the prepared table and `PADSPIKE2.vbs` together.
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

### Image imports and caching

The app extracts the SD-card image for you. A ZIP must contain one `.raw`
image and can reside on an SMB share accessed by UNC path or mapped drive.
Use **Choose folder…** to browse a folder of `.raw` images. If several images
are available, select the one you want to import.

In **Settings**, enable **Cache images on first load** and select **Save
settings** to cache images. ZIP import then saves one sparse `.raw` named for
the game, such as `foo_fighters_pro-<id>.raw`. It goes in
`SPIKE2-VPX-cardcache\imports` under the cache folder selected in the installer.
When that folder is blank, the app stores the image inside the local WSL
runtime. The game starts from that image even when the share is disconnected.
With caching disabled, ZIP import extracts a `.raw` file into the app's Windows
data folder. Importing the same unchanged ZIP from the same location reuses
its verified local image while that copy is available.

When a newer compact import matches a single saved game, it upgrades that
pairing and removes the older app-managed image if it is unused. Separately
saved versions can coexist. Any exported launch script that points to a
retired image needs to be exported again.

### What happens when you play

VPX opens directly in play mode with the editor hidden. With the bundled
controller, the table starts loading as soon as the launcher finds its Stern
session, while the emulator is still starting.

Play updates a prepared table where it is, once. A table prepared by an
earlier version creates Pinball Asset Decryptor's `PAD.Controller`, and Play
moves it to `Spike2Vpx.Controller`. A table that draws its own score display
on the playfield has it hidden, because the Stern LCD replaces it.

The runtime builds the guest filesystem from a card on its first run and
opens the source image read-only. Stern high scores and machine settings are
saved per title in the app's WSL runtime and reused on later launches. The
first launch after upgrading imports any existing save data it finds for
that title in the runtime's rig slots. See [PowerShell launches](Development.md#launch-from-powershell)
for command-line use.

## Cabinet displays

Open **Cabinet** and select **Identify screens**. Assign the VPX playfield,
B2S backglass, and Stern LCD to separate screens, or start with the
**Single-screen preset**. Select **Test layout** to preview the assignments
before saving. Use VPX windowed mode for app-managed playfield placement.
Under **Stern LCD mode**, choose **Borderless fullscreen**, **Borderless
region**, or **Windowed**, then select **Save display layout**.
Borderless fullscreen fills the screen selected under **Stern LCD screen**.
The **Automatic (spare screen)** default uses a spare secondary screen when
available and opens a window otherwise.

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
The single-screen preset uses VPX and B2S defaults and a windowed Stern LCD.
Hover over the LCD and use **Ctrl+scroll** to resize it, or drag its window
border. When SPIKE 2 VPX starts a game with a windowed LCD, it keeps the LCD
above the playfield and disables exclusive fullscreen for that VPX session.
For a screen-filling playfield on one monitor, use VPX's borderless windowed
mode at your desktop resolution.

### Set up the backglass

A managed backglass needs 64-bit B2S Server and a matching `.directb2s`
file. The app carries over a matching file when it patches a table. Use
**Attach backglass** if you downloaded it separately. A custom table
`.res` file takes precedence over the app's backglass placement.
Choose **Disabled** under **B2S backglass** and save the layout to play
without B2S. Select a screen or **B2S default** to turn it back on.

## Cabinet light strips through DOF

SPIKE 2 VPX sends the game's Expression Lighting blade colors to DirectOutput
Framework (DOF). If the game has speaker lights in place of blades, both strips
follow the speaker colors. DOF owns the strip controllers and controls their
output from your cabinet configuration.

The **DOF** tab's cabinet preview shows the DirectOutput DLL, configuration
path, and configured toys it found. Select a toy to highlight its position
on the cabinet diagram when its name identifies one. **Browse…** lets you
inspect another `Cabinet.xml`.

1. Open **DOF** and enter the first unused E event in a consecutive block.
   E200 is a suggested starting point. Each side uses eight events per part.
2. Set **Parts per side** to 1–24. Parts run from bottom to top so each section
   can follow a chase independently. At 24 parts, each pair of Expression
   Lighting blade pixels drives its own segment. Select **Save DOF settings**.
3. Select **DOF lines…** and paste each line into the game's corresponding
   left or right addressable strip column in the DOF Config Tool.
   Apply the updated DOF configuration before starting the game.

With 24 parts, the two strips use 384 consecutive events. If you change the
number of parts later, generate and apply new lines for both strips.

The old fixture assignments do not map to DOF event numbers. Configure the
two strip columns once for each DOF game entry you use. Scripted tables use
their B2S-hosted DOF instance. If an older prepared table cannot send cabinet
events, prepare a new copy. Disabling B2S for a table also disables its normal
DOF startup.

This uses upstream's strip mapping and whole-strip area fix.
[Upstream strip support](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ed04ed54dfa72956afdffaaee44d15a1bafa7548)
· [Whole-strip fix](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/0c1ac371d12343c9b17ee07baf0aa79afef2634d)

## Play in VR

SPIKE 2 tables can be played in a VR headset with the live Stern LCD in the
table's VR backbox. Desktop play stays unchanged when VR is off.

### 1. Requirements

- **VPX 10.8 x64 OpenGL build (`VPinballX_GL64.exe`):** SPIKE 2's VR LCD
  uses 10.8's external window capture. For the 10.9 BGFX beta, follow
  [Native Stern LCD output](#native-stern-lcd-output-for-vpx-109). Place
  `VPinballX_GL64.exe` in the VPX folder selected in **Setup** (alongside
  `VPinballX64.exe` if you also play on a desktop/cabinet).
- **A VR runtime matching `openvr_api64.dll` in your VPX folder:**
  - **SteamVR:** Uses the stock `openvr_api64.dll` beside `VPinballX_GL64.exe`
    with SteamVR installed.
  - **OpenXR (Quest Link, Virtual Desktop / VDXR, etc.):** Replace
    `openvr_api64.dll` in your VPX folder with
    **OpenComposite**'s `openvr_api64.dll` and ensure your OpenXR runtime is
    set as active in Windows.

### 2. Verify VR in Setup

Open the **Setup** tab and check the **Visual Pinball X** row:

- When configured, it reports `VR ready (SteamVR)` or
  `VR ready (<runtime> through OpenComposite)`.
- If it reports `VR unavailable`, it explains whether `VPinballX_GL64.exe` is
  missing from your VPX folder or whether no VR/OpenXR runtime was detected.
- If you previously pointed Setup to `VPinballX64.exe` in an older release,
  the app automatically looks in that folder for `VPinballX_GL64.exe`; you can
  also choose its player again with **Choose VPX…**.

### 3. Launch in VR

Start your VR runtime / headset connection, then:

- **In the app:** Tick **Enable VR** next to **Play** on the **Games** tab.
  The button changes to **Play in VR**, and your choice is saved for future
  sessions. Exported front-end scripts use the current VR setting at launch.
- **From PowerShell:** Pass `-Vr` to `Play-Spike2Vpx.ps1`:

  ```powershell
  .\Play-Spike2Vpx.ps1 -Card "C:\Images\godzilla_le.sdcard.raw" -Table "C:\Tables\Godzilla limited edition (PAD).vpx" -Vr
  ```

### How VR display capture works

- **Temporary VPX VR settings:** You do not need to edit `VPinballX.ini` by
  hand. On launch, SPIKE 2 VPX temporarily sets `[PlayerVR] AskToTurnOn = 0`,
  `[Player] CaptureExternalDMD = 1`, and `[Player] CapturePUP = 1`, then
  restores your original values when VPX closes (while keeping any in-VR
  table position changes you save). When playing in desktop mode with
  `VPinballX_GL64.exe`, it sets `AskToTurnOn = 2` so VR stays off.
- **Keep the Stern LCD window uncovered:** During a VR run, the Stern LCD
  opens as a borderless 16:9 window centered on your configured **Stern LCD**
  screen (or your main display) on top of a capture window (`Virtual DMD`)
  that VPX mirrors into the VR backbox. Do not cover or minimize that window
  while playing; your normal cabinet LCD layout is restored automatically when
  VPX exits.
- **First-run VR backbox LCD:** The first time you launch a table in VR, it
  gets its own 16:9 LCD, a `PadVrLcd` flasher shown only in VR, and the
  table's own DMD flashers are hidden. The LCD stands where the table's
  backbox DMD was, at its width on its bottom edge and growing upwards (some
  backbox art may be covered), or where a backbox would stand on a table
  without one. A table's map can place it more precisely.

### Native Stern LCD output for VPX 10.9

Choose your Windows x64 BGFX installation in **Setup**. On build **10.9.0.7092**
(`0001745d2`) or newer, Setup installs the bundled LCD plugin for the current
Windows user. The VPX row shows when it is ready.

- **Native Stern LCD (VPX 10.9)** is on by default when the compatible plugin is
  ready. You can turn it off on the **Cabinet** tab.
- For VR, set your headset's active Windows OpenXR runtime and select **Enable
  VR**. BGFX uses the native LCD automatically when its plugin is
  ready. You can also set the native LCD option explicitly.

The launcher configures the LCD flasher on a temporary table copy and copies
the table's companions, including `PADSPIKE2.vbs` when the table uses it. It
preserves an existing native LCD flasher and leaves the original table alone.
The launcher can reuse a cached preparation on later launches. The plugin
publishes the live display as a 640 × 360 color source, using local TCP when
available and shared files as a fallback.

To launch directly from PowerShell, pass `-NativeLcd` with `-Card`,
`-Table`, and the BGFX executable. Add `-Vr` for OpenXR play.

For a standalone display test, enable **SPIKE 2 LCD** in VPX's plugin
settings, set `$env:PAD_NATIVE_LCD = 'test'` in PowerShell, and launch a
table with a Display flasher sourced from `ctrl://spike2lcd/display`. The plugin draws an
RGB grid. Remove the environment variable after testing.

## Library, settings, and support

In **Games**, use the library cards to see which editions are ready and which
need an image, table, or setup. The detail view shows the matched VPX release
and an SD image version when its filename has one. **Show details** reveals
paths and logs. Add favorites and optional local PNG or GIF artwork, and use
**Recently played** to find games you launched.

Use **Remove pairing…** to remove an entry from the library and keep its
image and table files on disk.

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

### Game volume and SD-card cache

Open **Settings** to change **Game volume** or **Cache images on first load**,
then select **Save settings**. See [image imports and caching](#image-imports-and-caching)
for where imported files are stored.

### VPX launch arguments

To pass extra options to VPX for all games, enter them under **Settings → VPX
launch arguments** and select **Save settings**. Use double quotes around an
argument that contains spaces, for example `-c1 "Cabinet A"`. Clear the field
and save to remove the extra options. SPIKE 2 VPX supplies the table and play
mode automatically.
[Visual Pinball X command-line options](https://github.com/vpinball/vpinball/blob/master/docs/CommandLineParameters.txt)

![Settings tab with a quoted example in VPX launch arguments](../assets/screenshots/settings.png)

### Troubleshooting playback

If playback fails, the launch screen shows the last stage reached and a next
action. **Recover session** appears after the app verifies a stale record with
an expired heartbeat and no live processes in its slot. Active or unverifiable
sessions must be closed before retrying.

Use **Open logs** in **Games**, **Setup**, or **Settings** to see the logs.
In **Settings**, **Preview support report** shows the exact text you can save
as a diagnostic ZIP using **Save ZIP…**.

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
set up the emulator. Uninstall closes the bundled SPIKE 2 VPX processes and
removes the private `SPIKE2-VPX` WSL runtime, the controller registration,
and the app's local settings, logs, runtime download, and cached card copies.
This includes the `SPIKE2-VPX-cardcache` subfolders for current and previously
recorded cache locations. Uninstall also deletes high scores and machine
settings inside the runtime.
Keep any generated image you want to retain outside the app's cache before
uninstalling. Original SD-card downloads, external images, VPX tables, and
other WSL distributions are kept. WSL itself is shared and stays installed.
