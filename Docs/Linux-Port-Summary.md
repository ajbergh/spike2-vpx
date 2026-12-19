# The native Linux port: what changed from the Windows version

This is an architectural note about the original Linux port and its Windows
UnSpike counterpart. The current Windows 0.9.0-beta2 also supports VPMU on
VPX 10.9; see the [user guide](User-Guide.md#play-a-spike-2-game-with-vpmu-on-windows).
The Linux route still runs the game in the emulator rig (`qemu-user`,
`tools/spike2_emu`) and connects it to Linux VPX 10.9 through a small VPX
plugin. The routes share session code (`native_session.py`), the controller
(`padcontroller.Bridge`), table maps and the patcher. The Windows UnSpike
route was unchanged by the Linux port; Linux-specific process and plugin
behavior is selected on Linux.

The setup steps are in [Linux.md](Linux.md).

## 1. The emulator runs natively on Linux

The emulator rig already ran on Linux, inside WSL in earlier releases.
These are the changes it needed on a regular desktop distribution:

- **Fedora's cross compiler** (`tools/spike2_emu/xcc/`, `padpath.sh`): Fedora
  names its ARM compiler differently from Debian and Ubuntu. `xcc/` provides
  the names the build scripts expect, and is only used when the Debian
  compiler is missing.
- **Debian's `debugfs`** (`padpath.sh`, `parts.py`): it is in `/usr/sbin`,
  which isn't on a normal user's `PATH` on Debian, so the rig adds the sbin
  folders to its own.
- **NVIDIA graphics** (`padglhost.c`): the game's renderer chose a display
  format NVIDIA rejects. It fell back to slow software rendering; now it uses
  the GPU.
- **Service keys** (`padglhost.c`): they're on 7, 8, 9 and 0 like VPX,
  keypad + and − work, and volume up works on non-US keyboards. Enter is
  still Service Select too, so the game window works as before on Windows.
- **A crash bug** (`glbridge.c`): an error message overflowed its buffer.
  This fix helps Windows users too.

## 2. A VPX 10.9 plugin and the sidecar

- **The plugin** (`plugins/spike2/`, C++) answers the table's
  `CreateObject("Spike2Vpx.Controller")` inside VPX. On Windows, the
  launcher's COM server answers that call instead.
- **The sidecar** (`tools/spike2_emu/vpx/padsidecar.py`) is a small Python
  process the plugin starts with each table. It uses the same `Bridge` the
  Windows COM server uses, so the table maps, switch handling, lamp and coil
  decoding, and game start and stop are shared code. The plugin forwards
  each controller call to it over a private connection.
- **Linux launching** (`linux-engine/s2v-engine`, `native_posix.py`): the Windows UnSpike launcher
  starts the game through `native_session.NativeLaunch` and the UnSpike
  engine, and the controller reads the files the game's shim writes. On
  Linux, `s2v-engine` answers UnSpike's command line by running the rig
  (`watch.sh`, qemu-user) and linking the rig's files into the session.
  `native_posix.py` does the session's process and file handling without
  Windows handles. The game window no longer takes the focus, because VPX
  pauses whenever it loses focus.
- **The batched calls** (`PadBatchVersion`, `PadSwitchBatch`,
  `PadGetSwitches`, `PadFrameLamps`, `PadLampFrame`) are supported too. The
  only difference from Windows is that mechanism positions are read with
  `GetMech` instead of travelling in the lamp frame, because VPX's plugin
  arrays hold one fixed type.

## 3. The Stern LCD inside VPX

- The plugin offers the game's LCD to VPX as a 640×360 display, and VPX's
  own Nixie plugin draws it in the ScoreView.
- Frames pass from the game to the plugin through shared memory
  (`/dev/shm`) at up to 60 fps.
- The game's own window stays off the desktop. This also stopped it
  dropping to 1 fps while the monitor slept.
  `[Plugin.Spike2] ShowGameWindow = 1` brings it back.

On Windows, the separate `spike2lcd` plugin does the LCD job; on Linux it's
part of the same plugin.

## 4. Patching and preparing tables without Windows

- **`cfbwrite.py`** writes the `.vpx` file format in pure Python. Windows
  uses the Windows API through pywin32 for this.
- **`padvpx prepare`** does once what the Windows launcher does before every
  launch:
  - moves a table made for the old controller name to the current one;
  - hides the table's own score display;
  - puts `PADSPIKE2.vbs` next to tables that load it.

  On Linux, `padvpx patch` runs it automatically.
- **`PADSPIKE2.vbs`**: Linux VPX runs table scripts through Wine's VBScript
  engine, which keeps an error set after a subroutine returns. The script now
  clears it, which also fixes a latent bug on Windows.

## 5. Install, documentation and tests

- **The Linux release** is `SPIKE2-VPX-<version>-Linux-x64.tar.gz`: the
  tree plus the VPX plugin prebuilt against VPX's plugin headers. It fits
  every VPX build with the same headers (10.9.0-7175 and 7267 so far).
  `scripts/build-linux-release.sh` makes it and
  `scripts/test-linux-release.sh` smoke tests it.
- **CI:** the release workflow builds and smoke tests the archive on
  Ubuntu 24.04 beside the Windows installer, and a release tag's draft gets
  both. The Linux runtime test job also runs the port's tests and compiles
  the ARM guest libraries.
- **`plugins/spike2/install.sh`** uses the prebuilt plugin when your VPX
  build has the same plugin headers, or builds the plugin against your
  build's headers, downloaded from GitHub. It links the plugin
  into VPX's plugins folder and enables it in `VPinballX.ini`.
- **`Docs/Linux.md`** is the setup guide, linked from the README.
- **Tests:** `tests/test_cfbwrite.py`, `tests/test_linux_engine.py`,
  `tests/test_padsidecar_linux.py`, `tests/test_padvpx_prepare.py`,
  `tests/test_dof_linux.py` and `tests/test_sbin_path_linux.py` cover the
  table writer, the Linux engine and session handling, the
  plugin-to-sidecar protocol, the prepare step, DOF and the Debian `PATH`.
  They run with plain `python3 -m unittest`.

## Tested on Linux

Fedora 44, NVIDIA, VPX `10.9.0-7175-4fc7801e7` (BGFX on Vulkan), on SPIKE 2
VPX 0.8.2:

| Table | Card | Result |
|---|---|---|
| Godzilla LE (PAD) | godzilla_le 1.16 | Played |
| JP's Deadpool 7.0.1 | deadpool_pro 1.16 | Played; lights and LCD confirmed |
| GOTG 2.1.1 | guardians_le 1.15 | Played |
| Batman 66 1.1.0 | batman 1.14 | Played |
| Iron Maiden (VPW) 1.0.12 | iron_maiden_le 1.18 | Played |
| JAWS 50th Anniversary | jaws_le 1.02 | Played |

## Still missing compared to Windows

- **The backbox GI bulbs on a B2S backglass.** Linux VPX crashes when a
  table passes an object to a plugin, so `PadB2S` isn't supported. None of
  the three tested tables has these bulbs.
- **DOF on real hardware.** DOF runs through VPX's Linux `libdof.so`, but it
  has only been tested against libdof's virtual `NullOutputController`.
- **A second display**, such as Metallica's topper.
- **The 800×480 cabinets** (Home Edition, 60th Anniversary, The Pin) are
  untested.
- **The Windows app itself.** The Linux route is command-line only: no
  Setup window, card import screen or front-end exports.

## A VPX issue to know about

When the ScoreView is embedded over the playfield, a table that turns on
screen-space reflections gets the playfield's ambient-occlusion shadows drawn
over the LCD. This is a known VPX issue, noted in its source
(`RenderView.cpp`, at the `ClearEmbeddedAncillaryWindow` calls). To avoid it,
place the ScoreView where it doesn't cover the playfield, or set
`SSRefl = 0` or `DynamicAO = 0` under `[Player]` in that table's `.ini`.
