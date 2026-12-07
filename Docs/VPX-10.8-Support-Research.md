# Research: Bringing VPX 10.8 Support to the 0.8.x Branch

**Branch:** `develop/0.8.x` (currently VPX 10.9 BGFX x64 build 7092+ only)
**Comparison branch:** `main` (the 0.7.x release line, which supports VPX 10.8 and the 10.9 BGFX beta)
**Current version:** 0.8.1-beta
**Last reviewed:** 2026-12-07, against `develop/0.8.x` at `7ce8a594b` and `main` at `8f8137672`

---

## Executive Summary

`develop/0.8.x` supports **only VPX 10.9 BGFX x64 (build 7092+)**. `Docs/Release-Notes-0.8.1-beta.md` says so explicitly: "VPX 10.8 is no longer supported, though an existing VPX 10.8 installation can stay side-by-side untouched."

`main` is **not** a newer branch that removed 0.8.x features. Both branches split at the 0.7.2 stable release (`6149d5a6a`). Since then:

- `main` has **11** commits: 0.7.x maintenance up to "Prepare the 0.7.4 release".
- `develop/0.8.x` has **61** commits. It **adds** Windows-native SPIKE 2 play, VPX 10.9 DOF migration, the bundled native LCD plugin, user/shadow maps and the native card cache, and **drops** VPX 10.8.

So `main` is a reference for how the *older* 0.7.x line handled 10.8, not a target to converge on.

Much of the low-level 10.8 code still exists in 0.8.x: player discovery, the 10.8 OpenGL VR sibling lookup, the legacy DX9/OpenGL launch branch in `play()`, and the INI helpers. The 10.8 block comes from **gates in the app layer** (Setup, Player, controller), not from missing helpers.

**The main obstacle is the LCD, not the INI.** On 0.8.x the app plays every table through the Windows-native runtime. In desktop play that runtime delivers the Stern LCD through the `spike2lcd` VPX plugin, which only runs in VPX 10.9 BGFX 7092+. A 10.8 path needs another way to show the LCD. The native runtime's own `unspike-display` window is the most likely candidate (see [The LCD problem](#the-lcd-problem-for-vpx-108)).

---

## Branch Relationship

| | `main` | `develop/0.8.x` |
|---|---|---|
| Release line | 0.7.x (latest 0.7.4) | 0.8.x beta (latest 0.8.1-beta) |
| Commits since merge base `6149d5a6a` (0.7.2) | 11 | 61 |
| SPIKE 2 runtime used by the app | WSL runtime (`runtime`, `wsl_up`) | Windows-native runtime (`native_session`, `native_card`, `native_rig`) |
| Stern LCD delivery | External LCD capture/overlay (`vpx_lcd`); optional native LCD plugin on 10.9 BGFX beta | Bundled `spike2lcd` plugin in VPX 10.9 BGFX (required) |
| VPX supported by Setup | 10.8 (release link points to `v10.8.0-2051-28dd6c3`), 10.9 BGFX beta optional | 10.9 BGFX x64 build 7092+ only |
| DOF | Cabinet light strips through legacy DirectOutput | Backend choice (auto/native libdof/legacy/disabled) plus 10.8 → 10.9 DOF migration |

The 0.8.1-beta installer **uninstalls** 0.7.x, including its WSL runtime. `spike2_vpx/runtime.py` and `spike2_vpx/wsl_up.py` are still in the 0.8.x tree, but Setup and Player no longer use them; the only remaining importer is `padlaunch.py:401` (`wsl_up.distribution_record`). Bringing back the WSL runtime just to get 10.8 play would undo the main point of 0.8.x.

---

## What Already Works for 10.8 in 0.8.x (no changes needed)

