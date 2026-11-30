# ![SPIKE 2 VPX](assets/readme-banner.svg)

Play Stern SPIKE 2 games with Visual Pinball X on Windows x64. VPX runs the
playfield and the SPIKE 2 runtime runs the game, LCD, and audio. The bundled
`Spike2Vpx.Controller` connects them. It has its own name, so SPIKE 2 VPX and
Pinball Asset Decryptor can be installed side by side.

## Download for Windows

### [Download SPIKE 2 VPX v0.4.0 for Windows x64](https://github.com/ajbergh/spike2-vpx/releases/download/v0.4.0/SPIKE2-VPX-Setup-0.4.0-x64.exe)

[Release notes](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.4.0) ·
[SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.4.0/SPIKE2-VPX-Setup-0.4.0-x64.exe.sha256) ·
[Setup instructions](#set-up)

Requires Windows 10 build 19044 or later (x64), WSL 2, and Visual Pinball X
10.8 or later (x64). Bring your own Stern SPIKE 2 SD-card image and compatible
VPX table.

### New in v0.5.0-beta

- Support VPX 10.9 BGFX alongside VPX 10.8. The beta includes automatic
  Native Stern LCD setup for VPX BGFX build 10.9.0.7092 or newer.
  [Download VPX 10.9 BGFX for Windows x64](#download-vpx-109-bgfx-for-windows-x64).
- Send cabinet light strips through DirectOutput Framework (DOF), using the
  game's Expression Lighting blades or its speaker lights.

### New in v0.4.0

- Play SPIKE 2 tables in VR (`VPinballX_GL64.exe`) with the live Stern LCD
  fitted into the VR backbox, automatic temporary `VPinballX.ini` VR settings,
  and hidden stale playfield score displays.
- Choose a Visual Pinball X folder in **Setup** so desktop play uses
  `VPinballX64.exe` (or `VPinballX_GL64.exe` when alone) and VR uses
  `VPinballX_GL64.exe`.
- Isolate SPIKE 2 VPX under its own `Spike2Vpx.Controller` COM identity so it
  can coexist with Pinball Asset Decryptor, automatically migrating older
  prepared tables on play.
- Add VPX table mapping for **Godzilla 70th Anniversary Premium**
  (`Godzilla limited edition v3.1_nFozzy 70th B&W.vpx`).

## Credits

**SPIKE 2 VPX** is a heavily modified fork of
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)
by **David Vanderburgh**, extended with a Windows launcher, WSL 2 setup, VPX
table integration, cabinet display management, and expression lighting support.
All credit to David Vanderburgh for the underlying SPIKE 2
emulation foundation.

No Stern or game code is shipped in this repo.

## Screenshots

![Games tab with a sample Godzilla LE pairing ready to play](assets/screenshots/games.png)

<details>
<summary>Show setup and cabinet screenshots</summary>

![Setup checklist showing the WSL 2 requirement and virtualization help](assets/screenshots/setup.png)

![Cabinet tab with the playfield, backglass, and LCD assigned to three example screens](assets/screenshots/cabinet.png)

</details>

## Set up

Open **SPIKE 2 VPX** from the Start menu, or run `python Spike2Vpx.pyw` from a
checkout with x64 Python and Tcl/Tk. For a checkout, install the bundled
Python dependencies with `python -m pip install -r requirements-windows.txt`.

**WSL 2 (Windows Subsystem for Linux) and hardware virtualization are required.**
When the installer opens the app, setup starts automatically. Approve the
Windows administrator prompts so setup can enable Virtual Machine Platform,
install or update WSL, and register the controller as needed. Setup also imports
the app's private `SPIKE2-VPX` distribution when needed. If Windows requests a
restart, restart and reopen the app to continue setup. You can also run setup
from the app's **Setup** tab.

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

The checklist also covers WSLg display and audio, Visual Pinball X 10.8+ x64,
and the controller. The app checks `C:\vPinball\VisualPinbal` by default and
prompts you to choose the Visual Pinball X folder if it cannot find a player
there. **Get VPX** opens the VPX 10.8 release page. For the 10.9 beta, follow
the [BGFX download steps](#download-vpx-109-bgfx-for-windows-x64). If the folder
contains multiple players, use **VPX version** in **Setup** to pick the installed
build. The selection follows the saved executable, including when you add BGFX
to an existing 10.8 folder.
When you choose a new folder, BGFX is the initial selection if present.
For [VR](#play-in-vr), 10.8 can use the matching OpenGL executable and 10.9 uses
the selected BGFX executable with Native Stern LCD and OpenXR. Settings and
setup logs are under `%LOCALAPPDATA%\Spike2Vpx`.

The beta has its own VPX preferences under `%APPDATA%\VPinballX\10.9`.
Configure your input bindings in VPX 10.9 after upgrading. For a latency
baseline, try **Frame Pacing** with **Max. Prerendered Frames** set to **1**.
HDR is available with BGFX's DirectX 11 backend on a compatible display.
SPIKE 2 VPX uses a temporary settings copy when a session overrides VR,
B2S, or the LCD plugin. Save persistent preferences from VPX itself.
[VPX 10.9 upgrade notes](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Upgrading%20Table%2010.9.0.md)
· [Latency settings](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Latency.md)
· [BGFX build features](https://github.com/vpinball/vpinball/blob/0001745d2/docs/Build%20Differences.md)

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
Windows settings, app logs, and the runtime download archive are stored
under `%LOCALAPPDATA%\Spike2Vpx`.

Setup verifies that WSL can execute an ARM program inside a chroot. It
repairs a missing ARM handler in the app's distro, and the launcher checks
again before preparing a game in case WSL has restarted. This repair keeps
your existing distribution, card images, and cache.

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
   open **Setup**, select **Choose VPX**, and choose the extracted folder
   containing `VPinballX_BGFX64.exe`.

## Prepare and play

Supply your own SPIKE 2 SD-card image and a compatible VPX table. Godzilla LE
is the reference title. The VPX kit can create a patched copy of a recognized
table. Keep the patched table and `PADSPIKE2.vbs` together.

```powershell
python tools/spike2_emu/vpx/padvpx.py patch "C:\Tables\Godzilla limited edition.vpx"
.\Play-Spike2Vpx.ps1 -Card "C:\Images\godzilla_le.sdcard.raw" -Table "C:\Tables\Godzilla limited edition (PAD).vpx"
```

Browse **Supported Tables** to find the table version for your game and open
its download page where one is listed. In **Games**, **Get image from Stern**
opens Stern's download page. Select the `.zip` you downloaded from Stern
directly in **Import image**. The app extracts the SD-card image for you, so
you can skip unzipping the download. The ZIP must contain one `.raw` image.
**Import image** also accepts an already extracted `.raw` file. You can select
a ZIP on an SMB share using a UNC path or mapped drive. With **Cache images on
first load** enabled, ZIP import saves one sparse `.raw` named for the game, such
as `foo_fighters_pro-<id>.raw`. It goes in `SPIKE2-VPX-cardcache\imports` under
the cache folder selected in the installer. When that folder is blank, the app
stores the image inside the local WSL runtime. The game starts from that
image even when the share is disconnected. With caching disabled, ZIP import extracts a
RAW into the app's Windows data folder. Importing the same unchanged ZIP from
the same location reuses its verified local image while that copy is available.
When a newer compact import matches a single saved game, it upgrades that
pairing and removes the older app-managed image if it is unused. Separately
saved versions can coexist. Any exported launch script that points to a
retired image needs to be exported again.
You can also select a folder of raw
images to add multiple local cards.
Choose a compatible VPX table to make a playable `(PAD).vpx` copy, or use an
existing prepared table. The app saves new conversions and their companion
files beside the original table. Prepared pairings appear in the game library.
Select **Play** to start the game and
open VPX. Closing VPX stops the run and returns to the library.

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
that title in the runtime's rig slots. The PowerShell launcher also accepts
`-VpxExe` and `-Distro` overrides. Manage game volume and card caching in
**Settings**.

## Supported VPX tables

Use the VPX release listed for your Stern SD-card edition. Some download
pages default to a newer release, so check their version history. The app's
**Supported Tables** tab lists the releases targeted by the
[bundled VPX maps](tools/spike2_emu/vpx).

The **Expression lighting** column shows outputs documented in at least one
build of that title. Support can vary by SD-card edition and software version.
**Unverified** means the project has no confirmed lighting result for that
entry. The DOF integration uses blade or speaker data for the two side strips.
[Device-table lighting survey](tools/spike2_emu/cablights.py)

| Stern game | SD-card edition | VPX release | Expression lighting |
| --- | --- | --- | --- |
| Aerosmith | Pro | [Aerosmith (Original 2021) 1.01](https://vpuniverse.com/files/file/13403-aerosmith-pro-sterntribute-2017-v102zip-with-vr/?changelog=3668) | Unverified |
| Batman ’66 | Batman ’66 (`batman`) | [Batman 66 1.1.0](https://vpuniverse.com/files/file/6868-batman-66-stern-tribute/) | Unverified |
| The Beatles | The Beatles (`beatles`) | [The Beatles 1.0.0 on VPUniverse](https://vpuniverse.com/files/file/27903-the-beatles/) (patch targets v007) | Unverified |
| Black Knight: Sword of Rage | LE | [Black Knight Sword Of Rage LE](https://vpuniverse.com/files/file/32118-black-knight-sword-of-rage-stern-2019/) | Unverified |
| Deadpool | Pro | [JP’s Deadpool 7.0.0 or 6.1.0](https://www.vpforums.org/index.php?app=downloads&showfile=15967) | Topper |
| Foo Fighters | Pro, LE | [JP’s Foo Fighters 0.5.0](https://www.vpforums.org/index.php?app=downloads&showfile=19519) | Speakers |
| Godzilla | LE | [Godzilla Limited Edition v2.6](https://vpuniverse.com/files/file/8449-godzilla-limited-edition/) or [Godzilla 70th Anniversary Premium (v3.1 nFozzy 70th B&W)](https://vpuniverse.com/files/file/26391-godzilla-70th-anniversary-premium/) | Topper |
| Guardians of the Galaxy | Pro, LE | [Guardians of the Galaxy 2.1.1](https://vpuniverse.com/files/file/6127-guardians-of-the-galaxy/) | Unverified |
| Iron Maiden: Legacy of the Beast | LE | [Iron Maiden (Original 2022) VPW 1.0.12](https://vpuniverse.com/files/file/12603-iron-maiden-legacy-of-the-beast-original-2022-vpw/) | Unverified |
| James Bond 007 | Pro, LE | [BOND for Visual Pinball X 4.3](https://vpuniverse.com/files/file/11827-bond-60-th/) | Unverified |
| JAWS | LE | [JAWS 50th Anniversary 3.2](https://vpuniverse.com/files/file/25943-jaws_50th_anniversary/) | Unverified |
| John Wick | Pro, LE | [John Wick 3.0](https://vpuniverse.com/files/file/32204-john-wick-legend/) | Blades |
| Jurassic Park | Pro, LE | [Jurassic Park Pro Le 4.02](https://vpuniverse.com/files/file/20502-jurassic-park-pro-le/) or [Jurassic Park 30TH LE Tribute 2.0](https://vpuniverse.com/files/file/20485-jurassic-park-30th-le-stern-2023-tribute/) | Unverified |
| Metallica Remastered | SPIKE 2 (`metallica_spike`) | [Metallica Premium Monsters VPW 2.0.2](https://vpuniverse.com/files/file/6058-metallica-premium-monsters-stern-2013-vpw-mod/) | Blades |
| The Munsters | Pro | [Munsters (Original 2020) 1.05](https://vpuniverse.com/files/file/10068-munsters-original-2020-105vpx/) or [The Munsters Pro MOD 1.0.0](https://vpuniverse.com/files/file/33195-the-munsters-prooriginal-2020-mod/) | Unverified |
| Rush | LE | [Rush LE Tribute 2.0.2](https://vpuniverse.com/files/file/32514-rush-le-tribute-20/) | Blades, speakers |
| Star Wars (2017) | Pro | Llyrric’s Stern-layout build dated July 13, 2025. [Author’s beta thread](https://vpuniverse.com/forums/topic/6988-star-wars-2017-stern-inspired/page/2/) | Topper |
| Teenage Mutant Ninja Turtles | Pro | [Teenage Mutant Ninja Turtles (Stern–Data East mash-up) v2.86d](https://vpuniverse.com/files/file/22296-teenage-mutant-ninja-turtles-stern-data-east-remix-v286-table/) | Unverified |

### SPIKE 2 games with no known public VPX table

As of November 24, 2026, these titles had no public VPX table located for
their Stern playfield. The Home Edition games have their own layouts.
[SPIKE 2 game list](https://www.pinwiki.com/wiki/index.php/Stern_SPIKE%E2%84%A2_System_Repair#SPIKE_2)

- Avengers: Infinity Quest
- Dungeons & Dragons: The Tyrant’s Eye
- Heavy Metal
- Jurassic Park Home Edition
- King Kong: Myth of Terror Island
- Led Zeppelin ([a same-theme VPX original exists](https://vpuniverse.com/files/file/5940-led-zeppelin-pinball/))
- Star Wars Home Edition (2019)
- The Uncanny X-Men
- Venom

Public VPX projects also exist for the following titles. This project has no
bundled maps for those releases.

- Elvira’s House of Horrors ([Elvira VPX mash-up](https://vpuniverse.com/files/file/26714-elvira-mash-up-blood-red-kiss-edition/))
- Stranger Things ([community VPX release](https://vpuniverse.com/files/file/25396-stranger-things/))
- The Mandalorian ([community VPX release](https://vpuniverse.com/files/file/16087-the-mandalorian/))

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
2. Set **Parts per side** to 1–8. Parts run from bottom to top so each section
   can follow a chase independently. Select **Save DOF settings**.
3. Select **DOF lines…** and paste each line into the game's corresponding
   left or right addressable strip column in the DOF Config Tool.
   Apply the updated DOF configuration before starting the game.

The old fixture assignments do not map to DOF event numbers. Configure the
two strip columns once for each DOF game entry you use. Scripted tables use
their B2S-hosted DOF instance. If an older prepared table cannot send cabinet
events, prepare a new copy. Disabling B2S for a table also disables its normal
DOF startup.

This uses upstream's strip mapping and whole-strip area fix.
[Upstream strip support](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ed04ed54dfa72956afdffaaee44d15a1bafa7548)
· [Whole-strip fix](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/0c1ac371d12343c9b17ee07baf0aa79afef2634d)

## Cabinet displays and front ends

Open **Cabinet** and select **Identify screens**. Assign the VPX playfield,
B2S backglass, and Stern LCD to separate screens, or start with the
**Single-screen preset**. Select **Test layout** to preview the assignments
before saving. Use VPX windowed mode for app-managed playfield placement.
Under **Stern LCD mode**, choose **Borderless fullscreen**, **Borderless
region**, or **Windowed**, then select **Save display layout**.
Borderless fullscreen fills the screen selected under **Stern LCD screen**.
The **Automatic (spare screen)** default uses a spare secondary screen when
available and opens a window otherwise.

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

A managed backglass needs 64-bit B2S Server and a matching `.directb2s`
file. The app carries over a matching file when it patches a table. Use
**Attach backglass** if you downloaded it separately. A custom table
`.res` file takes precedence over the app's backglass placement.
Choose **Disabled** under **B2S backglass** and save the layout to play
without B2S. Select a screen or **B2S default** to turn it back on.

In **Games**, select a prepared game and choose **Export launch script**.
For LaunchBox, use the exported `.bat` as the game's **Application Path**
and leave emulator selection off. The script stays running until VPX closes.

To pass extra options to VPX for all games, enter them under **Settings → VPX
launch arguments** and select **Save settings**. Use double quotes around an
argument that contains spaces, for example `-c1 "Cabinet A"`. Clear the field
and save to remove the extra options. SPIKE 2 VPX supplies the table and play
mode automatically.
[Visual Pinball X command-line options](https://github.com/vpinball/vpinball/blob/master/docs/CommandLineParameters.txt)

New launch scripts capture the saved VPX arguments when you export them.
Export again after changing those arguments or moving the app, table, or image.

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
  also re-select the folder with **Choose VPX**.

### 3. Launch in VR

Start your VR runtime / headset connection, then:

- **In the app:** Tick **Enable VR** next to **Play** on the **Games** tab.
  The button changes to **Play in VR**, and your choice is saved for future
  sessions and for launch scripts created with **Export launch script**.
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
- **First-run VR backbox fit:** The first time you launch a table in VR, its
  backbox DMD flasher is updated in place to 16:9 and made opaque and visible
  (keeping its width and bottom edge, growing upwards—some backbox art may be
  covered). Tables without a VR room or backbox DMD receive a `PadVrLcd`
  backbox flasher shown only in VR.

### Native Stern LCD output for VPX 10.9

Choose your Windows x64 BGFX installation in **Setup**. On build **10.9.0.7092**
(`0001745d2`) or newer, Setup installs the bundled LCD plugin for the current
Windows user. The VPX row shows when it is ready.

- **Native Stern LCD (VPX 10.9)** is on by default when the compatible plugin is
  ready. You can turn it off in **Cabinet Setup**.
- For VR, set your headset's active Windows OpenXR runtime and select **Enable
  VR**. BGFX uses the native LCD automatically when its plugin is
  ready. You can also set the native LCD option explicitly.

The launcher configures the LCD flasher on a temporary table copy and copies
the table's companions, including `PADSPIKE2.vbs` when the table uses it. It
preserves an existing native LCD flasher and leaves the original table alone.
For tables with large media folders, creating the copy can take a moment.
The plugin publishes the live display as a 640 × 360 color source.

To launch directly from PowerShell, pass `-NativeLcd` with `-Card`,
`-Table`, and the BGFX executable. Add `-Vr` for OpenXR play.

For a standalone display test, enable **SPIKE 2 LCD** in VPX's plugin
settings, set `$env:PAD_NATIVE_LCD = 'test'` in PowerShell, and launch a
table with a Display flasher sourced from `ctrl://spike2lcd/display`. The plugin draws an
RGB grid. Remove the environment variable after testing.

The Windows installer build compiles the plugin with SDK headers pinned to
the supported VPX build. [VPX plugin headers](https://github.com/vpinball/vpinball/tree/0001745d2/plugins/plugins)

## Library and maintenance

In **Games**, use the library cards to see which editions are ready and which
need an image, table, or setup. The detail view shows the matched VPX release
and an SD image version when its filename has one. **Show details** reveals
paths and logs. Add favorites and optional local PNG or GIF artwork, and use
**Recently played** to find games you launched.

The app includes small PNG previews in `assets/backglasses/`. Add a PNG
named for a title's detected ID, such as `godzilla_le.png`, to bundle a
preview for that title. Use artwork you can redistribute. The app previews the
main image in the matching local `.directb2s` beside a prepared table. A
player's custom artwork takes priority. If the backglass has no usable
image, the app uses the bundled title preview or `default.png`.

Press **F11** for the fullscreen cabinet library. Use Up/Down or cabinet
flippers mapped to the left/right Shift keys, Enter or Space to select, and
Esc to leave. In **Cabinet**, choose **Desktop** or **Cabinet** and save your
screen assignments to that profile. **Load profile** applies a saved layout.
**Test layout** outlines the assigned screens. **Test speakers** plays a tone
using the current volume and the Windows default output.

If playback fails, the launch screen shows the last stage reached and a next
action. **Recover session** appears after the app verifies a stale record with
an expired heartbeat and no live processes in its slot. Active or unverifiable
sessions must be closed before retrying.

In **Settings**, **Preview support report** shows the exact text you can save
as a diagnostic ZIP. **Back up library** stores your pairings, artwork paths,
favorites, play history, display profiles, and preferences as JSON. Copy your
image, table, and artwork files separately when moving to another PC. After
restoring, use **Locate image** or **Locate table** for files that moved and
verify the display assignments on the new PC.

## Build and test

Use **Actions → Windows installer → Run workflow** to build an installer.
Enter a version such as `0.1.0`. The workflow runs the tests, compiles the
installer, and smoke-tests it by installing it on a Windows runner and
loading the installed application with its bundled Python. Download the
versioned x64 installer and its SHA-256 file from the workflow run's
**Artifacts** section.

Pushing a tag such as `v0.1.0` uses the tag as the installer version and
attaches the tested installer and checksum to a draft GitHub Release.
The installer is currently unsigned. Review the draft and publish it from
**Releases** when ready.

### Build locally

Run `.\scripts\build-windows-installer.ps1` with full x64 Python with Tcl/Tk
and Inno Setup 6.3 or later. The build writes
`installer\Output\SPIKE2-VPX-Setup.exe`. The installer bundles the tools and
Python. The first setup downloads the upstream runtime image and verifies
its pinned SHA-256.

### Uninstall

Uninstall from Windows **Installed apps** under the same Windows account that
set up the emulator. Uninstall closes the bundled SPIKE 2 VPX processes and
removes the private `SPIKE2-VPX` WSL runtime, the controller registration,
and the app's local settings, logs, runtime download, and cached card copies.
This includes the `SPIKE2-VPX-cardcache` subfolders for current and previously
recorded cache locations. High scores and machine settings inside the runtime are deleted.
Keep any generated image you want to retain outside the app's cache before
uninstalling. Original SD-card downloads, external images, VPX tables, and
other WSL distributions are kept. WSL itself is shared and stays installed.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## License

Licensed under the [MIT License](LICENSE). Original work Copyright (c) 2026
David Vanderburgh; SPIKE 2 VPX modifications and additions Copyright (c) 2026
Adam Bergh.
