# SPIKE 2 VPX command line and development

## Run from a source checkout

Install x64 Python with Tcl/Tk. From the repository root, install the Windows
dependencies and start the app.

```powershell
python -m pip install -r requirements-windows.txt
python Spike2Vpx.pyw
```

Follow the [setup instructions](User-Guide.md#set-up) before playing a table.
The source checkout shows the version from `VERSION` in the app title.

## Launch from PowerShell

Run these commands from the repository root. Keep the prepared table and its
`PADSPIKE2.vbs` companion together.

```powershell
python tools/spike2_emu/vpx/padvpx.py patch "C:\Tables\Godzilla limited edition.vpx"
.\Play-Spike2Vpx.ps1 -Card "C:\Images\godzilla_le.sdcard.raw" -Table "C:\Tables\Godzilla limited edition (PAD).vpx"
```

The PowerShell launcher accepts a `-VpxExe` override. Use
`-NativeRuntime` with `-Card` to bench a staged Windows engine from a
source checkout. Pass `-PerfLog` to write a 1 Hz `.jsonl` performance log
beside the native runtime log (summarize it with
`python tools/native-engine/perf-report.py`), or `-SoftwareVideo` to force
software video decoding instead of GPU DXVA.
Use `-VpxArguments` to pass a single line of custom VPX arguments. Use
Windows command-line quoting inside the PowerShell string for arguments
that contain spaces. Batch scripts exported from the desktop player
capture the saved **VPX launch arguments** value at export time.
Pass `-Vr` for [VR play](User-Guide.md#play-in-vr). VPX 10.8 uses OpenGL
and OpenVR. If `-VpxExe` names DirectX 9, the launcher looks for the 10.8
OpenGL x64 executable beside it. VPX 10.9 uses BGFX and OpenXR.

## Track table and VPX player compatibility

Add `table.vpx_compatibility` to a bundled or imported map when there is
evidence for that exact table release. Use the existing table detection
markers and script version to identify the release. If two releases need
different maps, give them distinct `title` values and the same `game` value.
They can share wiring with `base_map` and declare compatibility independently.

```json
{
  "table": {
    "name": "Example table v2.0",
    "vpx_compatibility": {
      "10.8-dx9": {"status": "incompatible", "note": "This release requires a VPX 10.9 table feature."},
      "10.9-bgfx": {"status": "verified", "note": "Desktop smoke test on VPX 10.9.0.7122."}
    }
  }
}
```

With VR enabled, the app checks tables and records local results against
the player used for VR. On 10.8 that is OpenGL even when DirectX 9 is
selected for desktop play.

The player keys are `10.8-dx9`, `10.8-opengl`, and `10.9-bgfx`. Each
accepts `verified`, `incompatible`, or `untested`, with an optional `note`.
Omitting a key or the entire object means untested. Keep the exact build and
test scope with the evidence. Use `padvpx patch --vpx-exe <player>` to
apply the player check when preparing a table from the command line.

## Build a Windows installer

Use **Actions → Windows installer → Run workflow** to build an installer.
Leave the version field blank to build the version in the repository's
`VERSION` file, currently `0.8.5`. You can enter another version for a
specific build. The workflow builds the pinned Windows-native engine,
runs the tests, and smoke-tests the per-user installer. Download the x64
installer and SHA-256 file from the run's **Artifacts** section.
To include an in-place upgrade, enter an earlier native release tag in
**previous_native_tag**. The runner downloads the installer and checksum
from that release in this repository and checks the file before running it.

The same workflow builds the Linux release archive on Ubuntu 24.04 (see
[Build a Linux release](#build-a-linux-release)), and the run's
**Artifacts** section has it too.

Pushing a version tag uses the tag's version and attaches the installer,
the Linux archive and their checksums to a draft release. Pre-release tags such as `v0.8.5-beta`
create an unsigned prerelease draft with the matching release notes;
stable tags such as `v0.8.5` create a normal draft release.
[0.8.5 release notes](Release-Notes-0.8.5.md)

### Build locally

Build and stage the [pinned native engine](../tools/native-engine/README.md).
Then run the Windows installer builder with x64 Python including Tcl/Tk,
CMake, Visual C++, Clang with LLD, and Inno Setup 6.3 or later. The engine
build cross-compiles the ARM guest shim from this checkout using pinned,
public link-only libraries; it does not need game files.

```powershell
.\scripts\build-windows-installer.ps1 -NativeEngineDir C:\work\spike2-native
```

The build reads `VERSION` by default. `-AppVersion` sets the version for
the installer and its bundled app. It writes the unsigned installer and
its SHA-256 sidecar under `installer\Output`. The installer bundles the
engine, the Python tools and runtime, and the LCD plugin.

The Windows installer build compiles the plugin with SDK headers pinned to
the supported VPX build. [VPX plugin headers](https://github.com/vpinball/vpinball/tree/0001745d2/plugins/plugins)

### Qualify an in-place native upgrade

In a disposable Windows profile with permission to subscribe to WMI
process-start events, run the installer smoke test with two verified native
packages. Keep each build under a different filename.

```powershell
.\installer\Test-NativeInstaller.ps1 -Installer C:\work\SPIKE2-VPX-Setup-0.8.5-x64.exe `
    -Version 0.8.5 -PreviousInstaller C:\work\SPIKE2-VPX-Setup-0.8.4-x64.exe
```

The test installs and repairs the previous version, updates it in place,
checks the selected install directory and saved data, then uninstalls the
new version. The files checked across repair and upgrade include the game
library, a prepared-table fixture, cabinet and VPX preferences, and native
saves. Run with just `-Installer` and `-Version` for the single-package test.

## Build a Linux release

The Linux release is `SPIKE2-VPX-<version>-Linux-x64.tar.gz`, with a
`.sha256` file. It holds the committed tree and the VPX plugin prebuilt
against the plugin headers of VPX 10.9.0-7175 (`4fc7801e7`, see
`plugins/spike2/fetch-sdk.sh --print-pinned`). It fits every VPX build with
the same headers; `fetch-sdk.sh --list-known` lists the builds checked to
have them. Players unpack it and follow
[Linux.md](Linux.md). The rig's own binaries aren't prebuilt: the rig
builds them on the player's machine on the first run, because the guest
libraries link against the libc of the player's card image.

To build and check one on Linux (needs git, cmake, g++ and curl):

```sh
scripts/build-linux-release.sh            # VERSION, into dist/
scripts/test-linux-release.sh dist/SPIKE2-VPX-0.8.5-Linux-x64.tar.gz
```

The archive is built from the commit, so uncommitted changes aren't in it.
The test checks the checksum and contents and the plugin's exports and
libraries. It then installs the plugin with the archive's own `install.sh`
into a stand-in VPX folder, with no compiler on `PATH`, and runs the Linux
tests from the unpacked tree. It only writes to a temporary folder.

The plugin headers are downloaded from the vpinball repository and checked
against the SHA-256 values in `fetch-sdk.sh`. When a new VPX build comes
out:

- **Same headers** (`fetch-sdk.sh --for <commit> /tmp/sdk` then
  `fetch-sdk.sh --matches /tmp/sdk/plugins/plugins`): add it to
  `KNOWN_COMMITS`. The Linux build job's `fetch-sdk.sh --check-known` step
  checks every listed build on each run.
- **Changed headers:** move `PINNED_COMMIT` and the hashes to the new build,
  start a new `KNOWN_COMMITS` list with it, and test the plugin in that
  build of VPX. Older VPX builds then get the plugin built by `install.sh`.

## Native save durability

The guest shim stores each game's 64 KiB EEPROM in its persistent upper layer.
A commit writes a temporary generation, checks the complete write, flushes it,
rotates the current image to `.prev`, and promotes the temporary file. If the
rotation fails (for example, antivirus holds `.prev` open), the new generation
is still promoted and only the older one is lost. Startup prefers a complete
current image, then a complete `.prev`. If neither is complete, it keeps the
title's own incomplete image (the missing tail reads as zeros) and never
replaces it with the shared `nvram.bin`, which can belong to another title. It
seeds from `nvram.bin` only when the title has no image at all. The pinned
Windows engine maps guest `fsync`/`fdatasync` to `FlushFileBuffers` and makes
renames write-through.

Commits are coalesced so the game's i2c thread does not wait on a disk flush
for every page it writes. The first EEPROM write after a quiet period commits
at once. Writes that follow within 200 ms are folded into one commit once the
window has passed. The shim checks for a pending commit on every i2c
transaction and in its `usleep` interposer, and a clean guest `exit` forces one.
A failed commit is retried after a second. The engine is ended by killing its
process, so writes from the last ~200 ms before a kill can be lost.
Failures are logged; set `PAD_NV_TRACE=1` in the launch environment to log every
successful EEPROM generation (the default logs the first and each hundredth).
`runrec` recordings capture and restore `nvram-<game>.bin.prev` with the current
image, so a replay cannot boot from a stale previous generation.

The pinned engine does not expose a cooperative guest save request or
acknowledgement. Shutdown logging records when teardown begins and ends, but
cannot flush state a game has kept only in memory or provide a saving indicator
based on a guest acknowledgement. Validate high scores, audits, and other
game-specific stores with a reproducible title/card before claiming their
end-to-end persistence is fixed; file-based stores under `/data/nv/<game>` are
separate from the EEPROM.

## Run tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

To run the DOF discovery, migration, ownership, and Expression Lighting suites
directly:

```powershell
python -m pytest tests/test_dof_migration.py tests/test_dof_config.py tests/test_dof_delivery.py tests/test_native_dof_overlay.py tests/test_vpx_cabinet.py
```

When a local VPX 10.9 BGFX x64 installation (build 7092+) is present at
`D:\VPX 10.9\plugins\dof\dof64.dll`, the suite also exercises live `libdof`
initialization against a virtual `NullOutputController` without touching
physical hardware. See [DOF-Migration-Guide.md](DOF-Migration-Guide.md) for
upstream build verification and physical PinCab qualification notes.

On Linux, the tests for the native VPX plugin's Python side run without
pytest:

```sh
python3 -m unittest tests.test_cfbwrite tests.test_linux_engine tests.test_padsidecar_linux tests.test_padvpx_prepare tests.test_dof_linux tests.test_sbin_path_linux
```

`tests/test_dof_linux.py` also drives the real `libdof.so` against a virtual
`NullOutputController` when it finds a VPX 10.9 Linux build under `~/VPX/`.
Set `PAD_TEST_LIBDOF` to the library's path to use another build. Without one,
those tests are skipped.

## Monitor coil and switch activity in the previous WSL release

Run Coilspy inside `SPIKE2-VPX` while a game is running. From PowerShell, use
the WSL path to your checkout.

```powershell
wsl -d SPIKE2-VPX -e python3 /mnt/c/path/to/spike2-vpx/tools/spike2_emu/coilspy.py
```

Use `--shaker` or `--coil TEXT` to filter coil events, `--csv events.csv` to
record output, and `--dump DIR` to choose a run's `dump` folder explicitly.
Coilspy reports switch changes it observes and marks events from the same
poll, where their order is unknown.

## Bundled artwork

The app includes small PNG previews in [assets/backglasses](../assets/backglasses/).
To bundle a preview for a title, add a PNG named for its detected ID, such as
`godzilla_le.png`. Use artwork you can redistribute. If a player has selected
custom artwork, it takes priority. If a matching backglass has no usable image,
the app uses the bundled title preview or `default.png`.
