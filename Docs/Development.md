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

The PowerShell launcher also accepts `-VpxExe` and `-Distro` overrides.
Use `-VpxArguments` to pass a single line of custom VPX arguments. Use
Windows command-line quoting inside the PowerShell string for arguments
that contain spaces. Batch scripts exported from the desktop player
capture the saved **VPX launch arguments** value at export time.
See [VR launch options](User-Guide.md#play-in-vr) for OpenVR and OpenXR.

## Build a Windows installer

Use **Actions → Windows installer → Run workflow** to build an installer.
Leave the version field blank to build the version in the repository's
`VERSION` file, currently `0.7.1`. You can enter another version for a
specific build. The workflow runs the tests, compiles the installer, and checks
that the executable, Setup wizard, Windows registration, and installed app
title all report the selected version. Download the x64 installer and its
SHA-256 file from the run's **Artifacts** section.

Pushing a version tag uses the tag's version and attaches the tested installer
and checksum to a draft GitHub release. Pre-release tags such as `v0.7.0-beta`
produce a draft marked as a prerelease. Stable tags such as `v0.7.1` produce
a normal draft release. The installer is currently unsigned. Review the draft
and its assets in **Releases** and use the matching
[0.7.1 release notes](Release-Notes-0.7.1.md) as the stable release description.

### Build locally

Run `.\scripts\build-windows-installer.ps1` with full x64 Python with Tcl/Tk,
CMake, Visual C++, and Inno Setup 6.3 or later. The build reads `VERSION` by
default. `-AppVersion` sets the version for both the installer and its bundled
app. The build writes
`installer\Output\SPIKE2-VPX-Setup.exe`. The installer bundles the tools and
Python. The first setup downloads the upstream runtime image and verifies
its pinned SHA-256.

The Windows installer build compiles the plugin with SDK headers pinned to
the supported VPX build. [VPX plugin headers](https://github.com/vpinball/vpinball/tree/0001745d2/plugins/plugins)

## Run tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Monitor coil and switch activity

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
