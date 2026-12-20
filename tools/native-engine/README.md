# Build the native Windows engine

The [Windows installer workflow](../../.github/workflows/windows-installer.yml)
builds the engine, runs tests and uploads an installer with its SHA-256 checksum.
Run it manually from GitHub Actions or open a pull request to build on a
GitHub-hosted Windows runner. Release tags also run the workflow and attach the
tested installer to a draft release.

`Build-ReleaseEngine.ps1` fetches UnSpike v1.0.0 and Dynarmic at pinned commits,
initializes the Dynarmic submodules and downloads Boost 1.86.0 headers. It
verifies the Boost archive and the separate UnSpike release ZIP by SHA-256.
The build exports the pinned UnSpike commit into the build workspace and applies
[`unspike.patch`](unspike.patch) there. The runtime includes the patched engine,
ANGLE DLLs, guest overlay, license notices and the x64 VC++ redistributable
DLLs. The ARM hardware shim is cross-compiled from this checkout with Clang
and LLD; the other guest libraries come from the verified upstream archive.
The patch uses LF line endings; run `python -m pytest -q tests/test_native_perf.py`
to check its format after editing it.
The build downloads SHA-256-pinned Debian ARM libraries for linking only; it
does not distribute them. The output `manifest.json` records the guest source
hashes, pinned inputs and runtime file hashes. Packaging rejects a stale shim.
[UnSpike source](https://github.com/mGGk-fr/unspike-emulator/tree/5593939cc09480655f437fb255fef1cc3a5e1734) · [UnSpike release](https://github.com/mGGk-fr/unspike-emulator/releases/tag/v1.0.0) · [Dynarmic source](https://github.com/Vita3K/dynarmic/tree/e6fc9c5d8e6bad0572fd916a734d144d5048258c)

## Optional local build

On Windows x64 with Python 3, Git, tar, Clang with LLD, Visual Studio C++ Build Tools, CMake and Ninja,
run the same bootstrapper as CI and give it a new or empty workspace.

```powershell
.\tools\native-engine\Build-ReleaseEngine.ps1 -WorkDirectory C:\work\spike2-engine
```

The runtime is staged at `C:\work\spike2-engine\runtime`. To reuse downloaded
inputs, run `Build-NativeEngine.ps1` from an x64 Visual Studio Developer
PowerShell with `-UnSpikeSource`, `-DynarmicSource`, `-BoostHeaders` and
`-UpstreamArchive`. Give it separate new or empty build and output directories.

The guest shim build uses the pinned UnSpike guest headers and the upstream
build flags with a redistributable ARM hard-float link sysroot. Keep card
images and any local reference files out of source and distribution.
[Guest build](https://github.com/mGGk-fr/unspike-emulator/blob/5593939cc09480655f437fb255fef1cc3a5e1734/tools/build-guest.sh)

For a bench run, register this checkout's `Spike2Vpx.Controller`, install the LCD plugin, and use a prepared table with the LCD flasher. The launch validates VPX 10.9 BGFX x64 build 7092 or later in the 10.9 family. Logs go to `%LOCALAPPDATA%\Spike2Vpx\logs\native`.

```powershell
.\Play-Spike2Vpx.ps1 -NativeRuntime C:\work\spike2-engine\runtime -Card 'D:\Cards\Godzilla.raw' `
  -Table 'D:\Tables\Godzilla.vpx' -VpxExe 'C:\Visual Pinball\VPinballX_BGFX64.exe'
```

## Video decoding and performance logs

The patched `s2v-engine.exe` decodes video on the GPU with Media Foundation + DXVA on a shared D3D11 device (falling back to software per clip, and for the session after three failures) and steps forward within 2 s in an already-open clip without reopening or keyframe-seeking (`reposition`). Set `UNSPIKE_VIDEO_HW=0` to force software decoding, or `UNSPIKE_VIDEO_REOPEN=1` to restore per-request reopening.

To record 1 Hz JSON-lines performance metrics (frame times, hitches, guest wait share, per-thread CPU including guest thread names, syscalls, GPU 3D/video decode, JIT counters, and `VPinballX` process usage), enable **Record performance log (.jsonl)** in **Settings**, pass `-PerfLog` to `Play-Spike2Vpx.ps1`, set `UNSPIKE_PERF=<path\to\run.jsonl>`, or pass `--perf <path\to\run.jsonl>` to `s2v-engine.exe`, then open **Perf report…** in **Settings** or run:

```powershell
python tools/native-engine/perf-report.py C:\path\to\run.jsonl
```


With x64 Python and Inno Setup 6 installed, build the unsigned development
installer and its SHA-256 file from the checkout. The script uses the version in
`VERSION` and builds the pinned engine under `installer\build`.

```powershell
.\scripts\build-windows-installer.ps1
```

Pass `-NativeEngineDir` to reuse a staged runtime.

```powershell
.\scripts\build-windows-installer.ps1 -AppVersion 0.9.0-beta2 -NativeEngineDir C:\work\spike2-engine\runtime
```

This produces `installer\Output\SPIKE2-VPX-Setup.exe` and a `.sha256` sidecar.
Run the installer smoke test in a **clean, disposable Windows profile** (it
refuses if `%LOCALAPPDATA%\Spike2Vpx` or a prior install/controller exists):

```powershell
.\installer\Test-NativeInstaller.ps1 -Installer .\installer\Output\SPIKE2-VPX-Setup.exe -Version 0.9.0-beta2
```

Before marking a card build as tested, compare its derived profile with UnSpike's pinned `roms.ini` when the card matches one of its 28 entries. The script finds the entry by image size and MD5, derives the profile with the staged engine, and lists each field. It exits with 0 when every compared field matches, 1 when a field differs, and 2 when no entry applies. **Not derived** marks a value the app leaves to another source, such as boot switches that come from the table map, and doesn't count as a difference. Pass `--md5` to skip hashing the image, or `--reference` to name an entry. `unspike-roms.ini` is a verbatim copy of the pinned upstream file. Replace it when the engine revision changes.

```powershell
python tools/native-engine/check_card_profile.py --runtime C:\work\spike2-engine\runtime --card 'D:\Cards\Godzilla.raw'
```

After adding an exercised card to the compatibility catalog, regenerate the **Tested card builds** column with `python tools/native-engine/update-tested-tables.py`.
