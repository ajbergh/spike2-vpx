# Implementation plan for Windows-native SPIKE 2 VPX

**Branch** `research/windows-without-wsl` · **Date** December 4, 2026 · **Revised** December 4, 2026 after a source review against SPIKE 2 VPX `ba2499bec` and UnSpike `5593939`

## Implementation status

| Milestone | Status |
| --- | --- |
| Pinned engine source and card inspection | UnSpike v1.0.0 resolves to `5593939cc09480655f437fb255fef1cc3a5e1734`. The branch adds an engine patch for read-only ext4 inspection, logical partition numbering, and Unicode arguments. The upstream runtime archive passed its published SHA-256 check. The patched engine built for Windows x64 with MSVC 19.44, Vita3K Dynarmic and Boost 1.86.0. [Build instructions](../tools/native-engine/README.md) |
| Card derivation and native boot | The branch derives and caches card profiles, stages per-profile saves, and starts the engine in a kill-on-close Job Object. Windows tests cover logical ext4 partitions, Unicode launch arguments, Job Object shutdown, lock contention, and shared-file replacement. The app and exported commands can select the staged engine through the kit's `native_runtime` setting. The native card catalog records the Godzilla desktop run. A vendored copy of the pinned `roms.ini` is golden data for CI. Tests check the common environment, the title maps, the tested-build identities, and the engine command against all 28 entries. A bench script compares a card's derived profile with its matching entry, and the cached Godzilla LE 1.16.0 profile matches it. [Profile check](../tools/native-engine/README.md) Import checksums run in the background, and other card builds remain labeled Untested until verified. Godzilla LE 1.16.0 reached desktop attract and reloaded existing NVRAM after a forced engine stop. More revisions and a kill during a score write remain open. |
| VPX, cabinet, and OpenXR | The branch adds a native controller transport and a BGFX launch path. The renderer patch publishes offscreen LCD frames over localhost with an atomic file mode. The audio patch reads the app's gain and mute settings on the WASAPI worker. Pause requests now use the shared-switch acknowledgement fields and park the guest at JIT block boundaries. Godzilla passed desktop loopback LCD, WASAPI output, and pause acknowledgement on the bench. A prepared table opened directly in VPX can resolve a registered local card. The Godzilla mechanism guard passed live adjustment checks and restores the timed plunger after guest readiness. The runtime can place its external LCD window in a cabinet layout. Direct desktop VPX play and cleanup after a player crash passed the Godzilla bench. A sampled output block showed that Godzilla initializes its node boards by sending every node 8 and 9 coil full power for zero ticks. The controller had turned each of these commands into a 40 ms pulse to the table and DOF at every boot. It now ignores drive commands with no pulse or hold time. Qualification remains open for cabinet placement and physical I/O, and OpenXR. |
| Native installer and release | The native packaging path stages the engine and its file manifest, targets a per-user install, and includes a gate for uninstalling WSL-based releases. The release workflow builds the pinned native engine, publishes a SHA-256 sidecar, and wraps the per-user installer smoke test in a Windows process trace for `wsl.exe`. The smoke test checks legacy refusal, repair, COM registration, and uninstall data ownership. The old machine-wide uninstaller now starts only when the elevated Windows account matches the account that started Setup. A compiled installer fixture passed both SID outcomes and launched a harmless executable from a path with spaces, brackets, apostrophes, and Unicode. The fixture simulated the account mismatch without UAC. The complete installer compiled and its 0.8.0-beta version and SHA-256 were checked. An exported Godzilla command passed desktop launch and shutdown. The hosted smoke run, real UAC handoff, and clean-machine release gates remain open. |
| Native upgrade verification | The installer smoke test accepts an older native package and tests an in-place upgrade using the recorded install directory. It checks the installed version and hashes the game library, prepared-table fixture, cabinet and VPX preferences, and native saves across repair and upgrade. Two minimal Inno fixture packages upgraded in place and preserved the test file hash. The test exposed a short-path alias in Inno's registry entry, so the smoke test normalizes the path before comparing it. Preflight rejected both a same-version baseline and the bench profile with existing app data. WMI process tracing also requires permission this account lacks. The manual Windows workflow now accepts a previous native release tag and verifies the downloaded installer against its SHA-256 sidecar. Local workflow validation passed for a valid package and for rejection of invalid hashes and invalid tags. A hosted two-package run with the application installers remains open. [Smoke-test instructions](Development.md#qualify-an-in-place-native-upgrade) |
| VPX 10.9 native DOF setup & migration | Implemented deterministic VPX 10.9 and legacy DirectOutput discovery, static controller compatibility analysis, staged/atomic migration with repair/refresh/rollback, single-owner runtime backend selection, isolated Expression Lighting writes, Setup/DOF UI integration, and redacted diagnostics. Verified via 202 automated tests (including live Windows `dof64.dll` build 7092 `NullOutputController` boot). Physical PinCab hardware qualification remains open. [DOF migration guide](DOF-Migration-Guide.md) |

### VPX 10.9 Native DOF Provisioning & Migration Workstream

