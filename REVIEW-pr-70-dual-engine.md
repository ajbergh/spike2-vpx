# Code review: `pr-70-dual-engine-1c64a99` vs `main`

- **Date:** 2026-12-16
- **Range:** `main...HEAD` (merge base `34135b64c`, tip `bede59c8e`), 20 commits, 79 files, about 24k lines added (about 12k of them catalog JSON)
- **Scope:** bugs and logic errors in the application code, tooling, build/CI/packaging, and doc consistency. Style and refactoring are out of scope.

## Summary

No high-severity bug was found. The new code checks file signatures again around every write, publishes atomically, keeps a rollback journal for VPMU installs, verifies downloads by SHA-256, and blocks unsafe ZIP member paths ("zip-slip"). Five issues need action: one medium and four low. The largest remaining risk is the native launch paths, which CI never runs (see "Not covered").

| # | Severity | Area | Finding |
|---|----------|------|---------|
| 1 | Medium | `spike2_vpx/collection.py:157` | VPMU cache lookup compares a resolved path with an unresolved one, so cards reached through a junction or symlink show as "not cached" |
| 2 | Low | `spike2_vpx/matching.py:69` | `IndexError` when a game title has no letters or digits |
| 3 | Low | `tools/vpmu/community_snapshot.py:31,49` | Workbook capture crashes on internal hyperlinks and drops links that span a range of cells |
| 4 | Low (hygiene) | `.github/workflows/*.yml` | Workflows committed with CRLF line endings; the diff shows whole files rewritten |
| 5 | Low | `installer/build_spike2_vpx.ps1:84` | Installer build fails if one hardcoded upstream set id (`dpool_116h`) is ever renamed |
| 6 | Low | `spike2_vpx/vpmu.py:37` | An empty set title in the builder's catalog output raises `IndexError` instead of `ValueError` |
| 7 | Nit | `tools/vpmu/stage_patcher.py:25` | `mkdir(parents=True)` without `exist_ok` makes local re-staging fail |

All findings below were checked against the source.

---

## Findings

### 1. Medium: VPMU cache lookup misses cards behind junctions or symlinks

