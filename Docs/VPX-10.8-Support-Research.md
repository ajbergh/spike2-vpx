# Research: Bringing VPX 10.8 Support to the 0.8.x Branch

**Branch:** `develop/0.8.x` (currently VPX 10.9 only)
**Reference:** `main` branch (supports both VPX 10.8 and 10.9)
**Current version:** 0.8.1-beta

---

## Executive Summary

The `develop/0.8.x` branch currently supports **only VPX 10.9 BGFX x64 (build 7092+)**. VPX 10.8 is explicitly unsupported. The `main` branch supports both VPX 10.8 and 10.9. This document analyzes what changed between the branches and what would be needed to add VPX 10.8 support back into 0.8.x.

---

# Plan: Add VPX 10.8 Support to develop/0.8.x (keeping 10.9 unchanged)

## Goal

Add VPX 10.8 as a supported VPX version option in the 0.8.x branch, while keeping all existing VPX 10.9 functionality completely unchanged. Users who select VPX 10.8 get a supported (but feature-limited) experience; users who select VPX 10.9 keep everything they have today.

## Design Principles

1. **10.9 support is frozen** — no behavior changes for 10.9 users
2. **10.8 is a supported but limited experience** — basic table play works; features requiring 10.9 BGFX (native LCD, native play, DOF migration, VR) are unavailable for 10.8
3. **Version detection by file version** — `vpx_file_version()` already exists; use it to distinguish 10.8 from 10.9
4. **INI handling is version-aware** — 10.8 uses root `VPinballX.ini`; 10.9 BGFX uses `10.9/VPinballX.ini`

## Files to Change

### 1. `tools/spike2_emu/vpx/padvpx.py` — Add INI helper functions

Add `vpx_ini_path()`, `vpx_ini_get()`, `vpx_ini_set()`, `vpx_ini_values()` (already exist in main branch). These are used by `play_spike2.py` for version-aware INI handling.

### 2. `tools/spike2_emu/vpx/vpxsetup.py` — Version-aware VPX detection

- Add `VPX_10_8 = "VPinballX64.exe"` and `VPX_10_9_BGFX = "VPinballX_BGFX64.exe"` constants (already have `VPX_BGFX`)
- Add `vpx_version_major_minor(exe)` helper returning `(major, minor)` or None
- Add `vpx_is_10_8(exe)` and `vpx_is_10_9_bgfx(exe)` helpers
- Keep `native_player_supported()` unchanged (10.9-only) — native play remains 10.9-only
- Keep `legacy_vr_exe()` unchanged (already uses `VPX_MIN = (10, 8, 0)`)

### 3. `tools/spike2_emu/vpx/play_spike2.py` — Version-aware launch

- `bgfx_ini(exe)` — make version-aware: 10.8 returns root `VPinballX.ini`; 10.9 BGFX returns `10.9/VPinballX.ini` (current behavior)
- `bgfx_launch_ini()` — keep `dof_backend` parameter but only apply DOF override for 10.9; for 10.8 skip DOF override (10.8 uses legacy DirectOutput)
- `play()` — for 10.8, skip `require_native_lcd()` and native LCD path; for 10.9, keep current behavior
- `play_native()` — keep 10.9-only gating via `native_player_supported()` (unchanged)
- `check_controller()` — keep `native` parameter (unchanged)
- CLI `--vr` help text — update to mention both 10.8 OpenGL and 10.9 BGFX
- CLI `--native-lcd` help text — update to mention 10.9 BGFX only
- Remove `--native-runtime`? No — keep it, it's 10.9-only functionality

### 4. `spike2_vpx_setup.py` — Setup UI for VPX version selection

- `choose_vpx(path)` — accept both 10.8 and 10.9 executables; validate version appropriately:
  - 10.9 BGFX: require `native_player_supported()` (build 7092+)
  - 10.8: require `vpx_file_version()[:2] == (10, 8)`
  - Store `vpx_version` in settings ("10.8" or "10.9")