| Item | Location | Notes |
|---|---|---|
| All three VPX players are known | `tools/spike2_emu/vpx/vpxsetup.py:107-114` (`VPX_BGFX`, `VPX_EXES`) | `VPinballX_BGFX64.exe` (BGFX), `VPinballX64.exe` (DirectX 9), `VPinballX_GL64.exe` (OpenGL, `vr: True`). Same list as `main`. |
| Version helpers | `vpxsetup.py`: `vpx_file_version()`, `vpx_version()`, `vpx_is_bgfx()`, `vpx_player()`, `vpx_exe_for()` | Enough to tell 10.8 from 10.9; no new `vpx_is_10_8` helpers are strictly needed. |
| `VPX_MIN = (10, 8, 0)` | `vpxsetup.py:31` | Same value on both branches. |
| 10.8 OpenGL VR sibling lookup | `vpxsetup.py:278-290` (`legacy_vr_exe`) | Accepts only a 10.8 OpenGL build (`build[:2] == VPX_MIN[:2]`). |
| Launcher resolves any player | `play_spike2.py:223-237` (`resolve_vpx`) | For VR on a non-BGFX exe it switches to the 10.8 OpenGL sibling. |
| Legacy (DX9/OpenGL) launch branch | `play_spike2.py:550-564` (in `play()`) | `-ExtMinimized`, `-DisableTrueFullscreen`, `b2s_disabled_ini()`, `vr_ini()`. This is the WSL-runtime launch path, not `play_native()`. |
| INI helpers | `tools/spike2_emu/vpx/padvpx.py:321-367` | `vpx_ini_path()` (root `%APPDATA%\VPinballX\VPinballX.ini`), `vpx_ini_get()`, `vpx_ini_values()`, `vpx_ini_set()` **already exist on 0.8.x**. |
| 10.8 INI copy for B2S-disabled runs | `play_spike2.py:322-324` (`b2s_disabled_ini`) | Docstring "Copy the user's 10.8 INI…"; identical on both branches. |
| Table maps | `padvpx.fitting()`, `spike2_vpx/player.py` | Match table scripts, not VPX versions. Tables whose map needs a 10.9-only table copy (native LCD flasher `ctrl://spike2lcd/display`) need checking per table; see `Docs/Supported-Tables.md`. |

---

## Hard 10.9 Gates That Block 10.8

| Location | Gate |
|---|---|
| `vpxsetup.py:108` | `NATIVE_LCD_MIN_BUILD = (10, 9, 0, 7092)` |
| `vpxsetup.py:194-196` | `native_lcd_build_supported()`: version ≥ 10.9.0.7092 |
| `vpxsetup.py:198-213` | `native_player_supported()`: BGFX **and** `version[:2] == (10, 9)` **and** ≥ 7092 **and** AMD64 PE header |
| `vpxsetup.py:~227-231` | `install_native_lcd()` / `native_lcd_user_folder()`: plugin goes under `%APPDATA%\VPinballX\10.9\plugins\spike2lcd`; skipped unless BGFX and the build is supported |
| `play_spike2.py:363-369` | `bgfx_ini()` hard-codes `%APPDATA%\VPinballX\10.9\VPinballX.ini` (portable INI fallback). Only called for BGFX players. |
| `play_spike2.py:430-443` | `require_native_lcd()`: "requires the VPX 10.9 BGFX beta" / "requires VPX BGFX 10.9.0.7092 or newer"; VR also needs an OpenXR runtime |
| `play_spike2.py:528` | `play()`: BGFX VR without the native LCD → "SPIKE 2 VR requires VPX 10.8 OpenGL for Stern LCD capture." |
| `play_spike2.py:607-617` | `play_native()`: `native_player_supported()` → "Native SPIKE 2 play requires VPX 10.9 BGFX x64, build 7092 or newer."; then **always** calls `require_native_lcd()` |
| `play_spike2.py:776-782` | `main()`: the same gate whenever a native runtime is configured |
| `spike2_vpx_setup.py:161-180` | `choose_vpx()`: "That folder has no VPinballX_BGFX64.exe…" and "Choose VPX 10.9 BGFX x64 build 7092 or later in the 10.9 family." |
| `spike2_vpx_setup.py:192-217` | `_saved_vpx_executable()` / `vpx_executable()` accept only BGFX; `vpx_choices()` returns only `VPX_BGFX`; `vpx_folder()` default needs `VPX_BGFX` |
| `spike2_vpx_setup.py:251-283` | `check_vpx()`: "Missing", "Needs attention", and "Repair needed" if the LCD plugin isn't installed |
| `spike2_vpx_setup.py:285-317` | `vr_status()`, `native_lcd_available/selected/wanted()`: BGFX + native LCD only |
| `spike2_vpx/player.py:751-769` | `Player._play()`: needs a native runtime, `check_vpx() == "Ready"` and a BGFX exe; calls `require_native_lcd()`, then `play_native()` (`:803-804`) |
| `tools/spike2_emu/vpx/padcontroller.py:3547-3550` | `Spike2Vpx.Controller` direct (native) mode: "Use VPX 10.9 BGFX x64 build 7092 or newer with the SPIKE 2 LCD plugin." |
| `padcontroller.py:~1877-2043` | DOF/INI/libdof discovery hard-coded to `%APPDATA%\VPinballX\10.9` |
| `padcontroller._vpx_10_9_info()` → `spike2_vpx/cabinet.py` `backglass_available()` | Backglass availability also checks the 10.9 B2S plugin DLL |
| `spike2_vpx/dof_migration.py:31, ~576-773` | `UPSTREAM_VPX_BUILD = "10.9.0.7092"`; resolves `<dir>/VPX_BGFX`; prefs `…\VPinballX\10.9`. Imports *from* 10.8 DOF config, never writes for 10.8 |
| `spike2_vpx/dof.py` (UI text) | Copy assumes VPX 10.9 throughout (not a runtime gate) |

