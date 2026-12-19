# SPIKE 2 VPX — Upstream integration review and roadmap

- **Review date:** 2026-12-08 (revalidated same day; extended 2026-12-10 through upstream `v1.772.0` on `release/0.8.4`)
- **Status:** Engineering roadmap (`release/0.8.3` PRs `#54`–`#57` merged; `release/0.8.4` adds `PAD-1976` Linux `hwshim.c`, `PAD-1993`/`PAD-1994` Rush fixes, `PAD-2018` `nfozzy_arming`, `PAD-2023`/`PAD-2027` TMNT Glider Remix + `vpxmerge`, UnSpike `4f4a30fc` DXVA video decode / seek-storm `reposition()` / `--perf`, `native-tables` cache pruning, LCD z-order guard, and Settings/diagnostics UI; live VPX/card/PinCab validation and remaining P1/P2 items pending)
- **Downstream:** [SPIKE 2 VPX](https://github.com/ajbergh/spike2-vpx), `release/0.8.3` at [3b95fde](https://github.com/ajbergh/spike2-vpx/commit/3b95fde8e), `release/0.8.4` working tree
- **Upstream:** [Pinball Asset Decryptor (PAD)](https://github.com/davidvanderburgh/pinball-asset-decryptor), `1.772.0` at [834a0a7](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/834a0a77f) (prior watermark `1.745.0` at [3492109](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/3492109909c1c690aae8789f4f75e73270fc8fe1))

## 1. Executive summary

The strongest immediate backport candidates are the latest TMNT LE/Pro, John Wick LE/Pro, and Rush LE table-mechanics and lighting fixes. These address observable gameplay defects rather than merely adding features. A second group of changes improves LCD window handling, VPX version-specific configuration, native-runtime compatibility, test coverage, and I/O performance.

Do **not** perform a blanket upstream merge. SPIKE 2 VPX 0.9.0-beta2 is a purpose-built Windows-native application with a different runtime, packaging, controller, DOF, and VR architecture. Port the behavioral intent of shared components while preserving downstream-specific code and tests.

| Area | Priority | Decision | Initial target |
| --- | --- | --- | --- |
| ~~TMNT mechanics and lighting~~ | P1 | ~~Port coordinated series~~ (Merged in `PR #54`) | 0.8.3 |
| John Wick mechanics and lighting | P1 | ~~Port maps/patcher~~ (Merged in `PR #55`); adapt motor behavior separately | 0.8.3 |
| ~~Rush inserts, flashers, ramp diverter and GI~~ | P1 | ~~Port PAD-1953 and the post-watermark PAD-1984 together~~ (Merged in `PR #56`) | 0.8.3 |
| ~~LCD positioning and focus~~ | P1 | ~~Adapt~~ (Overlap-aware `_keep_on_top` adapted in `fix/lcd-keep-on-top`) | 0.8.3 |
| VPX 10.8/10.9 configuration isolation | P1 | Reconcile partial overlap | 0.8.3 |
| King Kong game-start stability | P1 | Reproduce and adapt only if necessary (a D&D LE native startup workaround already exists downstream) | 0.8.3 / 0.9.0 |
| Rush directory-entry handling | P2 | Investigate native equivalent | 0.9.0 |
| Automated game qualification | P2 | Adapt route data and testing | 0.9.0 |
| Large-card I/O | P2 | Benchmark and adapt | 0.9.0 |
| Progress reporting and async logging | P2 | Adapt | 0.9.0 |
| Upstream integration ledger and monitoring | P2 | Establish | Ongoing |
| Gameplay film recording | P3 | Defer | Optional |
| WSL/other manufacturers/physical flashing | — | Skip for native product | — |

P1 = maintenance-release candidate; P2 = follow-on engineering work; P3 = optional feature. Release numbers are proposals, not commitments.

### Scope, evidence, and limitations

- Screened 300 upstream commit entries from 2026-12-05 13:28 UTC through 2026-12-08 15:14 UTC, including release and merge entries. Examined selected commit descriptions, changed-file inventories, and corresponding downstream source files.
- This is a focused review of the recent upstream window, not a complete audit of every historical difference or every patch hunk. No reliable historical last-sync baseline was established; the pinned upstream HEAD is a **review watermark**, not a claim that all earlier changes were reconciled.
- Source findings below distinguish verified missing symbols or mappings from candidate behaviors requiring reproduction. Upstream test results are attributed to upstream and are not downstream certification.
- No native builds, game cards, real PinCab tests, headless VPX sessions, or regression suites were executed as part of the review. No claims of downstream runtime correctness are made.
- The downstream source links in this report refer to the reviewed snapshot where possible. Recheck current branch state and intervening changes before implementing.
- Findings were revalidated against current downstream `main` (ee1b08d64) and against upstream commit messages and file lists. All cited upstream commit SHAs, PAD ticket assignments, downstream commit SHAs and relative links were confirmed to exist; the review watermark itself is deliberately unchanged.

### Post-watermark updates

Both repositories moved after the review watermark. None of the changes below alters a P1/P2 decision except where stated.

- **Downstream (1fbb8cd → ee1b08d, and `release/0.8.3` through 01c2f4f):** [f58e042](https://github.com/ajbergh/spike2-vpx/commit/f58e042c5) fixed a Windows startup crash for the Dungeons & Dragons LE card build by forcing `PAD_NB_HEXREG=0` in [native_card.py](../tools/spike2_emu/vpx/native_card.py). On `release/0.8.3`, PR `#53` ([01c2f4f](https://github.com/ajbergh/spike2-vpx/commit/01c2f4f96)) additionally restricts `swstruct` `PAD_SW_STRUCT`/`PAD_SW_COUNT` globals to ELFs with writable spans of 64 MiB or larger so D&D LE uses the shim's switch finder, and PRs `#54`, `#55`, and `#56` land the TMNT, John Wick, and Rush table-fidelity backports (recorded in sections 9 and 10).
- **Upstream (e89d7da, 1.742.0 → 3492109, 1.745.0):** 18 further commits through 2026-12-08 17:40 UTC. The Rush-relevant ones are PAD-1984 ([9afb9bd](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/9afb9bda9), [a7340ff](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/a7340ff00), [2dda380](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/2dda3802e)); all three change only `rush_le.shadow.json`. They are folded into section 3.3 and the ledger. The rest (JJP model picker, JJP cabinet/topper lamps, JJP music-dip setting, and PAD-1985/1986 merges) are JJP-only and out of scope under section 8. They were screened by commit message only.

## 2. Architecture and integration boundaries

The UnSpike path in SPIKE 2 VPX 0.9.0-beta2 uses a native Windows x64 engine based on UnSpike v1.0.0 and Dynarmic. It builds from pinned revisions, applies [unspike.patch](../tools/native-engine/unspike.patch), and bundles the native engine, guest overlay and runtime dependencies. See [native engine build documentation](../tools/native-engine/README.md), [development guide](Development.md), and [0.8.2 release notes](Release-Notes-0.8.2.md).

| Layer | Upstream PAD | Downstream SPIKE 2 VPX | Integration treatment |
| --- | --- | --- | --- |
| Game runtime | Linux/WSL SPIKE 2 path, hwshim.c | Native UnSpike/Dynarmic and downstream patches | Translate behavior; never overwrite wholesale |
| Table generation | padvpx, vpxshadow, title maps | Related but modified implementations | Selective backport |
| Controller | PAD VPX bridge | Spike2Vpx.Controller; native LCD, focus, DOF and VR | Adapt interfaces and tests |
| Application UI | PAD project-oriented UI/web UI | Windows Tk application and setup/player modules | Reimplement useful concepts |
| Installer | PAD release and platform tooling | Native Windows installer, pinned inputs, smoke tests | Preserve downstream |
| Product scope | Multiple manufacturers, image/project tools | Stern SPIKE 2 VPX interoperability | Exclude unrelated systems |

Protect existing downstream functionality:

- VPX 10.8 DX9/OpenGL x64 and VPX 10.9 BGFX x64 (minimum supported 10.9 build 7092); OpenXR VR on supported 10.9 builds.
- Native DOF, one hardware owner, Expression Lighting, per-session overlays, and Metallica lamp-routing fixes.
- Existing table maps, compatibility metadata, controller identity, native engine manifest and hash checks, installer repair/upgrade/uninstall safeguards.
- Read-only source cards; separate prepared VPX copies; preserve user settings and saves according to documented lifecycle.
- No proprietary game code, SD-card images, extracted media, unlicensed table files, or generated installers in Git. See [LEGAL.md](../LEGAL.md) and [LICENSE](../LICENSE).

## 3. P1 — Table fidelity backports

### 3.1 Teenage Mutant Ninja Turtles LE and Pro

**Recommendation:** Backport the recent TMNT series together, with dependencies and repatch markers, in one focused PR.

| Upstream commit | Change | Porting decision |
| --- | --- | --- |
| [91d65cf](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/91d65cfe80) | Ramp training panels | Reconcile with later ramp-sign fixes |
| [ee234ce](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ee234ce9d6) | Dynamic ramp-sign illumination | Port relevant changes |
| [6b09eb3](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/6b09eb342a) | Training domes rather than incorrect sign effects | Port final behavior |
| [9fbd3fa](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/9fbd3facbe) | Pizza disc magnet (PAD-1950) | Port |
| [9a0c55f](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/9a0c55f1c4) | Pro lock release and independent upper-left flipper (PAD-1952) | Port |
| [bebef3e](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/bebef3ed59) | Independent orbit flashers (PAD-1963; Pro lamp 61/24 remapped onto 8/63) | Port |
| [d4ab6d6](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/d4ab6d69aa) | Recover balls left in locks between games (PAD-1963) | Port |

#### Findings

- **Pizza magnet:** Upstream connects the game-controlled PIZZA MAGNET (node 9, coil 6) to a VPX magnet callback and avoids competing turntable forces while it holds a ball. Upstream reports three balls held clustered on the disc for seven seconds in headless VPX, then thrown by the turntable on release. Upstream adds a `cvpmMagnet` on `PizzaTrigger` (strength 25, no centre grab) switched by `SolCallback(8) PadPizzaMagnet`, on both the LE and Pro maps. Downstream maps identify PIZZA MAGNET, but the inspected patcher lacks the new PadPizzaMagnet implementation.
- **Ball lock recovery:** A roll-down step lost from core.vbs's timer queue can leave a ball on no switch when a game ends, causing an extra release (and a miscounted ball) in the next Ninja Pizza Multiball. Downstream already has PadVanHeal; upstream additionally calls recovery on the lamp tick so recovery does not depend on another lock-coil event, and takes a lost LAIR post disarm the same way. Upstream reports recovery to LOWER LOCK 1 in about 1.5 seconds in headless testing.
- **Flippers and lock release:** Reconcile independent Pro upper-left flipper control (SolULFlipper follows the machine's UPPER LEFT FLIPPER coil, 8/6, rather than the left flipper coil), the Pro lock's new hidden-kicker exit at the top of the left orbit (map key `van_exit`), and LE/Pro differences. With the flipper held, lock balls spill onto the pizza disc magnet.
- **Lamp ownership:** Upstream introduces lamp_flasher_objects to separate physical flasher objects that previously shared a lamp block. The inspected downstream maps lack this key. Preserve independent left/right orbit behavior and Training/Glider effects rather than reverting to a static sign.

#### Downstream touch points

- [patch_turtles_le.py](../tools/spike2_emu/vpx/patch_turtles_le.py)
- [turtles_le.vpxmap.json](../tools/spike2_emu/vpx/turtles_le.vpxmap.json)
- [turtles_pro.vpxmap.json](../tools/spike2_emu/vpx/turtles_pro.vpxmap.json)
- Applicable upstream cases from tests/test_vpx_bridge.py, adapted to the downstream test layout and controller.

#### Acceptance criteria

- [ ] LE and Pro patch successfully from the appropriate original table revisions, with no duplicate callbacks or generated-script errors.
- [ ] The pizza disc holds multiple balls when energized and releases them on de-energization; ball accounting is correct.
- [ ] Upper-left flipper and lock release behave as expected for each edition.
- [ ] A game ending with a locked ball cannot leave an orphan that contaminates the next game.
- [ ] Left/right orbit flashers and ramp-training indications respond independently to correct lamp states.
- [ ] Old prepared tables are identified for repatching; original tables are untouched.
- [ ] Headless tests plus applicable player/cabinet/DOF checks pass.

### 3.2 John Wick LE and Pro

**Recommendation:** Port the table mechanics and script changes together. Handle the guest motor-status protocol as a separate native-runtime investigation.

| Upstream commit | Change | Decision |
| --- | --- | --- |
| [fcf623b](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/fcf623b8d1) | Car collision coverage (PAD-1904) | Port table behavior |
| [e2190c7](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/e2190c70f8) | Car position/status reporting | Investigate native equivalent |
| [4bd65c6](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/4bd65c6e54) | Parked car hit scoring and ball deflection | Port |
| [e74d05d](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/e74d05d9fb) | Crate-to-VUK routing (PAD-1933) | Port prerequisite |
| [da401b1](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/da401b1fa2) | Suppress conflicting rain/spotlights/GI (PAD-1935) | Port |
| [40cb890](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/40cb890662) | Open-crate physics (PAD-1937) | Port final behavior |
| [f2f070b](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/f2f070b05f) | Visible arch-lane ball locks (PAD-1945) | Port |

#### Findings

- **Car:** Improve collision coverage and switch behavior for home/away states, including the later LE-specific parked-car correction and ball deflection. Upstream reports that corrected native-game motor status allows away-position hits to score. The upstream status change (e2190c7: home 0x08, out 0x10, nothing while travelling; previously the game saw node 9's switch byte 0xeb at home and dropped every hit) is in the Linux hardware shim, hwshim.c, not the downstream Windows runtime.
- **Crate/VUK:** The open crate should allow balls to roll into the small VUK above it. Its own kicker must not capture balls merely passing through an open crate. The closed crate can still capture a ball when appropriate.
- **Continental lock:** Upstream keeps the same physical balls visible in the arch lane, with LOCK 1–3 switches reflecting actual held balls. The release post lets them roll out, avoiding disappearance/recreation artifacts.
- **Shadow-game effects:** Suppress the original table's rain overlay, spotlights, return-lane posts, and GI coloration where the emulated game owns those outputs. This is an ownership correction, not a blanket removal of table lighting.
- **Script extension:** Upstream vpxshadow.py introduces replaced_subs so extra_vbs can replace original routines such as Karche_Hit. This capability and several associated map entries are absent from the inspected downstream files. Ensure safe name matching and avoid double event handlers.

#### Downstream touch points

- [john_wick_le.shadow.json](../tools/spike2_emu/vpx/john_wick_le.shadow.json)
- [john_wick_pro.shadow.json](../tools/spike2_emu/vpx/john_wick_pro.shadow.json)
- [vpxshadow.py](../tools/spike2_emu/vpx/vpxshadow.py)
- Upstream test cases in test_pad1904_wick.py, test_pad1842_wick_le.py, test_pad1933_wick_crate.py, test_pad1935_wick_rain.py, test_pad1937_wick_crate.py, and test_vpx_bridge.py.
- Separate native engine investigation in [tools/native-engine](../tools/native-engine/).

#### Acceptance criteria

- [ ] Correct scoring and mechanical response for valid car hits; home/away state and switch behavior are verified separately.
- [ ] Open-crate shots roll through toward the VUK; soft shots can roll back out; closed-crate capture remains correct.
- [ ] Three locked balls remain visible and switch states agree with physical ball count; release does not duplicate or lose balls.
- [ ] Shadow rules cannot override Stern-owned rain/spotlight/GI behavior; unrelated effects remain functional.
- [ ] replaced_subs is tested for correct replacement, missing routines, and repeat patching.
- [ ] Existing prepared tables require repatch when appropriate; original tables are not modified.
- [ ] LE/Pro headless tests and applicable PinCab checks pass.

### 3.3 Rush LE

| Upstream commit | Change | Decision |
| --- | --- | --- |
| [dbf4233](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/dbf4233a62) | Inserts, Super Jackpot sign, and flashers follow game (PAD-1953) | Port |
| [9afb9bd](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/9afb9bda9) | Action button picks the ramp side; a table's own ramp diverter follows (PAD-1984, post-watermark) | Port after PAD-1953 |
| [a7340ff](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/a7340ff00) | Table-added GI bulbs (RushGIUpper/Flippers/Back/Scoop) follow machine GI after repatch (PAD-1984, post-watermark) | Port |
| [2dda380](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/2dda3802e) | Diverter flap moves with each action press (PAD-1984, post-watermark) | Port; supersedes the ramp-entry guess in 9afb9bd |
| [8df336e](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/8df336ec036844cfa3b57698b2407f70b2810a94) | Filesystem directory-entry type correction (PAD-1976) | Investigate native behavior |

The downstream [rush_le.shadow.json](../tools/spike2_emu/vpx/rush_le.shadow.json) still carries the pre-PAD-1953 guessed lamp layout: it has a lamps block and repatch entries, but the combo inserts remain marked GUESS (for example I028, I023 and Fl7 at their old LED positions), the Cygnus X-1 books (I001/I004), multiball (I022), upper-scoop extra ball (I020) and Rush ramp decal (I099) are not mapped, and the PAD-1953 repatch marker (`PadLamps.Add "1817", Array(I001)`) is absent. Port the mapping while preserving downstream-specific metadata and controller behavior.

PAD-1984 builds on that map: with rush_le 1.19, the game pulses RAMP DIVERTER (node 9, coil 6; downstream currently lists it with no callback) and lights LOWER LEFT/RIGHT FLASH for the picked side, and the three PAD-1984 commits are the final form (the last one drops the ramp-entry guess). Tables without the fork are unchanged upstream. Land it in the same PR as PAD-1953 since both rewrite the same file.

Upstream's second fix is not a direct table change: the Linux emulator's fuse2fs mount reported every directory entry as DT_UNKNOWN, so Rush (which counts only DT_REG entries under assets/lcd/GameLogos) always fell back to one cover. Upstream reports varied startup cover images following a Linux shim correction. Test native enumeration independently before changing the engine.

- [ ] Correct Cygnus X-1 inserts, Super Jackpot sign, Rush ramp decal and flashers follow the game.
- [ ] Action button changes the ramp-diverter side; the diverter flap and LOWER LEFT/RIGHT flashers agree; tables without the fork are unaffected; table-added GI bulbs survive repatch.
- [ ] Repatch marker identifies stale prepared tables.
- [ ] Native cold boots are sampled for startup artwork variation and directory enumeration behavior; no unnecessary engine change if already correct.
- [ ] Verify native firmware-title discovery if relevant to the reported directory-entry issue.

## 4. P1/P2 — Native runtime compatibility

### 4.1 King Kong LE and Pro: game-start stability

[PAD-1979 / ac051a4](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ac051a4018f35bdde5ec6cf615b4c65ea052ad73) identifies three distinct issues:

| Upstream cause | Native applicability |
| --- | --- |
| Shared card store unmounted after WSL restart; overloaded 9p access | Skip WSL mount fix |
| King Kong LE/Pro crash in the game's own code: an event handler walks an unlocked global list while the main thread grows it and reads the freed block; upstream's hwshim gives the list room at the first pthread_create | Potentially applicable to a native engine only if the same fault reproduces; reproduce first |
| King Kong charges $1.00 per credit but the automated test dropped a quarter | Adapt test setup |

Upstream reports 22/22 successful start checks after fixes (11 King Kong LE, 5 King Kong Pro, Avengers LE/Pro, D&D LE, Star Wars LE, Stranger Things/LE). This does not establish native-engine correctness.

Downstream already has one native start-stability workaround that postdates the review watermark: f58e042c5 (see [post-watermark updates](#post-watermark-updates)) addresses a Windows startup crash for the D&D LE build by using derived node identities. Treat it as existing evidence for the baseline in the first checklist item below, not as a port of PAD-1979.

- [ ] Establish repeated native cold-start/game-start baseline with legally supplied local cards; record firmware and engine versions.
- [ ] Separate credit/setup failures from hangs and crashes.
- [ ] Compare native logs and protocol behavior; only implement a native workaround if the defect is demonstrated.
- [ ] Validate affected LE/Pro builds and representative unaffected titles; preserve engine pins and reproducibility.
- [ ] Record exact success counts and failures in compatibility evidence.

### 4.2 John Wick car status and downstream stepper work

Review [e2190c7](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/e2190c70f8) against native motor status handling. Do not assume the Linux shim's fix applies unchanged.

Existing downstream commits to preserve and reconcile:

- [54becdb](https://github.com/ajbergh/spike2-vpx/commit/54becdb513bab2042a98b9799f6d723bc3f176b1): live stepper position and optional timed moves.
- [62e2de6](https://github.com/ajbergh/spike2-vpx/commit/62e2de657b2d71d692f8bdc481ef504005920c58): home-finished status.
- [7919773](https://github.com/ajbergh/spike2-vpx/commit/791977336357fa861b3f2ece41fba5350fb9d788): 2025-generation device array parsing.
- [0c83cc8](https://github.com/ajbergh/spike2-vpx/commit/0c83cc8b613806a566d8f2d2e3be935cfc38a8c7): aligned firmware-profile records.

These commits establish existing downstream work, not proof that every change is active in the Windows-native execution path.

Acceptance: validate home/away/in-motion transitions, valid hits, and reset behavior. Include D&D and Batman or other relevant motor-bearing titles in regression testing where fixtures are available. Upstream's e2190c7 regression-checked Batman 1.14's motors; note the D&D LE build now takes the derived-identity startup path (f58e042c5), so motor behavior there should be validated on that path.

### 4.3 Rush directory enumeration

[PAD-1976 / 8df336e](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/8df336ec036844cfa3b57698b2407f70b2810a94) corrects Linux directory-entry metadata and firmware-title name handling. Verify native guest filesystem semantics first; the upstream root cause is the fuse2fs mount returning DT_UNKNOWN, which may not exist in the native engine. The same commit also fixes `nb_fw_title` reading `d_name` at the wrong offset (readdir64 +19 vs readdir +11), which truncated the name's first eight characters. Treat existing downstream hwshim.c as legacy/reference code unless its active use is established. Do not change proprietary firmware or distribute game assets.

## 5. P1 — Window management and VPX configuration

### 5.1 LCD stacking, focus, and fullscreen

| Upstream commit | Change |
| --- | --- |
| [0efd248](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/0efd2483a6) | Keep LCD above player (PAD-1912) |
| [fc0204a](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/fc0204a538) | Detect exclusive fullscreen and support borderless |
| [2c419eb](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/2c419ebc50) | Only raise when necessary; bound retries (PAD-1963) |

Upstream observed repeated window raises roughly four times per second. Its solution raises only when the table window really overlaps the game screen (a table on another monitor hides nothing), and after four consecutive undone raises backs off for 30 seconds and logs once. Note that 0efd248 and fc0204a are changes to PAD's Visual Pinball tab and bridge; downstream's equivalents live in its launcher and controller, so adapt behavior rather than code.

The inspected downstream [padcontroller.py](../tools/spike2_emu/vpx/padcontroller.py) has its own native LCD identification and foreground handling, but lacks upstream windows_overlap and _keep_on_top implementations. This is a candidate for behavioral adaptation, not proof the same defect occurs in 0.8.2.

- [ ] Reproduce overlap/stacking issues on desktop and cabinet; distinguish true fullscreen from borderless.
- [ ] Use overlap-aware, non-focus-stealing raise behavior with bounded retries and throttled diagnostics where needed.
- [ ] Never continuously raise a display located on another monitor unnecessarily.
- [ ] Preserve keyboard focus, pause behavior, player window/grip handling, native LCD plugin, and OpenXR.
- [ ] Avoid modifying user display preferences without explicit user action.

### 5.2 VPX 10.8/10.9 side-by-side settings

[PAD-1964 / 191d17c](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/191d17c08d) adds player discovery and version-aware INI resolution. Upstream's motivation: 10.9 ships its BGFX, OpenGL and DirectX players as separate downloads (BGFX default), so a 10.9 folder may lack VPinballX64.exe; PAD now finds any of the three, prefers BGFX then OpenGL for 10.9, and skips the DirectX runtime check for 10.9. [b15f280](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/b15f280101) fixes cross-platform test mocking.

Downstream already implements VPX 10.8 DX9/OpenGL and 10.9 BGFX selection, player-build identification, per-table compatibility metadata, native DOF and VR. Do not replace these with upstream's broader but different support policy.

The inspected [padvpx.py](../tools/spike2_emu/vpx/padvpx.py) exposes a parameterless vpx_ini_path(), whereas upstream accepts version and executable directory. Audit actual caller paths before concluding that any configuration is misdirected.

| Config scenario | Expected outcome |
| --- | --- |
| 10.8 shared configuration | Selected 10.8 instance only |
| 10.9 per-version directory (`%APPDATA%\VPinballX\10.9`) | Resolve selected 10.9 config |
| Executable-local/legacy INI | Respect actual player layout |
| First-run 10.9, no version folder yet | Decide deliberately: upstream writes the shared INI until 10.9 creates its own folder. Confirm VPX 10.9's actual initialization before copying this; avoid unintended 10.8 writes |
| Side-by-side 10.8 and 10.9 | Preserve independent configuration and DOF migration rules |

Touch points: [padvpx.py](../tools/spike2_emu/vpx/padvpx.py), [vpxsetup.py](../tools/spike2_emu/vpx/vpxsetup.py), [player.py](../spike2_vpx/player.py), [test_vpx_ini.py](../tests/test_vpx_ini.py), and setup/DOF paths as indicated by caller audit.

- [ ] Resolve selected executable/version for all INI writes and reads.
- [ ] Exercise legacy/shared and version-specific paths with disposable fixtures.
- [ ] Verify 10.8 fullscreen/borderless and relevant 10.9 settings without changing unrelated config.
- [ ] Retain current supported-player policy, native plugin setup, and DOF migration safeguards.

## 6. P2 — Automated native game qualification

The route and automated-player series is a strategic testing opportunity rather than a replacement for real VPX table physics.

| Upstream commit | Change |
| --- | --- |
| [0d0c3be](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/0d0c3be4dc37b738b0fac70bb141e7bed7d16425) | Named shot routes |
| [62f3038](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/62f3038f3c03a3ba3f61f2e41118a8fd8d2aa898) | Routes across SPIKE 2 titles and fail on unknown switches |
| [057bb5c](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/057bb5c253ea734dd4fd6322c35a429473a81217) | Auto-play and film recording |
| [4fd7e07](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/4fd7e07ea99bf04cf69fbe38e486284da18f1fc8) | Realistic shot timing; separate JJP music feature |
| [ac051a4](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/ac051a4018f35bdde5ec6cf615b4c65ea052ad73) | Rig game-start fixes |

Upstream's latest timing change covers 32 SPIKE 2 route files. Evaluate autoplay.py, ballpath.py, balldrive.py, routes/*.json, test_ball_routes.py, test_autoplay.py, and test_pad1979_rig_start.py under their upstream paths. Do not import JJP-only changes or WSL launch machinery.

### Proposed test architecture

1. Launch pinned native runtime with locally supplied test card, isolated temporary saves, bounded startup timeout, and no physical outputs by default.
2. Feed title-appropriate synthetic shot routes through a native test adapter, with deterministic seeds and explicit switch/route validation.
3. Observe switch, coil, lamp, status, LCD, and process telemetry where available.
4. Assert expected state transitions, fail on unknown switches, enforce timeouts, and capture sanitized failure evidence.
5. Export machine-readable results keyed by card/build, engine manifest, table revision and player version.
6. Independently run actual VPX headless physics tests and physical cabinet qualification; simulated switches do not prove physics or hardware correctness.

| Test group | Required evidence |
| --- | --- |
| Cold boot | Reaches attract state within agreed timeout |
| Credits/start | Correct credit handling and successful start |
| Ball serve/plunge | Correct trough and shooter transitions |
| Routes/scoring | Named shots generate expected switch/score responses |
| Flippers/motors | Expected coil and mechanical state transitions |
| Lamps | Title-appropriate lamp changes |
| Multiball/drain | Correct ball accounting |
| Stability | No crash/hang during bounded test |
| Shutdown | Processes terminate and logs flush |
| Persistence | Test saves remain consistent across restart |

- [ ] Define independent pure route tests using synthetic fixtures.
- [ ] Establish native transport adapter and isolated test harness.
- [ ] Pilot Godzilla plus affected TMNT/John Wick/Rush and King Kong builds as fixtures permit.
- [ ] Extend to supported titles incrementally.
- [ ] Keep proprietary card/table fixtures out of public CI; use explicit opt-in local qualification or appropriately isolated private test infrastructure.
- [ ] Integrate evidence into [Supported Tables](Supported-Tables.md) without marking untested combinations verified.
- [ ] Defer browser playfield film recording unless a specific diagnostic requirement justifies it.

## 7. P2 — Application performance and reliability

### 7.1 Pace large card-image writes

[593a306](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/593a306a5da8cae685d9654fbbb0c99ea8121f08) and [d333d21](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/d333d21417ad910d5de82c2482022d9354b2d580) introduce periodic flushing every 256 MB in upstream sparse/full copies, card import and in-place expand. Upstream reported unwritten data of up to 6 GB sitting in the Windows cache and build-thread write waits of 15, 14, and 18 seconds before and zero afterward on three runs of its project workflow. These are upstream measurements, not SPIKE 2 VPX benchmarks.

Downstream touch points:

- [player.py](../spike2_vpx/player.py), copy_card(), archive extraction and preparation.
- [native_cache.py](../spike2_vpx/native_cache.py), which already contains flush/fsync logic.
- [cardcopy.py](../tools/spike2_emu/cardcopy.py), inherited legacy card-copy code; currently imported only by [import_vpx_card.py](../tools/spike2_emu/import_vpx_card.py) (it uses `cardcopy.unused_ranges`). Confirm whether that importer is on any native path before treating cardcopy as relevant. Upstream's change is to its `sparse_copy`, which flushes every `FLUSH_EVERY` (256 MB).

Benchmark SATA SSD, NVMe, and external USB where available. Measure wall time, UI responsiveness, write latency, output integrity, cancellation and cleanup. A Python buffer flush is not equivalent to durable OS synchronization; choose the correct operation based on actual contention, platform and durability requirements. Do not apply fsync indiscriminately. Preserve sparse behavior, source-card immutability, atomic publication and hash verification.

- [ ] Establish repeatable baseline and test candidate intervals.
- [ ] Verify byte-identical outputs and expected sparse allocation where applicable.
- [ ] Confirm interrupted imports never publish an incomplete card or damage existing data.
- [ ] Adopt only if measurements support benefit.

### 7.2 Nonblocking logs and progress

[a8ca1b9](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/a8ca1b9575da3258997c20d87ded263ff7b1dd6c) introduces async session logging and better progress behavior. Upstream reported its app loop stalled for up to 27 seconds during heavy writes. Related progress-plan series includes [d1dfff7](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/d1dfff72d3), [3dd1e26](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/3dd1e2617f), [950c471](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/950c47194b), and [9a8cc37](https://github.com/davidvanderburgh/pinball-asset-decryptor/commit/9a8cc37e1e).

Adapt to the downstream Windows UI, not PAD's web UI and extraction project model. Audit existing worker threads, progress callbacks and controller logging before adding new machinery.

- [ ] Keep UI responsive during card imports, analysis, table preparation and runtime startup.
- [ ] Use a bounded log queue or equivalent, ordered writes and explicit shutdown flush; retain important failure messages.
- [ ] Report actual stage and measured progress; use indeterminate progress when work cannot be measured, not misleading estimates.
- [ ] Preserve cancellation semantics and cleanup on exceptions.
- [ ] Test slow disk simulation, log-writer failure, full queue and shutdown.

## 8. Out of scope and deferred changes

| Upstream feature area | Decision / rationale |
| --- | --- |
| JJP Godfather/Wonka, Kiss the Ring, JJP key server and custom modes | Skip: other manufacturer |
| American Pinball and other non-Stern emulators | Skip: unrelated to SPIKE 2 VPX |
| WSL startup/recovery, shared mounts, key cleanup and distro setup | Skip for native builds. Preserve legacy upgrade guidance. |
| Physical card writing/resizing and embedded project bundles | Skip: outside native read-only play workflow |
| Custom sound-bank encoding and other asset-modification workflows | Skip: outside scope |
| PAD project UI/web UI, release numbering, installer/update tooling | Skip: downstream architecture and release process differ |
| Browser film recorder and separate virtual playfield | Defer: VPX supplies playfield; diagnostic use may be evaluated separately |
| Full upstream hwshim replacement | Reject: runtime mismatch; evaluate individual behaviors |

An upstream fix may include multiple concerns; for example 4fd7e07 combines useful SPIKE 2 route timing with JJP-only audio changes. Review hunks, not just commit titles.

## 9. Implementation roadmap

Use one focused PR per workstream, branched from current main and reconciled with already-merged changes. Do not use an indefinite mega-branch or cherry-pick release/merge commits. Proposed maintenance release 0.8.3 and engineering release 0.9.0 require maintainer approval.

| PR | Workstream | Effort | Dependencies | Target | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | TMNT coordinated mechanics/lighting backport | Medium | Current maps and tests | 0.8.3 | Merged (`PR #54` / `43d835272`; live table/PinCab pending) |
| 2 | John Wick table fidelity and replaced_subs | Medium–high | Script generator compatibility | 0.8.3 | Merged (`PR #55` / `1b06dbdee`; live table/PinCab pending) |
| 3 | Rush mapping, ramp diverter, GI and repatch (PAD-1953 + PAD-1984) | Medium | Current Rush map; PAD-1953 before PAD-1984 | 0.8.3 | Merged (`PR #56` / `5f388df72`; live table/PinCab pending) |
| 4 | LCD focus, overlap and VPX config isolation | Medium | Native controller and player paths | 0.8.3 | LCD `_keep_on_top` adapted (`fix/lcd-keep-on-top`); `0.8.x` already separates 10.8/10.9 INIs |
| 5 | Native runtime compatibility | High | Reproduction; pinned engine contract | 0.8.3 / 0.9.0 | Pending reproduction (D&D LE `f58e042` & `PR #53` landed separately) |
| 6 | Automated gameplay qualification | High | Native test adapter; local fixtures | 0.9.0 | Pending |
| 7 | I/O and async progress/logging | Medium | Benchmarks and responsiveness baseline | 0.9.0 | Pending |
| 8 | Upstream monitoring and maintenance ledger | Low–medium | Review watermark; agreed cadence | Ongoing | Active |

For each PR: review upstream diff and dependencies; identify downstream equivalents; port minimal coherent changes; include adapted regression tests; record upstream SHA attribution; validate patch generation and repatch handling; document manual test limitations. Merge only after required CI and appropriate review. Do not increment VERSION, tag or release without approval.

## 10. Upstream integration ledger

Entries marked **Ported (code/maps)** have been merged into `release/0.8.3` with automated unit/patcher tests passing; live VPX table, card, and PinCab validation remain pending unless explicitly noted.

| Ticket / commits | Component | Decision | Status | Downstream PR / evidence |
| --- | --- | --- | --- | --- |
| PAD-1914 / 91d65cf, ee234ce, 6b09eb3 | TMNT signs/flashers | Port final state | Ported (code/maps) | PR `#54` (`43d835272`), `tests/test_tmnt_backport.py`; live table/PinCab pending |
| PAD-1950 / 9fbd3fa | TMNT magnet | Port | Ported (code/maps) | PR `#54` (`43d835272`), `tests/test_tmnt_backport.py`; live table/PinCab pending |
| PAD-1952 / 9a0c55f | TMNT flipper/lock | Port | Ported (code/maps) | PR `#54` (`43d835272`), `tests/test_tmnt_backport.py`; live table/PinCab pending |
| PAD-1963 / bebef3e, d4ab6d6 | TMNT orbit/lock recovery | Port | Ported (code/maps) | PR `#54` (`43d835272`), `tests/test_tmnt_backport.py`; live table/PinCab pending |
| PAD-1904 / fcf623b, 4bd65c6 | John Wick car | Port | Ported (code/maps) | PR `#55` (`1b06dbdee`), `tests/test_john_wick_backport.py`; live table/PinCab pending |
| PAD-1904 / e2190c7 | John Wick motor status | Investigate/adapt | Pending | — |
| PAD-1933/1937 / e74d05d, 40cb890 | John Wick crate/VUK | Port | Ported (code/maps) | PR `#55` (`1b06dbdee`), `tests/test_john_wick_backport.py`; live table/PinCab pending |
| PAD-1935 / da401b1 | John Wick lighting ownership | Port | Ported (code/maps) | PR `#55` (`1b06dbdee`), `tests/test_john_wick_backport.py`; live table/PinCab pending |
| PAD-1945 / f2f070b | John Wick locks/replaced_subs | Port | Ported (code/maps) | PR `#55` (`1b06dbdee`), `tests/test_john_wick_backport.py`; live table/PinCab pending |
| PAD-1953 / dbf4233 | Rush lighting | Port | Ported (code/maps) | PR `#56` (`5f388df72`), `tests/test_rush_backport.py`; live table/PinCab pending |
| PAD-1984 / 9afb9bd, a7340ff, 2dda380 | Rush ramp diverter and GI (post-watermark) | Port with PAD-1953 | Ported (code/maps) | PR `#56` (`5f388df72`), `tests/test_rush_backport.py`; live table/PinCab pending |
| PAD-1912/1963 / 0efd248, fc0204a, 2c419eb | LCD windows | Adapt | Adapted (`0efd248` + `2c419eb`) | Merged into `0.8.3`, `tests/test_lcd_keep_on_top.py` (`fc0204a` not needed: `0.8.x` already sets `-DisableTrueFullscreen` for 10.8); live VPX 10.8 check pending |
| PAD-1964 / 191d17c, b15f280 | VPX support/INI | Partial overlap; audit | Pending (`padvpx.vpx_ini_path`) | `play_spike2.py` and `dof_migration.py` already separate 10.8/10.9 INIs; parameterless `padvpx.vpx_ini_path()` still hardcoded |
| PAD-1976 / 8df336e | Directory entries & `nb_fw_title` | Port on Linux; verify native | Ported on Linux (`release/0.8.4`) | `tools/spike2_emu/hwshim.c` (`+11` offset + `dt_fill`), `tests/test_linux_engine.py`; Windows UnSpike native enumeration verification pending |
| PAD-1979 / ac051a4 | Runtime start stability | Reproduce/adapt | Pending | Related but separate: downstream `f58e042c5` (D&D LE startup) and PR `#53` / `01c2f4f96` (D&D LE switch-table discovery) |
| PAD-1975 / 0d0c3be, 62f3038 | Routes | Adapt | Pending | — |
| PAD-1978 / 057bb5c | Autoplay/film | Adapt testing; defer film | Pending | — |
| PAD-1982 / 4fd7e07 | Route timing | Adapt SPIKE 2 portion | Pending | — |
| PAD-1968/1972/1974/1980 / progress series | Progress and logging | Adapt concepts | Pending | — |
| PAD-1981 / 593a306, d333d21 | Card copy | Benchmark/adapt | Pending | — |
| PAD-1993 / a64f3c945 | Rush right orbit & right ramp shots | Port | Ported (`release/0.8.4`) | `rush_le.shadow.json`, `tests/test_rush_backport.py`; live table/PinCab pending |
| PAD-1994 / 5470501c6, 7a184c779 | Rush upward LL1, arrows, `optional` GI & `PadHasItems` | Port | Ported (`release/0.8.4`) | `vpxshadow.py`, `rush_le.shadow.json`, `tests/test_rush_backport.py`; fixes Windows `RushGIUpper1` undefined error |
| PAD-2018 / 6af5162f2 | Automatic nFozzy flipper arming & `.vbs` warning | Port | Ported (`release/0.8.4`) | `vpxshadow.py`, `tests/test_nfozzy_arming.py` (including `cscript` edge test) |
| PAD-2023 / 4f6ef905f, ae09667cc, d0a332cf8 | `raw_coil_rewrite`, `gi_leds` `9/0` & `9/1` exclusion, multi-key `launch_key` | Port | Ported (`release/0.8.4`) | `padcontroller.py`, `vpxshadow.py`, `turtles_le.vpxmap.json`, `tests/test_pad2023_tmnt_glider.py`, `tests/test_tmnt_backport.py` |
| PAD-2027 / ad295e482 | TMNT with Glider Remix, `vpxmerge`, `builds_on`, `rebase` | Port & adapt | Ported (`release/0.8.4`) | `vpxmerge.py`, `cfbwrite.py`, `vpxfile.py`, `patch_turtles_le.py`, `turtles_le_glider.vpxmap.json`, `padvpx.py`, `vpxsetup.py`, `spike2_vpx/player.py`, `tests/test_pad2027_tmnt_glider_remix.py` |
| PAD-2027 / 321a70083f | Centre the Glider diverter and give the LE remix a distinct output name | Port | Ported (`release/0.8.5` branch) | `patch_turtles_le.py`, `turtles_le_glider.vpxmap.json`, `tests/test_pad2027_tmnt_glider_remix.py`, `tests/test_player_workflow.py`; headless VPX validation pending |
| UnSpike `4f4a30fc` | GPU video decode (DXVA), `reposition()` seek-storm fix, and `--perf` / `UNSPIKE_PERF` engine monitor + `perf-report.py` | Port engine & report tool; skip `src/vpx/controller.cpp` | Ported (`release/0.8.4`) | `tools/native-engine/unspike.patch`, `tools/native-engine/perf-report.py`, `tests/test_native_perf.py`; live VPX/Metallica validation pending |
| PAD-1987..2029 (non-VPX/out-of-scope) | JJP modes/UI, Spike 3 custom modes/co-op/Pokemon 0.88, Emulate/Practice/Write-tab card edits, CGC spaces, PAD updater/remote send | Skip | Skipped (`v1.745.0`–`v1.772.0`) | Outside Windows-native read-only Stern SPIKE 2 VPX scope |

### Ongoing process

- Keep this document as the initial ledger; split into a dedicated ledger and roadmap if maintenance volume warrants it.
- Consider scripts/review-upstream.py and .github/workflows/upstream-review.yml to periodically report new upstream commits since the reviewed watermark. Generate review reports rather than automatically merging upstream code.
- Record full SHA, date, ticket, relevant file paths, decision (port/adapt/skip/investigate/already present), reason, downstream PR/commit and validation status. Do not label an older unreviewed commit as reconciled.
- Detect new commits on the actual upstream main branch; distinguish version bump and merge commits from functional changes. If ancestry comparison is unreliable, use an explicit reviewed-SHA ledger.
- Preserve upstream MIT attribution and all applicable third-party license notices. Review the repository's legal guidance; no upstream license grants rights to proprietary games or tables.

## 11. Release qualification

The maintainer confirmed physical cabinet and VR testing for 0.8.5.
The matrix below describes the validation scope. Individual results for every
table and player combination were not recorded. Use only table/player combinations supported by existing metadata; record unsupported and untested combinations rather than claiming universal support.

| Validation | VPX 10.8 DX9 | VPX 10.8 OpenGL | VPX 10.9 BGFX |
| --- | --- | --- | --- |
| TMNT LE/Pro gameplay | If supported | If supported | If supported |
| John Wick LE/Pro gameplay | If supported | If supported | If supported |
| Rush LE gameplay | If supported | If supported | If supported |
| LCD focus, placement, fullscreen | Required | Required | Required |
| Native DOF and Expression Lighting | Required | Required | Required |
| Cabinet/multimonitor | Required | Required | Required |
| VR and live Stern LCD | N/A | OpenVR capture | OpenXR with spike2lcd |
| Repatch older prepared tables | If supported | If supported | If supported |
| Native installer upgrade from 0.8.2 | Required (installer-level) | Required (installer-level) | Required (installer-level) |

### Engineering gates

- Run the repository's documented Python regression suite (python -m pytest -q) with isolated dependencies. Include targeted map, controller, native cache, native Windows, DOF, VR and LCD tests as relevant.
- Run the existing [Linux/legacy tests](../.github/workflows/test.yml) and [Windows installer workflow](../.github/workflows/windows-installer.yml) as required by the affected subsystem; do not treat Linux coverage as native proof.
- Use pinned native engine build and SDK inputs; retain manifest and checksum checks.
- Test repair, upgrade and uninstall in a disposable Windows profile for changes that affect installer/runtime integration.
- Use headless VPX to validate table mechanics where legally available. Test native runtime with local owned cards and physical PinCab hardware separately, with outputs disabled by default in automated tests.
- Capture exact firmware version, table version, player build, native engine version, test environment and result. Update the supported-table catalog only on actual evidence.
- Check no source card or original table is mutated, no new WSL dependency appears, and no native DOF ownership/VR/display regression is introduced.

## 12. Recommended execution order and decision

Begin with TMNT, John Wick and Rush: these have the strongest source-level evidence of downstream gaps and high player-visible benefit. Follow with window/configuration improvements and native compatibility reproduction. Then invest in automated gameplay qualification and measured performance improvements.

The goal is not to keep SPIKE 2 VPX identical to PAD. The goal is to continuously benefit from upstream behavioral discoveries and shared VPX integration improvements while maintaining the project's Windows-native architecture, reliable installer, cabinet compatibility, VR and DOF capabilities.

## References

- [Upstream reviewed main snapshot](https://github.com/davidvanderburgh/pinball-asset-decryptor/tree/e89d7da0216b65e85f78bdc696514e38f6e77eb3)
- [Upstream main at revalidation (1.745.0)](https://github.com/davidvanderburgh/pinball-asset-decryptor/tree/3492109909c1c690aae8789f4f75e73270fc8fe1)
- [Downstream reviewed main snapshot](https://github.com/ajbergh/spike2-vpx/tree/1fbb8cdbc9fdd1bd4198e7b1fd7eb31356ff33d4)
- [Upstream MIT license](https://github.com/davidvanderburgh/pinball-asset-decryptor/blob/main/LICENSE)
- [Downstream native engine build guide](../tools/native-engine/README.md)
- [Downstream development guide](Development.md)
- [Downstream supported tables](Supported-Tables.md)
- [Downstream DOF migration guide](DOF-Migration-Guide.md)
- [Downstream legal notice](../LEGAL.md)
