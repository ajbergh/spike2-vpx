# SPIKE 2 VPX command line and development

This source is VPMU-only. Games run through the VPMU plugin in
VPX 10.9 BGFX x64 (build 7092+).

## Run from a source checkout

Install x64 Python 3.13 with Tcl/Tk. From the repository root, install the
Windows dependencies and start the app.

```powershell
python -m pip install -r requirements-windows.txt
python Spike2Vpx.pyw
```

The app needs `vpmu-rombuilder.exe` at the repository root to build and
identify ROM sets. [Build it](#build-and-track-vpmu) first, then follow the
[setup instructions](User-Guide.md#set-up).

## Launch from PowerShell

`Play-Spike2Vpx.ps1` plays a paired VPMU table.

```powershell
.\Play-Spike2Vpx.ps1 -Card "D:\VPinMAME\roms\<set>.zip" -Table "C:\Tables\<table>.vpx"
```

| Parameter | Meaning |
| --- | --- |
| `-Card` | The paired ROM set ZIP, or card image for an older pairing. Required. |
| `-Table` | The paired VPMU table. Required. |
| `-AppGame` | Game title recorded in an exported launch script. |
| `-Vr` | [Play in VR](User-Guide.md#play-in-vr). |
| `-VpxArguments` | One line of custom VPX arguments, using Windows command-line quoting. Without it, the saved arguments apply. |
| `-Python` | Python interpreter to use. Defaults to the bundled one, then `python.exe`. |

The player and settings come from the app's **Setup**. A ZIP card must match a
saved library pairing. The script calls `spike2_vpx/launch.py`.

## Build and track VPMU

The Windows installer builds `vpmu-rombuilder.exe` from `tools/vpmu`. For a
source checkout, run these commands at the repository root with CMake 3.25+
and Visual Studio C++ x64 installed. The first build fetches the pinned VPMU
source from GitHub during CMake configuration, so it needs network access. A
local VPMU checkout can replace the fetch with
`FETCHCONTENT_SOURCE_DIR_VPMU`.

```powershell
cmake -S tools/vpmu -B installer/build/vpmu -A x64
cmake --build installer/build/vpmu --config Release
cmake --install installer/build/vpmu --config Release --prefix installer/build/vpmu-stage
# The cabinet strip plugin, which tests/test_lights_plugin.py and a source checkout use.
Copy-Item installer/build/vpmu-stage/plugins . -Recurse -Force
Copy-Item installer/build/vpmu-stage/vpmu-rombuilder.exe . -Force
.\vpmu-rombuilder.exe --catalog | Select-String dpool_116h
python -m pytest tests/test_vpmu.py -q
```

CMake pins the VPMU source by commit. To exercise a sibling checkout add
`"-DFETCHCONTENT_SOURCE_DIR_VPMU=$pwd/../vpmu"` to the configure command and
use a separate build directory. The compatibility workflow builds both the pin
and upstream main weekly. To update the pin, review changes to the builder,
catalog, license notices, VPX scripts and plugin, revise `GIT_TAG`, and test
with a matching VPMU installation. The workflow never updates a pin.

The helper links upstream rombuild as a static library. Its `--catalog` output
contains tab-separated set and ROM records for SPIKE 2 playback. The build
command takes a `.sdcard.raw` path and an empty output folder. Python stages
the output, checks the ROM metadata and archive CRCs, and verifies the
requested set before publishing. Cache hits use source and destination file
metadata.

The official plugin download pin in `spike2_vpx/standalone.py` is independent
of the CMake source pin. `PLUGIN_FILES` in `spike2_vpx/standalone.py` lists the
runtime files a release puts in `plugins/vpmu`, including helper programs,
Python modules and the nested `mpf/` folder; names with a slash are subfolders.
`REQUIRED_PLUGIN_FILES` is the core subset every release must contain, so a
release ZIP from before a newer optional runtime file leaves that file alone.
`spike2_vpx/vpmu_install.py` rechecks the preview after staging, locks the
selected executable and checks for running VPX players. It journals full
destination paths and hashes under `standalone/backups` before publishing
files, keeps nested backup subfolders, and accepts older flat backup records
during restore. Restore uses the same player and profile allowlist and refuses
conflicting edits. Run
`python -m pytest tests/test_vpmu_install.py tests/test_standalone.py -q`
for synthetic update, interruption, restore and release metadata coverage.
Automatic installation is opt-in for one active player. Startup requires fresh
release metadata and compares every destination to the approved hashes before
applying changes. The stored hashes authorize local file states only. Release
integrity still comes from the verified ZIP.

### Installed VPMU library discovery

At startup (and after the player or VPMU plugin changes), `spike2_vpx/vpmu_library.py`
loads the selected player's `vpmu64.dll` with `ctypes` and calls its libpinmame
API: `PinmameSetConfig` (a zeroed config, no callbacks), `PinmameGetGames`,
`PinmameGetGameSourceFile` and `PinmameGetGameRoms`. Games the bundled catalog does
not know are added in memory to `platforms.data()` (platform from the driver source
file, title and version from the description) and, for SPIKE 2 sets, to
`vpmu.catalog()` with the ROM names, sizes and CRCs from `PinmameGetGameRoms`. Bundled
entries always win, and `catalogs/vpmu.json` remains the offline fallback.

The result is cached as `vpmu-library.json` in the app data folder, keyed by the
SHA-256 of the installed `vpmu64.dll`, so unchanged plugins need no repeated query.
Unknown games with a driver but no ROM list (new Barrels of Fun, Haggis Pinball,
Pinball Brothers or SPIKE 3 sets) are accepted only as `<set>.zip` with the stored,
unencrypted layout; VPMU itself checks the executable or pack at launch. Any DLL,
API or cache error falls back silently to the bundled catalog. Tests for this are in
`tests/test_vpmu_library.py`.

### Experimental SPIKE 3 build

This branch pins `tools/vpmu/CMakeLists.txt` to the
[ajbergh/vpmu](https://github.com/ajbergh/vpmu/tree/spike3-support) `spike3-support`
branch commit `2d74dba`. The helper exports its 21 experimental sets through
`--platforms`: each `spike3` catalog entry records the set's game executable path and
SHA-256 digest from `src/spike3/spike3_sets.inc`, plus its version. Rebuild the helper
and regenerate `catalogs/vpmu.json` as described above. `spike2_vpx/vpmu.py` validates
SPIKE 3 root ZIPs (one `games/<title>/game`, the AArch64 loader under `lib` or `lib64`,
stored/unencrypted, executable digest when known; unverified releases need the set's
filename). The catalog check tests these fields.

Build the Spike 3-enabled plugin locally from the pinned fork source:

```powershell
cmake -S <vpmu-spike3-checkout> -B build\vpmu-spike3 -G "Visual Studio 17 2022" -A x64 `
    -DBUILD_STATIC=OFF -DPINMAME_VPMU=ON -DPINMAME_SPIKE2=ON -DPINMAME_SPIKE3=ON `
    -DPINMAME_CGC=ON -DPINMAME_SPOOKY=ON -DPINMAME_PROC=ON -DPINMAME_FAST=ON -DPINMAME_PB=ON `
    -DSPIKE2_DYNARMIC_DIR=<dynarmic> -DCGC_DYNARMIC_DIR=<dynarmic>
cmake --build build\vpmu-spike3 --config Release --target vpmu_plugin --parallel 8
```

The fork routes Spike 3's netbridge WS2812 frames to PinMAME lamps for expression
lighting: speaker rings on manual callouts 1000-1119 and cabinet strips on 1500-1931.
`spike2_vpx/dof_overlay.py` maps those fixed ranges to `SPIKE3_LIGHTING` (72 RGB
pixels per side and 40 speaker pixels), so launch sessions drive Spike 3 strips without
parsing the game's AArch64 device tables.

The Release folder holds the runtime files to copy into the player's `plugins\vpmu`
folder (with the ANGLE `libEGL.dll`, `libGLESv2.dll` and `ANGLE-NOTICES.txt`). The
fork's `scripts/build-installer.ps1` can also package a local setup with Spike 3
enabled. Official VPMU releases do not include Spike 3, so this branch locks the
stock updater: `vpmu_install.LOCAL_SPIKE3_LOCK = True` makes **Install or repair
VPMU**, **Auto-install**, **Restore VPMU** (except recovery of an interrupted
`pending` backup), **Get VPX + plugins** and **Update VPMU in a copy** refuse before
any player write. The UI disables those controls and allows disabling an existing
auto-install policy; **Verify VPMU** stays read-only. Copy the locally built plugin
into the player manually to change VPMU on this branch.

### ROM import

New imports read `[Plugin.PinMAME] PinMAMEPath` from the VPX 10.9 settings and
publish to its `roms` subfolder. The app resolves the VPX settings file on each
attempt, including explicit `-Ini` or `-PrefPath` arguments, because the
private launch profile can hold stale paths. Test with a temporary profile and
check that an unset folder stops preparation before extraction. The
launch-only `[Plugin.VPMU]` override does not configure the import destination.

### VPX table files

VPX compound-file reading uses `spike2_vpx.vpxole.VpxOleFile` to traverse
directory entries and list nested storages iteratively, including tables with
very deep directory trees. It follows the defect checks of the pinned olefile
0.47; review that adapter when changing the olefile version. `vpx.py`,
`vpxfile.py` and `vpxole.py` derive from Pinball Asset Decryptor; keep that
attribution in [LEGAL.md](../LEGAL.md).

### Manual check

Use your own game software and a ready-made VPMU table in an isolated
installation. Import, pair and play, repeat to check ROM reuse, then check a
mismatched set, a renamed ZIP and an exported launcher.

## Review upstream changes and stage catalogs

Run `python tools/vpmu/sync.py --check` to compare the configured fork branch
(`ajbergh/vpmu` `refs/heads/spike3-support`) with the pin. A scheduled or
manually dispatched workflow performs this check alongside the compatibility
tests. A new revision requires review. Nothing is pushed or installed.

```powershell
python tools/vpmu/sync.py --stage .venv/review-next
```

The output must be a new directory. Add `--builder` with the current pinned
executable. Review `review.json`, the changes in the staged tools and catalogs,
and upstream licenses. For a changed VPMU revision, build the staged CMake
sources, update the reviewed pin in the checkout, then regenerate the machine
catalog with `platform_catalog.py`. Keep the previous snapshots until their
replacements have been checked.

## Refresh VPMU platform metadata

The helper exposes `--platforms` separately from `--catalog`. The former lists
the linked upstream machine tables for offline discovery. The latter remains
the SPIKE 2 playback contract. After building the pinned revision, run

```powershell
python tools/vpmu/platform_catalog.py vpmu-rombuilder.exe --check
```

When updating the CMake pin, rebuild the helper from that revision, run the
same command without `--check`, review `catalogs/vpmu.json`, and retest
platform filters and discovery. Review `sets.h` for any added platform or
Chicago Gaming machine declarations. Use `--upstream` for a nonpublishing check
of an unpinned helper.

## Windows community test ZIP

Build the ROM builder in Release mode and install it into a clean staging
directory with its notices. From a Windows x64 Python 3.13 environment with
`requirements-windows.txt` installed, run

```powershell
python tools/vpmu/portable.py --builder path/to/stage --output installer/Output/community.zip
```

The packager compares the linked machine catalog and starts a hidden test
window from a fresh extraction using the bundled interpreter. It emits a
separate SHA-256 file. This ZIP is for local testing. The launcher isolates app
data under `Profile`. VPX and cabinet settings are shared. Test those
separately before release.

## Build a Windows installer

Use **Actions → Windows installer → Run workflow** to build an installer. Leave
the version field blank to build the version in the repository's `VERSION`
file, currently `1.0.1`, or enter another version. The workflow runs the tests,
builds the installer and smoke-tests the per-user install. Download the x64
installer and SHA-256 file from the run's **Artifacts** section. To include an
in-place upgrade, enter an earlier native release tag in
**previous_native_tag**; the runner downloads that installer and checksum from
this repository and checks the file before running it.

Pushing a version tag uses the tag's version and attaches the installer and its
checksum to a draft release. Pre-release tags such as `v0.9.0-beta2` create an
unsigned prerelease draft with the matching release notes; stable tags such as
`v0.9.2` create a normal public-release draft. Do not push tags without
maintainer agreement.

### Build locally

Run the installer builder with full x64 Python including Tcl/Tk, CMake, Visual
C++ and Inno Setup 6.3 or later (6.x).

```powershell
.\scripts\build-windows-installer.ps1
```

`-Python`, `-InnoSetupPath` and `-AppVersion` override the defaults; the version
otherwise comes from `VERSION`. It writes the unsigned
`installer\Output\SPIKE2-VPX-Setup.exe` and its SHA-256 sidecar. The installer
bundles Python with the dependencies, the app modules, the VPMU ROM builder
with its notices, the cabinet strip plugin, the offline catalogs, artwork and `LICENSE`. It removes the
files of the UnSpike engine and table tools left by earlier releases.

### Qualify an in-place native upgrade

In a disposable Windows profile, run the installer smoke test with two verified
native packages. Keep each build under a different filename.

```powershell
.\installer\Test-NativeInstaller.ps1 -Installer C:\work\SPIKE2-VPX-Setup-<new>-x64.exe `
    -Version <new> -PreviousInstaller C:\work\SPIKE2-VPX-Setup-<old>-x64.exe
```

Run with just `-Installer` and `-Version` for the single-package test.

## Run tests

```powershell
python -m pip install -r requirements-dev.txt -r requirements-windows.txt
python -m pytest -q
```

Windows CI stages Python's Tcl/Tk files in runner temporary storage and checks
that a Tk window opens before running the UI tests. Pytest uses Python-level
output capture because its default file-descriptor capture can invalidate Tcl's
cached Windows standard handles and cause intermittent Tk initialization
failures ([CPython issue 161620](https://github.com/python/cpython/issues/161620)).
Output written directly to file descriptors is not captured by default.

See [DOF-Migration-Guide.md](DOF-Migration-Guide.md) for upstream DOF build
verification and physical cabinet qualification notes.

## Bundled artwork

The app includes small PNG previews in [assets/backglasses](../assets/backglasses/).
To bundle a preview for a title, add a PNG named for its detected ID, such as
`godzilla_le.png`. Use artwork you can redistribute. A player's custom artwork
takes priority. If a matching backglass has no usable image, the app uses the
bundled title preview or `default.png`.
