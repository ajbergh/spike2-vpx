# SPIKE 2 VPX 0.8.5 release notes

0.8.5 brings VR back to VPX 10.8 on Windows, keeps cabinet backglasses
visible during DOF play and improves recovery after interrupted saves.

## Downloads

- **Windows x64 installer:** [Download SPIKE2-VPX-Setup-0.8.5-x64.exe](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-Setup-0.8.5-x64.exe) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-Setup-0.8.5-x64.exe.sha256)
- **Linux x64 release archive (VPX 10.9):** [Download SPIKE2-VPX-0.8.5-Linux-x64.tar.gz](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-0.8.5-Linux-x64.tar.gz) · [SHA-256 checksum](https://github.com/ajbergh/spike2-vpx/releases/download/v0.8.5/SPIKE2-VPX-0.8.5-Linux-x64.tar.gz.sha256)

Verify the checksum after downloading. See the [Windows-native setup and upgrade guide](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/User-Guide.md#windows-native-development-preview) or [Linux setup guide](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/Linux.md) for installation instructions.

## VR on Windows

- **VPX 10.8 OpenGL x64** can display the live Stern LCD in the VR backbox
  again. Start SteamVR or use OpenComposite with an active OpenXR runtime.
  In **Games**, select **Enable VR**, then **Play in VR**.
- If you prefer DirectX 9 for desktop play, keep it selected. Install
  `VPinballX_GL64.exe` in the same folder. VR sessions use OpenGL for
  table compatibility checks, local test results and play.
- VPX 10.8 captures the visible LCD from the desktop. Keep the LCD uncovered
  and close any other **Virtual DMD** window. The launcher positions the LCD
  even if it opens late or the engine recreates it.
- **VPX 10.9 BGFX** continues to use OpenXR and the bundled `spike2lcd`
  plugin. See [VR setup and troubleshooting](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/User-Guide.md#play-in-vr).

## Cabinet DOF and B2S backglasses

- **The B2S backglass stays on while SPIKE 2 drives DOF (VPX 10.8).** Each
  launch now writes `ArePluginsOn = 0` to the staged table folder's
  `B2STableSettings.xml` for that session only. The backglass keeps working,
  but classic B2S Server can't load `DirectOutput.dll` alongside SPIKE 2's DOF
  host. Your permanent B2S settings are unchanged. SPIKE 2 reads the setting
  back after writing it. If it can't be changed (for example, the file is
  malformed), the player log says so and SPIKE 2 leaves DOF to classic B2S
  instead of starting a second DOF host on the same hardware.
- **Disable B2S backglass during Native DOF play is now only a fallback.**
  Normal VPX 10.8 setups should leave it off. Use it only if a B2S
  installation ignores the per-session setting. The DOF tab's hint and B2S
  warning were updated to match.
- **Stern ROM cabinet, button, and matrix mappings are on by default.**
  Supported cards now get shaker, playfield mechanism, button, and letter-insert
  output rules with Native DOF without opting in. If you never changed this
  setting, it is now on. If you turned it off, it stays off. To turn it off,
  clear **Enable Stern ROM cabinet, button, and matrix mappings** on the
  **DOF** tab. **Stern ROM matrix award captions** remain experimental and
  off by default.

## Save durability

- **Safer EEPROM saves.** Each title's 64 KiB EEPROM save is written to a
  temporary file, checked, flushed to disk, and then swapped in. The previous
  save is kept as a `.prev` copy. The native engine now maps the game's
  `fsync`/`fdatasync` calls to `FlushFileBuffers` and writes renames straight
  to disk (`MOVEFILE_WRITE_THROUGH`).
- **Recovery from damaged saves.** At startup, SPIKE 2 loads the newest
  complete save, then falls back to a complete `.prev` copy. If both are
  incomplete, it keeps the title's own partial data, and any missing part
  reads as zeros. The shared `nvram.bin` is used only when a title has no save
  at all, because that file can belong to another title. If the previous copy
  can't be replaced (for example, antivirus has it open), the new save is
  still kept.
- **Less disk work during play.** The first EEPROM write after a quiet period
  is saved at once. Writes that follow within 200 ms are combined into one
  save, so the game no longer waits on a disk flush for every page it writes.
  A clean exit saves any pending writes, and a failed save is retried after a
  second. Set `PAD_NV_TRACE=1` to log every successful save.
- **Shutdown logging and recordings.** The engine log notes when shutdown
  starts and when the engine stops. If the log can't be written, the stop is
  no longer reported as a failure. `runrec` recordings now capture and
  restore the `.prev` copy, so a replay can't start from a stale save.

## Tables and library

- **Teenage Mutant Ninja Turtles LE with Glider.** Ported PAD-2027
  (`321a70083f`).
  - The glider centres when the machine centres its servo.
  - The table's own diverter angles are saved when the glider starts and
    restored before each left or right turn.
  - Newly patched tables are saved as
    `Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx`. A table already
    patched under the old name keeps that name and is patched again in place,
    so its library pairing still works.
- **Readable card image names.** Newly imported SD-card images are named after
  the game edition and detected card version, such as
  `godzilla_le-1.12.0-<unique-id>.raw`. The version is `unknown` if it can't be
  detected.
- **Readable, shorter prepared-table names.** Cached tables in
  `%LOCALAPPDATA%\Spike2Vpx\native-tables` are now named
  `<game>-<table>-<desktop|vr>-<key>.vpx`, with each part capped in length.
  Long Windows user names no longer push cached tables past `MAX_PATH`, which
  made every launch prepare the table again. Existing tables are prepared once
  more on their first launch after upgrading.
- **Remove pairing cleans up its cache.** **Remove pairing…** now deletes the
  pairing's unused cached SD-card image and prepared table cache. It keeps
  source images, original tables, and cached files used by another pairing. If
  another program has the cached image open, the pairing is still removed and
  the status line shows the image's path so you can delete it later.

## Desktop app and installer

- **Faster startup and library updates.**
  - The window opens without waiting for disk checks. Cache pruning, library
    file checks, and the supported-table catalogue load in the background, and
    each game shows **Checking…** until the first check finishes.
  - Game cards are reused instead of rebuilt.
  - A change on the **DOF** tab refreshes the checklist without hashing the
    runtime files again. **Check again** and **Set up** still verify every
    runtime file.
  - Favourite, artwork, and image changes no longer trigger cache pruning.
- **Optional desktop shortcut.** The installer offers **Create a desktop
  shortcut**, unchecked by default. The Start menu shortcut is always created.
  Uninstalling removes both.
- **New application icon and README banner.** The icon has new SPIKE 2 VPX
  logo artwork, and the README banner was redrawn to match it.

## Known limitations

- The native engine is stopped by ending its process and has no way to confirm
  that a game has finished saving. EEPROM writes from the last ~200 ms before
  a stop can be lost. Data a game keeps only in memory is lost on stop.
- The Glider changes have not been checked in a headless VPX run yet. See
  [Upstream integration](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/Upstream-Integration.md).

## Install or upgrade

- **Windows x64:** Run `SPIKE2-VPX-Setup-0.8.5-x64.exe` after verifying its
  `.sha256` checksum. Requires Windows 10 build 19044 or later (x64) and
  VPX 10.8 x64 or VPX 10.9 BGFX x64 (build 7092 or later). Follow the
  [Windows-native setup and upgrade](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/User-Guide.md#windows-native-development-preview)
  instructions if upgrading from an older WSL release.
- **Linux x64 (VPX 10.9):** Download `SPIKE2-VPX-0.8.5-Linux-x64.tar.gz`,
  verify its `.sha256` checksum, and follow [Linux.md](https://github.com/ajbergh/spike2-vpx/blob/v0.8.5/Docs/Linux.md).
- **After upgrading:**
  - Glider tables prepared by 0.8.4 are marked for **Patch again**.
  - Cabinet owners who never changed the Stern ROM mappings setting will find
    it on.

## Credits

- Icon artwork: Gear323.
