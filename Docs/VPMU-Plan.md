# SPIKE 2 VPX 0.9.0-beta2 · VPMU for VPX 10.9

Working plan for `pr-70-dual-engine-1c64a99`, started 2026-12-13.
Update this file with each implementation pass. A checked item means implemented
and covered by automated checks. Hardware and release checks are tracked separately.

## P0 · Player selection and setup

- [x] Require Windows x64 BGFX 10.9 build 7092+ for VPMU. Keep 10.8 on UnSpike.
- [x] Default new compatible cards to VPMU on 10.9. Preserve explicit choices,
  old library entries, and separate table paths. Imported ROM sets require VPMU.
- [x] Show installed versus stable upstream VPMU in Setup → VPX & plugins.
  Distinguish the pinned download from a live check. Verify download size and SHA-256.
- [x] Check at startup with a 24-hour cache, last successful check and offline status.
  Warn on stale versions. Block incompatible players, missing files, invalid
  plugin configurations and disabled plugins at launch.
- [x] Verify the player plugin, emulator, dependencies and scripts against the
  release, including profile fallback and duplicate copies.
- [x] Check table-local script hashes at game preflight and explain custom overrides.
- [x] Preview additions, replacements and unchanged files during Verify VPMU.
- [x] Extend updating in a copy with optional in-place update, repair and restore.
  Require VPX closed, stage and back up, verify after
  deployment and roll back failures. Preserve unrelated plugins, settings and saves.
- [x] Opt in per active player to automatic installation with a fresh upstream
  check and a reviewed baseline. Leave shared and modified files for manual review.
- [x] Allow VPMU-only card import without a configured UnSpike runtime.
- [x] Show builder progress during fallback import and avoid repeat preparation
  when a ZIP's extracted card moves from staging into the managed cache.

## P1 · Prepare and play

