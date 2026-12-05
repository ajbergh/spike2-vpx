# SPIKE 2 VPX 0.7.1 release notes

SPIKE 2 VPX 0.7.1 makes 0.7's VR and setup improvements dependable for more
tables and more everyday setup changes. This stable release includes the 0.7
startup, Native Stern LCD, DOF recovery, Coilspy, and table-map work.

## Independent VR backbox LCDs

- Every VR table now receives a dedicated 16:9 `PadVrLcd` flasher instead of
  reusing a table's DMD or score-display flasher.
- The LCD is untinted, smoothed in VPX 10.9, and no longer duplicates score
  tiles as overlapping displays.
- Placement follows the table's backbox DMD. Tables without a usable backbox
  DMD receive an LCD at the default backbox position.
- Maps can position the LCD with width, horizontal position, bottom height,
  and depth. Godzilla 70th and IgaBiva's Jurassic Park VR build now include
  tuned positions.
- Existing prepared tables upgrade automatically. Their VR LCD stays on the
  same spot where it was in the earlier 0.7 beta.

## Cabinet and setup usability

- The Cabinet tab marks unsaved display changes and offers Revert.
- The Settings tab marks unsaved volume, SD-card cache, and VPX launch argument
  changes and offers Revert.
- **Choose VPX…** now opens a file picker that lists VPX players first. Picking
  a player saves both the player and its folder. Picking another file in the
  folder saves the folder and its preferred player.

## Install or upgrade

- Download `SPIKE2-VPX-Setup-0.7.1-x64.exe` and its matching `.sha256` file
  from the release assets.
- Close the app and VPX before running the installer over an earlier 0.7 beta
  or 0.6.1 installation.
- Setup keeps the registered WSL runtime and saved settings in place.
- Requirements include Windows 10 build 19044 or later, WSL 2, VPX 10.8 or
  later, and your own SPIKE 2 SD-card image and compatible VPX table.

## Contributors and testing

Thanks to Tony Zito ([@tonyrobots](https://github.com/tonyrobots)) for:

- [PR #33](https://github.com/ajbergh/spike2-vpx/pull/33), which replaces
  table-owned VR LCD flashers with a dedicated LCD and adds table-specific
  placement.
- [PR #34](https://github.com/ajbergh/spike2-vpx/pull/34), which adds unsaved
  change/revert controls and improves VPX player selection.
- VR testing on Batman, GotG, Mandalorian, and 12 end-to-end VPX 10.9 tables,
  plus 10.8 OpenGL testing for Batman, GotG, Jurassic Park, and JAWS.
- Adding regression coverage for VR LCD placement, depth, migration behavior,
  unsaved settings, and non-player VPX file selection.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.7.0-beta...v0.7.1)
