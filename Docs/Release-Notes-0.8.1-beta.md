# SPIKE 2 VPX 0.8.1-beta release notes

> **Download Windows x64 Installer (0.8.1-beta):**
> **[SPIKE2-VPX-Setup-0.8.1-beta-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.1-beta/SPIKE2-VPX-Setup-0.8.1-beta-x64.exe)** ·
> [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.1-beta/SPIKE2-VPX-Setup-0.8.1-beta-x64.exe.sha256)

SPIKE 2 VPX `0.8.1-beta` is a Windows-native beta update built from
`develop/0.8.x`. It fixes native launches for large-`.data` ROMs (such as
*Rush LE*), dramatically speeds up first-launch card profile derivation,
hardens boot readiness and firmware-crash recovery, and adds *Dungeons &
Dragons: The Tyrant's Eye (LE)* support along with improved static switch-table
detection across recent titles.

## Before you install (important)

- **Working VPX 10.9 BGFX x64 setup required first:** This release requires
  **Visual Pinball X 10.9 BGFX x64 (build 7092 or later)**. You must have a
  working VPX 10.9 BGFX installation set up **before** installing `0.8.1-beta`
  (VPX 10.8 is no longer supported, though an existing VPX 10.8 installation can
  stay side-by-side untouched).
- **Upgrading from 0.8.0-beta:** `0.8.1-beta` upgrades in place over
  `0.8.0-beta` and preserves your library, preferences, and native saves.
- **Upgrading from 0.7.x and earlier:** Installing `0.8.1-beta` **will
  uninstall your existing 0.7.x or earlier SPIKE 2 VPX release**, removing its
  WSL runtime, local saves, app-managed card copies, and settings. Keep a copy
  of each source SD-card image outside the app's storage before upgrading, keep
  WSL enabled until Setup finishes uninstalling the previous release, and run
  Setup from the same Windows account that owned the previous installation.

## What's new in 0.8.1-beta

- **Large-`.data` ROM switch-table support (*Rush LE*, *Metallica Remastered*,
  and future builds):** Added `swstruct.py` to derive `PAD_SW_STRUCT` and
  `PAD_SW_COUNT` directly from the 32-bit ARM ELF instead of hardcoding
  per-build addresses. This avoids `hwshim.so`'s 64 MiB runtime memory-scan
  limit that prevented VPX from opening on titles such as *Rush LE* 1.19.0.
  Cached non-Metallica profiles automatically re-derive with the new globals.
- **Much faster first-launch card profile derivation:** Replaced slow
  word-by-word Python scans over large `.data` segments in `nbdir.py` and
  `swelf.py`, reused parsed node-directory data in `native_card.py` instead of
  re-reading the ELF, and added cancellation checks during `derive_profile()`
  (cutting first-launch *Rush LE* derivation from ~180 s to ~36 s).
- **Boot readiness and recovery improvements:**
  - Wired `switch_list.txt` (`sw_file_table`) fallback staging and readiness
    detection for titles whose in-memory switch table is not the 32-byte shape.
  - Enabled the one-time `PAD_NB_HEXREG=0` retry for tested builds in launcher
    mode if a `[nbexp]` firmware-claim `SIGSEGV` happens before VPX opens.
  - Reported closed Stern LCD windows accurately when the user closes the LCD
    window during boot.
- **Dungeons & Dragons: The Tyrant's Eye (LE) & `swelf` fixes:**
  - Added the unlisted `dungeons_and_dragons_le.vpxmap.json` table map
    (coils, lamps, trough switches, dragon stepper `GetMech`, and VR backbox
    LCD placement).
  - Added `swelf.py` support for the 2025-generation direct-name-pointer device
    array and filtered unaligned/code-segment board-table candidates, restoring
    static switch tables on *Batman '66*, *Guardians of the Galaxy LE*,
    *JAWS LE*, *Jurassic Park LE*, *The Mandalorian LE*, *Black Knight: Sword of
    Rage LE*, and *TMNT Pro*.
  - Added `hwshim.c` stepper home-finished status (`0x80`) and live `GetMech`
    position reporting (`PAD_STEPPER_LIVE`) for WSL and future overlay rebuilds.

## Install and verification

- Download **[SPIKE2-VPX-Setup-0.8.1-beta-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.1-beta/SPIKE2-VPX-Setup-0.8.1-beta-x64.exe)** and its matching **[.sha256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.1-beta/SPIKE2-VPX-Setup-0.8.1-beta-x64.exe.sha256)**.
- **Unsigned pre-release:** Verify the installer's SHA-256 checksum against the
  `.sha256` sidecar. If Windows SmartScreen warns on the verified installer,
  choose **More info**, then **Run anyway**.
- Open **Setup**, verify your **VPX 10.9 BGFX x64** executable
  (`VPinballX_BGFX64.exe`), and launch your tables from **Games**.
  [User Guide](https://github.com/ajbergh/spike2-vpx/blob/v0.8.1-beta/Docs/User-Guide.md) ·
  [Supported Tables](https://github.com/ajbergh/spike2-vpx/blob/v0.8.1-beta/Docs/Supported-Tables.md) ·
  [Implementation & Qualification Status](https://github.com/ajbergh/spike2-vpx/blob/v0.8.1-beta/Docs/Windows-Native-Implementation-Plan.md)

## Contributors

Thanks to everyone whose PRs and commits are included in this release:

- **dkkohler** ([@dkkohler](https://github.com/dkkohler)) for
  [PR #43](https://github.com/ajbergh/spike2-vpx/pull/43) and
  [PR #45](https://github.com/ajbergh/spike2-vpx/pull/45) (merged via
  [PR #48](https://github.com/ajbergh/spike2-vpx/pull/48)) — *Dungeons &
  Dragons: The Tyrant's Eye (LE)* map, 2025-generation `swelf` layout support,
  board-table candidate filtering, and `hwshim` stepper fixes.
- **Adam Bergh** ([@ajbergh](https://github.com/ajbergh)) for
  [PR #48](https://github.com/ajbergh/spike2-vpx/pull/48) and the
  `develop/0.8.x` native `swstruct` derivation, ELF scan optimizations, and
  boot-readiness fixes.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.8.0-beta...v0.8.1-beta)