- [x] Compare the native helper with [ROM Builder 1.0.0](https://github.com/VPMUnleashed/vpmu-rom-builder/releases/tag/v1.0.0).
  Test direct archive input, machine detection, ZIP64, CRCs, missing companions,
  disk space and unsupported revisions. Keep source software read-only.
- [x] Add a shared readiness assessment for Setup, Games, Supported Tables and
  Add table. Show exact set, edition, revision, conversion support, warnings
  and next action. Separate build-only machines from playable ones.
- [x] Offer Convert to VPMU on existing UnSpike entries. Reuse the saved original
  or locate it, never patch a PAD copy. Preview the map and exact ROM, preserve
  companions and verify output. Saves are separate.
- [x] Offer test play before switching and a dedicated switch-back action.
- [x] Extend the isolated [patcher 0.2.11](https://github.com/stenou/vpmu-patcher/releases/tag/v0.2.11)
  adapter with dry run and warning preview.
- [x] Add optional script review, lamp fades and DMD linking.
  Require trusted custom maps. Test specific WPC conversions before enabling them.
- [x] Add table wizard accepts an original table, card, prepared ROM, ready-made
  table or catalog selection. Identify → check player → prepare ROM → pair or
  convert → review and play. Include access to the plugin manager for repairs.
- [x] Add compatibility filters for conversion method, missing requirements and
  prepared pairings in Supported Tables.

## P2 · Collections

- [x] Folder import, drag and drop, sequential preparation, pause, cancel and
  resume. Reuse verified sets and report each result.
- [x] Group UnSpike pairings by missing card, missing original, unknown revision,
  missing bundled map or available conversion preview. Review one game at a time.
- [x] Extend migration review with dry-run results for mismatched ROMs,
  experimental and unsupported entries. Convert selected entries independently.

## Shared ROM storage for legacy games

- [x] Offer opt-in automatic preparation for new Games imports and Add table.
  Use Games → VPMU batch → Load library cards → Share ROMs for existing games.
  Prepare selected cards sequentially and leave failed entries on their raw path.
- [x] Point successful entries at the standard set ZIP, retain the original path
  and keep both table pairings, favorite, play history and engine preference.
  Refuse to merge a duplicate destination silently. Support old exported
  card launchers and look up shared companions for direct table launches.
- [x] Keep the VPMU plugin on 10.9. Feed UnSpike on both versions through its
  existing TAR input using a verified temporary filesystem and private local
  companion. Preserve the profile and ELF-based UnSpike save path.
- [x] Offer Restore cards and explicit cleanup for tested managed imports with
  recoverable original downloads. Verify the backup contents before deletion.
  Exercise cleanup only with synthetic data.
- [ ] Verify gameplay through the normal registered controller in an isolated
  Windows environment on 10.8. Check additional game revisions before calling
  shared storage generally compatible. Keep migration opt-in.

## Release checks

- [x] Test pinned and upstream builder and patcher contracts, catalog drift,
  Windows installer build, SDK-enabled suite and Linux runtime workflow locally.
  No new shipped dependencies. The release package includes the ANGLE notice.
- [x] Exercise fresh, existing, mixed and offline plugin installations, failed
  updates, interrupted conversions, wrong editions and switch-back in isolation.
- [x] Check desktop and VR launch arguments, temporary profile isolation,
  display, audio, LCD and DOF settings, null DOF output and NVRAM preservation.
- [ ] Validate real software and physical outputs on the authorized test setup.
  Keep this open until the items below have been observed.

### Live acceptance checklist

- [x] Use a permitted original table and matching card. Record the edition,
  code version and expected set. Compare the native and upstream builders'
  member names, sizes and CRCs on the same download. Recheck the source hash.
- [ ] Repeat the comparison with a real ZIP64 output over 4 GiB.
- [x] Prepare an isolated UnSpike pairing, decline a staged conversion, accept
  another and switch back. Verify both table paths and the player profile.
- [x] Launch the converted Iron Maiden copy on the isolated desktop player,
  reopen it and verify clean shutdown and NVRAM writes.
- [ ] Start from a working UnSpike pairing. Preview and test the converted
  copy on the selected 10.9 player, decline the switch once, then repeat
  and accept. Verify the active table, display and audio in desktop play.
- [ ] On a test cabinet, verify screen positions, backglass, LCD, score display,
  switches, lamps, permitted DOF outputs and audio routing. Check VR separately.
  Record which devices were connected and which checks were omitted.
- [ ] Reopen the VPMU copy to verify save persistence. Switch back to UnSpike,
  verify the original table and its separate saves, and compare player settings
  with the pre-test snapshot. Record outcomes without including game data.

## Work log

- 2026-12-13 · Baseline has separate engine pairings, managed player copies,
  native ROM preparation and isolated conversion. [VPMU releases](https://github.com/VPMUnleashed/vpmu/releases)
  list 1.2.8 while the managed download pins 1.2.7. Started P0.
- 2026-12-13 · Updated the Windows download to 1.2.8 after checking the official
  archive size, SHA-256, plugin version and scripts. The CMake ROM helper stays
  at its independent 1.2.7 source pin. Check releases uses GitHub's latest stable
  VPMU endpoint. Verify VPMU compares seven files on demand. An isolated copy of
  the official ZIP matched all seven, then correctly flagged a changed spike2.vbs.
- 2026-12-13 · New card Automatic resolves by player and catalog title. Exact
  revision matching still occurs at preparation. Old pairings keep their engine.
  VPMU-only imports build a verified set when the native card probe is absent.
  Conversion now offers the saved original and previews the patcher report.
  Cancelling after preview keeps the verified ROM without changing the pairing.
- 2026-12-13 · Windows x64 Python 3.13.7, hash-checked SDK headers, locally built
  pinned ROM helper and staged pinned patcher. Full pytest result was 787 passed,
  29 skipped, 85 subtests passed. Skips include platform-specific tests and
  missing optional runtime, DOF and cabinet fixtures. No installer build, real
  game software, installed VPX changes or hardware playback tests in this pass.
- 2026-12-13 · Added optional startup checks for supported 10.9 players, enabled
  by default. Cached version and time are informational. Downloads require
  pinned or freshly fetched digests. Manual checks can recover VPMU metadata
  independently of VPX. Setup and play hints report updates and offline status.
  A malformed player-local configuration cannot silently fall through to a
  roaming plugin. Local system scripts are compared to the installed copy
  before interactive play. Full release integrity verification remains manual.
- 2026-12-13 · The live metadata check returned 1.2.8. A temporary Tk manager
  showed the update for a synthetic 1.2.7 install. The read-only repair preview
  reported seven additions on an empty folder, seven matches on the official
  package and one replacement after changing a script. The script was preserved.
  Final Windows suite with explicit Tcl/Tk library paths after a transient Tk
  startup failure ran 795 passed, 29 skipped and 85 subtests passed. No cabinet,
  real gameplay, Linux CI or installer tests were performed in this pass.
- 2026-12-13 · Added Install or repair VPMU and Restore VPMU. The updater
  verifies the reviewed destinations and release, includes the packaged ANGLE
  notice, preserves unrelated files and updates managed player metadata.
  The latest per-player backup supports offline restore. An interrupted
  transaction blocks VPMU play until recovery. The Windows guard failed closed
  when process enumeration was unavailable. An isolated Tk smoke test used
  the official 1.2.8 ZIP, a synthetic 1.2.7 player installation and simulated
  confirmation. Installation and restore preserved an unsaved profile edit.
  Full Windows suite on Python 3.13.7 with pinned SDK, ROM helper and patcher
  passed on rerun after a Tk initialization failure. Results were 805 passed,
  29 skipped and 85 subtests passed. Failure tests cover locked files, stale
  previews, interrupted install and restore, checksum failures, changed paths
  and user edits. No real player installation or cabinet was modified.
- 2026-12-13 · Forwarded native builder output to import progress and retained
  the exact revision and cache identity when a verified extracted card moves.
  A synthetic ZIP test covers reload, reuse and invalidation on source changes.
  Added a two-step Add table workflow in Games and Supported Tables. Review
  checks selected sets, active scripts and existing table-local ROMs, or runs
  the patcher preview. Cancellation retains cached inputs without saving the
  pairing. UnSpike validates the table map during save. SPIKE 1 stays build-only.
  The full Windows suite passed with 810 tests, 29 skips and 85 subtests.
  A separate Tk smoke test ran the actual background review and save with
  the official 1.2.8 plugin files, a simulated compatible VPX player, a
  synthetic ROM ZIP and a table stub with an external script. It verified
  that review left the library empty and Save paired the selected table.
  Real gameplay, cabinet hardware and the installer were not exercised.
- 2026-12-13 · Shared the plugin, dependencies and effective profile checks
  across Setup, Games, Supported Tables, Add table and launch. Account for
  table-local loader scripts. Show exact imported or cached IDs beside game
  details and keep PAD name suggestions out of exact-set filters. Added Show
  filters and a Games review list for UnSpike conversions. The list uses
  existing files and metadata. Only a preview verifies conversion support.
  Setup workers now collect cached set IDs with the library file snapshot.
  Full Windows rerun passed with 813 tests, 29 skips and 85 subtests.
  Two Tk startup errors on the prior run cleared without changing the code.
  Tests used synthetic fixtures. Real gameplay, cabinet hardware and installer
  packaging remain unverified in this pass.
- 2026-12-13 · Compared 94 exact set IDs in the official SHA-256-checked
  ROM Builder 1.0.0 package and the pinned native inventory. The catalog
  drift check passed. Both builders recognized and rejected the same invalid
  SPIKE 1 ISO ZIP, SPIKE 2 raw ZIP and SPK without changing the source or
  publishing output. Tests cover forced ZIP64 records on small fixtures,
  low space, CRCs, missing kit files and unknown sets. A separate 4,299,162,039
  byte synthetic stored ZIP passed inspection and CRC verification with a
  member offset beyond 4 GiB. Real card builds still need licensed inputs.
- 2026-12-13 · Added automatic installation for one explicitly approved
  player, shared conversion preview, optional generated script review, direct
  patch options, a trial launch and Back to UnSpike. Five synthetic WPC
  source IDs passed the staged 0.2.11 patcher with integrity, controller,
  ROM ID, lamp and display checks. Other WPC conversions stay disabled.
  Batch preparation accepts folders, files and Explorer drops. Pause and
  resume work between entries in the open dialog. Conversion requires a
  successful preview for each selected entry. The Windows focused suite
  passed 72 tests including a Unicode drop and simulated trial outcomes.
- 2026-12-13 · Verified the supplied VPX 10.9.0.7267 x64 player on a temporary
  copy. Checked a live 1.2.8 release digest, installed into the copy under
  the Windows process guard, verified all eight files and passed the SPIKE 2,
  CGC and WPC loader checks using temporary preferences. No source player,
  real game, registry or cabinet settings were changed by these checks.
- 2026-12-13 · The verified Windows patcher 0.2.11 release and staged source
  produced identical scripts and valid table integrity hashes on five synthetic
  WPC documents. The copied VPX executable opened a generated Medieval Madness
  test document with ExtractVBS, exited successfully and exported the expected
  VPMU controller and set ID. This only exercises the table reader.
- 2026-12-13 · Verified an official 1.2.7 → 1.2.8 automatic update on another
  copy, blocked network and archive access during restore, and checked all
  1.2.7 hashes, INI and synthetic NVRAM afterward. Duplicate player and roaming
  plugins blocked automatic installation. A separate migration test using the
  supplied DOF library with a virtual null controller passed across simulated
  10.9, 10.8 and 10.9 selections. No physical outputs were exercised.
- 2026-12-13 · Windows Python 3.13.7 x64 with the SDK, staged UnSpike engine,
  pinned helper and patcher passed 833 tests and 85 subtests with 27 skips.
  The final rerun used installer-staged Tcl/Tk after an intermittent Tk startup
  failure. The installer built in a short temporary source path with the
  matching runtime and Inno Setup. Recompiled the updated Python files into
  a fresh installer and checked the SHA-256 sidecar. Staged Python passed
  a GUI smoke test for setup, opt-in, unsaved profile edits, catalog, wizard
  and queue. No installer was run against an existing user profile.
- 2026-12-13 · Reproduced the Linux workflow commands locally in a disposable
  Debian 13 QEMU guest on Python 3.13.5. The two suites ran 31 and 30 tests
  with 59 passes and two optional libdof.so skips in total. Shell checks, the
  LCD renderer build and all six ARM object builds completed successfully.
  GCC reported an existing unused function warning in hwshim.c. No hosted
  workflow was triggered.
- 2026-12-13 · Iron Maiden LE 1.18.0 produced iron_118h with the native
  builder and upstream ROM Builder 1.0.0. All 485 names, sizes and CRCs
  matched. The output was 2,311,970,708 bytes. The input ZIP and original
  VPW 1.0.2 table hashes stayed unchanged. No game data is included here.
- 2026-12-13 · Added an opt-in bundled map preview after automatic detection
  failed, with the script revision and map target shown together. Batch
  conversion defers these cases to individual review. The Iron Maiden map
  targets VPW 1.0.12 and warns about missing lights l911 through l915 on
  1.0.2. Added Discord patch discovery in Add table and DIF → Apply patch.
- 2026-12-13 · Tested a temporary copy of VPX 10.9 BGFX x64 with VPMU 1.2.8
  and physical output plugins excluded. Decline, accept and switch-back
  were tested at the library level separately from desktop playback.
  Reproduced the VPMKeys dialog and removed a duplicate key script load in
  the isolated patcher worker for both preview and output. The regenerated
  table ran without a sidecar or dialog, with one VPMKeys read, 1,800 frames,
  1,736 LCD pictures and a clean NVRAM commit. Reopening updated the save.
  Logs showed two audio underruns and a stream reset. Audible quality,
  actual saved game values, full gameplay, UnSpike save isolation, cabinet
  hardware and VR remain unverified. Desktop permission excluded hardware.
- 2026-12-13 · Windows Python 3.13 rerun passed 834 tests and 85 subtests
  with 28 skips after an intermittent Tcl/Tk startup failure. Added checks
  for Discord link targets, preview consent, ambiguous maps, changed script
  matches and duplicate loader handling. The links were tested with a mocked
  browser. No Discord account or download was used. The installer predates
  this desktop validation pass.
- 2026-12-13 · Verified Iron Maiden LE 1.18.0 migration, engine selection and
  rollback in a scratch library. The standard iron_118h ZIP lacks eleven
  libraries required for this UnSpike build. Preserved them and the native
  profile in a 4,835,721-byte private companion. UnSpike reached ready with
  101 switch mappings, reused its ELF save directory and wrote 65,536-byte
  NVRAM. A second test exposed a 262-character temporary NVRAM path. A
  shorter profile worked, so migration now checks this path before switching.
- 2026-12-13 · A copied VPX 10.8.0 DX9 build 2051 read the prepared UnSpike
  table and extracted its correct script. An isolated VBScript client could
  bind the temporary controller, but VPX rejected that test connection and
  exited abnormally. The shared guest stayed alive. No live controller was
  registered and cabinet outputs were excluded. Full 10.8 play remains open.
- 2026-12-13 · Final Windows Python 3.13 run passed 848 tests and 85 subtests
  with 27 skips. Shared ROM tests cover automatic import and fallback,
  changed files, duplicate pairings, direct launch, a simulated 10.8 launch
  with the card offline, temporary filesystem contents, path limits, rollback
  and verified cleanup. No real card was deleted. The installer was not
  rebuilt for this source-only change.
- 2026-12-13 · Set the branch version to 0.9.0-beta and added beta release
  notes. Built the unsigned Windows installer with Inno Setup 6.7.3. Verified
  the staged VERSION, file and product version strings, numeric 0.9.0.0
  resource and SHA-256 sidecar. Windows tests passed with 849 tests and
  85 subtests, including desktop, cabinet and Credits headings. 27 skipped.
  No installation, upgrade, tag or publication was performed.
- 2026-12-19 · Independent review of main. The five WPC conversion tests
  skipped without the staged patcher and failed once it was staged, because
  they predated the ROM-home lookup. They are fixed and now run in CI.
  Writes now keep their own error and leave no temporary file on failure,
  and reach the disk before the rename (every settings, journal and player-file
  write). Applying VPMU display files rolls back every earlier file when a
  later write fails. The SD-card cache migration reads each copy back before
  it removes an original. Downloads stop at the pinned size. Patcher staging
  refuses paths outside its folder. Windows Python 3.13 with the staged
  patcher passed 909 tests and 85 subtests with 38 skipped. The native helper,
  real cards, cabinet hardware and a VPX 10.8 desktop run remain untested.
