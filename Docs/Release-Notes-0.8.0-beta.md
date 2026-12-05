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
