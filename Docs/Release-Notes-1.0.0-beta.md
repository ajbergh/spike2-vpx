# SPIKE 2 VPX 1.0.0-beta

The first beta of SPIKE 2 VPX 1.0. Games now run only through the
[VPMU](https://github.com/VPMUnleashed/vpmu) plugin inside VPX. This beta has not
been published yet.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player. The app can install it.
- Your own Stern SD-card image or prepared VPMU ROM ZIP, and a ready-made VPMU
  table for the same game, edition and code version.

## Changes since 0.9.2

### Removed

- The UnSpike engine, and with it Linux packages, WSL and VPX 10.8 support.
- Table conversion and the **DIF** tab. The app no longer converts original
  tables, or applies or creates `.dif` patches. Apply a patch with the patch
  author's tool, then pair the result. Tables already converted to VPMU by
  Pinball Asset Decryptor can still be paired.

### Added

- Every machine VPMU 1.3.0 supports, including Godzilla 1.17, Pulp Fiction 1.04,
  Tales of the Arabian Nights, Whirlwind: Total Chaos, and Spooky Pinball's and
  American Pinball's games. See [Supported tables](Supported-Tables.md).
- More VPMU tables are recognized, and a renamed or updated table beside a
  missing one is offered when you fix the pairing.
- [Tables made for another version](User-Guide.md#tables-made-for-another-version):
  switch to the ROM set a table needs, get it, or run the table with the version
  you have.
- Installed VPMU ROM sets are detected automatically and marked in
  **Supported Tables**.
- [Expression lighting and toys from the game](User-Guide.md#expression-lighting-and-toys-from-the-game)
  through DOF for SPIKE 2 games, without changing your tables, VPX settings or
  DOF files.

### Changed

- Playing or applying a layout changes only the Stern LCD settings in a table's
  `.ini`. Your point of view and other table settings are kept.
- The **B2S backglass screen** choice in **Cabinet** writes the table's `.res`.
  See [Backglass](User-Guide.md#backglass).

## Upgrading

Back up your library, saves and original cards first, then run the installer
over your current native installation. If UnSpike is installed, Setup lists what
will be removed and lets you cancel. UnSpike saves do not carry over, games
without a VPMU table need one before they play, and launch scripts must be
exported again. See
[Upgrade from an earlier release](User-Guide.md#upgrade-from-an-earlier-release).

## Known limitations of this beta

- DOF lighting and toys have been checked against Metallica game data and
  simulated outputs, not during gameplay or on a real cabinet.
- The cabinet strip plugin has not been checked on a cabinet.
- Blade lighting needs VPMU 1.2.13 or later.
- An upgrade from an installed 0.9.2 has not been tested.
- A locally built installer is unsigned. Only run a build you trust.
