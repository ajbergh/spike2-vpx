# Plan: Bring PR 49's Native DOF work into `release/0.8.2`

**PR:** #49, "0.8.x Support Native DOF without B2S and map Stern cabinet events" (author: goldshlager, head `fix/dof-integration` @ `f18c65a48`)
**Target branch:** `release/0.8.2` (6 commits ahead of `develop/0.8.x`, which is still at the PR's stated base `1072191`)
**PR state:** open, `CONFLICTING` / `DIRTY`
**Verified:** 2026-12-07 (git history, `git merge-tree`, and a scripted 3-way merge of the zip contents)

> **Recommendation: do not merge PR 49. Port its Native DOF changes onto `release/0.8.2` as a normal commit and credit goldshlager (`Co-authored-by`, release notes, a closing comment on the PR).** Reasons are in the next section. This replaces the earlier plan, which resolved 13 conflicts by hand.

---

## What the PR actually contains

The earlier plan assumed the PR's diff contained the Native DOF source code. **It does not.**

| Part of the PR | Author | What it is | Already in `release/0.8.2`? |
|---|---|---|---|
| `SPIKE2-Native-DOF-GitHub-Web-Upload.zip` (single commit `f18c65a48`, "Add files via upload", 377 KB) | goldshlager | **The entire Native DOF change**, as a zip of 47 files (DOF config/migration, new `native_dof_overlay.py`, 31 table maps, padcontroller, play_spike2, tests). A git merge adds only the zip, never the code. | No |
| 11 commits and merges from the `main`/0.7.x line (#39 support report, #40 0.7.3 release, #41 VR focus, #42 0.7.4 release) | tonyrobots | Support report, VR focus hand-back, release prep | **Yes, in 0.8.x form.** `support.py` on HEAD already has `LAUNCH_LINES`/`SESSION_BYTES` (also present at `1072191`). `is_vr_player_title`, `VR_PLAYER_TITLE` and `NATIVE_LCD_TITLE` are already in HEAD's `padcontroller.py` and tests. Only the 0.7.3/0.7.4 release notes are missing, and they belong to the 0.7.x line. |

Consequences:

- **The merge base is `6149d5a6a` (0.7.2 stable), not `1072191`.** The PR branch grew from `main`, so a merge pulls in 0.7.x release history that 0.8.x does not want. That is the source of the VERSION, README, installer-script and release-note conflicts.
- A trial merge (`git merge-tree`) gives **12 conflicted files**, not 13. `spike2_vpx/cabinet.py` and `tools/spike2_emu/vpx/padlaunch.py` auto-merge. Every one of the 12 conflicts is on the tonyrobots side, which HEAD already supersedes. The one piece of real DOF work (the zip) is not part of the merge at all.
- Resolving those 12 conflicts would be effort spent on code that has no value, and it would still leave the DOF work un-applied.

## Why port instead of merge

| | Merge PR as-is | Port the zip contents (recommended) |
|---|---|---|
| Brings in Native DOF code | No, only the zip file | Yes |
| Conflicts to resolve | 12 files, all low value | **3 files, 5 hunks** (below) |
| Drags in 0.7.x history | Yes (version bumps, release notes) | No |
| Commits a binary zip into the repo | Yes, permanently in history | No |
| Credit to author | Preserved in PR history | Preserved with `Co-authored-by`, release notes and a PR comment |

Scripted 3-way merge result (base = `1072191`, ours = `HEAD`, theirs = the zip's file):

- **Applies cleanly** (HEAD side unchanged, or non-overlapping edits): `dof_config.py`, `dof_migration.py`, `padcontroller.py`, `padcabinet.py`, `native_rig.py`, `native_session.py`, `Docs/User-Guide.md`, `tests/test_dof_config.py`, `tests/test_dof_delivery.py`, all 31 `*.shadow.json` / `*.vpxmap.json` maps.
- **New files, no conflict:** `spike2_vpx/native_dof_overlay.py`, `tools/spike2_emu/vpx/native_dof_extra_toys.py`, `tests/test_native_dof_overlay.py`, `tests/test_native_dof_hotfix.py`.
- **Real conflicts (3 files):**
  1. `tools/spike2_emu/vpx/play_spike2.py`: 2 hunks. The first is HEAD's `prepare_launch_table(...)` against the PR's new `_shadow_native_dof()`. They are independent additions, so **keep both**. Check the second hunk when it is open.
  2. `tools/spike2_emu/vpx/native_card.py`: 2 hunks. The PR hardcodes `schema = 9` and builds the cache key inline, but HEAD has since moved this into `_profile_key()` using `PROFILE_SCHEMA = 9` plus `nbdir.HEADER`. **Keep HEAD's `_profile_key`. Bump `PROFILE_SCHEMA` to 10**, because both sides now claim "9" for different profile shapes (HEAD's aligned-node change and the PR's `device_table`). Keep the PR's added `device_table` argument. Keep HEAD's `if saved is not None and nodes:` guard ("retry failed derivation next launch").
  3. `tests/test_native_reference.py`: 1 hunk. Use `native_card._profile_key(identity, game)` as HEAD does, not the PR's hardcoded `[9, identity, game]` hash.

## What the earlier plan got wrong

- **Wrong premise:** it said the PR adds DOF code to `support.py`, `player.py`, `padcontroller.py` etc. Those diffs are tonyrobots's 0.7.x work. HEAD already has equivalents.
- **Conflict count:** 12 real conflicts, not 13. It listed `cabinet.py` as one of the 13 while also saying it auto-merged.
- **Uncommitted changes:** it claimed `tests/test_spike2_vpx_setup.py` has uncommitted geometry-check edits. The working tree only has `MERGE-PLAN-PR49.md` modified. Section 1.2 was dropped.
- **Commits ahead:** `release/0.8.2` is 6 commits ahead of `develop/0.8.x`, not 5. `0b776a9da` was missing from the list.
- **Contradictory instruction:** it said to keep HEAD's `launches()` with `LAUNCH_LINES`, then to add the PR's `LAUNCH_LINES`. HEAD already has the constant.
- **`play_spike2.py` advice** mentioned `legacy_vpx_ini`, `_effective_bgfx_ini` and similar as the conflict. The real conflict is `prepare_launch_table` against `_shadow_native_dof`.
- **Stale branch name:** an earlier edit had left some `feature/vpx-10.8-native` references. All now say `release/0.8.2`.
- **Missing risk:** PROFILE_SCHEMA collision (above).

---

## Steps

### 1. Branch

```powershell
git checkout -b port/pr49-native-dof release/0.8.2
git fetch origin pull/49/head:pr49
```

### 2. Extract the zip into a scratch folder (not the repo)

```powershell
git show pr49:SPIKE2-Native-DOF-GitHub-Web-Upload.zip > $env:TEMP\pr49.zip
Expand-Archive $env:TEMP\pr49.zip $env:TEMP\pr49-zip
```

Treat the contents as untrusted until read. Skim `native_dof_overlay.py` and `native_dof_extra_toys.py` in particular, since they are new code that runs inside the player.

### 3. Three-way apply each file

For every file under `SPIKE2-Native-DOF-GitHub-Web-Upload/`, with base `1072191`, ours = working tree, theirs = the zip file:

```bash
git show 1072191:$f > base.tmp
git merge-file $f base.tmp "$ZIP/$f"      # exit code = number of conflicts
```

Files absent at `1072191` are new: copy them in. Then resolve the three conflicts as described above and bump `PROFILE_SCHEMA` to 10.

Note: the zip's `Docs/User-Guide.md` also needs a read-through. HEAD's copy differs from base in places the PR never saw.

### 4. Commit with credit

```text
Add Native DOF without B2S and Stern event mapping

Ported from #49 by goldshlager, applied to release/0.8.2 rather than
merged: the PR carried the change as an uploaded zip.

Co-Authored-By: goldshlager <1140039+goldshlager@users.noreply.github.com>
```

The `Co-Authored-By` line makes GitHub show goldshlager as a contributor on the commit. Using the account's noreply address avoids republishing their personal email, which is in the zip commit's metadata. Also:

- Add a line crediting goldshlager (#49) in `Docs/Release-Notes-0.8.2.md` if one is being written, or the README release section.
- If the 0.7.3/0.7.4 release notes should exist in the 0.8.x docs, bring those over separately from `main`. They are not part of this work.

### 5. Validate

```powershell
python -m pip install -r requirements-dev.txt -r requirements-windows.txt
python -m pytest -q
python -m pytest tests/test_dof_config.py tests/test_dof_delivery.py tests/test_dof_migration.py tests/test_native_reference.py tests/test_native_dof_overlay.py tests/test_native_dof_hotfix.py -q
python -m unittest discover -s tests -p 'test_*_linux.py' -v
```

`test_dof_config.py` is among the files the zip changes, so it belongs in the DOF run. `test_native_cache.py` and `test_native_windows.py` are worth keeping in the full run because of the `native_card.py` cache-key change.

Also run the `windows-installer.yml` workflow (`workflow_dispatch`) on the branch. Nothing in the port should change the version (`VERSION` stays `0.8.2`).

### 6. Hardware test

The PR author states the automatic DOF configuration "still needs a live Windows test across different cabinet layouts." Their macOS run also had 5 failing tests on the unchanged base. Test Metallica and Iron Maiden on a physical cabinet, plus at least one table using the new matrix lettering (METALLICA or MUMMY), before calling it release-ready.

### 7. Land it and close the PR

Open a PR from `port/pr49-native-dof` into `release/0.8.2` for review. After it lands, comment on #49 with the commit link and a thank-you, then close it as superseded. Ask goldshlager for future changes as normal source files on a branch, not a zip.

---

## Key risks

1. **Unreviewed code arrives as a blob.** Nobody has read the zip's diff in review form. Read `git diff` of the ported tree carefully before committing, especially `padcontroller.py` (+200 lines) and `play_spike2.py` (+195 lines).
2. **`PROFILE_SCHEMA` collision.** Two different meanings of "9". Bump to 10 so cached profiles regenerate.
3. **No live hardware test yet**, per the PR author. See step 6.
4. **The PR description describes more than was verified.** Its claims (33 map audit, 532 passing tests on macOS) come from the author. Only the file contents were checked here, not those claims.
5. **Contributor relations.** Closing a PR instead of merging it can feel dismissive. The `Co-Authored-By` trailer, release-note credit and a friendly comment address that.

## Not verified

The ported tree has not been built or tested. The conflict counts come from a scripted `git merge-file` / `git merge-tree` run against current refs. Whether the Native DOF code works is untested.

---

## Port status (2026-12-07, branch `port/pr49-native-dof`, uncommitted)

Scope chosen: **all of the DOF work** in the zip. Nothing from the tonyrobots 0.7.x commits.

- Applied the zip file by file as a 3-way merge. Conflicts were exactly the 3 files predicted. They are resolved: both functions kept in `play_spike2.py`, HEAD's `_profile_key` kept in `native_card.py`, and `PROFILE_SCHEMA` bumped to 10.
- Working-tree files are CRLF (`core.autocrlf=true`) and the zip is LF. Merge using `git show` blobs as "ours", then write CRLF. Merging against the working-tree files instead produces false whole-file conflicts.
- **Test result before the design fix below: 27 PR tests failed; HEAD alone passes all 542.** One more test, `test_spike2_vpx_setup.py::UnsavedChangesTest::test_native_ui_omits_wsl_controls_and_uses_in_table_lcd_mode`, failed in 2 of 3 full runs before the fix but passes alone. It did not recur in the final full run (593 passed). Likely intermittent, cause not established.

### Design conflict: resolved in favour of goldshlager's route

`release/0.8.2` had its own "DOF with B2S off for shadow tables" mechanism from `fcd1875ac` (`padmigrate.shadow_dof_script()`, `PadShadowDOFInit`). It overlapped with the PR's `_shadow_native_dof()` / `PadNativeDOFInit`, and HEAD's rewrite changed the script text the PR's rewrite matches on, so the PR's route silently did nothing (27 failing tests).

Decision: the PR's design is the one that runs. Changes made:

- `vpxshadow.patch()` and `padmigrate.moved()` no longer call `shadow_dof_script()`. Scripts keep the shape the PR expects, and `play_spike2._stage_native_dof_scripts()` applies the PR's rewrite at launch.
- `tests/test_dof_delivery.py::test_foo_fighters_shadow_routes_scripted_shaker_through_b2s` now applies the PR's rewrite and checks `PadShadowNativeDOF` instead of `PadShadowDOFOn`. Same three routing cases, same expected output.
- **Left in place, now unused by the launch path:** `padmigrate.shadow_dof_script()`, `Bridge.shadow_dof_init()` and the `padshadowdofinit` dispatch key. `test_native_shadow_routes_dof_through_one_host` still covers `shadow_dof_init`. Remove them in a follow-up if you want a single mechanism.

Test result after the change: 593 passed, 23 skipped, 0 failed. Linux tests pass.

**Known regression to check:** HEAD's route also enabled DOF for shadow tables on VPX 10.8 through the shared legacy config. The PR's route is VPX 10.9 libdof only (`_native_dof_eligible`, `dof64.dll`). On 10.8, scripted shadow tables with B2S off will likely get no DOF. Not tested.

**Not verified:** none of this has run against real cabinet hardware.
