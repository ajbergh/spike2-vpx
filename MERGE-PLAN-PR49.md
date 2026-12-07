# Merge Plan: PR 49 into `feature/vpx-10.8-native`

**PR:** #49 — "0.8.x Support Native DOF without B2S and map Stern cabinet events" (author: goldshlager, branch: `fix/dof-integration`)
**Target branch:** `feature/vpx-10.8-native` (current branch, 5 commits ahead of `develop/0.8.x`)
**PR base branch:** `develop/0.8.x` at commit `1072191`
**PR merge status:** `CONFLICTING` against its own base
**Date:** 2026-12-07

---

## Situation Summary

PR 49 adds Native DOF support for prepared SPIKE2-VPX tables with B2S disabled, Stern event mapping, expression lighting, matrix lettering, per-cabinet configuration, and a support-report infrastructure. It was authored against `develop/0.8.x`, but you want it merged into `feature/vpx-10.8-native` (the next major release branch).

A test merge of PR 49 into `feature/vpx-10.8-native` produced **13 files with conflicts**. The PR also bundles release-prep changes (VERSION 0.7.3/0.7.4, README download links, installer script version) that conflict with your branch's `0.8.2` release line.

---

## Phase 1: Preparation

### 1.1 Create a dedicated merge branch

```powershell
git checkout -b merge/pr49-dof-native feature/vpx-10.8-native
```

Do not merge directly into `feature/vpx-10.8-native` yet. Validate on the merge branch first.

### 1.2 Handle uncommitted changes

The working tree has uncommitted changes in `tests/test_spike2_vpx_setup.py` (geometry checks for table test buttons). Either:

- Commit them: `git add tests/test_spike2_vpx_setup.py && git commit -m "Add window geometry checks to table test"` 
- Or stash them: `git stash push -m "WIP: table test geometry checks" tests/test_spike2_vpx_setup.py`

### 1.3 Fetch PR 49 locally

```powershell
git fetch origin pull/49/head:pr49-merge-test
```

### 1.4 Verify PR base

Confirm PR 49 was built against `develop/0.8.x` at `1072191` (as stated in the PR description). Your feature branch is 5 commits ahead of that point:

```
0c83cc8b6 Preserve aligned node records during firmware profile derivation
1c47f6eb0 Record local table test results from Supported Tables
8eca18e52 Track VPX player compatibility per table map
fcd1875ac Share DOF configuration across VPX 10.8 and 10.9
7a0a2e43d Support VPX 10.8 with the Windows-native runtime
```

---

## Phase 2: Execute the Merge

### 2.1 Start the merge

```powershell
git merge --no-commit --no-ff pr49-merge-test
```

Expected result: automatic merge fails with conflicts in 13 files.

### 2.2 Conflict resolution strategy (13 files)

**General rule:** Keep the `feature/vpx-10.8-native` (HEAD / `--ours`) version where it represents the 0.8.2 release line. Cherry-pick the PR's additive DOF/support-report logic on top. Do **not** accept the PR's version bumps (0.7.3/0.7.4) over your branch's 0.8.2.

