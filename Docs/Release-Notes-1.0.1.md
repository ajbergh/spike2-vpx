# SPIKE 2 VPX 1.0.1

SPIKE 2 VPX 1.0.1 is the first stable 1.0 release. It moves to VPMU 1.4.5,
adds machines from more manufacturers, and updates the full VPMU runtime when
the app installs or repairs VPMU.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player, 1.4.5 or later recommended. The app can
  install or update it.
- Your own game software or prepared VPMU ROM ZIP, and a ready-made VPMU table
  for the same game, edition and code version.

## Changes since 1.0.0-beta2

### Added

- Every set VPMU 1.4.5 supports. New since VPMU 1.4.1 are:
  - Stern: Beastie Boys (Iron Maiden 1.16.0 unofficial MOD) and the Jurassic
    Park 1.15.0 custom assets and 1.16.0 director's cut MODs.
  - Spooky Pinball: Beetlejuice, Texas Chainsaw Massacre and Looney Tunes.
  - American Pinball: Galactic Tank Force.
  - Barrels of Fun: Labyrinth, Dune and Winchester Mystery House.
  - Pinball Brothers: Alien.
  - Haggis Pinball: Fathom Revisited.
  See [Supported tables](Supported-Tables.md).
- **Install or repair VPMU…** and **Update VPMU in a copy** now manage every
  VPMU runtime file, including helper programs, Python modules and nested
  folders such as `mpf`. Backups keep the folder layout, and **Restore VPMU…**
  restores the previous files or removes the added ones.
- **Verify VPMU** reports added, replaced and kept files across the full VPMU
  runtime, not only the core plugin.

### Changed

- The app downloads and recommends VPMU 1.4.5.
- The Uncanny X-Men LE Animated Series MOD set is named `uxm_098hc` (was
  `uxm_098ch`).
- The app is no longer a beta release.

### Fixed

- VPMU 1.4.5 updates its lamp matrix in one step, avoiding flicker in
  flippers, coils and lamps. The app rechecks every installed hash after an
  update and restores the previous files if verification fails.

## Upgrading

Run the installer over 1.0.0-beta2 or earlier 1.0 betas, then install VPMU
1.4.5 from **VPX & plugins…**. Your games and settings are kept. If Setup
reports a missing VPMU file, use **Install or repair VPMU…**.

Coming from 0.9.2 or earlier, read the
[1.0.0-beta2 release notes](Release-Notes-1.0.0-beta2.md) and
[Upgrade from an earlier release](User-Guide.md#upgrade-from-an-earlier-release)
first.

## Known limitations

- The VPMU download is pinned to a release ZIP and verified by SHA-256; the
  installer is unsigned. Verify its checksum before you run it.
- DOF lighting, toys and the cabinet strip plugin need qualification on real
  cabinet hardware. The strip lighting for machines outside SPIKE 2 follows
  VPMU's documentation of their lights and shows one color along a whole strip.
- The newly added machines and sets have not all been played with this app.
- Barrels of Fun, Pinball Brothers and Haggis Pinball sets are made by VPMU
  on Windows only. Godot games and Fathom Revisited ask to download parts VPMU
  does not ship.
- Upgrading a real library with UnSpike games has not been tried.

## Downloads

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.1/SPIKE2-VPX-Setup-1.0.1-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.1/SPIKE2-VPX-Setup-1.0.1-x64.exe.sha256))

There is no Linux package. Game software, card images and tables are not
included.
