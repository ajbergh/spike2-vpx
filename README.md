# ![SPIKE 2 VPX](assets/readme-banner.svg)

Play Stern SPIKE 2 games with Visual Pinball X on Windows x64. VPX runs the
playfield and the SPIKE 2 runtime runs the game, LCD, and audio. The bundled
`Spike2Vpx.Controller` connects them. It has its own name, so SPIKE 2 VPX and
Pinball Asset Decryptor can be installed side by side.

## Credits

**SPIKE 2 VPX** is a heavily modified fork of
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)
by **David Vanderburgh**, extended with a Windows launcher, WSL 2 setup, VPX
table integration, cabinet display management, and expression lighting support.
All credit to David Vanderburgh for the underlying SPIKE 2
emulation foundation.

No Stern or game code is shipped in this repo.

[Legal notice](LEGAL.md)

## Download for Windows

### [Download SPIKE 2 VPX v0.6.1 for Windows x64](https://github.com/ajbergh/spike2-vpx/releases/download/v0.6.1/SPIKE2-VPX-Setup-0.6.1-x64.exe)

[Release notes](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.6.1) ·
[SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.6.1/SPIKE2-VPX-Setup-0.6.1-x64.exe.sha256) ·
[All releases](https://github.com/ajbergh/spike2-vpx/releases)

Requires Windows 10 build 19044 or later (x64), WSL 2, and Visual Pinball X
10.8 or later (x64). Bring your own Stern SPIKE 2 SD-card image and compatible
VPX table.

Version `0.6.1` fixes a Windows settings save error that could block Setup.
It includes the **Deadpool Color Rush** table map, WSL recovery improvements,
and support for up to **24 DOF strip segments per side** from `0.6.0`.

### [Download SPIKE 2 VPX 0.7.1](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.7.1)

**Windows x64 installer:** [SPIKE2-VPX-Setup-0.7.1-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.7.1/SPIKE2-VPX-Setup-0.7.1-x64.exe)

**0.7.1** includes every table's own untinted, smooth VR backbox LCD,
unsaved-change indicators for Cabinet and Settings, and an easier VPX player
picker. It also retains the 0.7.0 startup, LCD, and DOF improvements.
[0.7.1 release notes](Docs/Release-Notes-0.7.1.md)

## Set up

1. Install SPIKE 2 VPX and open it from the Start menu. Complete the **Setup**
   checklist, including WSL 2. Reopen the app if Windows requests a restart.
2. In **Setup**, select **Choose VPX…** and pick your Windows x64 VPX player,
   such as `VPinballX64.exe`.
3. Check **Supported Tables** for the VPX table version that matches your
   Stern game and edition.
4. In **Games**, select **Import image…**, choose your Stern ZIP or `.raw`
   image, then select **Choose table…**. Select the resulting pairing and
   click **Play**.

## Documentation

- [User guide](Docs/User-Guide.md) for setup, game preparation, cabinet
  displays, DOF, VR, settings, and front-end exports.
- [VPX 10.9 BGFX download steps](Docs/User-Guide.md#download-vpx-109-bgfx-for-windows-x64).
- [Supported VPX tables](Docs/Supported-Tables.md) for compatible releases by
  Stern game and edition.
- [Command line and development](Docs/Development.md) for PowerShell launches,
  installer builds, and tests.

![Games tab with a sample Godzilla LE pairing ready to play](assets/screenshots/games.png)



## License

Licensed under the [MIT License](LICENSE). Original work Copyright (c) 2026
David Vanderburgh; SPIKE 2 VPX modifications and additions Copyright (c) 2026
Adam Bergh.
