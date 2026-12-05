# Build the native Windows engine

Use Windows x64, Visual Studio 2022 C++ Build Tools, CMake and Ninja. Run the build from an x64 Developer PowerShell. The engine source is UnSpike v1.0.0 at `5593939cc09480655f437fb255fef1cc3a5e1734`. Check out Vita3K Dynarmic at `e6fc9c5d8e6bad0572fd916a734d144d5048258c` and initialize its submodules. Use Boost 1.86.0 headers. [UnSpike source](https://github.com/mGGk-fr/unspike-emulator/tree/5593939cc09480655f437fb255fef1cc3a5e1734) · [Dynarmic source](https://github.com/Vita3K/dynarmic/tree/e6fc9c5d8e6bad0572fd916a734d144d5048258c) · [Boost 1.86.0](https://www.boost.org/releases/1.86.0/)

Download `UnSpike-1.0.0.zip` from the pinned release. The build script verifies its SHA-256 before sourcing ANGLE, the upstream guest overlay and the license notices. The output contains the patched engine and a manifest with SHA-256 values for all staged files. [UnSpike v1.0.0 release](https://github.com/mGGk-fr/unspike-emulator/releases/tag/v1.0.0)

```powershell
.\tools\native-engine\Build-NativeEngine.ps1 `
  -UnSpikeSource C:\work\unspike -DynarmicSource C:\work\dynarmic `
  -BoostHeaders C:\work\boost_1_86_0 -UpstreamArchive C:\work\UnSpike-1.0.0.zip `
  -BuildDirectory C:\work\unspike-build -OutputDirectory C:\work\spike2-native
```

The current build uses the released guest shim for bench testing. A change to the guest ABI requires rebuilding the overlay with the pinned UnSpike guest build tools and a redistributable ARM hard-float sysroot. Keep card images and any local reference files out of source and distribution. [Guest build](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/tools/build-guest.sh)

For a bench run, register this checkout's `Spike2Vpx.Controller`, install the LCD plugin, and use a prepared table with the LCD flasher. The launch validates VPX 10.9 BGFX x64 build 7092 or later in the 10.9 family. Logs go to `%LOCALAPPDATA%\Spike2Vpx\logs\native`.

```powershell
.\Play-Spike2Vpx.ps1 -NativeRuntime C:\work\spike2-native -Card 'D:\Cards\Godzilla.raw' `
  -Table 'D:\Tables\Godzilla.vpx' -VpxExe 'C:\Visual Pinball\VPinballX_BGFX64.exe'
```


Use the staged runtime to build the unsigned development installer and its SHA-256 file.

```powershell
.\scripts\build-windows-installer.ps1 -AppVersion 0.8.0-beta -NativeEngineDir C:\work\spike2-native
```

Before marking a card build as tested, compare its derived profile with UnSpike's pinned `roms.ini` when the card matches one of its 28 entries. The script finds the entry by image size and MD5, derives the profile with the staged engine, and lists each field. It exits with 0 when every compared field matches, 1 when a field differs, and 2 when no entry applies. **Not derived** marks a value the app leaves to another source, such as boot switches that come from the table map, and doesn't count as a difference. Pass `--md5` to skip hashing the image, or `--reference` to name an entry. `unspike-roms.ini` is a verbatim copy of the pinned upstream file. Replace it when the engine revision changes.

```powershell
python tools/native-engine/check_card_profile.py --runtime C:\work\spike2-native --card 'D:\Cards\Godzilla.raw'
```

After adding an exercised card to the compatibility catalog, regenerate the **Tested card builds** column with `python tools/native-engine/update-tested-tables.py`.
