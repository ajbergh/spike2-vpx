# ![SPIKE 2 VPX](assets/readme-banner.svg)

Play Stern games with Visual Pinball X on Windows x64. SPIKE 2 VPX prepares a
VPMU ROM set from your own game software, pairs it with a ready-made VPMU
table and starts both in VPX. The [VPMU](https://github.com/VPMUnleashed/vpmu)
plugin inside VPX runs the game, its display and its sound.

> **This branch is VPMU-only and unreleased.** It differs from the published
> 0.9.2 release described next. Run it [from source](Docs/Development.md#run-from-a-source-checkout)
> or [build the installer yourself](Docs/Development.md#build-a-windows-installer).

## SPIKE 2 VPX 0.9.2

[Release notes](Docs/Release-Notes-0.9.2.md) · [Packages and checksums](https://github.com/ajbergh/spike2-vpx/releases)

The published 0.9.2 release is the dual-engine release (UnSpike and VPMU).
The rest of this README describes the VPMU-only branch, so use the
[release notes](Docs/Release-Notes-0.9.2.md) for 0.9.2.

### Download the published 0.9.2 release

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-Setup-0.9.2-x64.exe)
- [Windows x64 installer SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-Setup-0.9.2-x64.exe.sha256)

## What the VPMU-only branch does

- Imports a Stern SD-card image (`.raw` or ZIP) or a prepared VPMU ROM ZIP and
  saves a verified ROM set.
- Pairs that set with a ready-made VPMU table, one game at a time with
  [Add table](Docs/User-Guide.md#add-a-table) or many at once with
  [batch Prepare](Docs/User-Guide.md#prepare-multiple-games). Tables that
  Pinball Asset Decryptor already converted to VPMU pair the same way.
- [Creates and applies VP Universe DIF patches](Docs/User-Guide.md#apply-or-create-a-vp-universe-dif).
- Indexes your files in the [Library](Docs/User-Guide.md#library-and-local-discovery).
- Places the Stern LCD on a [cabinet screen](Docs/User-Guide.md#cabinet-displays),
  sets up [DOF](Docs/DOF-Migration-Guide.md) for VPX 10.9, and plays in
  [VR](Docs/User-Guide.md#play-in-vr) through OpenXR.
- [Exports launch scripts](Docs/User-Guide.md#export-a-front-end-launch-script)
  for front ends.

[Chicago Gaming and FunHouse 2.0](Docs/User-Guide.md#chicago-gaming-and-funhouse-20)
can use VPMU-ready tables. SPIKE 1 supports ROM building only.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X **10.9 BGFX x64, build 7092 or later**. VPX 10.8 is not
  supported.
- The VPMU plugin in that player. The app can install it.
- Your own Stern SD-card image and a ready-made VPMU table. The app does not
  convert original tables, except through a `.dif` patch written for that
  exact release.

Upgrading from an earlier release? Games saved for UnSpike stay in the library
but need a VPMU table. See [Upgrade](Docs/User-Guide.md#upgrade-from-an-earlier-release).

## Set up

1. Install SPIKE 2 VPX and open it. In **Setup**, select **Choose VPX…** and
   pick `VPinballX_BGFX64.exe`.
2. Open **VPX & plugins...** and install VPMU for that player.
3. In VPX, open the **PinMAME** plugin settings, set **PinMAME Folder** to your
   VPinMAME folder, then save and close VPX.
4. In **Games**, select **Import image…**, then **Choose table…** and open the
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
