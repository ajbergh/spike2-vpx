# SPIKE 2 VPX command line and development

## Run from a source checkout

Install x64 Python with Tcl/Tk. From the repository root, install the Windows
dependencies and start the app.

```powershell
python -m pip install -r requirements-windows.txt
python Spike2Vpx.pyw
```

Follow the [setup instructions](User-Guide.md#set-up) before playing a table.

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
Enter the version you intend to build. The workflow runs the tests, compiles the
installer, and smoke-tests it by installing it on a Windows runner and
loading the installed application with its bundled Python. Download the
versioned x64 installer and its SHA-256 file from the workflow run's
**Artifacts** section.

Pushing a version tag uses that version for the installer and
attaches the tested installer and checksum to a draft GitHub Release.
The installer is currently unsigned. Review the draft and its assets in
**Releases**. For `v0.5.1`, use the [0.5.1 release notes](Release-Notes-0.5.1.md)
as the draft description before publishing.

### Build locally

Run `.\scripts\build-windows-installer.ps1 -AppVersion 0.5.1` with full x64
Python with Tcl/Tk, CMake, Visual C++, and Inno Setup 6.3 or later. Use
the version you intend to build. The build writes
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

## Bundled artwork

The app includes small PNG previews in [assets/backglasses](../assets/backglasses/).
To bundle a preview for a title, add a PNG named for its detected ID, such as
`godzilla_le.png`. Use artwork you can redistribute. If a player has selected
custom artwork, it takes priority. If a matching backglass has no usable image,
the app uses the bundled title preview or `default.png`.
