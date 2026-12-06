# SPIKE 2 VPX 0.8.0-beta development notes

This branch builds the Windows-native preview. It runs the patched UnSpike
engine directly on Windows x64. Play requires **VPX 10.9 BGFX x64**, build
**7092** or later in the 10.9 family. Use **Choose VPX** in Setup to select
`VPinballX_BGFX64.exe`. For VR, select your headset's OpenXR runtime.
[VPX download instructions](User-Guide.md#download-vpx-109-bgfx-for-windows-x64)

## Upgrade from the WSL release

1. Keep a copy of each source SD card outside the app's storage.
2. Keep WSL enabled until the old release is uninstalled. Native Setup checks
   for the previous installer, distro registration, and controller before
   continuing. Run Setup from the Windows account that owns the WSL distro.
   If prompted for administrator approval, use that same account. The old
   uninstall removes its private distro, local saves, app-managed card copies,
   temporary tables, and app settings.
3. Install the native preview, select VPX 10.9 BGFX, and import your cards
   and prepare your tables again. Generate new front-end commands for the
   pairings. [Native setup](User-Guide.md#windows-native-development-preview)

## Installer and qualification

The preview installer is unsigned. Verify its SHA-256 with the sidecar
provided by the build. If SmartScreen warns about the verified installer,
choose **More info**, then **Run anyway**.

Godzilla LE 1.16.0 on Godzilla 2.6 has desktop bench coverage in VPX
10.9 BGFX build 7122. Other card builds can be imported and are labeled
**Untested card build** until recorded in the catalog. ZIP imports are cached
as compact **sparse** `.raw` files on NTFS, so unused and all-zero blocks take
no disk space. Clean-system installation, additional card builds, cabinet
hardware, and headset qualification remain open.
[Implementation and verification status](Windows-Native-Implementation-Plan.md)

## Automated VPX 10.9 Native DOF Setup & Migration

- **Read-only discovery & Setup checklist integration:** Selecting a VPX 10.9
  BGFX x64 executable automatically inspects VPX 10.9's native DOF plugin
  (`plugin-dof64.dll` / `dof64.dll`), effective INI/preference paths, and
  existing legacy DirectOutput installations without modifying VPX 10.8. DOF
  remains optional for desktop users.
- **Guided migration, repair, refresh, and rollback:** Import an existing VPX
  10.8 DirectOutput cabinet configuration into an isolated
  `%APPDATA%\VPinballX\10.9\directoutputconfig\` directory with staged atomic
  writes, automatic backups, `libdof` XML normalization, SPIKE 2 Expression
  Lighting row preservation on refresh, and one-click rollback. Uninstall
  preserves user-owned DOF configurations.
- **Single DOF hardware owner & backend selector:** Choose **Automatic**,
  **Native libdof (VPX 10.9)**, **Legacy DirectOutput**, or **Disabled** on the
  **DOF** tab. Session-scoped VPX INI overrides keep `Spike2Vpx.Controller` as
  the sole DOF owner during SPIKE 2 play without disabling `[Plugin.DOF]` for
  conventional VPX 10.9 tables, and unsafe fallback after partial hardware
  initialization is blocked.
- **Controller compatibility & diagnostics:** Static `Cabinet.xml` analysis
  identifies `libdof`-supported, qualification-needed, and unsupported
  controllers (such as Philips Hue and DOF-controlled SSF) and integrates
  redacted DOF diagnostics into the **DOF** tab and support reports.
  [VPX 10.9 DOF Migration Guide](DOF-Migration-Guide.md)
