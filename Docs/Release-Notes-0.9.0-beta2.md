# SPIKE 2 VPX 0.9.0-beta2

This beta refreshes the Windows and Linux packages for the dual-engine
0.9.0 release. See the [0.9.0-beta release notes](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.9.0-beta)
for the original feature overview and known limitations.

## Downloads

Download each package and verify it with the matching SHA-256 file:

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.0-beta2/SPIKE2-VPX-Setup-0.9.0-beta2-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.0-beta2/SPIKE2-VPX-Setup-0.9.0-beta2-x64.exe.sha256))
- [Linux x64 archive](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.0-beta2/SPIKE2-VPX-0.9.0-beta2-Linux-x64.tar.gz) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.0-beta2/SPIKE2-VPX-0.9.0-beta2-Linux-x64.tar.gz.sha256))

Verify the matching checksum before installing. The Windows installer is
unsigned. Game software, card images and tables are not included.

## Changes since 0.9.0-beta

- Windows now supports version 1809 (build 17763) and later.
- Game cards and VPMU cache entries work through Windows junction and symbolic
  link paths.
- VPMU catalog validation, matching, community workbook capture and patcher
  staging handle malformed or repeated input more reliably.

For setup, upgrade and shared-ROM instructions, see the
[user guide](https://github.com/ajbergh/spike2-vpx/blob/v0.9.0-beta2/Docs/User-Guide.md#windows-native-development-preview).
