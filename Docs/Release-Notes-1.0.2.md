# SPIKE 2 VPX 1.0.2

SPIKE 2 VPX 1.0.2 adds VPMU 1.4.6 support, discovery of the ROM sets from the
installed VPMU plugin, and full VPMU runtime file updates and backups.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player, 1.4.6 or later recommended. The app can
  install or update it.
- Your own game software or prepared VPMU ROM ZIP, and a ready-made VPMU table
  for the same game, edition and code version.

## Changes since 1.0.1

### Added

- New VPMU 1.4.6 ROM sets:
  - Batman 66 SLE 1.14.0 (`bm66_114s`), played from the `bm66_114h` card.
  - Pinball Brothers: Alien 4.14 (`alien_414`) and Predator (`predator_102`).
  - Heighway Pinball: Alien 1.4 (`alienh_14`) and Alien 1.8 (`alienh_18`).
- Runtime VPMU library discovery. At startup the app asks the selected
  player's installed `vpmu64.dll` which games and ROM files it supports, caches
  the result by the plugin file's hash, and adds any sets missing from the
  bundled catalog. A VPMU update can therefore add support for a new ROM set
  without requiring a new SPIKE 2 VPX release. The bundled catalog remains the
  offline fallback.
- **Install or repair VPMU** and **Update VPMU in a copy** now manage the full
  VPMU runtime file set, including helper programs, Python modules and nested
  folders such as `mpf`. Backups preserve the folder layout, and **Restore
  VPMU** restores the previous files or removes the added ones.

### Changed

- The app downloads and recommends VPMU 1.4.6.
- Heighway Pinball is listed as its own machine maker.
- Invalid or missing VPMU library cache data is discarded and rebuilt from the
  installed plugin; a bad plugin or API falls back to the bundled catalog.

### Fixed

- VPMU library queries no longer repeatedly load directory handles or re-hash
  an unchanged plugin DLL on every check.
- Imported ROM set cache checks avoid re-reading a large verified set on every
  launch.
- The installer cleanup now removes the app's `vpmu-library.json` cache.

## Upgrading

Run the installer over 1.0.1. Your games and settings are kept. Then update
the VPMU plugin from **VPX & plugins…** if it is older than 1.4.6.

Coming from 1.0.0-beta2 or earlier, read the
[1.0.1 release notes](Release-Notes-1.0.1.md) and
[Upgrade from an earlier release](User-Guide.md#upgrade-from-an-earlier-release)
first.

## Known limitations

- The installer is unsigned. Verify its checksum before you run it.
- DOF lighting, toys and the cabinet strip plugin still need qualification on
  real cabinet hardware.
- The newly added machines and sets have not all been played with this app.

## Downloads

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.2/SPIKE2-VPX-Setup-1.0.2-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.2/SPIKE2-VPX-Setup-1.0.2-x64.exe.sha256))

There is no Linux package. Game software, card images and tables are not
included.
