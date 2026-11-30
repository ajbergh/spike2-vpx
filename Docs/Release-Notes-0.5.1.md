# SPIKE 2 VPX 0.5.1 release notes

## New table support

- **The Mandalorian LE.** The bundled map targets the `mando_le` SD-card image
  and the table by marty02 and JP Salas. The map author used Stern code
  `1.45.0` and table script v4.0. VPUniverse labels the download 3.0.
  [Table download](https://vpuniverse.com/files/file/16087-the-mandalorian/)
  · [Setup and gameplay notes](User-Guide.md#prepare-the-mandalorian-le)

## Playing and launching games

- Choose VPX 10.8 or 10.9 BGFX in **Setup**. VPX 10.9 BGFX build 7092 or newer
  supports automatic Native Stern LCD setup and OpenXR playback.
  [BGFX setup](User-Guide.md#download-vpx-109-bgfx-for-windows-x64)
- Configure cabinet light strips through the **DOF** tab.
  [DOF setup](User-Guide.md#cabinet-light-strips-through-dof)
- Save extra VPX launch arguments in **Settings**. Newly exported batch files
  carry the arguments saved when you export them.
  [Launch arguments](User-Guide.md#vpx-launch-arguments)

## Fixes

- Corrected Foo Fighters Pro light and switch mappings for New York mode.
- Fixed Metallica Remastered's coffin lock and Black Knight Sword of Rage
  LE's second catapult lock.
- Kept the borderless region LCD above the VPX playfield and gave WSLg time
  to start its display and audio sockets before Setup reports them missing.

Reprepare Foo Fighters Pro, Metallica Remastered, and Black Knight Sword of
Rage LE from their original `.vpx` files to apply the table fixes.
