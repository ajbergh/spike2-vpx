# SPIKE 2 VPX 0.5.1 release notes

0.5.1 brings the VPX 10.9 BGFX and cabinet lighting features from the 0.5.0
beta into the stable release. It also adds The Mandalorian LE, custom VPX
launch arguments, and fixes for table mechanics, LCD placement, and WSLg setup.

## The Mandalorian LE

The bundled map pairs Stern's `mando_le` SD-card image with the community VPX
table by marty02 and JP Salas. The map author used Stern code `1.45.0` and
table script v4.0. VPUniverse labels its download 3.0. Import your LE image,
then use **Choose table…** on the original `The Mandalorian.vpx` to prepare
your copy. The VPX upper playfield stays stationary. The map reports its
up and down switches from the Stern motor outputs.
[Table download](https://vpuniverse.com/files/file/16087-the-mandalorian/)
· [Setup and gameplay notes](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#prepare-the-mandalorian-le)

## VPX, cabinet, and front-end features

- **VPX 10.9 BGFX and Native Stern LCD.** Use **VPX version** in **Setup** to
  select an installed player. For BGFX build `10.9.0.7092` or newer, Setup
  installs the bundled Stern LCD plugin. BGFX uses OpenXR for VR. VPX 10.8
  remains supported, including OpenGL for its existing VR mode.
  [BGFX downloads](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#download-vpx-109-bgfx-for-windows-x64)
  · [VR setup](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#play-in-vr)
- **DOF cabinet light strips.** Set the first DOF event number and the number
  of parts per side in the **DOF** tab, then copy the generated mappings into
  the DOF Config Tool. The strips follow a game's Expression Lighting blades
  or its speaker lights when blade data is unavailable.
  [DOF setup](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#cabinet-light-strips-through-dof)
- **Custom VPX launch arguments.** Save options for all games in **Settings**.
  Each new `.bat` or `.cmd` export captures the arguments saved at export
  time. Re-export your front-end scripts after changing those arguments.
  [Launch arguments](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#vpx-launch-arguments)
- **User guide and screenshots.** The README is now a quick start. The user
  guide covers setup, table preparation, cabinet displays, VR, and front-end
  exports with refreshed screenshots.
  [User guide](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md)

## Fixes

- **Foo Fighters Pro.** Corrected the light map and the Left Crossover Exit
  and Center Loop switches for New York mode.
- **Metallica Remastered.** Report the magnet's grab status so the game can
  complete the coffin lock sequence.
- **Black Knight: Sword of Rage LE.** Count the balls at the upper-playfield
  lock so one ball registers as one lock and the second catapult lock can
  start.
- **Cabinet LCD.** Keep a borderless region LCD above the VPX playfield when
  both windows are set to stay on top.
- **WSLg setup.** Wait up to 15 seconds for WSLg display and audio sockets after
  a cold start. If setup still fails, it identifies which socket is missing.

## Upgrading

- Use the x64 Windows installer and its SHA-256 file from the release assets.
- Reprepare **Foo Fighters Pro**, **Metallica Remastered**, and **Black Knight:
  Sword of Rage LE** from their original `.vpx` files to apply the fixes.
  Reprepare **The Mandalorian LE** if you used an earlier copy of the community
  map. Re-export any launch scripts that still point to a previous prepared
  table.
- Set up the DOF event mappings for each game whose cabinet strips you use.
  The previous cabinet lighting assignments used a different format.
  [Cabinet light strip setup](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#cabinet-light-strips-through-dof)

## Contributors

- Adam Bergh ([@ajbergh](https://github.com/ajbergh)) added VPX 10.9 BGFX,
  the native Stern LCD plugin, and DOF cabinet lighting.
  [PR #10](https://github.com/ajbergh/spike2-vpx/pull/10)
- [@panterro](https://github.com/panterro) corrected the Foo Fighters Pro
  lights and switches for New York mode.
  [PR #11](https://github.com/ajbergh/spike2-vpx/pull/11)
- Tony Zito ([@tonyrobots](https://github.com/tonyrobots)) fixed the WSLg
  startup check.
  [PR #12](https://github.com/ajbergh/spike2-vpx/pull/12)
- [@wickcreativeAdmin](https://github.com/wickcreativeAdmin) fixed both ball
  locks and the borderless region LCD's stacking order.
  [PR #14](https://github.com/ajbergh/spike2-vpx/pull/14)

The SPIKE 2 emulation foundation comes from David Vanderburgh's
[Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor).
