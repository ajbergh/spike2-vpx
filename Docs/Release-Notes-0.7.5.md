# SPIKE 2 VPX 0.7.5 release notes

SPIKE 2 VPX 0.7.5 adds an offline installer containing the pinned SPIKE 2
Linux runtime.

## Online and offline installers

- `SPIKE2-VPX-Setup-0.7.5-x64.exe` is the smaller installer; setup downloads and
  verifies the runtime when it is needed.
- `SPIKE2-VPX-Offline-Setup-0.7.5-x64.exe` includes the same pinned runtime.
  Setup verifies and imports it directly, without downloading or making a
  second copy of the archive.
- Both installers include the third-party notices and have a matching
  `.sha256` checksum file.

The offline installer avoids a runtime download, but WSL installation or
updates may still require an internet connection. WSL 2 and hardware
virtualization are required.

## Install or upgrade

- Choose the online or offline installer from the release assets.
- Close SPIKE 2 VPX and Visual Pinball X before running the installer over an
  existing installation.
- Setup preserves an already registered `SPIKE2-VPX` runtime.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.7.4...v0.7.5)
