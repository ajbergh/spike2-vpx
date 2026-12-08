# SPIKE 2 VPX 0.8.2 development notes

## Playback and setup

- **Desktop and cabinet.** Use VPX 10.8 DirectX 9 or OpenGL x64, or VPX 10.9
  BGFX x64. The minimum VPX 10.9 build is 7092. Setup also recognizes the
  official 10.9 BGFX beta build 7267. [VPX setup and download instructions](User-Guide.md#choose-your-vpx-version)
- **VR.** Use VPX 10.9 BGFX x64, an active OpenXR runtime, and a prepared
  table with a Stern LCD flasher for the VR backbox. Exported launch scripts
  use the saved VR setting. [VR setup](User-Guide.md#play-in-vr)
- **Windows-native launch.** The Windows launcher and installer no longer
  include WSL runtime paths. Re-import your local cards and re-export older
  WSL-era front-end launch scripts. [Upgrade from a WSL release](User-Guide.md#windows-native-development-preview)

## Cabinet lighting and table fixes

- **Native DOF.** The application can use VPX 10.9's `libdof` for SPIKE 2
  sessions in either supported VPX version. SPIKE 2 starts the backend even
  when B2S is disabled. [Native DOF setup and migration](DOF-Migration-Guide.md)
- **Automatic Expression Lighting.** A recognized RGB source takes priority
  on mapped side strips. Speaker RGB drives both strips on games that use
  speakers in place of blades. With Native DOF, a game can use the mapped
  outputs without its own DOF Config Tool entry. The application creates any
  required row in its session copy. [Expression Lighting setup](User-Guide.md#expression-lighting)
- **Metallica Remastered.** Restored the VPX lamp mapping that preceded the
  table crash regression. The nine letter effects are routed separately to
  Native DOF's cabinet matrix. Launching an existing prepared table through
  SPIKE 2 VPX updates its affected lamp script. [Native cabinet rules](User-Guide.md#native-dof-cabinet-rules-during-spike-2-play)

## Install or upgrade

The development preview requires Windows 10 build 19044 or later (x64), a
supported VPX player, your own Stern SD-card image, and a compatible VPX table.
Before running an unsigned preview installer, compare its SHA-256 hash with
the accompanying checksum. Follow the upgrade instructions for your current
installation. [Windows-native development preview](User-Guide.md#windows-native-development-preview)