| Phase | Scope | Implemented | Automated-test verified | Windows-runtime verified | Physically qualified |
| --- | --- | --- | --- | --- | --- |
| Phase 1 — Upstream architecture verification | Verified `vpinball/vpinball` build 7092 (`0001745d2`) `DOFPlugin.cpp`, `FileLocator.cpp`, `VPApp.cpp`, `B2SPlugin.cpp`, and pinned `libdof` (`f2a80bf45` / v0.5.4 `087c636eb`) API, `DOFPath`, singular `CabinetConfigFilePattern`, `IniFilesPath`, and controller list. | Yes | Yes | Yes (`D:\VPX 10.9` build 7092) | N/A |
| Phase 2 — Deterministic configuration discovery | `spike2_vpx/dof_migration.py` (`resolve_vpx_10_9_context`, `discover_legacy_dof`) + `padcontroller._vpx_10_9_info()` honoring selected VPX exe, `%APPDATA%\VPinballX\10.9\VPinballX.ini`, portable INI, explicit `-Ini`, `DOFPath`, plugin/dependency DLLs, and registry/B2S/shortcut legacy sources. | Yes | Yes | Yes | Open |
| Phase 3 — Legacy configuration migration | Staged/atomic import, repair, refresh (preserving SPIKE 2 Expression Lighting rows), backup, manifest, rollback, XXE/traversal/overlap guards, and VPX 10.9 INI updates preserving 10.8 files untouched. | Yes | Yes | Yes (live migrated config loaded by build 7092 `dof64.dll`) | Open |
| Phase 4 — Hardware ownership & runtime integration | `Spike2Vpx.Controller` (`DofHost`) single-owner model (`auto` / `native` / `legacy` / `disabled`), session `-Ini` `[Plugin.DOF] Enable = 0` isolation preserving permanent user INI, direct-launch conflict detection, and no unsafe fallback after partial `Init()`. | Yes | Yes | Yes (mocked + virtual `NullOutputController`) | Open |
| Phase 5 — Setup & DOF UI integration | Optional `dof` row in Setup checklist (10 readiness states), automatic read-only discovery on VPX selection, enhanced DOF tab with backend selector, runtime status, async migration/repair/refresh preview dialog, rollback, and diagnostics modal. | Yes | Yes | Yes (Tkinter UI tests) | Open |
| Phase 6 — Expression Lighting integration | `allowed_write_root` isolation guard in `dof_config.py`, isolated native writes, explicit consent gate for shared legacy INI writes, and SPIKE 2 row preservation across refresh. | Yes | Yes | Yes | Open |
| Phase 7 — Diagnostics & recovery | Structured `build_dof_diagnostics()` distinguishing configuration vs. runtime readiness, `controller.log` last-init extraction, redacted inclusion in `support.report()`, automatic failure rollback, and uninstall preservation of user-owned DOF configs. | Yes | Yes | Yes | Open |
| Phase 8 — Automated testing | `tests/test_dof_migration.py` (16 tests) plus full DOF/setup/cabinet/INI/uninstall/workflow regression suite (202 passed, 1 skipped). | Yes | Yes | Yes | N/A |
| Phase 9 — Documentation | Added `Docs/DOF-Migration-Guide.md`; updated `README.md`, `Docs/User-Guide.md`, `Docs/Development.md`, `Docs/Release-Notes-0.8.0-beta.md`, and this roadmap. | Yes | N/A | N/A | N/A |
| Phase 10 — Physical PinCab qualification | Real cabinet testing on VPX 10.8 + clean VPX 10.9 with physical controllers (Pinscape / Pinscape Pico / PinOne Ultra / Teensy / Wemos / LED-Wiz / PacLED64), 24-segment strips, Foo Fighters shaker (`E126`), forced-kill de-energization, and side-by-side 10.8 / 10.9 play. | N/A | N/A | Open | **Open (not yet performed)** |

### Godzilla Windows bench

The user-supplied card extracted to 7,861,174,272 bytes with MD5
`e5a13f9507237eeb774a59ab64199931`, matching Godzilla LE 1.16.0 in the
pinned UnSpike catalog. ZIP extraction and hashing took 60.5 seconds combined.
The bundled Godzilla 2.6 patcher produced a table with a valid VPX MAC.

The first engine run took 6.98 seconds through profile derivation and process
creation. It found root 2, boot 1 and games 3. The node array
`0x007bceb0` and validation sites `0x7d6c1c` and `0x7f86a0` matched the
reference. The prepared-run census also silenced topper nodes 12 and 14 in
addition to the reference's node 2. The engine rendered attract video and
reported WASAPI output. A hidden-window capture delivered 30 consecutive
640 x 360 frames with monotonically increasing sequence values and a
32.6 ms median receive interval.

The first run timed out at the cabinet gate. The LCD showed the coin door
interlock warning and the LED block stayed zeroed. The next run uses the
prepared table map to seed the interlock and trough when the ELF switch
decoder cannot supply them. Windows successfully activated the controller
registered for the standard user.

With the interlock and six trough switches seeded and only node 2 silenced,
the profile matched the pinned reference. VPX 10.9 BGFX x64 build 7122
loaded the Godzilla 2.6 table and the LCD plugin, and rendered live LCD
frames over TCP. The engine reached the shared-block gate in 22.56 seconds
from the start of the warm-save launch, including 5.41 seconds through
profile derivation and process creation. The controller connected when
VPX finished loading, read 97 switch positions and v9 output data, and
logged the table's trough changes. Pause requests 3 and 4 were
acknowledged for pause and resume. VPX closed with exit code 0 and its
engine exited. The engine had reloaded the NVRAM written during the
previous run. A subsequent fault run confirmed the coin, start and two
flipper switch edges in the guest's merged input array, then killed the
engine while VPX was open. The launcher reported the failure and stopped
the session. No output changes were observed during that short input
sequence. A high-score write interrupted by a kill and hardware DOF, B2S,
and OpenXR runs remain unverified. The bench host had no active OpenXR
runtime. The temporary COM registration was removed after the bench runs.

The latest x64 engine rebuilt and booted the same card. It identified five
operator-adjustment descriptors, reloaded saved NVRAM and reached the
shared-block gate in 18.16 seconds. The Windows suite finished with 358
tests passed, 12 skipped and 95 subtests passed.