| File | Conflict nature | Resolution approach |
|------|----------------|---------------------|
| `VERSION` | HEAD: `0.8.2` vs PR: `0.7.4` | Keep `0.8.2`. The PR's 0.7.3/0.7.4 release notes are superseded by your 0.8.x work. |
| `README.md` | Download links + release notes for 0.7.2→0.7.3→0.7.4 | Keep HEAD's 0.8.2 section. Optionally add a note about Native DOF support from the PR. |
| `scripts/build-windows-installer.ps1` | `-AppVersion 0.8.2` vs `0.7.4` | Keep `0.8.2`. |
| `spike2_vpx/support.py` | 8 conflict hunks: `private()`, `trough_line()`, `launches()`, `settings_lines()`, `vpx_display_lines()`, `report()` | Keep HEAD's `private()` (with `str(home).replace("\\", "\\\\")`), `trough_line()` (with `isinstance` guard), `launches()` (with `LAUNCH_LINES` slicing), `settings_lines()` (with `legacy_vpx`, `dof_backend`, `vpx_display_lines`), and `report()` (with DOF diagnostics, redaction, native logs). Add PR's `REPORT_NAME`, `LAUNCHES`, `LAUNCH_LINES`, `SESSION_BYTES` constants if not already present. |
| `spike2_vpx/player.py` | `import vpxsetup`, `LAUNCH/BEGINS` constants, `play()` logging wrapper | Keep HEAD's version; add PR's `import vpxsetup` and `LAUNCH, BEGINS` constants if missing. Merge in PR's `play()` logging wrapper (step timing, "before play began"). |
| `spike2_vpx/cabinet.py` | `describe()` function | Auto-merged cleanly. Keep it — used by player.py launch logging. |
| `tests/conftest.py` | Add/add: two different implementations | Keep HEAD's full conftest (log redirection, `wait_for_output` fixture). Add PR's `LOCALAPPDATA` redirect if not already covered. |
| `tests/test_player_workflow.py` | 2 conflict hunks: `play_through` helper + support report test | Keep HEAD's `play_through` (uses `prepare_launch_table`/`play_native`). Add PR's new support report tests. |
| `tests/test_play_spike2.py` | VR player title tests (`is_vr_player_title`, `is_lcd_window`) | Keep HEAD's tests (VR focus hand-back, native LCD window). Important for 10.8-native work. |
| `tools/spike2_emu/vpx/padcontroller.py` | `PLAYER_TITLES`, `VR_PLAYER_TITLE`, `NATIVE_LCD_TITLE`, `is_vr_player_title`, `is_lcd_window`, `find_player_window` | Keep HEAD's versions (VR_PLAYER_TITLE, NATIVE_LCD_TITLE, is_vr_player_title, is_lcd_window, find_player_window with `unique` param). Needed for 10.9 VR focus hand-back. |
| `tools/spike2_emu/vpx/play_spike2.py` | `legacy_vpx_ini` vs `b2s_disabled_ini`, `bgfx_launch_ini` source | Keep HEAD's `legacy_vpx_ini`, `legacy_launch_ini`, `b2s_disabled_ini`, `_cli_ini_path`, `_strip_ini_args`. Keep PR's `player_ini()` and `_effective_bgfx_ini()` if additive. In `bgfx_launch_ini`, keep HEAD's `source = _effective_bgfx_ini(exe, vpx_arguments)`. |
| `Spike2Vpx.pyw` | `show_credits()` vs `save_support_report()` | Keep HEAD's `show_credits()`. Add PR's `save_support_report()` as a separate method (different features). |
| `Docs/User-Guide.md` | Support report section ("Preview support report" vs "Save support report…") | Keep HEAD's "Preview support report" text. Add PR's "Save support report…" description as additional detail. |

### 2.3 Resolve conflicts

For each conflicted file, use `git checkout --ours <file>` or `git checkout --theirs <file>` as a starting point, then hand-edit to combine both sides' changes. After editing each file:

```powershell
git add <file>
```

### 2.4 Complete the merge

```powershell
git commit -m "Merge PR 49: Native DOF support and support report"
```

---

## Phase 3: Validation

### 3.1 Run the Windows test suite

```powershell
python -m pip install -r requirements-dev.txt -r requirements-windows.txt
python -m pytest -q
```

### 3.2 Run DOF-specific tests

```powershell
python -m pytest tests/test_dof_delivery.py tests/test_dof_migration.py tests/test_native_cache.py tests/test_native_windows.py tests/test_native_reference.py -q
```

### 3.3 Run Linux runtime tests

```powershell
python -m unittest discover -s tests -p 'test_*_linux.py' -v
```

### 3.4 Verify uncommitted geometry changes still pass

```powershell
python -m pytest tests/test_spike2_vpx_setup.py -q
```

### 3.5 Run the Windows installer workflow

Trigger via `workflow_dispatch` or push to the merge branch to validate the installer builds with `0.8.2`.

### 3.6 Physical hardware test (per PR author's note)

The PR author states the automatic DOF configuration "still needs a live Windows test across different cabinet layouts." Test with Metallica and Iron Maiden on physical hardware before considering the release ready.

---

## Phase 4: Merge to `feature/vpx-10.8-native`

### 4.1 Merge the validated branch

```powershell
git checkout feature/vpx-10.8-native
git merge --no-ff merge/pr49-dof-native
git push origin feature/vpx-10.8-native
```

### 4.2 Close PR 49

PR 49 targets `develop/0.8.x`, which is not where you're merging. Close it on GitHub. Optionally open a new PR from `feature/vpx-10.8-native` if you want review before the final merge.

---

## Key Risks

1. **Version mismatch:** PR 49 bumps VERSION to 0.7.4; your branch is at 0.8.2. Do not let the PR's version bumps win — they would regress your release line.
2. **Support report divergence:** Both branches reworked `support.py` independently. HEAD's version includes DOF diagnostics, redaction, and native log excerpts that the PR's version lacks. Merge carefully to keep all functionality.
3. **Test infrastructure divergence:** `tests/conftest.py` was rewritten differently on each branch. Keep HEAD's more complete version.
4. **PR already conflicting against its own base:** PR 49 needs conflict resolution regardless of target branch. The conflicts are real and must be resolved manually.
5. **No live Windows test yet:** The automatic DOF configuration needs a live Windows test across different cabinet layouts before release.

---

## Recommended Next Step

Proceed with the merge on branch `merge/pr49-dof-native`, resolving all 13 conflicts per the strategy above, then validate with the test suite before merging into `feature/vpx-10.8-native`.