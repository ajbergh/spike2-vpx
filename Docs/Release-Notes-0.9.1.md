# SPIKE 2 VPX 0.9.1

SPIKE 2 VPX 0.9.1 is the first public release of the 0.9.x line. It establishes
dual-engine playback: UnSpike for VPX 10.8 and VPMU for compatible VPX 10.9
BGFX installations, with shared card preparation and migration support. It also
includes the native Windows runtime and the Linux VPX 10.9 runtime.

This release is suitable for public testing, but real cards, tables, VPX
profiles, cabinet hardware and VR hardware can vary. Back up card files,
library settings and native saves before upgrading.

## Downloads

Download each package and verify it with the matching SHA-256 file:

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.1/SPIKE2-VPX-Setup-0.9.1-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.1/SPIKE2-VPX-Setup-0.9.1-x64.exe.sha256))
- [Linux x64 archive](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.1/SPIKE2-VPX-0.9.1-Linux-x64.tar.gz) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.1/SPIKE2-VPX-0.9.1-Linux-x64.tar.gz.sha256))

Verify the matching checksum before installing. The Windows installer is
unsigned. Game software, card images and tables are not included.

## Major capability: choose an engine for each game

The 0.9.x line supports two Stern playback engines:

- **UnSpike** remains the compatible engine for VPX 10.8 DirectX 9 and
  OpenGL. It runs directly on Windows x64 and does not require WSL.
- **VPMU** is available on VPX 10.9 BGFX x64 build 7092 or later. It is the
  default for newly imported catalog-matched cards on a compatible 10.9
  player. VPMU and UnSpike keep separate saves and table pairings.

In **Games**, each pairing can retain its selected engine while the app stores
separate table paths for each route. Import one card, choose a compatible VPX
table, and switch engines from the game view. Existing library entries retain
their previous engine selection.

Before importing a VPMU set, configure **PinMAME Folder** in the VPX 10.9
PinMAME plugin settings. The app reads that setting on each import and saves a
verified ZIP under the player's `roms` folder. A prepared VPMU ZIP can also be
imported directly.

## Shared ROM preparation and migration

New supported card imports can create both a standard VPMU ROM ZIP and a
private UnSpike companion. VPMU reads the standard ZIP; UnSpike uses the ZIP
plus the companion for the same verified set.

- Temporary extracted RAW files are deleted after preparation.
- Original downloads and user-supplied RAW files remain in place.
- Existing RAW cards can be converted through **Convert existing RAW cards** at
  startup or through the Games batch tools.
- A conversion removes the original managed RAW only after the ZIP and
  companion are verified and the pairing is updated.
- Failed conversions leave the original RAW and previous pairing available.
- VPMU-only ZIP imports do not require an UnSpike companion or local UnSpike
  runtime.

The migration wizard, batch tools and **Share ROMs** workflow expose destination,
verification and cleanup choices before changing files. Keep a separate card
backup if an original image may be needed later.

## Table preparation, Library and DIF

- **Supported Tables** and **Add table** show matching card revisions, table
  versions and conversion warnings before a pairing is saved.
- Compatible ready-made VPMU tables can be paired directly.
- Original VPX tables can be patched with the bundled `vpmu-patcher`.
- The DIF tab creates and applies VP Universe patches for matching table maps.
- **Library** can scan a collection and compare engine pairings.
- Chicago Gaming and FunHouse 2.0 installations can use VPMU-ready VPX tables.
- SPIKE 1 remains a ROM-building route rather than a dual-engine game route.

## Windows and Linux runtime

The Windows package runs the Stern runtime directly on Windows x64 without
WSL or virtualization. It supports VPX 10.8 DirectX 9 and OpenGL for desktop
and cabinet play, plus VPX 10.9 BGFX build 7092 or later.

- VPX 10.8 OpenGL is the VR route for 10.8.
- VPX 10.9 BGFX with OpenXR is the VR route for 10.9.
- Cabinet setup includes LCD placement, backglasses, display layouts, DirectOutput
  migration and native saves.
- The Linux package runs the native VPX 10.9 workflow described in the Linux
  guide. It is separate from the Windows Setup UI and installer.

## Upgrades and installation

**Upgrading from 0.8.x:** close VPX and SPIKE 2 VPX, back up the library,
saves and original cards, then run the 0.9.1 installer over the native
installation. Existing games retain their engine choices and native saves.
Open **Setup -> VPX & plugins** on VPX 10.9 to verify VPMU before conversion.

**Upgrading from a WSL release:** back up cards and saves outside app storage,
uninstall the old release with WSL enabled, and complete the legacy migration
before installing 0.9.1. The old uninstaller can remove private cards and
saves stored in its WSL distro.

The Windows installer is unsigned. Compare it against the SHA-256 sidecar,
keep Defender enabled, and review SmartScreen's warning before proceeding.

## Known limitations

- VPMU compatibility depends on the VPX build, PinMAME folder, plugin,
  table revision and prepared ROM set.
- UnSpike and VPMU table pairings are engine-specific and should be tested
  before replacing a proven setup.
- A matching ROM set does not guarantee that every table or game revision is
  compatible.
- Physical cabinet layouts, displays, VR runtimes and DirectOutput hardware
  vary by installation and still require isolated validation.
- Source cards, tables and Stern game software are not bundled or redistributed.

## Public release highlights

- Windows x64 runs the Stern runtime directly without WSL.
- VPX 10.8 DirectX 9 and OpenGL are supported.
- VPX 10.9 BGFX build 7092 or later supports the native VPMU engine.
- UnSpike remains available for compatible VPX 10.8 and 10.9 games.
- Native setup preserves user settings, native saves and source cards.
- The Linux VPX 10.9 runtime is included in the public packages.

## Contributors

Thank you to everyone who merged or contributed improvements for this release:

- [@ajbergh](https://github.com/ajbergh) - dual-engine VPMU integration,
  release preparation and Windows-native hardening
- [@pnimbus](https://github.com/pnimbus) - GL bridge direct-texture video fix
- [@tonyrobots](https://github.com/tonyrobots) - coil/DOF behavior and test-hook
  performance improvements
- [@stdmffn](https://github.com/stdmffn) - Aerosmith VR stutter reduction

Related merged pull requests:
[#72](https://github.com/ajbergh/spike2-vpx/pull/72),
[#75](https://github.com/ajbergh/spike2-vpx/pull/75),
[#77](https://github.com/ajbergh/spike2-vpx/pull/77),
[#78](https://github.com/ajbergh/spike2-vpx/pull/78),
[#79](https://github.com/ajbergh/spike2-vpx/pull/79),
[#81](https://github.com/ajbergh/spike2-vpx/pull/81),
[#83](https://github.com/ajbergh/spike2-vpx/pull/83), and
[#84](https://github.com/ajbergh/spike2-vpx/pull/84).

For setup, upgrade, table preparation and shared-ROM instructions, see the
[user guide](https://github.com/ajbergh/spike2-vpx/blob/v0.9.1/Docs/User-Guide.md#windows-native-public-release).