The Godzilla 2.6 table also opened directly in VPX 10.9 BGFX x64 build
7122 from the VPX command line, with the card registered in the temporary
bench kit. The per-user controller started UnSpike and forwarded seven
queued trough states. It then mapped 97 switches and v9 output data.
VPX rendered the live LCD over loopback TCP. Forcibly closing VPX without
a table Stop call stopped the engine and removed the active session
record within the test's 10-second deadline. A Windows regression test
also verifies the immediate software output-clear call and the Job
Object shutdown when the player process dies. The isolated Windows
suite passed with 359 tests, 12 skipped and 95 subtests passed.

The Godzilla bench also exercised **Export** through the actual generated
Windows command. It reopened the prepared Godzilla 2.6 table against the
local LE 1.16.0 card in VPX build 7122. VPX rendered the live Stern LCD and
the command returned exit code 0 on normal close. The active engine record
was removed. The temporary card selection and COM registration were removed
after the test.

With separate copies of the same Godzilla saves and the same VPX build,
the controller attached in 40.23 seconds with serial startup and in
34.05 seconds with VPX loading during Stern boot. The launcher recorded
the VPX process identity before resuming it, and the controller waited
for the guest-readiness marker before mapping outputs. Both desktop
runs exited cleanly and removed their active records. Terminating Stern
before guest readiness reported a boot failure, stopped VPX, and removed
the active record. Older registered controllers use serial startup.

Windows cabinet tests blocked an in-flight DOF call while more actuator
commands queued. On engine loss or B2S replacement, the workers discarded
the queued activations and sent OFF once the call returned. A synthetic
128-pulse backlog covering 16 outputs drained as 16 OFF calls.

The save-recovery bench used a disposable copy of the Godzilla native saves.
It truncated the newest `NVM` generation (`00000001`) and kept its old
CRC-32 sidecar to represent an interrupted update. At restart, the guest
opened that generation and then read the previous valid `00000000`. It
wrote `00000002` with a matching CRC-32, preserved the previous generation
byte for byte, and reached the shared-block and switch-table readiness gate
in 28.19 seconds with syscall tracing enabled.

A second run interrupted a live Godzilla NVM update in another disposable
copy. A bench-only engine build paused immediately after Windows accepted
the 47,039-byte `00000002` payload. The launcher saw the payload and no
CRC-32 file, then terminated the engine. The unmodified engine restarted
against the same data, reached readiness in 15.12 seconds, preserved the
previous valid generation byte for byte, and rewrote `00000002` with a
matching CRC-32. This interruption occurred during a boot-time NVM update.
A forced stop during a high-score update in play remains open.

The Godzilla mechanism bench used a test engine that reported the real
guest adjustment slots and copied saves. The guard ignored an invalid
check byte, turned the magnet-disable adjustment Off, and held a 17-second
timed plunger at Off while backing up the setting. An initial restart
restored too early and the game overwrote the value during initialization.
After the fix, the launcher retained the backup until it saw valid shared
blocks and the guest switch table. The restarted guest kept the restored
17-second value through the observation period, and the backup was removed.
The production engine patch applied to the clean pinned source and linked
without bench probes. The Windows suite finished with 360 passed, 12 skipped,
and 95 passed subtests.

### LCD capture bench

The production Windows engine streamed Godzilla's Guided Setup screen at
640 × 360 over loopback TCP. The captured text was upright in all three
window states, and the frame sequence stayed strictly increasing across an
engine restart.

| Native LCD window | Complete frames | Mean rate | Median capture interval | 95th percentile | Longest interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Visible | 237 | 29.51 fps | 33.37 ms | 35.25 ms | 172.92 ms |
| Minimized | 241 | 30.03 fps | 33.36 ms | 35.11 ms | 36.18 ms |
| Hidden after restart | 146 | 29.10 fps | 33.35 ms | 35.45 ms | 184.17 ms |

These are engine-to-client measurements on the bench. The renderer
disconnected a stalled TCP reader, then sent 12 ordered frames to its
replacement. In a separate five-second atomic file run, a Windows reader
observed 113 complete ordered frames with 72 distinct images and no TCP
port sidecar. The Windows OpenXR loader had no active runtime entry, so
headset presentation remains open.

The rebuilt VPX plugin renders the live Godzilla LCD over loopback TCP
with one fewer 691,200-byte copy per published frame. The Windows DLL
tests also cover a late TCP port, stale frame rejection across transports,
and a render snapshot remaining intact while another thread renders.

## Target

Deliver SPIKE 2 VPX as a Windows x64 application that plays supported SPIKE 2 card images in **Visual Pinball X 10.9 BGFX x64**, including desktop play, DirectOutput Framework (DOF), B2S, and OpenXR VR with the live Stern LCD in the table's backbox. A fresh Windows installation must be able to install, import a card, prepare and launch a table, export a front-end command, and uninstall with WSL and Virtual Machine Platform disabled. Windows on ARM is out of scope because the engine is an x64 build.