- `vpx_folder()` — unchanged (returns folder of chosen exe)
- `vpx_choices()` — return all known VPX executables in folder (10.8 DX9, 10.9 BGFX, 10.8 OpenGL)
- `vpx_executable(vr=False)` — return the chosen exe (10.8 or 10.9)
- `check_vpx()` — report status for whichever version is chosen; 10.8 shows "Ready" without native LCD checks
- `native_lcd_available()`, `native_lcd_selected()`, `native_lcd_wanted()` — return False for 10.8
- `dof_backend()`, `set_dof_backend()`, `dof_legacy_source()`, `dof_allow_legacy_writes()`, `check_dof()` — keep unchanged for 10.9; for 10.8, DOF migration is unavailable (show appropriate message)
- `ROWS` — keep "dof" row (it's 10.9-relevant)

### 5. `spike2_vpx/dof.py` — No changes needed

DOF migration UI remains 10.9-only. For 10.8 users, the setup check simply won't offer DOF migration (or shows "not available for VPX 10.8").

### 6. `spike2_vpx/dof_migration.py` — No changes needed

Remains 10.9-only.

### 7. `spike2_vpx/player.py` — No changes needed

Table maps are version-agnostic (they detect table scripts, not VPX versions).

## Features Unavailable for VPX 10.8

| Feature | 10.8 | 10.9 |
|---------|------|------|
| Basic table play | Yes | Yes |
| Native Stern LCD | No | Yes |
| Native SPIKE 2 play | No | Yes |
| DOF migration | No | Yes |
| VR | No (10.8 OpenGL not supported for VR in this branch) | Yes |
| DOF auto strips | No | Yes |

## Implementation Steps

1. Add `vpx_ini_*` functions to `padvpx.py`
2. Add version detection helpers to `vpxsetup.py`
3. Make `bgfx_ini()` and `bgfx_launch_ini()` version-aware in `play_spike2.py`
4. Update `play()` to skip native LCD for 10.8
5. Update `spike2_vpx_setup.py` to accept both versions and store version in settings
6. Update CLI help text
7. Add tests for version detection and INI selection

## Testing

- Verify 10.9 behavior is unchanged (all existing tests pass)
- Verify 10.8 executable is accepted in Setup
- Verify 10.8 play works (basic launch without native LCD)
- Verify INI selection: 10.8 uses root INI, 10.9 uses `10.9/` subfolder



## Key Differences Between Branches

### 1. DOF Migration (`dof_migration.py`, `dof.py`)

**0.8.x:** Has a full VPX 10.9-native DOF migration system:
- `spike2_vpx/dof_migration.py` (2,521 lines) — automated VPX 10.9 native DOF discovery, compatibility analysis, migration, and rollback
- `spike2_vpx/dof.py` — UI with DOF backend selection (auto/native/legacy/disabled), VPX 10.9 migration dialogs, import/repair/refresh/rollback
- `spike2_vpx/dof_config.py` — DOF cabinet auto-configuration with INI sync

**main:** DOF migration removed entirely:
- `dof_migration.py` deleted
- `dof.py` simplified to just "Cabinet light strips" (Expression Lighting strip configuration only)
- `dof_config.py` simplified to read-only cabinet preview

**Implication for 10.8 support:** VPX 10.8 uses legacy DirectOutput COM (`DirectOutputComObject.dll`), not native libdof. The 0.8.x DOF migration UI is 10.9-specific. To support 10.8, either:
- Keep the 10.9 migration path and add a 10.8 legacy DirectOutput path, or
- Simplify DOF handling like main did (remove migration, keep strip config only)

### 2. Native Player Support (`vpxsetup.py`, `play_spike2.py`)

**0.8.x:**
- `vpxsetup.native_player_supported(exe)` — requires `version[:2] == (10, 9)` AND build >= 7092 AND AMD64 PE
- `play_spike2.play_native()` — requires `native_player_supported(exe)`, raises "Native SPIKE 2 play requires VPX 10.9 BGFX x64, build 7092 or newer."
- `play_spike2.bgfx_launch_ini()` — has DOF backend override logic (`dof_backend` parameter)
- `play_spike2.check_controller(native=False)` — has `native` parameter with stricter checks

**main:**
- `native_player_supported()` removed entirely
- `play_native()` removed — no native SPIKE 2 play at all
- `bgfx_launch_ini()` simplified — no `dof_backend` parameter, no DOF override
- `check_controller()` — no `native` parameter
- `legacy_vr_exe()` checks `VPX_MIN = (10, 8, 0)` — accepts any 10.x build

**Implication:** The 0.8.x native play path is 10.9-only. Supporting 10.8 means either making native play version-agnostic or gating native features behind a 10.9 check.

### 3. VPX INI Handling (`padvpx.py`, `play_spike2.py`)

**0.8.x:**
- `padvpx.py` does NOT have `vpx_ini_path()`, `vpx_ini_get()`, `vpx_ini_set()`, `vpx_ini_values()`
- `play_spike2.bgfx_launch_ini()` uses `_effective_bgfx_ini()` with CLI `-ini` override support
- `play_spike2.player_ini()` does not exist; uses `bgfx_ini()` with 10.9 subfolder logic

**main:**
- `padvpx.py` HAS `vpx_ini_path()`, `vpx_ini_get()`, `vpx_ini_values()`, `vpx_ini_set()`
- `play_spike2.player_ini(exe)` — returns the INI the VPX player reads; for BGFX uses `10.9/` subfolder, falls back to portable INI
- `play_spike2.bgfx_launch_ini()` simplified — no `dof_backend`, no `_strip_ini_args`, no `_cli_ini_path`
- `b2s_disabled_ini()` comment says "Copy the user's 10.8 INI" — acknowledges 10.8 INI handling

**Implication:** The main branch centralized INI handling in `padvpx.py` and made it version-aware (10.9 uses `10.9/` subfolder, 10.8 uses root `VPinballX.ini`).

### 4. Table Map / Patch System (`padvpx.py`, `player.py`)

**0.8.x:**
- `padvpx.fitting()` supports `user_maps` parameter for imported shadow maps
- `padvpx.imported_shadow_fits()` — user map matching with SHA256 identity
- `padvpx.matches_table_script()` — validates detection markers
- `player.supported_tables(user_maps=None)` — includes user maps
- `player.shadow_map_identity()` — validates map detection/release fields
- `player.read_map_for_import()` — reads user map files

**main:**
- `padvpx.fitting()` — no `user_maps` parameter, simplified matching
- `imported_shadow_fits()`, `shadow_output()`, `user_table_maps()` all removed
- `player.supported_tables()` — no `user_maps`, simpler
- `shadow_map_identity()`, `read_map_for_import()` removed

**Implication:** 0.8.x has a richer user-map system. Main simplified it. For 10.8 support, the map system itself doesn't need to change — maps are version-agnostic (they detect table scripts, not VPX versions).

### 5. Setup / Preflight Checks (`spike2_vpx_setup.py`)

**0.8.x:**
- `ROWS` includes `"dof": "DirectOutput (DOF)"`
- `VPX_NATIVE_RELEASES = "https://github.com/vpinball/vpinball/releases"`
- Imports `native_session`, `padlaunch`
- References VPX 10.9 throughout

**main:**
- `ROWS` does NOT include `"dof"` — DOF removed from setup checks
- `VPX_RELEASE = "https://github.com/vpinball/vpinball/releases/tag/v10.8.0-2051-28dd6c3"` — specifically points to VPX 10.8 release
- Imports `runtime`, `storage`, `wsl_up` instead of `native_session`, `padlaunch`
- `DISTRO = "SPIKE2-VPX"`, `REINSTALL_RUNTIME` constants added
- WSLg session wait logic added

**Implication:** Main's setup is oriented toward VPX 10.8 specifically (the release URL points to a 10.8 tag). 0.8.x setup is 10.9-oriented.

### 6. Cabinet / Backglass (`cabinet.py`)

**0.8.x:**
- `backglass_available()` checks B2S COM registration AND VPX 10.9 plugin DLL via `padcontroller._vpx_10_9_info()`

**main:**
- `backglass_available()` simplified — only checks B2S COM registration, removed 10.9 plugin check

### 7. Storage (`storage.py`)

**0.8.x:**
- `native_image_dir()`, `NATIVE_CACHE_NAME`, `NATIVE_CACHE_SETTING`
- `plain_directory()`, `cached_raw_files()` — safety checks for redirected folders

**main:**
- All native cache functions removed

### 8. Player (`player.py`)

**0.8.x:**
- `supported_tables(user_maps=None)` — includes user map support
- `read_map_for_import()`, `shadow_map_identity()` — user map import
- `install_image()` — native image management
- `inspect_image(path, expected=None)` — uses `native_session.configured_runtime()`, `native_card.identify_game()`
- `managed_card()` — checks `storage.native_image_dir()`

**main:**
- `supported_tables()` — no user_maps
- `read_map_for_import()`, `shadow_map_identity()` removed
- `install_image()` — simplified (compact import)
- `inspect_image(path)` — uses WSL `inspect_vpx_card.py` script, no native runtime
- `managed_card()` — checks compact import naming pattern

### 9. CLI Arguments (`play_spike2.py` main())

**0.8.x:**
- `--vr` help: "Play in VR with VPX 10.9 BGFX x64 and OpenXR"
- `--native-lcd` help: "Use the bundled Stern LCD plugin in VPX 10.9 BGFX (automatic in native play)"
- `--native-runtime` — path to SPIKE 2 VPX native runtime
- Native play path with `NativeLaunch`, `play_native()`

**main:**
- `--vr` help: "Play in VR with VPX 10.8 OpenGL or 10.9 BGFX and Native Stern LCD"
- `--native-lcd` help: "Use the optional Stern LCD plugin in the VPX 10.9 BGFX beta"
- No `--native-runtime`
- No native play path

---

## What Needs to Change to Support VPX 10.8 in 0.8.x

### Files to Modify

| File | Changes Needed |
|------|---------------|
| `tools/spike2_emu/vpx/vpxsetup.py` | Remove or relax `native_player_supported()` 10.9-only check; `legacy_vr_exe()` already uses `VPX_MIN = (10, 8, 0)` |
| `tools/spike2_emu/vpx/play_spike2.py` | Remove 10.9-only gating from `play_native()`; simplify `bgfx_launch_ini()`; remove `dof_backend` parameter |
| `tools/spike2_emu/vpx/padvpx.py` | Add `vpx_ini_path()`, `vpx_ini_get()`, `vpx_ini_set()`, `vpx_ini_values()` (already in main) |
| `spike2_vpx/dof.py` | Simplify or make DOF backend selection version-aware (10.8 = legacy only, 10.9 = native/legacy) |
| `spike2_vpx/dof_migration.py` | Either keep for 10.9 only, or remove like main did |
| `spike2_vpx/dof_config.py` | Simplify or make version-aware |
| `spike2_vpx/player.py` | Simplify `supported_tables()`, `inspect_image()`, `install_image()`, `managed_card()` |
| `spike2_vpx/support.py` | Minor cleanup (already partially done in main) |
| `spike2_vpx/cabinet.py` | Simplify `backglass_available()` |
| `spike2_vpx/storage.py` | Remove native cache functions |
| `spike2_vpx_setup.py` | Update VPX release URL, remove DOF from setup rows, update imports |

### Files to Delete

| File | Reason |
|------|--------|
| `spike2_vpx/dof_migration.py` | 10.9-specific DOF migration; main deleted it |
| `tools/spike2_emu/vpx/native_card.py` | Native runtime-specific; main deleted it |
| `tools/spike2_emu/vpx/native_rig.py` | Native runtime-specific; main deleted it |
| `tools/spike2_emu/vpx/native_session.py` | Native runtime-specific; main deleted it |
| `tools/spike2_emu/vpx/native-tested-builds.json` | 10.9-specific; main deleted it |

### Design Decisions Needed

1. **DOF for 10.8:** VPX 10.8 uses legacy DirectOutput COM. Should 0.8.x keep the DOF migration UI for 10.9 and add a legacy path for 10.8, or simplify DOF like main did?

2. **Native play:** 0.8.x has Windows-native SPIKE 2 play that requires VPX 10.9. Should native play be gated behind 10.9 detection, or made version-agnostic?

3. **User maps:** 0.8.x has a richer user-map system than main. Should this be preserved when adding 10.8 support?

4. **Setup UI:** Should setup check for VPX 10.8, 10.9, or both? Main points to a 10.8 release URL.

---

## Recommended Approach

Based on the main branch as reference, the cleanest path to VPX 10.8 support in 0.8.x would be:

1. **Simplify DOF handling** — Remove the 10.9-specific migration UI (`dof_migration.py`), simplify `dof.py` to cabinet light strips only (like main). DOF backend becomes version-agnostic.

2. **Centralize VPX INI handling** — Add `vpx_ini_path/get/set/values` to `padvpx.py` (already in main). Make `player_ini()` version-aware: 10.9 BGFX uses `10.9/` subfolder, 10.8 uses root `VPinballX.ini`.

3. **Relax version gating** — Remove `native_player_supported()` 10.9-only check. Gate native LCD features behind build >= 7092 check instead of version == 10.9.

4. **Simplify player** — Remove user-map import complexity if not needed, or keep it as an optional feature.

5. **Update setup** — Point to VPX release that supports both versions, or document both 10.8 and 10.9 as supported.

---

## Risks and Considerations

- **Existing 10.9 users:** Changes must not break existing VPX 10.9 installations. The DOF migration, native play, and 10.9-specific features need to continue working for 10.9 users.
- **Dual installation:** Users may have both 10.8 and 10.9 installed side-by-side. The app needs to detect which version each VPX executable is and behave accordingly.
- **INI conflicts:** 10.8 and 10.9 use different INI locations (root vs `10.9/` subfolder for BGFX). The app must not corrupt one version's INI when configuring the other.
- **Native LCD plugin:** The spike2lcd plugin is 10.9 BGFX only. 10.8 users won't have native LCD support.

---

## References

- `develop/0.8.x` — current branch, VPX 10.9 only
- `main` — reference branch, supports VPX 10.8 and 10.9
- `Docs/Release-Notes-0.8.1-beta.md` — documents that "VPX 10.8 is no longer supported" in 0.8.x
- `Docs/Supported-Tables.md` — lists VPX releases per table
- `tools/spike2_emu/vpx/native-tested-builds.json` — 10.9 build test catalog