**Where:** [spike2_vpx/collection.py:157](spike2_vpx/collection.py#L157)

```python
if Path(record[0][0]) != Path(game.image):
    continue
```

`record[0]` is written by `vpmu.prepare()` as `vpmu.signature(image)`. Its first element is `str(path.resolve())` ([spike2_vpx/vpmu.py:264-266](spike2_vpx/vpmu.py#L264-L266)). `game.image` keeps the path as the user chose it, without resolving it. When the raw card sits under a junction, a symlink, a `subst` drive or a mapped drive, the resolved path and the saved path differ, so the record is skipped. The full comparison on the next line (159) resolves both sides and would match.

**Effect:** for a game built from a raw card (not an imported set) stored on a junctioned or symlinked path, `collection.cached()` returns `""`:
- The Library page shows the ROM as not cached ([library_page.py:333, 374-375, 404](spike2_vpx/library_page.py#L333)).
- `readiness.py:54` treats the set as missing.
- Table matching and `vpmu.table_set` get an empty ROM name.

This is the exact case commit `642fe2ce1` ("support for Windows junctions and symbolic links in game paths") sets out to support. No data is corrupted.

**Fix:** compare resolved paths, and add a regression test that uses a symlinked or junctioned card path:

```python
if Path(record[0][0]) != Path(game.image).resolve():
    continue
```

---

### 2. Low: `IndexError` in `matching.recommendations` for titles with no letters or digits

**Where:** [spike2_vpx/matching.py:69](spike2_vpx/matching.py#L69)

```python
edition = words(game.title).split()[-1]
```

`collection.words()` replaces every non-alphanumeric run with a space and strips the result. A title such as `_` or `--` becomes `""`, so `split()[-1]` raises. Titles are only checked against `[a-z0-9_-]+` (`support.py:66`, `player.py:140`), and that pattern allows such titles. The function is called from [library_page.py:175](spike2_vpx/library_page.py#L175). This is unlikely with real catalog titles, but a crafted backup or a user-made map can trigger it.

**Fix:**

```python
parts = words(game.title).split()
edition = parts[-1] if parts else ""
```

You could also require at least one letter or digit in the title in `support.read_backup`.

---

### 3. Low: `community_snapshot.py` crashes on some workbook hyperlinks and drops others

**Where:** [tools/vpmu/community_snapshot.py:30-31](tools/vpmu/community_snapshot.py#L30-L31), [:49](tools/vpmu/community_snapshot.py#L49), [:96](tools/vpmu/community_snapshot.py#L96). This is offline maintainer tooling, not the runtime.

1. `relation_id()` calls `next(...)` with no default. An internal hyperlink (`<hyperlink ref="A2" location="Sheet2!A1"/>`, with no `r:id`) raises an uncaught `StopIteration`. `rels[...]` also raises a bare `KeyError` if the id isn't a hyperlink relationship.
2. `links` is keyed by the raw `ref` attribute. A hyperlink on a range of cells (`ref="A2:A3"`) is stored under that range string. The lookup by single cell at line 96 never finds it, so the URL is silently dropped from the published catalog.

**Fix:** skip hyperlinks that have no relationship id (`next(..., None)`, then `continue`), and give a clear error for unknown ids. Expand range refs into their cells, or at least raise an error instead of dropping them silently. Add a fixture workbook with both cases.

---

### 4. Low (hygiene): workflow files committed with CRLF line endings

**Where:** `.github/workflows/test.yml`, `.github/workflows/windows-installer.yml`

`git ls-files --eol` shows both files stored as `i/crlf` on this branch; on `main` they are LF. (`vpmu.yml` is stored as LF and is CRLF only in the working tree.) `core.autocrlf=true`, and `.gitattributes` only covers `*.sh`.

**Effect:** `git diff main...HEAD` shows `test.yml` as 122 changed lines. Ignoring CR, the real change is 4 lines in `test.yml` and 3 in `windows-installer.yml`. GitHub Actions accepts CRLF, but the noise hides the real change from reviewers and causes merge conflicts with other branches.

**Fix:** convert both files back to LF, and add `*.yml text eol=lf` (or `.github/** text eol=lf`) to `.gitattributes` so it doesn't happen again.

---

### 5. Low: installer build depends on one hardcoded upstream set id

**Where:** [installer/build_spike2_vpx.ps1:83-86](installer/build_spike2_vpx.ps1#L83-L86)

```powershell
if ($LASTEXITCODE -ne 0 -or -not ($catalog -match '^set\s+dpool_116h\s')) {
```

The build fails unless the pinned upstream VPMU still has a set literally named `dpool_116h`. The pin (`tools/vpmu/CMakeLists.txt`, `GIT_TAG 1304c57…`) protects normal builds. But moving the pin, or a `FETCHCONTENT_SOURCE_DIR_VPMU` override (as used by the `upstream` matrix leg in `vpmu.yml`), breaks the installer when that one id changes, even if the builder works.

**Fix:** check the structure instead of one id: at least one `set` line, and at least one `rom\tgame\t` line. Or compare against the set names in `catalogs/vpmu.json`.

---

### 6. Low: catalog parser raises an unexpected exception type

**Where:** [spike2_vpx/vpmu.py:37](spike2_vpx/vpmu.py#L37)

```python
current = sets[name] = RomSet(name, first, second.split()[-1], {})
```

If the builder prints a `set` line with an empty or whitespace-only title, `second.split()[-1]` raises `IndexError`. Every other malformed-catalog case raises `ValueError`, which callers catch to show a message. The parser that reads real builder output is only tested by a test that is skipped without the built exe (`tests/test_vpmu.py:501`).

Note also that `RomSet`'s `title` field receives the builder's *folder* column, and `version` receives the last word of the builder's *title* column. That may be intended, but the field names don't match the columns `tools/vpmu/main.cpp:53` prints, so it's worth a comment.

**Fix:** raise `ValueError("Unexpected VPMU catalog format.")` when `second.split()` is empty. Add a unit test that feeds sample `--catalog` output through `_catalog` with a stubbed `subprocess.run`, so the parser is tested without the native exe.

---

### 7. Nit: `stage_patcher.py` can't re-stage into an existing folder

**Where:** [tools/vpmu/stage_patcher.py:25](tools/vpmu/stage_patcher.py#L25)

`target.mkdir(parents=True)` raises `FileExistsError` if `vpmu-patcher/` already exists. Today the installer stages into a fresh folder and CI starts from a clean checkout, so this only affects a second local run.

**Fix:** delete the folder first, or stage into a temporary folder and rename it into place.

---

## Checked, no defect found

Listed so nobody repeats the work:

- **Downloads:** `standalone.fetch` checks the file before using it. `payloads.download` writes to `.part`, checks the size and SHA-256, then `os.replace`s. Release digests must be 64 hex characters.
- **ZIP extraction:** `standalone.unpack` and `shared_rom.members`/`guest_path` reject backslashes, colons, empty, `.` and `..` segments, trailing spaces or dots, and duplicate names (compared case-insensitively). They cap total size and open outputs with `xb`.
- **VPMU install and rollback** (`vpmu_install.py:197-264`): the journal is written before the first file write, and `_restore` handles written, untouched and added files correctly.
- **DIF codec** (`vpu_dif.py`): `create` round-trips every byte through `_Compare` before publishing. Fuzzed with about 11,000 adversarial cases; no failures.
- **Settings and backup:** `support.atomic_write`, `native_cache.migrate` and `standalone.save_profile` don't lose data. The `bool(native_pack) == bool(source_card)` rule in `support.read_backup` matches how `shared_rom.prepare` and `player.py` set those fields.
- **Tk threading:** `standalone_ui.ReleaseMonitor` passes results through a `SimpleQueue`, and `root.after` applies them on the main thread.
- **Engine selection:** the `("auto","unspike","vpmu")[combobox.current()]` maps match their value lists in all three comboboxes. `cabinet.resolve` ignores the new `EMBED_RECT` key.
- **Packaging:** the installer's destinations (`{app}\catalogs`, `{app}\vpmu-rombuilder.exe`, `{app}\vpmu-patcher`) match the runtime's `parents[1]` lookups. The `CommunityPatches-*.json` and `VRRooms-*.json` patterns in the installer script match tracked files. The manifest-hash checks for `unspike.patch` and the guest sources are still in place.
- **Version and minimum Windows:** `VERSION` is `0.9.0-beta`. Windows 10 1809 (build 17763) is used consistently in `spike2_vpx.iss`, `spike2_vpx_setup.py`, `README.md` and `Docs/User-Guide.md`. Older release notes still say 19044, which is correct for those releases.

## Not covered: residual risk

1. **Native launch paths aren't tested anywhere in CI.** Two tests are skipped: `tests/test_vpmu.py:768` (needs the staged vpmu-patcher) and `tests/test_shared_rom.py:348` (needs `SPIKE2_NATIVE_TEST_RUNTIME`). The untested code includes `player._play_vpmu`, `vpmu.launch_args/runtime`, `shared_rom.Guest.stage`, `native_session.NativeLaunch` (Windows file locking) and `native_card.engine_command --rom-index`.
2. **`shared_rom.Guest.stage` (lines 184-189) relies on CPython internals:** it reads each entry's payload offset with `container.fp.tell()` after `ZipFile.open()`. This is correct on current CPython, because only stored (uncompressed) entries are allowed, but a future `zipfile` change could break it silently.
3. **`tools/native-engine/unspike.patch`** adds about 130 lines of C++ (the `--rom-index` mode and `TarFs::load_index`, which memory-maps two ZIPs plus the `S2VZIP01` index). It can't be compiled in this repo, so the bounds checks and the unmapping in the destructor weren't checked.
4. **Build-time network access:** the installer build now clones VPMU during CMake configure (`FetchContent`) and downloads vpmu-patcher. Both are pinned by commit and SHA-256, but an offline build host now fails. `vpmu.yml` also depends on three third-party GitHub repos being available.
5. **Portable mode:** `Play-Spike2Vpx.ps1` sets `$env:LOCALAPPDATA` for exported launchers only. Whether the GUI and the exported launcher use the same data root in portable installs wasn't checked.

## Recommended actions

**Before merge**
1. Fix #1 (resolve `game.image` in `collection.cache_path`) and add a junction/symlink regression test, since this branch adds that feature.
2. Fix #4: convert the two workflows to LF and add a `.gitattributes` rule, so reviewers see the real 7-line CI diff.
3. Fix #2 (one-line guard).

**Soon after**

4. Make the installer catalog check structural (#5) and make the `_catalog` errors consistent, with a unit test that needs no native exe (#6).
5. Harden `community_snapshot.py` hyperlink handling (#3) and make `stage_patcher.py` safe to re-run (#7).

**Coverage**

6. Run the two skipped suites on a test machine with the UnSpike runtime and vpmu-patcher staged, before release, and record the result in the PR description, as AGENTS.md asks. Consider a self-hosted or manual CI job for them.
7. Review `unspike.patch` (`TarFs::load_index`) against the engine source, ideally with ASan or a fuzzer on malformed index files.
8. Mention the new build-time network requirement in `Docs/Development.md`.

## Test evidence

Run during this review in the project `.venv` (Python 3.13):

- `tests/test_collection.py tests/test_community_patching.py tests/test_player_workflow.py tests/test_standalone.py tests/test_vpmu.py tests/test_multiplatform.py tests/test_readiness.py tests/test_shared_rom.py`: **230 passed, 2 skipped**
- The VPMU-specific suites (`test_vpmu*.py`, `test_community_patching.py`): **86 passed, 11 skipped**. The skips need the native helper or the patcher.
- The full `python -m pytest -q` suite was not run as part of this review.
