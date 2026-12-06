# SPIKE 2 VPX 0.8.0-beta release notes

SPIKE 2 VPX `0.8.0-beta` is the first **Windows-native** public pre-release. It
runs SPIKE 2 directly on Windows x64 with **no WSL required**, adds automated
VPX 10.9 native DOF setup and cabinet migration, and brings lower input and
display latency along with VPX 10.9 OpenXR VR support.

## Before you install (important)

- **Working VPX 10.9 BGFX x64 setup required first:** This release requires
  **Visual Pinball X 10.9 BGFX x64 (build 7092 or later)**. You must have a
  working VPX 10.9 BGFX installation set up **before** installing `0.8.0-beta`
  (VPX 10.8 is no longer supported, though an existing VPX 10.8 installation can
  stay side-by-side untouched).
- **Uninstalls 0.7.x and earlier — table re-setup required:** Installing
  `0.8.0-beta` **will uninstall your existing 0.7.x or earlier SPIKE 2 VPX
  release**, removing its WSL runtime, local saves, app-managed card copies,
  and settings. After installing `0.8.0-beta`, **you will need to re-import
  your SD-card images, re-setup your tables, and re-export any front-end launch
  commands.**
  - Keep a copy of each source SD-card image outside the app's storage before
    upgrading.
  - Keep WSL enabled until Setup finishes uninstalling the previous release,
    and run Setup from the same Windows account that owned the previous
    installation.

## Highlights

- **Windows-native runtime (no WSL):** Runs directly on Windows x64
  (`s2v-engine.exe`, based on UnSpike) with per-user installation, faster
  startup, lower gameplay and display latency, and compact sparse NTFS caching
  for ZIP-imported SD-card images.
- **Automated VPX 10.9 Native DOF setup and cabinet migration:** Automatically
  detects existing VPX 10.8 DirectOutput cabinet configurations and imports
  them into an isolated VPX 10.9 native DOF setup without modifying VPX 10.8,
  with repair, refresh, rollback, controller compatibility checks, and
  single-owner hardware safety. DOF remains optional for desktop users.
  [VPX 10.9 DOF Migration Guide](https://github.com/ajbergh/spike2-vpx/blob/v0.8.0-beta/Docs/DOF-Migration-Guide.md)
- **Native Stern LCD & OpenXR VR for VPX 10.9:** Bundles the VPX 10.9
  `plugin-spike2lcd64.dll` display plugin for in-table desktop and 3D VR
  backbox LCD rendering, with OpenXR runtime detection and VPX 10.9 VR focus
  and backbox improvements.

## Install and verification

- Download `SPIKE2-VPX-Setup-0.8.0-beta-x64.exe` and its matching `.sha256`
  file from the release assets.
- **Unsigned pre-release:** Verify the installer's SHA-256 checksum against the
  `.sha256` sidecar. If Windows SmartScreen warns on the verified installer,
  choose **More info**, then **Run anyway**.
- Open **Setup**, choose your **VPX 10.9 BGFX x64** executable
  (`VPinballX_BGFX64.exe`), optionally import an existing DOF configuration on
  a cabinet, and re-add your games and tables.
  [User Guide](https://github.com/ajbergh/spike2-vpx/blob/v0.8.0-beta/Docs/User-Guide.md) ·
  [Supported Tables](https://github.com/ajbergh/spike2-vpx/blob/v0.8.0-beta/Docs/Supported-Tables.md) ·
  [Implementation & Qualification Status](https://github.com/ajbergh/spike2-vpx/blob/v0.8.0-beta/Docs/Windows-Native-Implementation-Plan.md)

## Known pre-release status

- This is a **beta pre-release**. Additional card builds can be imported (and
  are labeled **Untested card build** until cataloged), and physical PinCab DOF
  and VR headset qualification are ongoing—please report issues with a support
  report ZIP from **Settings**.

