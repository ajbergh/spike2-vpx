# SPIKE 2 VPX 0.8.3 release notes

## Downloads

- **Windows x64 installer:** [Download SPIKE2-VPX-Setup-0.8.3-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.3/SPIKE2-VPX-Setup-0.8.3-x64.exe) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.3/SPIKE2-VPX-Setup-0.8.3-x64.exe.sha256)
- **Linux x64 release archive (VPX 10.9):** [Download SPIKE2-VPX-0.8.3-Linux-x64.tar.gz](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.3/SPIKE2-VPX-0.8.3-Linux-x64.tar.gz) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.3/SPIKE2-VPX-0.8.3-Linux-x64.tar.gz.sha256)

Verify the checksum after downloading. See the [Windows-native setup and upgrade guide](User-Guide.md#windows-native-development-preview) or [Linux setup guide](Linux.md) for installation instructions.

## Windows-native runtime and compatibility

- **Dungeons & Dragons LE startup and switch-table fixes.** Added the D&D LE
  card ELF hash in `native_card.py` and forced `PAD_NB_HEXREG=0` for that
  build so the Windows launcher uses SD-card-derived node identities and avoids
  a startup crash (`f58e042`). Restricted `swstruct` `PAD_SW_STRUCT` /
  `PAD_SW_COUNT` switch-table globals to ELFs with writable segments of
  64 MiB or larger (`PR #53` / `01c2f4f`), so D&D LE uses the shim's
  by-shape switch finder and delivers playfield and trough switches cleanly.
  Updated [Supported Tables](Supported-Tables.md) and regression coverage.
- **Renderer buffer safety.** Fixed a stack buffer overrun in
  `tools/spike2_emu/glbridge.c` (`PR #50` / `fc1b80e`) when formatting the
  one-time `glTexDirectVIV` unsupported-format message.
- **VBScript error handling.** Updated `PADSPIKE2.vbs` (`PR #51`) to clear
  `Err` on return from `PadLog` and capture `Err` before logging, preventing
  latent error-state leaks across Windows and Wine VBScript engines.
- **Native switch-ID verification and fallback.** Runtime switch IDs now use
  only entry-table-verified IDs; when those are unavailable, a fallback switch
  table can be exposed through the native session overlay. Updated the
  Aerosmith Pro mapping to version 1.02 and added regression coverage.

## Native DOF cabinet options

- **Opt-in Stern ROM cabinet mappings.** Native DOF can add supported shaker,
  playfield mechanism, button, and matrix rules to the session configuration.
  Optional experimental award captions are available for supported matrix
  profiles. These options are off by default; session rules do not modify the
  source configuration. **Apply to Native DOF INIs…** can persist selected
  rules after creating a backup.
- **Expression Lighting controls.** Side-strip and speaker brightness can be
  adjusted independently. An optional setting preserves existing speaker
  column rules when synchronizing Expression Lighting. A separate option can
  disable B2S during Native DOF play when its DirectOutput plugin would compete
  for cabinet hardware. See the [DOF migration guide](DOF-Migration-Guide.md)
  and [user guide](User-Guide.md#expression-lighting).

## Table fidelity and lighting backports

Existing prepared tables for these titles should be repatched from their
original `.vpx` files to pick up the updated scripts and objects:

- **Teenage Mutant Ninja Turtles LE and Pro (`PR #54` / `43d8352`).**
  Added ramp sign clear-dome overlays (`PadDomeTrainingLeft` /
  `PadDomeTrainingRight`), the pizza disc magnet (`PadPizzaMagnet` +
  `PizzaTrigger`), Pro independent upper-left flipper (`SolULFlipper`) and
  left-orbit lock exit (`PadVanExit`), independent orbit flasher routing, and
  lamp-tick ball-lock and lair-post recovery (`PadVanHeal`).
- **John Wick LE and Pro (`PR #55` / `1b06dbd`).** Added full-car collision
  coverage and deflection (`PadCarHome` / `PadCarOut` / `PadCarTimer_Timer`),
  open-crate-to-VUK physics (`Kexitcoffre` -> `Krampcoude`, `kickz`),
  suppression of conflicting table rain/spotlights/GI tint, visible arch-lane
  ball locks via `replaced_subs` (`Karche_Hit`), and `full_colour` RGB arrows.
- **Rush LE (`PR #56` / `5f388df`).** Mapped Cygnus X-1 books (`I001` /
  `I004`), multiball (`I022`), extra ball (`I020`), Super Jackpot sign (`Fl7`),
  Rush ramp decal (`I099`), corner flashers, and numbered combo inserts
  (`PAD-1953`); added action-button ramp diverter (`PadRampEnter` /
  `PadRampDiverter` / `PadRdvCatch`) and table-added GI ownership (`PadRdvOwnGI`)
  (`PAD-1984`); and added `PadLampHome` WRB GI color restoration (`PAD-1714`).

## Native Linux port (VPX 10.9)

- **Linux VPX plugin and sidecar.** Added the native Linux VPX 10.9 C++
  plugin (`plugins/spike2/`) and Python sidecar (`padsidecar.py`) sharing
  `padcontroller.Bridge`, `native_session.py`, table maps, and `padvpx`
  patching with Windows. Matches VPX builds by plugin header hashes
  (including `10.9.0-7175` and `10.9.0-7267`).
- **Linux runtime, DOF, and table writer.** Added pure-Python `.vpx` writing
  (`cfbwrite.py`), `padvpx prepare`, POSIX session management
  (`native_posix.py`, `s2v-engine`), `libdof.so` integration, NVIDIA EGL /
  focus / service-key updates in `padglhost.c`, Fedora cross-compiler
  wrappers (`tools/spike2_emu/xcc/`), and Debian `/usr/sbin` `PATH` handling.
- **Linux release archive and docs.** Added `scripts/build-linux-release.sh`,
  `scripts/test-linux-release.sh`, and CI jobs that produce and smoke-test
  `SPIKE2-VPX-0.8.3-Linux-x64.tar.gz` alongside the Windows installer. See
  [Linux.md](Linux.md) and [Linux-Port-Summary.md](Linux-Port-Summary.md).

## Contributors

Thank you to the contributors whose pull requests made this release possible:

- **[Stefan Axelsson](https://github.com/saxelsso)** — Linux VPX 10.9 port,
  Linux CI and release archive, and renderer buffer-safety fix
  ([#50](https://github.com/ajbergh/spike2-vpx/pull/50),
  [#51](https://github.com/ajbergh/spike2-vpx/pull/51)).
- **[dkkohler](https://github.com/dkkohler)** — Dungeons & Dragons LE support,
  board-candidate fix, and switch-table compatibility
  ([#43](https://github.com/ajbergh/spike2-vpx/pull/43),
  [#45](https://github.com/ajbergh/spike2-vpx/pull/45),
  [#53](https://github.com/ajbergh/spike2-vpx/pull/53)).
- **[Goldschlager](https://github.com/goldshlager)** — Original native DOF
  compatibility and Stern ROM mapping contributions, incorporated into the
  Native DOF and Expression Lighting work ([#58](https://github.com/ajbergh/spike2-vpx/pull/58),
  [#64](https://github.com/ajbergh/spike2-vpx/pull/64)).
- **[Adam Bergh](https://github.com/ajbergh)** — Native runtime and compatibility
  fixes, table backports, Native DOF and Expression Lighting, and contributor
  documentation
  ([#47](https://github.com/ajbergh/spike2-vpx/pull/47),
  [#48](https://github.com/ajbergh/spike2-vpx/pull/48),
  [#52](https://github.com/ajbergh/spike2-vpx/pull/52),
  [#54](https://github.com/ajbergh/spike2-vpx/pull/54)–[#57](https://github.com/ajbergh/spike2-vpx/pull/57),
  [#59](https://github.com/ajbergh/spike2-vpx/pull/59)–[#63](https://github.com/ajbergh/spike2-vpx/pull/63)).

Release documentation and policy additions include [CONTRIBUTING.md](../CONTRIBUTING.md),
issue/PR templates, AI contributor instructions, [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md),
[SECURITY.md](../SECURITY.md), and [Upstream-Integration.md](Upstream-Integration.md).

## Install or upgrade

- **Windows x64:** Run `SPIKE2-VPX-Setup-0.8.3-x64.exe` after verifying its
  `.sha256` checksum. Requires Windows 10 build 19044 or later (x64) and
  VPX 10.8 x64 or VPX 10.9 BGFX x64 (build 7092 or later). Follow the
  [Windows-native development preview](User-Guide.md#windows-native-development-preview)
  instructions if upgrading from an older WSL release.
- **Linux x64 (VPX 10.9):** Download `SPIKE2-VPX-0.8.3-Linux-x64.tar.gz`,
  verify its `.sha256` checksum, and follow [Linux.md](Linux.md).
