# SPIKE 2 VPX on Linux (native VPX 10.9)

[Linux x64 archive and checksum for 0.9.0-beta2](Release-Notes-0.9.0-beta2.md#downloads).
The VPX 10.8 OpenGL VR instructions apply only to Windows.

This guide runs SPIKE 2 games in the Linux build of Visual Pinball X 10.9,
without Windows or WSL. It is a command-line setup: the Windows app, its
installer and its Setup window are not used.

Tested on Fedora 44 (x86-64, NVIDIA proprietary driver, Wayland with
XWayland) with VPX `10.9.0-7175-4fc7801e7` (BGFX) and three titles:
Godzilla LE, Deadpool Pro on JP's Deadpool 7.0.1, and Guardians of the Galaxy
LE on GOTG 2.1.1. Debian, Ubuntu and Fedora Atomic (such as Bazzite) have
their own package steps below, which haven't been tested yet.

**Check your glibc first.** VPX's Linux build needs a recent one: VPX
`10.9.0-7175` needs glibc 2.43. `ldd --version` shows yours. If it's older,
that VPX build doesn't start at all, whatever else is installed. Use a newer
distribution release or a VPX built for yours.

## How it fits together

- **The VPX plugin** (`plugins/spike2`) answers the table's
  `CreateObject("Spike2Vpx.Controller")`. On Windows that call reaches the
  app's COM server instead.
- **The sidecar** (`tools/spike2_emu/vpx/padsidecar.py`) is started by the
  plugin when a table starts. It runs the same controller code as Windows
  (`padcontroller.Bridge`): the table maps, switch delivery, coil and lamp
  decoding, and starting and stopping the game.
- **The game** runs in the emulator on this machine (qemu-user, the rig in
  `tools/spike2_emu`). On Windows, the UnSpike path uses the native engine. On
  Linux, `tools/spike2_emu/linux-engine/s2v-engine` takes UnSpike's command
  line and runs the rig, so the session code (`native_session.py`) is the
  same on both. Its window stays hidden. Each LCD frame goes to the plugin
  through `/dev/shm`, and the plugin gives it to VPX as a display.
- **The LCD in VPX** is drawn by VPX's own Nixie plugin, in the **ScoreView**.

## 1. Install the packages

Fedora:

```sh
sudo dnf install qemu-user-static-arm gcc-arm-linux-gnu gcc gcc-c++ make cmake \
    e2fsprogs fuse3 ffmpeg-free python3-olefile python3-pycryptodomex git
```

- `qemu-user-static-arm` registers the 32-bit ARM interpreter. Check that
  `/proc/sys/fs/binfmt_misc/qemu-arm` exists and shows `flags: F`; if it
  doesn't, run `sudo systemctl restart systemd-binfmt.service`.
- Fedora names its cross compiler `arm-linux-gnu-gcc`. `tools/spike2_emu/xcc`
  provides the Debian names the build scripts call. `padpath.sh` adds it to
  `PATH` only when the Debian compiler is missing.

Debian and Ubuntu (untested):

```sh
sudo apt install qemu-user-static gcc-arm-linux-gnueabihf libc6-dev-armhf-cross \
    gcc g++ make cmake e2fsprogs fuse3 fuse2fs ffmpeg python3-olefile \
    python3-pycryptodome git
```

- On releases where apt says `qemu-user-static` has no installation
  candidate (Ubuntu 26.04, for example), install `qemu-user-binfmt` instead.
  The rig's build prints the right name for your release if it's missing.
- Check the ARM interpreter as for Fedora:
  `/proc/sys/fs/binfmt_misc/qemu-arm` must exist and show `flags: F`.
- `debugfs` is in `/usr/sbin`, which isn't on a normal user's `PATH` on
  Debian. The rig adds `/usr/sbin` and `/sbin` to its own `PATH`, so you
  don't need to change yours.

Fedora Atomic, such as Bazzite or Silverblue (untested): layer the Fedora
packages with `rpm-ostree install` (leave out any already on the image), then
reboot.

To check the emulator's requirements, run
`bash tools/spike2_emu/setupcheck.sh`. Each line shows `1` for a requirement
that is met. `busybox=0` doesn't prevent play.

## 2. Install the plugin into VPX

The plugin must be built against the same plugin headers (VPX's plugin API)
as the VPX it goes into, because that API can change between VPX builds.
Most builds don't change it. `install.sh` reads the VPX build's commit from
its folder name (`4fc7801e7` in
`VPinballX_BGFX-10.9.0-7175-4fc7801e7-linux-x64-Release`) and picks the
plugin that fits.

**From a release:** download `SPIKE2-VPX-<version>-Linux-x64.tar.gz` and its
`.sha256` from the
[releases page](https://github.com/ajbergh/spike2-vpx/releases), check and
unpack it, and install the plugin:

```sh
sha256sum --check SPIKE2-VPX-<version>-Linux-x64.tar.gz.sha256
tar -xzf SPIKE2-VPX-<version>-Linux-x64.tar.gz -C ~
cd ~/spike2-vpx-<version>/plugins/spike2
./install.sh ~/VPX/VPinballX_BGFX-10.9.0-7175-4fc7801e7-linux-x64-Release
```

The release has the plugin prebuilt:

- **VPX 10.9.0-7175 and 10.9.0-7267** are known to fit it, so nothing is
  downloaded or compiled. `plugins/spike2/fetch-sdk.sh --list-known` lists
  these builds.
- **For another VPX build,** `install.sh` downloads that build's plugin
  headers from GitHub. If they're the same, it uses the prebuilt plugin.
  If not, it builds the plugin against them, which needs cmake and g++.

**From a source checkout,** the same command builds the plugin (cmake and
g++), with the headers downloaded as above.

**Without network access** for a VPX build that isn't known, give a clone
of the VPX source to take the headers from:

```sh
git clone https://github.com/vpinball/vpinball ~/src/vpinball
./install.sh ~/VPX/VPinballX_BGFX-10.9.0-<build>-<commit>-linux-x64-Release ~/src/vpinball
```

`install.sh` does three things:

- Uses the prebuilt plugin when it fits, or builds the plugin.
- Links the plugin folder into the VPX folder's `plugins/spike2`.
- Sets `[Plugin.Spike2] Enable = 1` in
  `~/.local/share/VPinballX/10.9/VPinballX.ini`. Set `VPX_INI` to use a
  different file. The first time it changes the ini, it saves the old one as
  `VPinballX.ini.before-spike2`.

Run VPX once before installing, so the ini exists. Run `install.sh` again
whenever you update VPX. The rest of this guide's commands run from the
unpacked release folder or the checkout in the same way.

## 3. Tell it where your card images are

Bring your own Stern SPIKE 2 SD-card images (`.raw`). Point the kit at the
folder that holds them, or name a single image for a title:

```sh
cd spike2-vpx/tools/spike2_emu/vpx
python3 padvpx.py library /mnt/nas/VPX            # every image in the folder
python3 padvpx.py card godzilla_le ~/cards/godzilla_le-1_16_0.Release.8G.sdcard.raw
```

Settings go to `~/Spike2Vpx/vpx.json`. On its first start, a title copies its
card into `~/cardcache`, about 8 GB per title. The card can also be read from
a network share. The first start of a title takes longer than later ones.

## 4. Patch a table

```sh
python3 padvpx.py tables                           # the tables the kit knows
python3 padvpx.py patch ~/Downloads/GOTG_2.1.1.vpx --out ~/VPX/tables
```

[Supported Tables](Supported-Tables.md) lists the table versions for each
title. On Linux, `patch` also prepares the patched table for VPX, the way the
Windows app does before every launch:

- It moves a table made for the old `PAD.Controller` to `Spike2Vpx.Controller`.
- It hides the table's own score display, because the Stern LCD replaces it.
- It puts `PADSPIKE2.vbs` next to a table that loads it.

To prepare a table that was patched earlier, run
`python3 padvpx.py prepare <table.vpx>`. A second run changes nothing.

## 5. Play

Open the patched table in VPX:

```sh
~/VPX/VPinballX_BGFX-10.9.0-7175-4fc7801e7-linux-x64-Release/VPinballX_BGFX -play ~/VPX/tables/"GOTG_2.1.1 (PAD).vpx"
```

- The game boots in about 20 seconds once its card is cached, and in a
  minute or more on its first start. The playfield stays dark until the
  game is up.
- **Keys** are VPX's. Enter is the plunger, F12 opens VPX's menu, and Esc
  closes the table. The SPIKE 2 service buttons are 7, 8, 9 and 0 (Back,
  Minus, Plus, Select).
- **The LCD** is shown in VPX's ScoreView by the Nixie plugin. The LCD is
  16:9, so a ScoreView of another shape gets black bars. Set the ScoreView's
  size and position in VPX (F12 → Settings → Display → ScoreView Display) or
  in the table's own `.ini` next to the `.vpx`:

  ```ini
  [ScoreView]
  ScoreViewWndX = 2211
  ScoreViewWidth = 853
  ScoreViewHeight = 480
  ```

  The position and size are in VPX's window units, not screen pixels, when
  the display is scaled.
- **VPX pauses the table, and the game with it, whenever its window loses
  focus.** Click back into VPX to resume.

## Plugin settings

These go in `VPinballX.ini`, under `[Plugin.Spike2]`:

| Setting | Default | |
|---|---|---|
| `Enable` | `0` | `1` loads the plugin (`install.sh` sets it). |
| `RigFolder` | found from the plugin's own location | The `spike2-vpx` checkout to run, if the plugin isn't inside one. `SPIKE2_VPX_RIG` does the same. |
| `Python` | `python3` | The Python that runs the sidecar. |
| `ShowGameWindow` | `0` | `1` puts the game's own LCD window on the desktop as well. |

## Logs

- `~/Spike2Vpx/logs/play/controller.log`: the controller, each run's start and stop, and the table's calls.
- `~/Spike2Vpx/logs/play/padvpx-<title>.log`: the game's own run.
- `~/.local/share/VPinballX/10.9/vpinball.log`: VPX. The plugin's lines start with `Spike2:`.
- `bash tools/spike2_emu/alive.sh` lists any game processes still running.

## DOF

The controller hosts DOF itself through the `libdof.so` that VPX 10.9's Linux
builds ship in `plugins/dof/`, as the Windows app does with `dof64.dll`. The
table's own DOF calls go to it, and so do the coils and lamps the game sets, by
the table map's DOF numbers. VPX's own DOF plugin only drives controllers that
register with it, and the SPIKE 2 plugin doesn't, so the two never open the
same device. `[Plugin.DOF]` can stay on or off.

> **Tested with a virtual cabinet only.** The code path was checked against
> libdof's `NullOutputController` and its `ArtNet` output sent to
> 127.0.0.1, with no real hardware. If you have a cabinet, please report what
> works and what doesn't.

1. Put your DOF configuration in VPX's preferences folder,
   `~/.local/share/VPinballX/10.9/directoutputconfig/`, or in the folder that
   `[Plugin.DOF]`'s `DOFPath` names. The files are the same as on Windows:
   `GlobalConfig_B2SServer.xml`, `Cabinet.xml` and the
   `directoutputconfig<n>.ini` files from the DOF Config Tool. Paths inside
   `GlobalConfig_B2SServer.xml` must be Linux paths.
2. Let your user open the devices. Serial devices (such as a Teensy or a
   WS2811 controller) need the `dialout` group:
   `sudo usermod -aG dialout $USER`, then log in again. USB HID devices need
   a udev rule for their vendor ID (shown by `lsusb`). For an LedWiz, for
   example, put this in `/etc/udev/rules.d/70-dof.rules`:

   ```
   SUBSYSTEM=="hidraw", ATTRS{idVendor}=="fafa", MODE="0660", TAG+="uaccess"
   ```

   Then run `sudo udevadm control --reload` and plug the device in again.
3. Play. `controller.log` shows `DOF for <rom>: up (VPX 10.9 libdof (...))`
   or the reason it's off.

For libdof's own log, start VPX with `PAD_LIBDOF_LOG=/path/to/libdof.log`.
Add `PAD_LIBDOF_DEBUG=1` for its debug lines.

Things to know when you test:

- **The ROM name DOF uses** is the one the table gives B2S, which may not be
  the game's own name. Godzilla's is `godzilla`, not `godzilla_le`. libdof's
  log shows it (`romname=...`), and an `.ini` line with another name lights
  nothing.
- **Short pulses are stretched.** libdof holds every effect for at least
  `LedControlMinimumEffectDurationMs` (60 ms unless `GlobalConfig_B2SServer.xml`
  sets it). A quick flipper tap keeps its toy on for 60 ms. This is DOF's own
  behaviour, not a delay.
- **Latency** measured on a Fedora PC playing Godzilla, with the virtual
  ArtNet output: a flipper button reached the controller and its DOF event
  was queued in about 0.15 ms, and that event left libdof as an ArtNet packet
  0.4 ms later (0.9 ms at worst, over 41 output changes). The keypress's way
  into the controller (VPX and the table script) and the device's own USB or
  serial time come on top of that.
- **Prepared tables need DOF routing.** A table prepared before 0.8.2 routes
  its own `DOF` calls to VPX's B2S plugin, not here. Prepare it again.

On Windows, a SPIKE 2 launch stages a per-session copy of the DOF
configuration with the cabinet's SPIKE 2 bindings. On Linux the run starts
after the table has started DOF, so your configuration is used as it is.

## Not done on Linux yet

- **Backbox lights on a B2S backglass.** The table's `Controller.PadB2S` call
  isn't answered, because Linux VPX crashes when an object is passed to a
  plugin member. VPX logs one error at start, and titles whose map has
  backbox GI bulbs don't light them.
- **DOF** is untested on real cabinet hardware (see [DOF](#dof)).
- **A second display** (such as Metallica's topper) isn't passed to VPX.
- **The 800×480 cabinets** (Home Edition, 60th Anniversary, The Pin) are
  untested. The LCD frame is 640×360 (16:9).

## Troubleshooting

- **VPX says "no displays"** with SDL on Wayland, for example while the
  monitor is asleep. Start VPX with `SDL_VIDEODRIVER=x11`.
- **"Can't start the game"** when the table starts: the reason is in
  `controller.log`, and the game's own log is in
  `~/Spike2Vpx/logs/native`. The usual causes are a missing card (see step
  3) or a game left over from a crashed run (`alive.sh`, then
  `bash tools/spike2_emu/killgame.sh`).
- **The lights never change and the LCD shows "Guided Setup".** A fresh
  card waits at Stern's one-time setup screen. Walk it with the arrow keys
  (Up/Down move, Right selects, Left goes back) and choose Save & Exit. The
  settings stay in the card copy in `~/cardcache`.
- **Notes for table script authors.** Linux VPX runs VBScript through Wine's
  engine, which differs from Windows in two ways:
  - `Err` keeps its value when a Sub returns, so clear it after an
    `On Error Resume Next` block.
  - `Scripting.FileSystemObject` isn't available.