---

## The LCD Problem for VPX 10.8

On 0.8.x, `play_native()` always calls `require_native_lcd()`, so the Stern LCD only reaches the user through the `spike2lcd` plugin inside VPX 10.9 BGFX. VPX 10.8 cannot load that plugin. The options:

1. **Native runtime's own display window (recommended to prototype).** `native_session.NativeLaunch` can already show its own `unspike-display` window. When `display_rect` is set, it clears `PAD_NATIVE_LCD_HIDE`, sets `PAD_NATIVE_LCD_NO_CAPTURE=1`, and `place_display()` pins the window topmost at that rectangle (`native_session.py:353-359`, `:578-594`). `play_native()` already sets `launch.display_rect = vpx_lcd.placement_target()` outside VR. A 10.8 path could skip `require_native_lcd()` and always show this window:
   - Cabinets with an LCD monitor: place it on `vpx_lcd.placement_target()` (code exists).
   - Desktop with no placement target: needs a new placement rule, such as a windowed overlay like the legacy `vpx_lcd.windowed_overlay()` path. **Not implemented.**
2. **Revive the WSL runtime + `vpx_lcd` capture path** (how `main` does it). The 0.8.x `play()` still has the code, but this brings back WSL, which 0.8.1 uninstalls. Not recommended.
3. **Port the LCD plugin to 10.8.** Not possible; VPX 10.8 has no plugin API of this kind.

The 10.8 plan depends on option 1. **Prototype it before committing to the rest.**

---

## Plan: Add VPX 10.8 Support to develop/0.8.x (keeping 10.9 unchanged)

### Goal

Add VPX 10.8 (x64, DirectX 9 `VPinballX64.exe` and/or OpenGL `VPinballX_GL64.exe`) as a supported player in 0.8.x, using the Windows-native runtime, while keeping VPX 10.9 BGFX behavior byte-for-byte unchanged. 10.8 users get a limited experience: no native LCD plugin, no libdof DOF migration, VR out of scope at first.

### Design Principles

1. **10.9 support is frozen.** Every 10.9 code path keeps its current gates and messages; 10.8 handling is added as a separate branch keyed on `vpx_is_bgfx(exe)` / `vpx_file_version(exe)[:2]`.
2. **Derive the version, don't store it.** Setup already saves `settings["vpx_exe"]` and `settings["vpx_dir"]`, so the version is read from the exe each time. A separate `vpx_version` setting would only drift out of sync.
3. **Root INI for 10.8, `10.9/` INI for BGFX.** This is already how the code works: the legacy branch of `play()` uses the root INI (`vpx_ini_path()`), and `bgfx_ini()` is only used for BGFX. `bgfx_ini()` does not need to become version-aware.
4. **Never write a 10.8 INI or DOF config from the 10.9 code.** `dof_migration` already treats 10.8 config as read-only source data; keep that.

### Files to Change

#### 1. `tools/spike2_emu/vpx/vpxsetup.py`

