# ![SPIKE 2 VPX](assets/readme-banner.svg)

Play Stern games with Visual Pinball X on Windows x64. SPIKE 2 VPX prepares a
VPMU ROM set from your own game software, pairs it with a ready-made VPMU
table and starts both in VPX. The [VPMU](https://github.com/VPMUnleashed/vpmu)
plugin inside VPX runs the game, its display and its sound.

## SPIKE 2 VPX 1.0.2

[Release notes](Docs/Release-Notes-1.0.2.md)

SPIKE 2 VPX 1.0.2 runs games only through VPMU. Read the release notes,
including the known limitations, before you upgrade.

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.2/SPIKE2-VPX-Setup-1.0.2-x64.exe)
- [Windows x64 installer SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.0.2/SPIKE2-VPX-Setup-1.0.2-x64.exe.sha256)

The installer is unsigned. Verify its checksum before you run it.

UnSpike users: 0.9.2 is the last release with the UnSpike engine and Linux
packages. See its [release notes](Docs/Release-Notes-0.9.2.md) and
[all releases](https://github.com/ajbergh/spike2-vpx/releases).

## What it does

- Imports a Stern SD-card image (`.raw` or ZIP) or a prepared VPMU ROM ZIP and
  saves a verified ROM set.
- Pairs that set with a ready-made VPMU table, one game at a time with
  [Add game](Docs/User-Guide.md#add-a-game) or many at once with
  [batch Prepare](Docs/User-Guide.md#prepare-multiple-games). Tables that
  Pinball Asset Decryptor already converted to VPMU pair the same way.
- Places the Stern LCD on a [cabinet screen](Docs/User-Guide.md#cabinet-displays),
  sets up [DOF](Docs/DOF-Migration-Guide.md) for VPX 10.9, and plays in
  [VR](Docs/User-Guide.md#play-in-vr) through OpenXR.
- Drives [cabinet lighting and toys](Docs/User-Guide.md#expression-lighting-and-toys-from-the-game)
  from SPIKE 2 games through DOF, and light strips from Tales of the Arabian
  Nights, Pulp Fiction, Cactus Canyon and
  [Rick and Morty's speakers](Docs/User-Guide.md#strip-lighting-on-other-machines).
- Helps with a [table made for another version](Docs/User-Guide.md#tables-made-for-another-version)
  of your game.
- [Exports launch scripts](Docs/User-Guide.md#export-a-front-end-launch-script)
  for front ends.

[Chicago Gaming, Pedretti Gaming, and Spooky, American, Dutch, Barrels of Fun, Pinball Brothers, Heighway Pinball and Haggis Pinball](Docs/User-Guide.md#other-machines)
machines can use VPMU-ready tables too. Experimental Stern SPIKE 3 support adds 21
sets with a locally built Spike 3-enabled VPMU plugin, including expression lighting
for cabinet strips and speaker rings; this special build disables the app's VPMU
repair/auto-update paths to keep that plugin. SPIKE 1 supports ROM building only.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X **10.9 BGFX x64, build 7092 or later**. VPX 10.8 is not
  supported.
- The VPMU plugin in that player. On this experimental SPIKE 3 build, copy the
  locally built Spike 3 plugin into `plugins\vpmu`; the app disables in-app
  VPMU install/repair and automatic updates.
- Your own Stern SD-card image and a ready-made VPMU table. The app does not
  convert or patch tables.

Upgrading from an earlier release? Games saved for UnSpike stay in the library
but need a VPMU table. See [Upgrade](Docs/User-Guide.md#upgrade-from-an-earlier-release).

## Set up

1. Install SPIKE 2 VPX and open it. In **Setup**, open the **Visual Pinball X**
   list, select **Browse for VPX…** and pick `VPinballX_BGFX64.exe`.
2. Copy the locally built VPMU plugin into the player's `plugins\vpmu` folder
   (this experimental SPIKE 3 build disables the in-app VPMU installer).
3. In VPX, open the **PinMAME** plugin settings, set **PinMAME Folder** to your
   VPinMAME folder, then save and close VPX.
4. In **Games**, select **Add game…** and choose your game software and the
   matching VPMU table.
5. Click **Play**.

## Documentation

- [User guide](Docs/User-Guide.md) for setup, game preparation, cabinet
  displays, DOF, VR, settings and front-end exports.
- [VPX 10.9 DOF setup and migration guide](Docs/DOF-Migration-Guide.md).
- [Supported tables](Docs/Supported-Tables.md) and how to find a matching one.
- [Command line and development](Docs/Development.md) for PowerShell launches,
  installer builds and tests.
- [Community developer and contribution guide](CONTRIBUTING.md), from GitHub
  signup to a tested pull request.

## Credits

**SPIKE 2 VPX** is a heavily modified fork of
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)
by **David Vanderburgh**. All credit to David Vanderburgh for the underlying
SPIKE 2 emulation foundation on which this project was built. The VPX file and
display code (`spike2_vpx/vpx.py`, `vpxfile.py` and `vpxole.py`) derives from
it.

The games run on [VPMU](https://github.com/VPMUnleashed/vpmu) by
VPMUnleashed and contributors, inside
[Visual Pinball X](https://github.com/vpinball/vpinball).

No Stern or game code is shipped in this repo.

[Legal notice](LEGAL.md)

## License

Licensed under the [MIT License](LICENSE). Original work Copyright (c) 2026
David Vanderburgh; SPIKE 2 VPX modifications and additions Copyright (c) 2026
Adam Bergh.
