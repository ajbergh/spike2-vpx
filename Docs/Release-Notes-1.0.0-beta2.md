# SPIKE 2 VPX 1.0.0-beta2

The second beta of SPIKE 2 VPX 1.0. It moves to VPMU 1.4.1, adds strip
lighting for some machines outside SPIKE 2, and makes it clearer what to do
next, from first run to Play.

**If you play with UnSpike, stay on 0.9.2** until you have a VPMU table for each
of your games.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player, 1.4.1 or later recommended. The app can
  install it.
- Your own game software or prepared VPMU ROM ZIP, and a ready-made VPMU table
  for the same game, edition and code version.

## Changes since 1.0.0-beta

### Added

- Every set VPMU 1.4.1 supports. New are King Kong 1.03.0, Foo Fighters 1.06.0,
  The Big Lebowski, Bride of Pinbot 2.0, Halloween and Ultraman. See
  [Supported tables](Supported-Tables.md).
- [Strip lighting on other machines](User-Guide.md#strip-lighting-on-other-machines)
  through DOF:
  - Tales of the Arabian Nights: side strips and speaker ring.
  - Pulp Fiction and the Cactus Canyon remake: side strips follow the left and
    right playfield GI.
  - Rick and Morty: speaker ring.
- **Setup** checks the VPMU plugin and the ROM folder as well as VPX.
- **Add game** says what Setup still needs, and which game and ROM set your
  table must match. For a card image this comes from the file name.
- Common errors say what to do, with a button to Setup, another file or the
  logs.
- A **Help** button that opens the user guide.

### Changed

- The app downloads VPMU 1.4.1.
- An empty **Games** page shows three steps and one button for the next one.
- **VPX & plugins** opens with one button for the next step. The rest is under
  **Show advanced options**.
- **Add game** replaces the other names for adding a game. **VPMU batch** is now
  **Add many games**, and **Remove pairing** is now **Remove game**.
- **Supported Tables** lists the manufacturer, game and ROM set. It no longer
  marks installed sets or filters by status.
- **Setup** has one **Visual Pinball X** list. Choose **Browse for VPX…** in it
  to pick another player.
- **DOF** shows status and warnings. Paths and controllers are under **View
  diagnostics**.
- **Cabinet** shows the embedded LCD editor only when the LCD is drawn in the
  table.

### Removed

- The **Library** tab, with folder scanning, pairing history and community
  patches.
- **Table listings**, including the online table search.

## Upgrading

Run the installer over 1.0.0-beta, then install VPMU 1.4.1 from **VPX &
plugins…**. Your games are kept. If Setup now reports the ROM folder, set
**PinMAME Folder** in VPX's PinMAME plugin settings.

Coming from 0.9.2 or earlier, read the
[1.0.0-beta notes](Release-Notes-1.0.0-beta.md) and
[Upgrade from an earlier release](User-Guide.md#upgrade-from-an-earlier-release)
first.

## Known limitations of this beta

- The new strip lighting is built from VPMU's documentation of each machine. It
  has not been tried with these games or on cabinet hardware.
- Those games show one color along a whole strip. Their tables have to take lamp
  levels (`UseVPMModSol = 2`) for brightness and fades; without that the Tales of
  the Arabian Nights strips stay dark.
- The newly added sets have not been played with this app.
- The new start and error messages have not been tried with a real VPX start.
- DOF lighting, toys and the cabinet strip plugin have had little testing on
  real cabinet hardware.
- Upgrading a real library with UnSpike games has not been tried.
- The installer is unsigned. Verify its checksum before you run it.

## Downloads

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.0-beta2/SPIKE2-VPX-Setup-1.0.0-beta2-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.0-beta2/SPIKE2-VPX-Setup-1.0.0-beta2-x64.exe.sha256))

There is no Linux package. Game software, card images and tables are not
included.
