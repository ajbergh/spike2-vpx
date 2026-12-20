# SPIKE 2 VPX command line and development

## Build and track VPMU

The Windows installer builds vpmu-rombuilder.exe from tools/vpmu. For a
source checkout, run these commands at the repository root with CMake 3.25+
and Visual Studio C++ x64 installed.
The first build fetches the pinned VPMU source from GitHub during CMake
configuration; installer staging also downloads the pinned patcher archive.
Both steps need network access for the standard installer build. A local VPMU
checkout can replace its fetch with `FETCHCONTENT_SOURCE_DIR_VPMU`, but patcher
staging still retrieves its pinned archive from GitHub.

```powershell
cmake -S tools/vpmu -B installer/build/vpmu -A x64
cmake --build installer/build/vpmu --config Release
cmake --install installer/build/vpmu --config Release --prefix installer/build/vpmu-stage
Copy-Item installer/build/vpmu-stage/vpmu-rombuilder.exe . -Force
.\vpmu-rombuilder.exe --catalog | Select-String dpool_116h
python tools/vpmu/stage_patcher.py
python -m pytest tests/test_vpmu.py -q
```

[stenou/vpmu-patcher](https://github.com/stenou/vpmu-patcher) owns table
conversion. The installer stages its Python package, notices and maps
from a SHA-256 checked archive. The player invokes cli.main in an isolated
Python worker because upstream modifies vpxshadow globals. The runtime
uses the existing Windows requirements. Set
`$env:SPIKE2_VPMU_PATCHER = (Resolve-Path ../vpmu-patcher).Path`
to test a trusted checkout. For releases, review the upstream changes,
update REVISION and DIGEST in tools/vpmu/stage_patcher.py and stage into
a clean directory. Test automatic and explicit maps with local assets.
The staging script refuses archive paths that leave its target folder.
Without the staged package `tests/test_vpmu_conversion.py` skips its WPC
conversion tests, so the Windows test job and the VPMU workflow stage it first.
A run that reports those tests as skipped has not exercised the patcher.

CMake pins VPMU v1.2.7 by commit. To exercise a sibling checkout add
`"-DFETCHCONTENT_SOURCE_DIR_VPMU=$pwd/../vpmu"` to the configure command
and use a separate build directory. The compatibility workflow builds both
the pin and upstream main weekly. To update the pin, review changes to the
builder, catalog, license notices, VPX scripts and plugin, revise GIT_TAG,
and test with a matching VPMU installation. The workflow never updates a pin.

The helper links upstream rombuild as a static library. Its --catalog output
contains tab-separated set and ROM records. The build command accepts a
.sdcard.raw path and an empty output folder. Python stages the output,
checks the ROM metadata and archive CRCs, and verifies the requested set
before publishing. Cache hits use source and destination file metadata.
The VPMU playback path requires the plugin in the selected VPX player or profile.
The official plugin download pin in `spike2_vpx/standalone.py` is independent
of the CMake source pin. `spike2_vpx/vpmu_install.py` rechecks the preview
after staging, locks the selected executable and checks for running VPX players.
It journals hashes under `standalone/backups` before publishing files. Restore
uses the same player and profile allowlist and refuses conflicting edits.
Run `python -m pytest tests/test_vpmu_install.py tests/test_standalone.py -q`
for synthetic update, interruption, restore and release metadata coverage.
Automatic installation is opt-in for one active player. Startup requires
fresh release metadata and compares every destination to the approved
hashes before applying changes. The stored hashes authorize local file
states only. Release integrity still comes from the verified ZIP.

Run `python tools/vpmu/platform_catalog.py vpmu-rombuilder.exe --check`
and `python -m pytest tests/test_vpmu_conversion.py tests/test_vpmu_batch.py -q`
with the patcher staged. The WPC tests generate small VPX compound documents
and run the real patcher without game software. The Windows drop test sends
a synthetic Explorer message to the queue dialog. Linux runtime checks are
listed in `.github/workflows/test.yml`.

For a manual check, use your own matching card and VPX tables in an isolated
installation. Play through UnSpike, switch to VPMU, verify the first build,
repeat to check reuse, then switch back and verify the previous table and
save data. Check a mismatched set, a renamed ZIP and an exported launcher.

VPX compound-file reading uses `vpxole.VpxOleFile` to traverse directory
entries and list nested storages iteratively, including tables with very deep
directory trees. It follows the defect checks of the pinned olefile 0.47;
review that adapter when changing the olefile version.
`tests/test_play_spike2.py` and `tests/test_cfbwrite.py` cover deep tables.
The isolated VPMU patcher worker uses the same adapter without replacing the
patcher's own VPX modules.

## Review upstream changes and stage catalogs

Run `python tools/vpmu/sync.py --check` to compare GitHub HEAD with the three pins.
A scheduled or manually dispatched workflow performs this check alongside the
compatibility tests. A new revision requires review. Nothing is pushed or installed.

~~~powershell
python tools/vpmu/sync.py --stage .venv/review-next --pad-repo ../pinball-asset-decryptor --vps
~~~

The output must be a new directory. Omit --pad-repo for a fresh shallow PAD
checkout. A supplied checkout must contain the latest upstream commit.
Add --workbook with a community XLSX, --rooms with a complete VRRooms listing,
or --builder with the current pinned executable. The VPS refresh stays in
cache and is excluded from distribution. Review review.json, changes in
the staged tools and catalogs, and upstream licenses. For a changed VPMU
revision, build the staged CMake sources, update the reviewed pin in the
checkout, then regenerate the machine catalog with platform_catalog.py.
A new patcher archive digest establishes identity only. Inspect its source
and run the contract tests before adopting it. Keep the previous snapshots
until their replacements have been checked.

## Windows community test ZIP

Build the LCD plugin and ROM builder in Release mode. Install the latter
into a clean staging directory with its notices. From a Windows x64 Python
3.13 environment with requirements-windows.txt installed, run

~~~powershell
python tools/vpmu/portable.py --engine path/to/native-engine --lcd path/to/spike2lcd --builder path/to/stage --output installer/Output/community.zip
~~~

An optional --patcher argument accepts the pinned, SHA-256 checked source ZIP.
The packager checks the engine manifest, compares the linked machine catalog,
and starts a hidden test window from a fresh extraction using the bundled
interpreter. It emits a separate SHA-256 file. This ZIP is for local testing.
The launcher isolates app data under Profile. VPX, COM registration, native
controller settings and hardware are shared. Test those separately before release.

## Refresh the community workbook snapshot

Export the community-maintained workbook as XLSX and run
`python tools/vpmu/community_snapshot.py "path/to/community.xlsx"`
from the repository root. The exporter reads both named sheets, checks
headers, resolves cell hyperlinks and converts Excel dates to ISO dates.
It records the capture time in UTC and the workbook SHA-256. Review the
generated catalogs/CommunityPatches-*.json and its external URLs before
distribution. Keep the original workbook and editable share link private.
The newest timestamp wins. Run tests/test_community_patching.py and check
both tabs in Library.

## Shared ROM validation

Run `python -m pytest -q tests/test_shared_rom.py tests/test_vpmu_batch.py`
with the Windows dependencies installed. The fixtures use synthetic data.
New imports read [Plugin.PinMAME] PinMAMEPath from the VPX 10.9 profile
and publish to its roms subfolder. Resolve the VPX settings file on each
attempt, including explicit -Ini or -PrefPath arguments. The private launch
profile can contain stale paths. Test with a temporary profile and check
that an unset folder stops preparation before extraction. The launch-only
[Plugin.VPMU] override does not configure the import destination.
The app stores private companions by SHA-256 in native/rom-packs. A pack
binds a native profile schema, executable identity, local libraries and
the exact ROM digest. Keep these files out of source, logs and releases.
The video_pipeline marker identifies packs with the GStreamer 0.10 core,
ISO MP4 and VPU plugins. The builder follows ELF DT_NEEDED dependencies
and reuses libraries in the ROM ZIP. The shared guest scans plugins in
process with a session-local registry. Check that qtdemux, queue, vpudec
and fakesink all load before assessing LCD output and sound. Rebuild an
older companion with Share ROMs on its shared entry. The ZIP remains usable
by VPMU without the companion. New imports extract zipped cards into
temporary storage and keep the original archive path for explicit restore.
Legacy managed card cleanup still requires the original checks.

The patched Windows engine accepts --rom-index followed by the session index,
ROM ZIP and companion ZIP. The launcher locks both archives against changes,
verifies their hashes and indexes stored member offsets. The engine maps
both archives read-only and validates each index range before starting.
Rebuild the native engine with the matching patch. Set SPIKE2_NATIVE_TEST_RUNTIME
to the built runtime directory to exercise the synthetic ARM ZIP64 launch in
tests/test_shared_rom.py.

For live validation use an isolated registered controller, original card,
matching table and separate application data. Compare both engines, then
restore the card. Test external cards, managed imports, long Windows paths,
changed ZIPs and cancellation. Verify that saves persist separately and
that unsupported sets keep their original pairing.

## Refresh VPMU platform metadata

The helper exposes --platforms separately from --catalog. The former lists
the linked upstream machine tables for offline discovery. The latter remains
the SPIKE 2 playback contract. After building the pinned revision, run

~~~powershell
python tools/vpmu/platform_catalog.py vpmu-rombuilder.exe --check
~~~

When updating the CMake pin, rebuild the helper from that revision, run the
same command without --check, review catalogs/vpmu.json, and retest platform
filters and discovery. Review sets.h for any added platform or Chicago
Gaming machine declarations. Use --upstream for a nonpublishing check of
an unpinned helper. The installer includes both offline JSON files.

## Update PAD listing data independently

Use a Git checkout of davidvanderburgh/pinball-asset-decryptor containing
the commit in tools/vpmu/pad_catalog.py. The exporter reads committed
JSON and the MIT license through git archive. Untracked changes and
executable patch logic are excluded.

~~~powershell
python tools/vpmu/pad_catalog.py ../pinball-asset-decryptor --check
python tools/vpmu/pad_catalog.py ../pinball-asset-decryptor --revision HEAD --check
python tools/vpmu/pad_catalog.py ../pinball-asset-decryptor --check --package installer/Output/PAD-data.zip
~~~

Review upstream licensing and metadata before changing PIN. Regenerate
catalogs/pad.json without --check, review its diff and run the collection
tests. The package contains the snapshot and a separate license file.
The installer uses the checked-in JSON. No PAD checkout is needed at runtime.
The weekly workflow exercises the pinned snapshot and the main branch
schema alongside the VPMU and patcher checks.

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
`VERSION` file, currently `0.9.1`. You can enter another version for a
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
the Linux archive and their checksums to a draft release. Pre-release tags such as `v0.9.0-beta2`
create an unsigned prerelease draft with the matching release notes;
stable tags such as `v0.9.1` create a normal public-release draft. The version
validators accept both an unnumbered `-beta` suffix and numbered suffixes such
as `-beta2`.
[0.9.1 release notes](Release-Notes-0.9.1.md)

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
.\installer\Test-NativeInstaller.ps1 -Installer C:\work\SPIKE2-VPX-Setup-0.9.1-x64.exe `
    -Version 0.9.1 -PreviousInstaller C:\work\SPIKE2-VPX-Setup-0.9.0-beta2-x64.exe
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
scripts/test-linux-release.sh dist/SPIKE2-VPX-0.9.1-Linux-x64.tar.gz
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
python -m pip install -r requirements-dev.txt -r requirements-windows.txt
python -m pytest -q
```

Windows CI stages Python's Tcl/Tk files in runner temporary storage and
checks that a Tk window opens before running the UI tests. Pytest uses
Python-level output capture because its default file-descriptor capture can
invalidate Tcl's cached Windows standard handles and cause intermittent Tk
initialization failures ([CPython issue 161620](https://github.com/python/cpython/issues/161620)).
Output written directly to file descriptors is not captured by default.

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
