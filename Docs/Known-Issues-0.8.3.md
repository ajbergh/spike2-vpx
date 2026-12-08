# SPIKE 2 VPX 0.8.3 — Audit & Known Issues Tracker

**Audit date:** 2026-12-08  
- **Initial audit:** `release/0.8.3` at `21457fe9e`
- **Status updated:** 2026-12-08 against `faab82581` (`release/0.8.3` after PRs #59–#63 merged).
- **Status:** Resolved (merged): items 1, 3, 6, 10, and 11. Remaining open: items 2, 4, 5, 7, 8, and 9.

**Not covered:** `59c364d82` (table controller repair/switch in `standalone_controller.py`, `spike2_vpx_setup.py` and `Spike2Vpx.pyw`) landed after the original audit. Its diff was read but not audited in depth.

---

## High Priority

- [x] **1. VPX 10.9 BGFX ignores custom `data` / `rig-board` path in `play_native`**
  - **Locations:** [`tools/spike2_emu/vpx/play_spike2.py`](../tools/spike2_emu/vpx/play_spike2.py) (`play_native`, line 638) and [`tools/spike2_emu/vpx/vpx_lcd.py`](../tools/spike2_emu/vpx/vpx_lcd.py) (`placement_target`, line 10)
  - **Details:** For VPX 10.8, `play_native` calls `vpx_lcd.legacy_native_target(launch.data / "rig-board")` (line 643). For VPX 10.9 BGFX, it calls `vpx_lcd.placement_target()` with no argument (line 638), falling back to `padlaunch.BOARD` (`DATA_ROOT/rig-board`, `%LOCALAPPDATA%\Spike2Vpx\rig-board` by default).
  - **Impact:** Default installs resolve to the same path, but any `NativeLaunch(..., data=...)` or `Setup(data=...)` override reads the wrong `display.conf` and ignores **Borderless fullscreen** / **Borderless region** Stern LCD assignments on VPX 10.9 BGFX. The GUI path is affected because [`spike2_vpx/player.py`](../spike2_vpx/player.py) (line 870) passes `data=self.setup.data` to `NativeLaunch`.
  - **Suggested fix:** Call `vpx_lcd.placement_target(launch.data / "rig-board")`. Update the two zero-argument monkeypatches (`lambda: None` and `lambda: (0, 0, 1280, 720)`, lines 432 and 489) in [`tests/test_native_windows.py`](../tests/test_native_windows.py) to accept the board argument. Add a regression test that asserts the board path is passed.
  - **Patch:** Fixed and merged to `release/0.8.3` in [PR #61](https://github.com/ajbergh/spike2-vpx/pull/61).
  - **Related:** The Bridge-started direct launch in [`padcontroller.py`](../tools/spike2_emu/vpx/padcontroller.py) (line 2956) also calls `legacy_native_target()` with no board. It uses the default data root, so it is only affected if that path gains a data override.

- [ ] **2. Linux `Sidecar::Close` and `s2v-engine` `SIGTERM` shutdown race / orphan risk**
  - **Locations:** [`plugins/spike2/spike2plugin.cpp`](../plugins/spike2/spike2plugin.cpp) (`Sidecar::Close`, line 406), [`tools/spike2_emu/vpx/native_posix.py`](../tools/spike2_emu/vpx/native_posix.py) (`close_engine`, line 117; `STOP_GRACE_S`, line 114), [`tools/spike2_emu/vpx/padsidecar.py`](../tools/spike2_emu/vpx/padsidecar.py) (`main`, line 166) and [`tools/spike2_emu/linux-engine/s2v-engine`](../tools/spike2_emu/linux-engine/s2v-engine) (`end`, line 206; `follow`, line 161)
  - **Details:**
    1. **Timeout mismatch (confirmed, the main risk).** The plugin closes the sidecar's stdin, and `Sidecar::Close` waits only `waitMs = 15000` ms (15 s) before `SIGKILL`ing `padsidecar.py`. On stdin EOF the sidecar runs `bridge.stop()`, which reaches `native_posix.close_engine`. That sends `SIGTERM` to the engine's process group (a separate session, from `start_new_session=True`) and waits `STOP_GRACE_S = 60` s. If the game takes longer than 15 s to stop, the sidecar is killed mid-shutdown and `s2v-engine` / `watch.sh` / `qemu` can be orphaned in their own process group.
    2. **Blocking signal handler (confirmed, low likelihood of the cited error).** `s2v-engine`'s `SIGTERM`/`SIGINT` handler (`end`) calls `say()` and then runs `killgame.sh` (`timeout=120`) and `riglock.sh` (`timeout=30`) synchronously inside the Python signal handler. A `RuntimeError: reentrant call` needs the main thread to be interrupted inside its own stdout write. The main thread only writes in `say()` before the handlers are installed and once after `watch.wait()` returns, so the window is narrow. The `follow` thread writes from a different thread and does not trigger it. The handler also blocks the main thread for up to 150 s.
    3. **Unguarded `stat()` (confirmed, depends on the rig).** `follow()` calls `path.stat()` (line 179) without catching `FileNotFoundError`. This matters only if the rig deletes and recreates the log rather than truncating it, as the comment in `follow` says it does. If it is hit, the daemon tail thread dies silently and log forwarding stops. `watch.sh` opens the log in append/truncate mode (`: >> "$LOG"`, line 306, and a `> "$LOG"` redirect at start) and was not seen deleting it, so confirm that the rig actually removes the file before treating this as reachable.
  - **Suggested fix:** Set a `threading.Event` in `s2v-engine`'s signal handler and run `killgame.sh` / `riglock.sh` on the main thread. Guard `FileNotFoundError` in `follow()`. Make the `Sidecar::Close` wait at least `STOP_GRACE_S` plus margin, or have `close_engine` use a shorter grace.

---

## Medium Priority

- [x] **3. Linux `plugins/spike2/install.sh` fails when `<vpx>/plugins` is absent**
  - **Location:** [`plugins/spike2/install.sh`](../plugins/spike2/install.sh) (lines 38–41 and 76–83)
  - **Details:** `ln -s "$plugin" "$dest"` (line 83) fails under `set -e` if `$vpx/plugins` does not exist yet, because `mkdir -p "$vpx/plugins"` is missing. The VPX commit (`rev`) is parsed only from the folder name (line 40). A renamed VPX directory exits with `can't read VPX's commit from the folder name`, and there is no CLI override. The failure is explicit, not silent.
  - **Patch:** Fixed and merged to `release/0.8.3` in [PR #59](https://github.com/ajbergh/spike2-vpx/pull/59).

- [ ] **4. `hwshim.c` `nb_fw_title` `d_name` offset and `DT_UNKNOWN` handling not ported on Linux (`PAD-1976`)**
  - **Location:** [`tools/spike2_emu/hwshim.c`](../tools/spike2_emu/hwshim.c) (`nb_fw_title`, line 5654; the `+19` read, line 5673)
  - **Details:** Linux VPX runs `tools/spike2_emu/hwshim.c` via `watch.sh`. Upstream `PAD-1976` (`8df336e`) fixed `nb_fw_title` reading `d_name` at `+19` (the `readdir64` layout) from a plain `readdir` result (`+11`), which truncated the first 8 characters of firmware names. `nb_fw_title` still resolves plain `readdir` and reads `d_name` at `+19`, so the offset fix is not ported. `hwshim.c` has no `d_type` / `DT_UNKNOWN` handling.
  - **Scope:** [`Docs/Upstream-Integration.md`](./Upstream-Integration.md) (line 210) says the upstream `DT_UNKNOWN` root cause is the `fuse2fs` mount, which may not exist in the native Windows engine. It also says to treat downstream `hwshim.c` as legacy/reference code unless its active use is established. This is a Linux-only item, not a 0.8.x Windows-native regression. The upstream commit contents were not re-fetched; the description follows that document.

- [ ] **5. `Bridge.stop()` skips `self.launch.stop()` if `_thread.join(2)` times out for `direct` launches**
  - **Location:** [`tools/spike2_emu/vpx/padcontroller.py`](../tools/spike2_emu/vpx/padcontroller.py) (`Bridge.stop`, line 3267; `_poll_loop`, line 3642)
  - **Details:** When `direct` (`NativeLaunch`) is active and `self._thread.join(timeout=2)` leaves the thread alive (`pending = True`), `Bridge.stop()` skips `self.launch.stop()` and sets `self.launch = None`. It relies on `_poll_loop`'s `finally:` block (`direct.stop()`) to stop the engine. This is deliberate: it avoids a double stop, and `running = False` makes the loop exit. If `_poll_loop` is blocked in a slow I/O or `DofHost` call, `Bridge.stop()` returns while the engine is still running, and nothing else stops it.

- [x] **6. `padmigrate.companion_in_place` only refreshes `PADSPIKE2.vbs` when it still holds the legacy `PAD.Controller` ProgID**
  - **Locations:** [`tools/spike2_emu/vpx/padmigrate.py`](../tools/spike2_emu/vpx/padmigrate.py) (`companion_in_place`, line 305; `_LEGACY`, line 32) vs [`tools/spike2_emu/vpx/padvpx.py`](../tools/spike2_emu/vpx/padvpx.py) (`prepare`, line 347)
  - **Details:** Linux `padvpx.prepare` compares bytes (`have != want`) to keep `PADSPIKE2.vbs` current. Windows `padmigrate.companion_in_place` (reached through `controller_in_place` and the native table-cache path in `play_spike2.py`) only replaces it if the file matches the legacy `CreateObject("PAD.Controller` regex. A helper copied by 0.8.0–0.8.2 already uses the new ProgID, so it is never refreshed.
  - **Impact:** `PADSPIKE2.vbs` changed after `v0.8.2` (`2b4229673`, clear `Err` after `PadLog` for Wine's VBScript). Tables prepared under 0.8.x keep the older copy unless repatched from the original `.vpx`. That fix targets Wine's VBScript, so the practical Windows impact is probably small, but any future helper change would not propagate either.
  - **Patch:** Fixed and merged to `release/0.8.3` in [PR #62](https://github.com/ajbergh/spike2-vpx/pull/62).

- [ ] **7. Hardware & live PinCab validation pending for `0.8.3` changes (`#53`–`#57`)**
  - **Locations:** [`Docs/Upstream-Integration.md`](./Upstream-Integration.md) and [`Docs/Supported-Tables.md`](./Supported-Tables.md)
  - **Details:**
    - John Wick LE car motor status (`PAD-1904` / `e2190c7`): the upstream status change lives in the Linux hardware shim (`hwshim.c`) and has no native-Windows counterpart yet (`Upstream-Integration.md`, lines 125 and 195). Review it against the Windows native engine (`s2v-engine.exe`, UnSpike-based) and validate home / away / in-motion transitions, valid hits and reset. Do not assume the Linux fix applies unchanged.
    - Run live `.vpx` patching and PinCab/desktop gameplay checks for D&D LE (`PR #53`), TMNT LE/Pro (`PR #54`), John Wick LE/Pro (`PR #55`), Rush LE (`PR #56`) and the overlapping VPX 10.8 `"SPIKE 2 VPX - LCD"` window (`PR #57`).
    - The D&D LE build takes the derived-identity startup path (`f58e042c5`), so validate motor behavior there too.

---

## Minor / Hygiene

- [ ] **8. `Test-NativeInstaller.ps1` reassigns `$work` mid-script and leaves temp folders behind**
  - **Location:** [`installer/Test-NativeInstaller.ps1`](../installer/Test-NativeInstaller.ps1) (lines 36 and 75)
  - **Details:** `$work` is first created (line 36) holding `setup.log` and the initial `$target`. It is then reassigned to a second GUID (line 75) that holds `older-install`, the card fixtures, the relocated install and the new cache. The second folder is created only implicitly, by `New-Item` on a child path. Neither folder is removed on exit, and `$log` still points into the first. `Remove-Item` is used only for registry keys and fixtures.

- [ ] **9. Transient Tcl/Tk init errors across consecutive `Tk()` tests in `UnsavedChangesTest`**
  - **Location:** [`tests/test_spike2_vpx_setup.py`](../tests/test_spike2_vpx_setup.py) (`Tk()` at lines 408 and 435, in `UnsavedChangesTest`; line 475, in `test_native_ui_omits_wsl_controls_and_uses_in_table_lcd_mode`)
  - **Details:** Intermittent `TclError` reading `init.tcl` / `button.tcl` / `en.msg`, reported on GitHub `windows-2025` (Python 3.13.17) and locally under Python 3.14.6 when running consecutive `Tk()` calls or parallel test runs. It passes on a clean rerun. The CI observation was not reproduced in this re-verification. The local interpreter here is 3.14.6, while `AGENTS.md` specifies 3.13 to match CI, so reproduce under 3.13 first.

- [x] **10. `cfbwrite.py` writes `END` (`0xFFFFFFFE`) instead of `0` for a storage's starting sector**
  - **Location:** [`tools/spike2_emu/vpx/cfbwrite.py`](../tools/spike2_emu/vpx/cfbwrite.py) (`write`, directory-entry packing, line 178: `node.start if node.size or node.kind == 5 else END`)
  - **Details:** Storage entries (`node.kind == 1`, e.g. `GameStg`) have `node.size == 0` and get `END` as their starting sector, where MS-CFB requires zero for storage objects. Zero-length streams also get `END`, which is the common convention and not part of this issue. `olefile` and `POLE` accept the current output. This is the non-Windows rebuild path only; Windows uses `pythoncom.StgOpenStorage`.
  - **Patch:** Fixed and merged to `release/0.8.3` in [PR #60](https://github.com/ajbergh/spike2-vpx/pull/60).

- [x] **11. `vpxfile.write_patched` `pythoncom` handles rely on CPython refcounting**
  - **Location:** [`tools/spike2_emu/vpx/vpxfile.py`](../tools/spike2_emu/vpx/vpxfile.py) (`write_patched`, lines 363–371; caller `patch_in_place`, line 380)
  - **Details:** The `StgOpenStorage` COM handles (`root`, `stg`, `stm`) are opened with `STGM_SHARE_EXCLUSIVE` and released only when the function scope exits. They are not explicitly set to `None` (or the objects otherwise released) before `patch_in_place` reopens the temp file with `VpxTable(tmp).verify()`. On the success path this works because CPython drops the locals on return. If `write_patched` raises, the traceback keeps its frame, and the handles, alive. The `finally` in `patch_in_place` then calls `os.remove(tmp)` against a file that may still be open exclusively, which can fail on Windows and mask the original error.
  - **Patch:** Fixed and merged to `release/0.8.3` in [PR #63](https://github.com/ajbergh/spike2-vpx/pull/63).

---

## Reviewed and withdrawn

- **`GetDisplaySrcMsg::count` incrementing past `maxEntryCount` in both C++ LCD plugins** ([`plugins/spike2/spike2plugin.cpp`](../plugins/spike2/spike2plugin.cpp) `OnGetDisplays`, line 951; [`plugins/spike2lcd/spike2lcd.cpp`](../plugins/spike2lcd/spike2lcd.cpp) `describeDisplay`, line 383). This was listed as a High Priority bug in the first pass and is **not a defect**. The pinned `ControllerPlugin.h` (`vpinball@0001745d2`, the SDK header this repo downloads) documents Vulkan-style sizing: "the count field is increased to the number of items while only maxEntryCount are actually copied", and `count` "should be increased even if exceeding maxEntryCount to get the total count". Both plugins increment first and bounds-check before writing `entries[slot]`, as the API specifies. The suggested guard would stop the host from learning that a larger array is needed. Do not change it.
