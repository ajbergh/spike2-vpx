# SPIKE 2 VPX 0.8.3 release notes

## Windows-native runtime and compatibility

- **Dungeons & Dragons LE startup fix.** Added the D&D LE card ELF hash in
  `native_card.py` and forced `PAD_NB_HEXREG=0` for that build so the Windows
  launcher uses SD-card-derived node identities and avoids a startup crash.
  Updated [Supported Tables](Supported-Tables.md) and regression coverage.
- **Renderer buffer safety.** Fixed a stack buffer overrun in
  `tools/spike2_emu/glbridge.c` when formatting the one-time
  `glTexDirectVIV` unsupported-format message.
- **VBScript error handling.** Updated `PADSPIKE2.vbs` to clear `Err` on
  return from `PadLog` and capture `Err` before logging, preventing latent
  error-state leaks across Windows and Wine VBScript engines.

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

## Contributor documentation and policies

- Added [CONTRIBUTING.md](../CONTRIBUTING.md), issue/PR templates, AI
  contributor instructions, [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md),
  [SECURITY.md](../SECURITY.md), and [Upstream-Integration.md](Upstream-Integration.md).

## Install or upgrade

- **Windows x64:** Run `SPIKE2-VPX-Setup-0.8.3-x64.exe` after verifying its
  `.sha256` checksum. Requires Windows 10 build 19044 or later (x64) and
  VPX 10.8 x64 or VPX 10.9 BGFX x64 (build 7092 or later). Follow the
  [Windows-native development preview](User-Guide.md#windows-native-development-preview)
  instructions if upgrading from an older WSL release.
- **Linux x64 (VPX 10.9):** Download `SPIKE2-VPX-0.8.3-Linux-x64.tar.gz`,
  verify its `.sha256` checksum, and follow [Linux.md](Linux.md).