Use the current LCD plugin floor of **10.9.0 build 7092** as the initial minimum. Require the BGFX executable and the 10.9 version family at Setup and at each launch entry point. Record the exact minimum and tested builds before release. VPX 10.8, in both its DirectX 9 and OpenGL players, is no longer supported or tested (decision 2). No 10.8 path carries over, because the required uninstall of the previous release removes its settings (decision 3). Setup rejects a 10.8 executable if the user picks one. [VPX detection and plugin installation](../tools/spike2_emu/vpx/vpxsetup.py) · [Current BGFX release notes](Release-Notes-0.7.0-beta.md#startup-and-native-stern-lcd)

## Card support policy

**Every SPIKE 2 card image that the WSL backend accepts today must run natively**: any code revision of any title with a VPX table map, and any file name. The project documents which card builds were tested. It doesn't restrict play to them.

UnSpike works the other way. Its `roms.ini` has 28 profiles, each pinned to one file size and MD5, and its launcher refuses any other image. We don't inherit that restriction. The profile fields that vary by build are already derived from the card on every WSL run:

| Profile field | Varies by | How the WSL rig derives it today |
| --- | --- | --- |
| Root, boot, and games partitions; game directory | Card layout and multi-game cards | `parts.py` (`identify`, `--list-games`, `--multiboot`, `--spike3`) |
| `PAD_NB_OBJS` (node-board object array) | Build | `nbobjs.py` scans the game ELF |
| `PAD_VAL_MOD`, `PAD_VAL_AUD` (validation sites) | Build | `valsite.py` scans the game ELF |
| `PAD_NB_SILENT`, `PAD_NB_SILENT_FF` | Title and card | `nodecensus.py`, then the `addcab.cfg` check in `run_game.sh` |
| Node identities (`nodes`, `PAD_NB_IDENT`) | Build | The guest shim's `nb_fident_load`, keyed by `PAD_GAME` |
| Switch IDs | Title | `mktables.py` writes `switch_list.txt`. The engine also logs `[sw]` lines. |
| `PAD_GAME` and the common `env` | Title only | Constants |

The analysis scripts are plain Python over the ELF bytes, so they can run under the app's Windows Python unchanged. The only Linux dependency is `parts.py`, which lists and reads ext4 partitions through `debugfs`. On Windows, read the partitions with the engine's own ext4 reader through a small list-and-extract mode added in our engine patch, or with a vendored pure-Python ext4 reader. Port each derivation once. The WSL scripts stay only as development tooling. [Partition discovery](../tools/spike2_emu/parts.py) · [Node objects](../tools/spike2_emu/nbobjs.py) · [Validation sites](../tools/spike2_emu/valsite.py) · [Node census](../tools/spike2_emu/nodecensus.py) · [Run setup](../tools/spike2_emu/watch.sh) · [UnSpike card list](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/compat/roms.ini) · [UnSpike filesystem](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/src/lowerfs.cpp)

How this policy plays out:

- **Identity doesn't gate play.** Cache the derived profile by path, size, and modification time, plus a hash of the game ELF that the analysis reads anyway. A full-image MD5 isn't needed to play. Compute it in the background after import, with progress and cancel, only to label the build. The images are 7.9 to 30.4 GB.
- **Tested builds are a label, not a whitelist.** Keep a versioned list of tested card builds, recording title, edition, code version, size, MD5, and the tables and VPX build they were tested with. Seed it from our own runs. Use UnSpike's 28 profiles as cross-checks for the derived values, not as the source. A build that matches shows **Tested**. Any other build plays with an **Untested card build** notice in the app, and that notice also goes in the support report.
- **Derivation failure is the only refusal.** If a required field can't be derived, report which one before opening VPX and log it. A missing `PAD_VAL_*` site is optional, as it is today. A Spike 3 card, or a title with no VPX table map, is refused just as it is today.
- **Document it.** Add a **Tested card builds** column to [Supported Tables](Supported-Tables.md), and state in the User Guide that other builds of a listed title are expected to work but haven't been verified.

## Decisions

The first draft of this plan assumed things the source doesn't support. All four are settled. Phases 1 to 3 don't depend on them.

1. **Card coverage.** Settled: see the card support policy above. The first native release waits until card-derived profiles pass on more than the pinned builds (see the Phase 1 gate).
2. **Player support.** Settled: **VPX 10.9 BGFX x64 is the only supported player.** VPX 10.8 support and testing are dropped, for both the DirectX 9 (`VPinballX64.exe`) and OpenGL (`VPinballX_GL64.exe`) players. This includes the 10.8 OpenGL VR path through external window capture. No 10.8 test runs are planned or recorded.
   - **What this costs.** Users who stay on 10.8 can't use the native release. The User Guide currently calls 10.9 a beta and points new users to 10.8, so the docs, the **Get VPX** link, and the Setup checklist have to change in the same release. Release notes must call this out as a breaking change, with the 10.9 BGFX upgrade steps.
   - **What to remove.** Remove the DirectX 9 and OpenGL entries from `VPX_EXES` and their tests. Also remove the OpenGL VR external-capture settings (`[PlayerVR]` and capture keys), the 10.8 branches in table preparation and launch, and 10.8 references in the docs.
   - **Risk accepted.** Because 10.9 is pre-release, VPX changes can break the LCD plugin or launch settings. Pin the minimum build, record every tested build, and re-test the plugin on each new 10.9 build before raising the supported version. [User Guide](User-Guide.md) · [Supported players](../tools/spike2_emu/vpx/vpxsetup.py)
3. **Upgrade path.** Settled: **the native installer requires any previous WSL-based release to be uninstalled first, and it migrates nothing.** Assume those releases hold no high scores or settings worth keeping. There is no bridge release, no WSL fallback, no save export, and no in-place upgrade from WSL. The per-title `/data` saves and any cards stored only inside the `SPIKE2-VPX` distro are deleted along with it. Phase 4 covers the mechanics. [Machine saves](../tools/spike2_emu/vpx_machine_data.sh) · [Current uninstaller](../spike2_vpx_uninstall.py)
4. **Code signing.** Settled: **the first native release ships unsigned, and signing starts when the release is stable.** Here "stable" means it leaves development preview, as defined under Verification and release.
   - **What to expect while unsigned.** SmartScreen will warn on the downloaded installer. An unsigned executable that JIT-compiles ARM code and holds its children in a job object may also trip Defender heuristics. Test every preview build with Defender on and real-time protection enabled. Submit any detection to Microsoft as a false positive. Never tell users to disable Defender. A per-folder exclusion is a last resort and must be documented.
   - **What replaces the signature.** Publish the SHA-256 of the installer with each release. Keep the existing pinned-digest check for the native payload, which works without a signature. Release notes and the User Guide show the SmartScreen **More info → Run anyway** step and say that the preview is unsigned.
   - **When signing starts.** Sign the installer, uninstaller, `s2v-engine.exe`, the LCD plugin DLL, and every other executable or DLL the project ships, and timestamp each signature. Add signing to the release build at that point, and change Setup's payload check to verify signatures as well as digests.

## Runtime and ownership

Use **UnSpike v1.0.0 at `5593939cc09480655f437fb255fef1cc3a5e1734`** as the initial engine baseline. It already provides ARM execution through Dynarmic, Linux syscall translation, read-only ext4 and FAT card filesystems, ANGLE/D3D11 graphics, Media Foundation video, and WASAPI audio. Its guest hardware shim and its `UnSpike.Controller` are ports of this project's code. They use the same `padsw` layout and version 9 of `padled.h`, which is also the local version. Keep the SPIKE 2 VPX Windows app, existing table patchers, `Spike2Vpx.Controller`, B2S and DOF dispatch, and the VPX LCD plugin. [Research findings](Windows-Without-WSL-Research.md) · [UnSpike release](https://github.com/mGGk-fr/unspike-emulator/releases/tag/v1.0.0) · [Shared LED block](../tools/spike2_emu/padled.h)

The engine executable, `s2v-engine.exe` (built from UnSpike with `-DS2_EXE_NAME=s2v-engine`), has no profile flag and no card identification. UnSpike's GUI launcher reads `roms.ini`, matches the image, and builds the command line. Our launcher builds the same command line from the card-derived profile:

- `--card`, `--root-part`, and `--boot-part`, plus `--part <games_part>:/<game>:/games/<game>`
- `--overlay <runtime>\guest:/opt/unspike` for the guest shims
- `--upper <persistent dir>` and `--volatile <scratch dir>`. The engine wipes the scratch directory at start and refuses to wipe a non-empty directory it didn't create.
- `--clearenv`, then the `_common` and per-profile `--env` values, plus `PAD_NB_IDENT` when the profile lists nodes
- `--mains-hz`, `--cwd /games/<game>`, `--display --no-activate`, and `-- ./game`

[Engine command line](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/src/main.cpp) · [Upstream launcher](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/src/gui/launcher.cpp)

| Component | Responsibility |
| --- | --- |
| Launcher | Verify the card and table, select the compatibility profile, build the engine command line, hold the per-title save lock, start and monitor the engine and VPX, and clean up the session. |
| Native engine | Run the guest, expose the Windows-backed `padsw` and `padled` blocks under the scratch directory's `dev\shm`, play audio and video, and publish Stern LCD frames to the VPX plugin. |
| Existing controller | Apply table switch inputs and decode lamp, coil, GI, and mech outputs. Retain the existing mapping, B2S, DOF, batched calls, and output shutoff logic. |
| VPX 10.9 BGFX | Render the table and consume the LCD through the existing plugin. In VR, use OpenXR and the prepared LCD flasher in the table's backbox. |

Keep the engine integration as a small, reviewable patch against a pinned upstream revision. Store the revision, patch, and build instructions together. The guest shims and the Windows controller share the `padsw.h` and `padled.h` ABI. Treat a header change here as a rebuild of the guest shims, and check the version at both ends. Upstream has no single-instance lock and no graceful stop, and the patch has to add any that we need. Send the generic framebuffer and lifecycle changes upstream once they've been exercised. Preserve project and third-party notices. [Upstream guest build](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/tools/build-guest.sh) · [Project legal notes](../LEGAL.md)

## What the WSL run does today that the engine doesn't

A prepared VPX run already turns off the boot selector, ball feeder, autoattract, recording, and save states (`PAD_BALL_FEED=0`, `PAD_AUTO_ATTRACT=0`, and others). Several guest-side and host-side pieces still run, and each needs a native owner or an explicit decision to drop it. [VPX launch environment](../tools/spike2_emu/vpx/padlaunch.py) · [Run script](../tools/spike2_emu/watch.sh)

| Today (WSL) | Purpose during VPX play | Native plan |
| --- | --- | --- |
| `mechguard.py` | Turns mech-disabling operator settings back off, such as Batman 66's turntable motor, and applies the hold-in-shooter-lane option (`PAD_LAUNCH_HOLD`). | Port to Windows against the `--upper` save files, or run before boot. Without it, affected tables silently lose mechs. |
| `pausekeep.py` | Stops and resumes the guest for Pause. | Needs engine support. The upstream controller stores the pause flag and does nothing with it. |
| `audio.json` through `PAD_AUDIO_CTL` | Applies the app's volume and mute settings to PCM playback. | The engine's WASAPI output must read the same file. |
| `mktables.py`, which writes `dump/tables/<title>/switch_list.txt` | Gives the controller its switch IDs. | The engine logs the same table as `[sw] id=… num=… node=… bit=…` lines, which upstream's controller parses. Generate `switch_list.txt` from that log, or teach the `Rig` to read it. |
| `padvidhost.py` (ffmpeg) | Decodes H.264 video for the guest. | Replaced by Media Foundation in the engine. Check every title's video codecs. |
| `ballfeed.off` writes | Stop the guest ball feeder when the table has its own trough. | Not needed, because prepared runs don't start the feeder. Remove the native code path. |
| WSLg window handling in `padcontroller.py` | Places and raises the LCD window and recovers WSLg's top-left reset. | Retarget to the engine's Win32 window for cabinet layouts. Drop the WSLg recovery. |

## 1. Prove native boot and card handling

- Reproduce the pinned Windows x64 runtime and record the exact runtime files and their hashes. These include the engine, guest shims, ANGLE DLLs, the C++ runtime, and notices. Check the ARM guest build against a redistributable armhf sysroot if feasible. Any reference files taken from a user's card for local verification stay out of source, CI inputs, and release artifacts.
- Start with the **Godzilla LE 1.16.0** card and the **Godzilla Limited Edition v2.6** table. Then try the **Foo Fighters Pro 1.05.0** card with JP's Foo Fighters 0.5.0 table, its scripted tribute map, and its DOF shaker. Treat the card build and the table map as independent checks. Add titles and revisions as combinations pass. Keep the local VPX map catalog authoritative for table revisions. It has 32 maps, and UnSpike imported 31 of them. [Current table catalog](../tools/spike2_emu/vpx/catalog.json) · [Supported tables](Supported-Tables.md)
- Port card-profile derivation to Windows according to the card support policy. Use the Windows ext4 reader for partition discovery, reuse the existing ELF analysis scripts, and build the engine command line from the result. Check the derived values against UnSpike's `roms.ini` for every one of its 28 builds that we can test. Cache the profile, and recheck when the file is replaced. Label the build **Tested** or **Untested** from the tested-builds list. Verify downloaded engine artifacts with a separate SHA-256 through the existing payload code. [Payload verification](../spike2_vpx/payloads.py)
- Cover the card shapes `parts.py` already handles. These include multi-game cards, where the prepared run picks the title's games partition and skips the boot selector, and test cards. Spike 3 detection must also still refuse.
- Point the engine at the selected `.raw` in place. For a ZIP containing one raw image, extract it into a Windows-managed folder with progress, a space check, a temporary file, and cleanup on failure. Support paths with spaces, Unicode, and secondary drives. A sparse import or a cached copy may have a different digest from the original image. Derive its profile the same way, and match it to the tested list by code version as well as by MD5. Cards that existed only inside the old distro are gone after the required uninstall (decision 3). Users re-import from their own copy of the card.
- Give each boot a unique, app-owned scratch directory. The engine wipes it at start. Use a stable `--upper` directory per card profile. Hold a **per-title** save lock across startup and shutdown, as `vpx_machine_data.sh` does with `flock` today, plus a single-session lock while the LCD plugin and controller registration serve one session. Treat these as distinct states: the engine has started, the blocks are mapped and valid, the game is ready (upstream waits for the first `[input]` log line), and the process has exited.
- **Save durability.** Both backends stop the game hard: upstream calls `TerminateProcess`, and `watch.sh` ends in `SIGKILL`. Don't assume a graceful stop exists. Measure NVRAM durability under a hard kill, including a kill during a high-score write, before deciding whether the engine needs a flush or a stop request.

**Gate** A standard user boots Godzilla into attract mode with WSL disabled, sees video, hears audio at the app's volume setting, and can restart the game with the same settings. Scores survive a forced kill. A card build absent from `roms.ini` also boots to attract from a derived profile and shows the **Untested** label, for example a Godzilla LE code revision other than 1.16.0. Derived values match `roms.ini` for each pinned build tested. Record profile derivation time, background hash time, cold start, and warm start. Capture a readable runtime log for both success and failure.

## 2. Connect VPX and preserve cabinet behavior

- Put the native launch boundary behind the existing app flow in `Player._play`, the `padlaunch.Launch` boundary, and `play_spike2.py`. Give it the card path, selected profile, save and scratch directories, the LCD frame path, readiness, and process lifetime. Keep one implementation of the launch flow for the GUI, PowerShell, and exported front-end commands. Pass session metadata to the VPX and COM processes explicitly, through `PAD_NATIVE_LCD` and the session environment, rather than WSL distro and root variables. Prepared tables launched directly must resolve a registered local card and use the same path. [Player](../spike2_vpx/player.py) · [Launcher](../tools/spike2_emu/vpx/padlaunch.py)
- Write a native transport at the `Rig` boundary. The current `Rig` builds paths under `\\wsl.localhost`, calls `wsl.exe` for reads, fetches, and seeding, and falls back to them when the share fails. The native `Rig` maps `<scratch>\dev\shm\padsw` and `padled` directly. It validates magic, size, and the `padled` version, and keeps the startup switch queue and switch confirmation. Reuse the existing switch writer semantics and output decoder. Map with `FILE_SHARE_DELETE`. Detect a replaced file or a dead engine by watching the process handle, not just by staleness, so stale outputs never reach the cabinet. [Controller](../tools/spike2_emu/vpx/padcontroller.py) · [Switch block](../tools/spike2_emu/padsw.py) · [Upstream connector](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/src/vpx/controller.cpp)
- Retain `Spike2Vpx.Controller` and the existing VBS interface so the same prepared scripts work. Exercise batched and older unbatched scripts. Verify the first trough state, short switch edges, repeated coil firings, mech positions, scripted callbacks, and a table affected by `mechguard`. Pause has to come from the engine patch (see the table above).
- Keep direct DOF and B2S-hosted DOF on the existing Windows paths. Check reconnect and replacement of the B2S host, the Foo Fighters Pro shaker on `E126`, and cabinet lighting. On engine exit, link loss, or table close, clear active cabinet outputs through the existing shutoff path and release held switches. Verify that an old session can't reassert state after cleanup. [DOF recovery behavior](Release-Notes-0.7.0-beta.md#cabinet-outputs-and-table-fixes)
- Own the engine in a kill-on-close Job Object held by the launcher, as upstream does. Test cancel during boot, early engine exit, VPX close, and a launcher crash. Persist diagnostic logs, and remove only scratch directories the stopped session owns. Remove the `wsl --terminate` reminder from exported commands.

**Gate** Godzilla and Foo Fighters Pro play in VPX 10.9 BGFX with WSL disabled. The table sees correct switches, lights, coils, and mechs. The cabinet receives the expected DOF events and de-energizes outputs on stop and after an injected engine kill.

## 3. Publish the LCD and qualify OpenXR VR

- **Where to capture.** The guest draws into an offscreen texture at the game's size, which is not 640 × 360. That texture is then scaled into the window, along with the guide, the F1 stats panel, and an optional splash. Capture from the offscreen texture, never from the window, and don't pass `--splash`. `present()` returns early when the client area is empty, so a minimized window would stop publication. Publish from the render loop independently of `present()`. [UnSpike framebuffer](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/src/display.cpp#L1037-L1150)
- **What to send.** Use the existing `PADRGB1` packet: 640 × 360 top-down sRGB with a 16-byte header. Downscale on the GPU, and flip, because `glReadPixels` returns bottom-up rows. Read back asynchronously through pixel buffer objects. The existing screenshot path calls `glReadPixels` synchronously on the render thread, which is acceptable for one shot but would stall a 60 Hz stream. The plugin drops any frame whose `sequence` isn't greater than the last one, and both current transports use a monotonic capture timestamp. Use a QueryPerformanceCounter value in that field, not a counter that restarts with the engine. [LCD frame format](../tools/spike2_emu/padlcdframe.h) · [VPX LCD plugin](../plugins/spike2lcd/spike2lcd.cpp)
- **Transport.** Lead with loopback TCP. The plugin already reads `<PAD_NATIVE_LCD>.port` and streams from that port by default, with the file as the fallback, so the engine only needs to listen and write the port file. The file path polls every 15 ms, which limits it to about 66 frames per second. It also reads the header and pixels in two calls, so a writer that overwrites in place produces torn frames. The file fallback must write a temporary file and rename it over the target, which the plugin's `FILE_SHARE_DELETE` open allows. At 60 frames per second that is about 41 MB/s of file churn, so mark the file temporary or keep it on the fallback path only. Drop frames for slow readers rather than blocking the renderer.
- Use the BGFX session INI and the existing LCD flasher preparation. Validate the plugin setup against the selected VPX executable, and enable OpenXR only for a VR session. Surface a missing plugin, flasher, or runtime before play. Keep the stored VPX INI intact. For cabinet layouts, place the engine's Win32 window. Show a single LCD when the in-table output is in use.
- Test in monitor mode and in a headset. Verify orientation, aspect ratio, color, attract and game modes, service screens, restart behavior, and uninterrupted video while the native window is minimized, hidden, or covered. Check DOF and B2S while VR is running. [BGFX launch settings](../tools/spike2_emu/vpx/play_spike2.py)

**Gate** A real OpenXR headset shows the live LCD in the correct VPX backbox with the native window minimized. Desktop and VR launches leave the user's normal VPX settings intact. Record the tested headset, OpenXR runtime, and measured LCD frame pacing.

## 4. Replace the WSL release with the native release

The first native release replaces every earlier, WSL-based release outright. It has no WSL backend or fallback, and it migrates nothing (decision 3). Card-derived profiles must therefore pass on the tested builds before it ships, because there is nothing to fall back to.

- **Require the old release's uninstall.** In the installer's `PrepareToInstall` step, look for the existing `SPIKE2-VPX_is1` uninstall entry, which is the current `AppId`. A version older than the first native release, or an install folder containing `installer\setup_spike2_wsl.ps1`, marks a WSL-based release. Show a page that lists what will be removed, then run that release's `UninstallString` and wait for it. Continue only after the uninstall entry is gone, the `SPIKE2-VPX` distro is no longer registered, and the `Spike2Vpx.Controller` registration has been removed. If the user declines or the uninstall fails, stop setup with a message and change nothing. Keep the same `AppId` so the native release shows up as the same product. [Installer](../installer/spike2_vpx.iss)
- **What the old uninstaller removes, and what it leaves.**

  | Removed | Left alone |
  | --- | --- |
  | The `SPIKE2-VPX` WSL distro, with its per-title saves and any cards stored inside it | The user's own card image files outside the app's data folder |
  | The `Spike2Vpx.Controller` registration | VPX, its tables, and its settings |
  | App data: `downloads`, `images`, `lighting-scans`, `logs`, `rig-board`, card caches, and the prepared-table cache | DOF and B2S installations and their configuration |
  | App files: `audio.json`, `setup.json`, `vpx.json` | Other WSL distributions, and the WSL feature itself |

  The native release therefore starts with an empty library. The user re-imports each card, selects VPX 10.9 BGFX, and prepares tables again. Release notes must say so plainly.
- **The old uninstaller needs WSL running.** It calls `wsl --terminate` and `wsl --unregister SPIKE2-VPX`, and it fails if WSL can't remove the distro. If the user has already disabled WSL, setup must stop. The message tells them to re-enable WSL long enough to finish, or to run `wsl --unregister SPIKE2-VPX` themselves and retry. Don't delete the WSL registration or its disk directly. Release notes must say to install the native release **before** turning WSL off. The distro is registered per user, so the elevated handoff checks the Windows account SID before running the old uninstaller. The interactive release test must confirm that credentials from a different administrator account stop the handoff before legacy cleanup runs.
- **Native install.** Update Setup and the installer to check the native engine, VPX 10.9 BGFX, the LCD plugin, and controller registration. Verify per-user installation and COM registration on a standard account. Remove WSL feature checks, distro setup, WSLg probes, cache controls, and recovery prompts. Keep the Linux tooling only where it still serves development, with no installed dependency. Package the pinned engine, required libraries, plugin, and license notices in the installer or a versioned native payload with a verified digest. The files are unsigned until the release is stable (decision 4). [Setup](../spike2_vpx_setup.py) · [Installer](../installer/spike2_vpx.iss)
- Update saved executable selection, the in-app launch action, `Play-Spike2Vpx.ps1`, exported commands, support reports, the README, and the User Guide for the 10.9 BGFX requirement. Retire the 10.8 DirectX 9 and OpenGL selection, the OpenGL VR capture path, and the matching installer and Setup checks. Preserve meaningful front-end arguments, and report incompatible legacy launch flags with a clear way to re-export. [Front-end entry point](../Play-Spike2Vpx.ps1)
- **Later native-to-native upgrades** install in place and keep game entries, prepared table paths, layout, DOF and backglass settings, VPX arguments, and native saves.
- **Native uninstall.** Remove the WSL distro removal (`remove_runtime`) from the native uninstaller, so it never calls `wsl.exe`. Keep the current behavior of removing app-owned data, including native saves, and keeping other files the user saved there. Update the `ConfirmUninstall` text, which still mentions the emulator runtime. [Uninstaller](../spike2_vpx_uninstall.py)

**Gate** On a machine without WSL enabled and with Defender on, the packaged application passes fresh install, repair, native-to-native upgrade, and uninstall without invoking `wsl.exe`. Installed over 0.7.0-beta with WSL enabled, it runs the old uninstall and confirms the distro and controller registration are gone. After that, a card re-import and play succeed. Installed over 0.7.0-beta with WSL disabled, or with the uninstall declined, setup stops with guidance and changes nothing. A front-end export opens the correct table, native game, and LCD.

## Verification and release

| Area | Automated coverage | Release evidence |
| --- | --- | --- |
| Setup and packaging | Accept eligible 10.9 BGFX, reject the 10.8 DirectX 9 and OpenGL players and 10.9 builds that are too old, verify payload digests (and signatures, once signing starts), fail a smoke test on any `wsl.exe` invocation. Detect WSL-based releases by version and marker file, and refuse to continue while the old uninstall entry, distro, or controller registration remains. Use two native packages to check that an upgrade stays in the installed directory and preserves the saved files. | Fresh standard-user install and play with WSL and Virtual Machine Platform disabled and Defender on. Install over 0.7.0-beta with WSL enabled, with WSL disabled, and with the uninstall declined. |
| Card profiles | Run the derivation scripts on synthetic ELF and partition fixtures. Compare the derived fields with every `roms.ini` entry as golden data. Test refusal of Spike 3 cards and cards with no map, and reporting of each underivable field. | Derived profiles boot on every tested build in the list, including at least one build absent from `roms.ini` for each title where such a card is available. Untested builds show the label and are named in support reports. |
| Launch and storage | Test command-line construction from derived profiles, replaced images, invalid ZIPs, path quoting, cancellation, timeout, lock contention, and teardown with a fake engine. | First-time and warm starts, clean restart after a forced kill, no stuck processes, and save retention across a hard kill. |
| Controller and DOF | Feed synthetic blocks and switch edges through the native adapter and existing decoder. Check ABI version mismatch, engine death, output clearing, reconnect, B2S/DOF routing, and the `E126` regression. | Godzilla and Foo Fighters Pro on a cabinet with real DOF feedback, including a forced engine kill. |
| BGFX LCD and VR | Test packet shape, orientation, timestamp ordering across engine restarts, torn-file rejection, plugin configuration, and preservation of the regular VPX settings file. | Correct in-table LCD in desktop and OpenXR VR with the native window minimized, plus a run with active DOF and B2S. |
| Compatibility and performance | Keep the versioned list of tested card builds (title, edition, code version, size, MD5), with table versions, VPX builds, and known problem combinations. Generate the **Tested card builds** column in Supported Tables from it. | Compare several cold and warm runs against a WSL baseline on the same hardware and table. Record profile derivation time, background hash time, time to attract and to a usable VPX, CPU and memory use, LCD pacing, and audio or input regressions. |

Use synthetic fixtures in CI and user-owned cards for bench and cabinet runs. Set performance thresholds from the first matched baseline. Treat native releases as an unsigned development preview until native desktop play, DOF, and headset VR pass. The release that leaves preview is the first signed one. Every card build of a listed title is playable. The tested list grows only as builds are exercised.

## First implementation slice

Derive the Godzilla LE 1.16.0 profile from the card on Windows, check it against its `roms.ini` entry, and build the engine command line from it in our launcher. Boot the exact Windows-local image in a kill-on-close job, and hold the session until VPX closes. Then attach a thin native `Rig` that maps the scratch directory's `padsw` and `padled`, with switch IDs taken from the engine's `[sw]` log lines. Capture the runtime build, the initial shared-block snapshot, a hard-kill save check, and a successful VPX play log.

The next slice adds the LCD publisher over loopback TCP and exercises the same BGFX table in OpenXR. The Foo Fighters Pro cabinet run verifies scripted DOF and covers a second card profile. Ship the preview unsigned, with published installer hashes (decision 4).
