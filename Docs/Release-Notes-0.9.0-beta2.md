# SPIKE 2 VPX 0.9.0-beta2

This beta refreshes the Windows and Linux packages for the dual-engine
0.9.0 release. See the [0.9.0-beta release notes](Release-Notes-0.9.0-beta.md)
for the original feature overview and known limitations.

## Downloads

After publication, download the packages and matching SHA-256 files from the
[v0.9.0-beta2 release](https://github.com/ajbergh/spike2-vpx/releases/tag/v0.9.0-beta2).

- Windows x64 installer — `SPIKE2-VPX-Setup-0.9.0-beta2-x64.exe`
- Linux x64 archive — `SPIKE2-VPX-0.9.0-beta2-Linux-x64.tar.gz`

Verify the matching checksum before installing. The Windows installer is
unsigned. Game software, card images and tables are not included.

## Changes since 0.9.0-beta

- Windows now supports version 1809 (build 17763) and later.
- Game cards and VPMU cache entries work through Windows junction and symbolic
  link paths.
- VPMU catalog validation, matching, community workbook capture and patcher
  staging handle malformed or repeated input more reliably.

For setup, upgrade and shared-ROM instructions, see the
[user guide](User-Guide.md#windows-native-development-preview).