- Add `legacy_native_player_supported(exe)` (name TBD): **not** BGFX, `vpx_file_version(exe)[:2] == (10, 8)`, AMD64 PE. Reuse the PE check by moving it out of `native_player_supported()` into a private `_is_amd64_pe()`.
- Leave `native_player_supported()`, `native_lcd_build_supported()`, `install_native_lcd()`, `legacy_vr_exe()` and `VPX_MIN` unchanged.
- No new exe-name constants are needed; `VPX_EXES` already lists the 10.8 players.

#### 2. `tools/spike2_emu/vpx/play_spike2.py`

- `play_native()`: accept `native_player_supported(exe) or legacy_native_player_supported(exe)`. For 10.8, skip `require_native_lcd()` / `require_native_lcd_flasher()` and make sure `launch.display_rect` is set so the runtime shows its own LCD window (see [The LCD problem](#the-lcd-problem-for-vpx-108)). Use the legacy launch flags (`-ExtMinimized`, plus `-DisableTrueFullscreen` when overlaying) and `b2s_disabled_ini()` instead of `bgfx_launch_ini()`.
- `main()` (`:776-782`): same widened check when a native runtime is configured.
- `bgfx_ini()`, `bgfx_launch_ini()` (including `dof_backend`), `check_controller(native=…)`: **unchanged**.
- CLI help: `--vr` stays 10.9 BGFX/OpenXR for native play; `--native-lcd` help is already 10.9-only. Add a note to the `--vpx-exe` help that 10.8 x64 is accepted for desktop play.

#### 3. `tools/spike2_emu/vpx/padcontroller.py`

- Direct (native) mode gate at `:3549`: also accept `legacy_native_player_supported(player)`; skip the `native_lcd_installed()` requirement for 10.8.
- DOF/INI discovery hard-coded to `%APPDATA%\VPinballX\10.9` (`~1877-2043`): use the root INI / legacy DirectOutput for a 10.8 player, or turn the controller's DOF ownership off for 10.8 (see design decision 1).

#### 4. `spike2_vpx_setup.py`

- `choose_vpx()`: accept a BGFX exe that passes `native_player_supported()` (unchanged), **or** a `VPinballX64.exe` / `VPinballX_GL64.exe` that passes `legacy_native_player_supported()`. When a folder is chosen, prefer BGFX, then DX9. Update the error text to name both options.
- `_saved_vpx_executable()`, `vpx_executable()`, `vpx_choices()`, `vpx_folder()`: stop requiring BGFX; list every valid player in the folder.
- `check_vpx()`: keep the 10.9 branch as is. Add a 10.8 branch that returns "Ready" with "VPX 10.8.x · <folder> · Native LCD unavailable (VPX 10.9 only) · VR unavailable", and skips plugin install/repair.
- `vr_status()`, `native_lcd_available()`, `native_lcd_selected()`, `native_lcd_wanted()`: return unavailable for 10.8 (they mostly do already, through `vpx_is_bgfx()`).
- `check_dof()` / `dof_backend()`: for 10.8, report the legacy DirectOutput state (or "DOF migration requires VPX 10.9") and don't offer native libdof or migration. Keep the `"dof"` row in `ROWS`.

#### 5. `spike2_vpx/player.py`

- `Player._play()` (`:751-804`): change the "Choose Visual Pinball X 10.9 BGFX x64 in Setup." messages to version-neutral text, and call `require_native_lcd()` only for BGFX. The Windows-native runtime stays required.
- Table maps / `supported_tables()`: no change. Flag maps that depend on a 10.9-only table copy (native LCD flasher) as unavailable on 10.8.

#### 6. `spike2_vpx/cabinet.py`

- `backglass_available()`: for a 10.8 player, require only B2S COM registration (the 0.7.x behavior); keep the `_vpx_10_9_info()` plugin check for 10.9.

#### 7. `spike2_vpx/dof.py`, `spike2_vpx/dof_migration.py`, `spike2_vpx/dof_config.py`

- No functional change; migration stays 10.9-only. `dof.py` needs UI text for a 10.8 selection ("DOF migration requires VPX 10.9 BGFX"). Check that `assess_dof_setup()` handles a non-BGFX `vpx_exe` cleanly instead of resolving `<dir>/VPX_BGFX`.

#### 8. Docs

- `Docs/Release-Notes-*` for the release that ships this: replace "VPX 10.8 is no longer supported" with the 10.8 feature limits.
- `Docs/Supported-Tables.md`: mark tables that need 10.9 (native LCD flasher table copies).

### Features by VPX Version (target)

| Feature | 10.8 (target) | 10.9 BGFX 7092+ |
|---------|---------------|-----------------|
| Desktop table play (Windows-native runtime) | Yes, LCD in the runtime's own window | Yes |
| Stern LCD via `spike2lcd` plugin | No | Yes |
| LCD on a cabinet LCD monitor | Yes, via `display_rect` / `placement_target()` (to be checked) | Yes |
| Backglass (B2S) | Yes, through B2S COM | Yes |
| Legacy DirectOutput DOF | Yes (to be checked with the controller's DOF ownership) | Yes |
| Native libdof / DOF migration | No | Yes |
| VR | No at first. The kit still has a 10.8 OpenGL VR path (`legacy_vr_exe`, `vpx_lcd.VrLcd`), but it runs on the WSL runtime | Yes (OpenXR + native LCD) |
| Cabinet light strips (DOF) | To be confirmed: works through legacy DirectOutput on `main` | Yes |

### Implementation Steps

1. **Prototype the LCD.** Launch a 10.8 x64 player through `play_native()` with `require_native_lcd()` skipped and `display_rect` set. Confirm the `unspike-display` window, input, sound, and the controller's direct mode.
2. Add `legacy_native_player_supported()` and the shared PE check to `vpxsetup.py`.
3. Widen the gates in `play_native()`, `play_spike2.main()` and `padcontroller` direct mode; use the legacy launch flags and INI for 10.8.
4. Choose the desktop LCD placement for 10.8 when there is no cabinet LCD monitor.
5. Update `spike2_vpx_setup.py` (choose/check/executable/choices) and `player.py` messages.
6. Update `cabinet.backglass_available()` and the 10.8 handling in `check_dof()`.
7. Update help text, UI copy, release notes and `Supported-Tables.md`.
8. Add tests (below).

### Testing

Existing suites that must stay green unchanged (the 10.9 freeze):

- `tests/test_play_spike2.py`: `resolve_vpx`, `bgfx_ini` / `bgfx_launch_ini`, `play` / `play_native`, `require_native_lcd`
- `tests/test_spike2_vpx_setup.py`: `choose_vpx`, `check_vpx`, `vpx_executable`, VR/native LCD status, DOF backend
- `tests/test_player_workflow.py`: `Player._play`
- `tests/test_dof_migration.py`, `tests/test_dof_config.py`, `tests/test_dof_delivery.py`, `tests/test_pad1571_cabinet_strips_dof.py`
- `tests/test_vrfit.py`, `tests/test_vr_lcd.py`, `tests/test_native_windows.py`, `tests/test_native_latency.py`, `tests/test_native_cache.py`

New tests:

- `vpxsetup`: `legacy_native_player_supported()` true for 10.8 x64 DX9/OpenGL; false for BGFX, 10.9, non-AMD64, unreadable version. (No test module targets `vpxsetup.py` directly today; add one or extend `test_play_spike2.py`.)
- Setup: `choose_vpx()` accepts 10.8 x64, still rejects 10.9 < 7092 with the existing message, and prefers BGFX when both are in the folder. `check_vpx()` returns "Ready" for 10.8 without installing the plugin.
- Launch: for 10.8, `play_native()` doesn't call `require_native_lcd()`, uses the root INI, never touches `10.9\VPinballX.ini`, and sets `display_rect`.
- Controller: direct mode accepts 10.8 without the LCD plugin.
- Regression: with a 10.9 exe selected, launch arguments and the INI temp copy are identical to before.

Manual: 10.8 and 10.9 installed side by side, switching between them in Setup. Confirm neither INI is changed by a run with the other.

---

## Key Differences Between Branches (inventory)

Verified with `git show main:<path>` against the 0.8.x working tree. In every row **0.8.x added** the item after the 0.7.2 split; `main` never had it. Nothing was removed from `main`.

### 1. DOF (`dof_migration.py`, `dof.py`, `dof_config.py`)

| | 0.8.x | main |
|---|---|---|
| `spike2_vpx/dof_migration.py` | 2,521 lines: VPX 10.9 native libdof discovery, compatibility check, migration, rollback | Absent |
| `spike2_vpx/dof.py` | 1,059 lines: backend choice (auto/native/legacy/disabled), migration dialogs, import/repair/refresh/rollback | 212 lines: "Cabinet light strips" through DirectOutput (Expression Lighting) |
| `spike2_vpx/dof_config.py` | 899 lines: cabinet auto-configuration with INI sync | 105 lines: read-only cabinet preview |

VPX 10.8 uses legacy DirectOutput through COM (`DirectOutputComObject.dll`), not native libdof.

### 2. Native player (`vpxsetup.py`, `play_spike2.py`)

| | 0.8.x | main |
|---|---|---|
| `native_player_supported(exe)` | BGFX + `(10, 9)` + ≥ 7092 + AMD64 PE | Absent |
| `play_native()` | Present; "Native SPIKE 2 play requires VPX 10.9 BGFX x64, build 7092 or newer." | Absent (WSL runtime only) |
| `bgfx_launch_ini()` | Has `dof_backend="auto"` (turns `Plugin.DOF` off in the temp INI) | No `dof_backend` |
| `check_controller()` | `check_controller(*, native=False)` | `check_controller()` |
| `legacy_vr_exe()`, `VPX_MIN = (10, 8, 0)` | Present | Present (identical) |

### 3. VPX INI handling (`padvpx.py`, `play_spike2.py`)

| | 0.8.x | main |
|---|---|---|
| `padvpx.vpx_ini_path/get/values/set` | **Present** (`padvpx.py:321-367`) | Present |
| `play_spike2.player_ini(exe)` | Absent; `bgfx_ini(exe)` (10.9 subfolder, portable fallback) | Present (10.9 subfolder for BGFX, portable fallback) |
| `_effective_bgfx_ini`, `_cli_ini_path`, `_strip_ini_args` | Present (`-ini` CLI override wins) | Absent |
| `b2s_disabled_ini()` "Copy the user's 10.8 INI" | Present | Present (identical) |

### 4. Table maps (`padvpx.py`, `player.py`)

0.8.x adds `user_maps` to `padvpx.fitting()` and `player.supported_tables()`, plus `imported_shadow_fits()`, `matches_table_script()`, `shadow_output()`, `user_table_maps()`, `player.shadow_map_identity()` and `player.read_map_for_import()`. None of these depend on the VPX version.

### 5. Setup (`spike2_vpx_setup.py`)

| | 0.8.x (448 lines) | main (681 lines) |
|---|---|---|
| `ROWS` `"dof"` | Present | Absent |
| VPX link | `VPX_NATIVE_RELEASES = "https://github.com/vpinball/vpinball/releases"` | `VPX_RELEASE = "https://github.com/vpinball/vpinball/releases/tag/v10.8.0-2051-28dd6c3"` |
| Imports | `dof_migration`, `payloads`, `native_session`, `padlaunch` | `payloads`, `runtime`, `storage`, `wsl_up` |
| WSL | None | `DISTRO = "SPIKE2-VPX"`, `REINSTALL_RUNTIME`, WSLg session wait |

Setup on `main` is the larger file because it manages the WSL distro.

### 6. Cabinet / backglass (`cabinet.py`)

0.8.x `backglass_available()` checks B2S COM registration **and** the VPX 10.9 plugin DLL via `padcontroller._vpx_10_9_info()` (which only exists on 0.8.x). `main` checks B2S COM only.

### 7. Storage and native cache (`storage.py`, `native_cache.py`)

0.8.x adds `native_image_dir()`, `NATIVE_CACHE_NAME`, `NATIVE_CACHE_SETTING`, `plain_directory()`, `cached_raw_files()`, and the `spike2_vpx/native_cache.py` module (151 lines).

### 8. Player (`player.py`)

0.8.x: `supported_tables(user_maps=None)`, `read_map_for_import()`, `shadow_map_identity()`, native image management in `install_image()`, `inspect_image(path, expected=None)` using `native_session` / `native_card`, `managed_card()` using `storage.native_image_dir()`, and `_play()` → `play_native()`.
main: WSL-based `inspect_image(path)` (`inspect_vpx_card.py`), compact import naming in `install_image()` / `managed_card()`.

### 9. CLI (`play_spike2.py` `main()`)

| Option | 0.8.x | main |
|---|---|---|
| `--vr` | "Play in VR with VPX 10.9 BGFX x64 and OpenXR" | "Play in VR with VPX 10.8 OpenGL or 10.9 BGFX and Native Stern LCD" |
| `--native-lcd` | "Use the bundled Stern LCD plugin in VPX 10.9 BGFX (automatic in native play)" | "Use the optional Stern LCD plugin in the VPX 10.9 BGFX beta" |
| `--native-runtime` | "Path to the SPIKE 2 VPX native runtime" | Absent |
| `NativeLaunch` / `play_native()` | Present | Absent |

### 10. Native-only files (present on 0.8.x, absent on main)

`spike2_vpx/dof_migration.py`, `spike2_vpx/native_cache.py`, `tools/spike2_emu/vpx/native_card.py` (439 lines), `native_rig.py` (246), `native_session.py` (601), `native-tested-builds.json`.

---

## Rejected Alternative: Port `main`'s Approach

An earlier draft of this document proposed deleting the files in section 10, removing `native_player_supported()`, simplifying DOF to cabinet strips, and pointing Setup at the 10.8 release. That would turn 0.8.x back into the 0.7.x WSL design: it removes native play, the native LCD and DOF migration for **10.9** users too, which breaks the "10.9 frozen" goal. It also needs the WSL runtime that 0.8.1 uninstalls. **Not recommended.** Use the plan above.

---

## Design Decisions Needed

1. **DOF ownership for 10.8.** On 10.9, `Spike2Vpx.Controller` owns the DOF hardware during play, and `bgfx_launch_ini()` turns `Plugin.DOF` off in the temp INI. For 10.8, should the controller drive legacy DirectOutput, or should table/B2S DirectOutput own it, with SPIKE 2 DOF off?
2. **Desktop LCD placement for 10.8** when no cabinet LCD monitor is set: a windowed overlay, a user-placed window, or 10.8 limited to cabinets?
3. **Which 10.8 builds:** DX9 only, or DX9 and OpenGL? A minimum 10.8 build (e.g. 10.8.0 2051)?
4. **10.8 VR:** out of scope (recommended), or bring back the OpenGL `VrLcd` path on the native runtime later?
5. **Release positioning:** is 10.8 "supported" or "best effort / legacy" in the release notes and Setup UI?

---

## Risks and Considerations

- **10.9 regressions.** Widening shared gates (`play_native()`, controller direct mode, Setup) is the main risk. Keep the 10.9 branches textually unchanged and add the 10.8 branches next to them.
- **Side-by-side installs.** 10.8 and 10.9 are often in the same or neighboring folders. `choose_vpx()` must prefer BGFX the same way it does today, so existing 10.9 users aren't switched silently.
- **INI isolation.** 10.8 reads `%APPDATA%\VPinballX\VPinballX.ini`; 10.9 BGFX reads `%APPDATA%\VPinballX\10.9\VPinballX.ini` (or a portable INI). Temp INI copies and `keep_vpx_changes()` must write back only to the INI of the player that ran.
- **LCD quality on 10.8.** The runtime's own window floats above VPX rather than rendering inside the backbox. Check fullscreen VPX z-order, focus, and multi-monitor setups.
- **Table copies.** Some maps change the table for the 10.9 native LCD flasher; these may not apply to 10.8.
- **Support load.** A second VPX family doubles the Setup and diagnostics combinations (`support.py` reports should include the VPX family).

---

## References

- `develop/0.8.x` (this branch): VPX 10.9 BGFX x64 7092+ only
- `main`: 0.7.x line (0.7.4), VPX 10.8 + optional 10.9 BGFX beta, WSL runtime
- Merge base `6149d5a6a`: "Prepare the 0.7.2 stable release"
- `Docs/Release-Notes-0.8.1-beta.md`: "VPX 10.8 is no longer supported…"; requires 10.9 BGFX x64 build 7092+; uninstalls 0.7.x and its WSL runtime
- `Docs/Supported-Tables.md`: per-table VPX builds tested (e.g. "VPX 10.9.0.7122")
- `tools/spike2_emu/vpx/native-tested-builds.json`: 10.9 build test catalog
- VPX 10.8 release used by 0.7.x Setup: https://github.com/vpinball/vpinball/releases/tag/v10.8.0-2051-28dd6c3
