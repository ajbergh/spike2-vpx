# ![SPIKE 2 VPX](assets/readme-banner.svg)

Play Stern SPIKE 2 games with Visual Pinball X on Windows x64. VPX runs the
playfield and the SPIKE 2 runtime runs the game, LCD, and audio. The bundled
`Spike2Vpx.Controller` connects them. It has its own name, so SPIKE 2 VPX and
Pinball Asset Decryptor can be installed side by side.

## [Download SPIKE 2 VPX 0.8.5 for Windows x64](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-Setup-0.8.5-x64.exe)
- [Download SPIKE 2 VPX 0.8.5 for Linux x64](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-0.8.5-Linux-x64.tar.gz) ([Linux setup guide](Docs/Linux.md))

[What’s new in 0.8.5](Docs/Release-Notes-0.8.5.md) · [Windows SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-Setup-0.8.5-x64.exe.sha256) · [Linux SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-0.8.5-Linux-x64.tar.gz.sha256)

## Dual-engine development preview

This Windows source branch adds [VPMU playback](Docs/User-Guide.md#play-a-spike-2-game-with-vpmu-on-windows)
alongside UnSpike. Import a card once, choose a compatible VPX table for each
engine, and switch engines from Games. A prebuilt VPMU ROM ZIP also works.
[Chicago Gaming and FunHouse 2.0](Docs/User-Guide.md#chicago-gaming-and-funhouse-20)
can use VPMU-ready VPX tables. SPIKE 1 supports ROM building only.
See the [Windows test ZIP instructions](Docs/Development.md#windows-community-test-zip).
[Patch an original VPX table](Docs/User-Guide.md#patch-an-original-table-for-vpmu)
using the bundled [vpmu-patcher](https://github.com/stenou/vpmu-patcher).
Use [Library](Docs/User-Guide.md#library-and-local-discovery) to scan your
collection and compare engine pairings. The DIF tab
creates and applies VP Universe patches.
The linked 0.8.5 release predates this feature. For source builds, follow the
[builder instructions](Docs/Development.md#build-and-track-vpmu).

## Credits

**SPIKE 2 VPX** is a heavily modified fork of
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)
by **David Vanderburgh**, extended with a Windows-native launcher and runtime,
VPX table integration, cabinet display management, and expression lighting
support. All credit to David Vanderburgh for the underlying SPIKE 2
emulation foundation.

No Stern or game code is shipped in this repo.

[Legal notice](LEGAL.md)

## Windows-native development preview

The 0.8.x source runs the Stern runtime directly on Windows x64 without WSL.
VPX 10.8 and 10.9 x64 support desktop and cabinet play. For [VR](Docs/User-Guide.md#play-in-vr),
use 10.8 OpenGL with OpenVR or 10.9 BGFX with OpenXR.
Version 0.8.5 restores the live Stern LCD in VPX 10.8 VR, improves EEPROM
save recovery and lets B2S backglasses stay visible while SPIKE 2 drives DOF.
See [setup and upgrade](Docs/User-Guide.md#windows-native-development-preview)
before installing the unsigned Windows package.

## Requirements

Requires Windows 10 build 19044 or later (x64) and Visual Pinball X
**10.8 DirectX 9 or OpenGL x64** or **10.9 BGFX x64 (build 7092 or later)**.
Bring your own Stern SPIKE 2 SD-card image and compatible VPX table.

The previous WSL-based release ([0.7.2](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.7.2),
[release notes](Docs/Release-Notes-0.7.2.md)) remains available on the releases
page. Back up your cards and saves before uninstalling a WSL release.
Re-export WSL-era launch commands from the app after importing a local card.
The PowerShell launcher accepts `-Card` or uses the card registered for the table.

## Set up

1. Install SPIKE 2 VPX and open it from the Start menu. Complete the **Setup**
   checklist to verify the Windows-native runtime and register the table
   controller.
2. In **Setup**, select **Choose VPX…** and pick `VPinballX64.exe` or
   `VPinballX_GL64.exe` for VPX 10.8, or `VPinballX_BGFX64.exe` for VPX 10.9.
3. Check **Supported Tables** for the VPX table version that matches your
   Stern game and edition.
4. In **Games**, select **Import image…**, choose your Stern ZIP or `.raw`
   image, then select **Choose table…**. Select the resulting pairing and
   click **Play**.

## Documentation

- [Community developer and contribution guide](CONTRIBUTING.md) — from GitHub signup to a tested pull request.

- [User guide](Docs/User-Guide.md) for setup, game preparation, cabinet
  displays, DOF, VR, settings, and front-end exports.
- [VPX 10.9 native DOF setup & migration guide](Docs/DOF-Migration-Guide.md)
  for migrating an existing VPX 10.8 DirectOutput cabinet configuration into
  VPX 10.9 without modifying VPX 10.8.
- [VPX 10.9 BGFX download steps](Docs/User-Guide.md#download-vpx-109-bgfx-for-windows-x64).
- [Supported VPX tables](Docs/Supported-Tables.md) for compatible releases by
  Stern game and edition.
- [Command line and development](Docs/Development.md) for PowerShell launches,
  installer builds, and tests.
- [Linux](Docs/Linux.md) for playing in the native Linux build of VPX 10.9,
  without Windows or WSL, through a VPX plugin.

![Games tab with a sample Godzilla LE pairing ready to play](assets/screenshots/games.png)



## License

Licensed under the [MIT License](LICENSE). Original work Copyright (c) 2026
David Vanderburgh; SPIKE 2 VPX modifications and additions Copyright (c) 2026
Adam Bergh.
