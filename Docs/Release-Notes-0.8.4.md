# SPIKE 2 VPX 0.8.4 release notes

## Downloads

- **Windows x64 installer:** [Download SPIKE2-VPX-Setup-0.8.4-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.4/SPIKE2-VPX-Setup-0.8.4-x64.exe) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.4/SPIKE2-VPX-Setup-0.8.4-x64.exe.sha256)
- **Linux x64 release archive (VPX 10.9):** [Download SPIKE2-VPX-0.8.4-Linux-x64.tar.gz](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.4/SPIKE2-VPX-0.8.4-Linux-x64.tar.gz) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.4/SPIKE2-VPX-0.8.4-Linux-x64.tar.gz.sha256)

Verify the checksum after downloading. See the [Windows-native setup and upgrade guide](User-Guide.md#windows-native-development-preview) or [Linux setup guide](Linux.md) for installation instructions.

## Native video, performance logging, and runtime fixes

- **DXVA hardware video decoding and seek-storm fix.** Ported upstream UnSpike
  `4f4a30fc` into `tools/native-engine/unspike.patch` (`#67`): single-D3D11-device
  Media Foundation DXVA decoding with automatic per-clip software fallback
  (`UNSPIKE_VIDEO_HW=0` opt-out) and forward-step `reposition()` / persistent
  `g_clips` decoding to prevent keyframe-rewind stalls.
- **Engine `--perf` instrumentation and report tool.** Added `--perf` /
  `UNSPIKE_PERF` JSONL performance logging (`src/perf.h`, `src/perf.cpp`),
  guest and host thread naming, `OP_SWAP` frame markers, and
  `tools/native-engine/perf-report.py`.
- **Stern LCD window stacking and Win32 error handling.** Kept the Stern LCD
  window above overlapping windows (`keep_display_on_top`) and guarded
  `place_display()` / `keep_display_on_top()` against transient vanished-window
  Win32 errors. Added clear guidance when VPX is configured to run as
  Administrator (`WinError 740`).
- **Known 0.8.3 runtime, guest, and installer fixes.** Lowered Linux stop
  grace timeout (`10 s`), raised `Sidecar::Close` wait (`20000 ms`), moved
  `killgame.sh`/`riglock.sh` out of the signal handler in `s2v-engine`, fixed
  `nb_fw_title` `d_name` offsets (`+ 11`) and `shim_readdir*` wrappers in
  `hwshim.c`, synchronized `NativeLaunch.start()`/`stop()`, hardened
  `Test-NativeInstaller.ps1` cleanup, and staged ARM guest build sysroots via
  `tools/native-engine/prepare_guest_sysroot.py`.

## Table patching, cache pruning, and Windows installer

- **TMNT with Glider Remix (`turtles_le_glider`), `vpxmerge.py`, and nFozzy
  flipper arming.** Added `vpxmerge.py`, `builds_on` / `patch_of_this` /
  `keep_edits` / `rebase` in `padvpx.py`, `turtles_le_glider.vpxmap.json`,
  `patch_turtles_le.py`, `raw_coil_rewrite` / `LVL_OFF` polling in
  `padcontroller.py`, and automatic `nfozzy_arming` in `vpxshadow.py`.
  In-place `builds_on` table preparation now preserves `PAD backups` and
  supports choosing between matching maps in the desktop UI.
- **Rush LE and TMNT LE lighting backports.** Updated `rush_le.shadow.json`
  with optional `RushGI*` bulbs, `PadHasItems(...)`, `LL1` upward-only gating,
  `full_colour`, and Trigger7/LL7 updates; removed `[9, 0]` and `[9, 1]`
  from `gi_leds` in `turtles_le.vpxmap.json`. Existing prepared tables for
  these titles should be repatched from their original `.vpx` files.
- **Prepared table cache pruning (`native-tables`).** `play_spike2.py` and
  `Player` automatically prune legacy, stale, and superseded entries in
  `AppData\Local\Spike2Vpx\native-tables` while protecting cached library
  tables on unmounted drives.
- **Read-only helper preservation and relocated COM registration.** Updated
  `Player.prepare_table()` to leave matching read-only `PADSPIKE2.vbs` copies
  untouched and handle read-only updates cleanly. Fixed
  `standalone_controller.py` to leave verified live SPIKE 2 VPX COM
  registrations untouched (handling 8.3 `LocalServer32` paths and shared
  64-bit/32-bit `ProgID` views) during relocated reinstalls.

## Desktop UI, diagnostics, and documentation

- **Settings & diagnostics controls.** Added **Check last log…**,
  **Perf report…**, **Hardware video decoding (DXVA)**, **Record performance
  log (.jsonl)**, and **Clear table cache** (with size/count summary) in
  `Spike2Vpx.pyw`, plus `-PerfLog` / `--perf-log` and `-SoftwareVideo` /
  `--software-video` flags in `Play-Spike2Vpx.ps1` and `play_spike2.py`.
- **Log health & `.vbs` sidecar visibility.** Extended `log_health.py` to
  track steady `[display]` FPS, software video fallbacks, and GPU decode
  errors without emitting false alerts on boot windows or pre-play failures,
  only recommending DirectX 9 when running OpenGL beside `VPinballX64.exe`.
  Added `.vbs` sidecar shadowing notices after table preparation.
- **Documentation & screenshots.** Updated `CONTRIBUTING.md`, `LEGAL.md`,
  `Docs/User-Guide.md`, `Docs/Development.md`, `Docs/Supported-Tables.md`,
  `Docs/Upstream-Integration.md`, `Docs/Known-Issues-0.8.3.md`, and refreshed
  all four `assets/screenshots/` UI screenshots.

## Install or upgrade

- **Windows x64:** Run `SPIKE2-VPX-Setup-0.8.4-x64.exe` after verifying its
  `.sha256` checksum. Requires Windows 10 build 19044 or later (x64) and
  VPX 10.8 x64 or VPX 10.9 BGFX x64 (build 7092 or later). Follow the
  [Windows-native setup and upgrade](User-Guide.md#windows-native-development-preview)
  instructions if upgrading from an older WSL release.
- **Linux x64 (VPX 10.9):** Download `SPIKE2-VPX-0.8.4-Linux-x64.tar.gz`,
  verify its `.sha256` checksum, and follow [Linux.md](Linux.md).
