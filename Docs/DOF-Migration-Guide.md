# VPX 10.9 Native DOF Setup & Legacy Cabinet Migration Guide

This guide explains how SPIKE 2 VPX automates DirectOutput Framework (DOF)
configuration for **VPX 10.9 BGFX x64** (build **7092** or later) while keeping
an existing **VPX 10.8** legacy DirectOutput installation untouched.

## Quick start (existing VPX 10.8 PinCab)

No manual INI editing, XML editing, COM registration, or DOF reinstallation is
required for a conventional PinCab:

1. Download and extract **VPX 10.9 BGFX x64** (build 7092 or newer) into its
   own directory (for example `D:\VPX 10.9`), separate from VPX 10.8.
2. Install **SPIKE 2 VPX** (0.8.0-beta or later) and open it.
3. In **Setup**, select **Choose VPX…** and pick `VPinballX_BGFX64.exe` from
   your new VPX 10.9 directory.
4. SPIKE 2 VPX automatically inspects VPX 10.9 and detects your existing legacy
   DirectOutput installation. When **DirectOutput (DOF)** shows **Legacy DOF
   detected**, click **Import existing configuration…**.
5. Review the migration preview (source folder, destination folder, file list,
   VPX 10.9 INI updates, and controller compatibility notes) and click **Apply
   migration**.
6. Verify that **DirectOutput (DOF)** reports **Ready — native DOF**.
7. Open **Games** and launch a prepared SPIKE 2 table.

Your VPX 10.8 installation, `%APPDATA%\VPinballX\VPinballX.ini`, DirectOutput
COM registration, and `C:\DirectOutput` (or `C:\vPinball\DirectOutput`) files
are never modified by migration.

---

## Architecture & Hardware Ownership

### Upstream revisions verified

- **Visual Pinball X 10.9 BGFX x64:** build `10.9.0.7092` (`vpinball/vpinball@0001745d2f3338b8fd14be5b464b79e17d4edbce`, cross-checked against `3aca4b667`).
- **libdof:** `vpinball/libdof@f2a80bf4570ee4476eab36dff46607d92c1c1aa9` (bundled in VPX 10.9 build 7092 `plugins\dof\dof64.dll`, cross-checked against `087c636eb` / v0.5.4).
- Upstream issue [vpinball/vpinball#3322](https://github.com/vpinball/vpinball/issues/3322) (Pinscape first-event drop) was resolved prior to build 7092.

### VPX native DOF plugin vs. SPIKE 2 VPX `libdof` helper

VPX 10.9 ships two distinct DLLs inside `<VPX 10.9>\plugins\dof\`:

| File | Role |
| --- | --- |
| `plugin-dof64.dll` | VPX MsgPlugin bridge that listens to VPX `CTLPI` controller plugins (such as `Plugin.PinMAME` and `Plugin.B2S`) for conventional VPX 10.9 tables. |
| `dof64.dll` (+ `hidapi64.dll`, `libftdi164.dll`, `libserialport64-0.dll`, `libusb64-1.0.dll`) | The `libdof` C++ library that parses `directoutputconfig\` and drives cabinet hardware. |

`Spike2Vpx.Controller` is a Windows COM out-of-process server, not a VPX
`CTLPI` plugin. Therefore VPX's `plugin-dof64.dll` cannot receive SPIKE 2
coils, lamps, switches, or Expression Lighting events directly. Instead,
SPIKE 2 VPX's `DofHost` hosts VPX 10.9's `dof64.dll` in an isolated helper
process (`_LibDofProcess`), or uses legacy DirectOutput when selected.

### Single DOF hardware owner model

To prevent two DOF instances from opening the same USB/HID/serial hardware at
the same time:

| Session type | DOF hardware owner | How contention is prevented |
| --- | --- | --- |
| **SPIKE 2 VPX on 10.8** | `Spike2Vpx.Controller` or classic B2S DirectOutput | The launcher disables B2S plugins in the session copy while keeping the backglass visible. If it cannot confirm the change, classic B2S retains control of DOF. |
| **SPIKE 2 VPX on 10.9** (GUI, PowerShell CLI, exported PinUP Popper / front-end `.cmd`/`.bat`, Desktop, Cabinet, VR) | `Spike2Vpx.Controller` (`_LibDofProcess` or Legacy DirectOutput) | SPIKE 2 VPX launches VPX 10.9 with a temporary session `-Ini` copy that sets `[Plugin.DOF] Enable = 0` for that session only. Your permanent `VPinballX.ini` stays untouched. |
| **Conventional non-SPIKE 2 VPX 10.9 tables** | VPX 10.9 `plugin-dof64.dll` | Permanent `[Plugin.DOF] Enable = 1` in `%APPDATA%\VPinballX\10.9\VPinballX.ini` remains active. |
| **Conventional VPX 10.8 tables** | Existing legacy DirectOutput / B2S Server | VPX 10.8 keeps its own INI, registry, COM objects, and `C:\DirectOutput` configuration. |
| **Opening a prepared SPIKE 2 table directly in VPX 10.9** (bypassing SPIKE 2 VPX) | `Spike2Vpx.Controller` | **Unsupported when both `[Plugin.DOF] Enable = 1` and `[Plugin.B2S] Enable = 1` are active globally.** Native `Plugin.B2S` can notify `Plugin.DOF` on `CreateObject("B2S.Server")`. Launch via SPIKE 2 VPX or an exported launch script instead. |

If a DOF backend attempts hardware `Init()` and fails (or fails to release
outputs on `Finish()`), SPIKE 2 VPX stops immediately and never silently falls
back to a second hardware owner.

> **Hardware safety note:** Software shutdown and output-clear commands cannot
> guarantee physical output de-energization following every possible process
> termination, OS crash, USB disconnect, or controller firmware fault. Ensure
> physical fuses and hardware watchdog timers (such as Pinscape's built-in
> watchdog) are configured appropriately on high-current solenoids and motors.

---

## Effective VPX 10.9 configuration paths

By default, VPX 10.9 stores preferences and native DOF configuration in:

```text
%APPDATA%\VPinballX\10.9\
    VPinballX.ini
    directoutputconfig\
        GlobalConfig_B2SServer.xml
        Cabinet.xml                 (or your custom cabinet XML filename)
        directoutputconfig.ini
        directoutputconfig30.ini
        tablemappings.xml
        DirectOutputShapes.xml
        DirectOutputShapes.png
        .spike2vpx-dof-migration.json
```

In `VPinballX.ini`:

```ini
[Plugin.DOF]
Enable = 1
DOFPath =
```

- When `DOFPath` is empty, VPX 10.9's `DOFPlugin` passes `%APPDATA%\VPinballX\10.9`
  to `libdof`'s `SetBasePath()`. `libdof` then loads
  `<BasePath>\directoutputconfig\GlobalConfig_B2SServer.xml`.
- If you set a custom `DOFPath`, point it to the **parent folder** containing
  `directoutputconfig\`, **not** to `directoutputconfig\` itself (otherwise
  `libdof` looks for `directoutputconfig\directoutputconfig\`).
- SPIKE 2 VPX also detects portable `<VPX 10.9>\VPinballX.ini` files and
  explicit `-Ini <path>` overrides in **VPX launch arguments**.
- Migration preserves all `[Plugin.PinMAME]` settings, `[Plugin.B2S]` settings,
  comments, encoding/BOM, line endings, and `[Controller]` `DOFContactors`–`DOFDropTargets`
  preferences. It never enables `[Plugin.B2S]` and `[Plugin.B2SLegacy]`
  simultaneously.

### What migration rewrites (destination copies only)

- Converts legacy `<CabinetConfigFilePatterns><FilePattern>` to singular
  `<CabinetConfigFilePattern>{GlobalConfigDir}\<CabinetFile></CabinetConfigFilePattern>`
  (because `libdof` only reads the singular element).
- Clears `<IniFilesPath>` so `libdof` reads INI files from the isolated
  `directoutputconfig\` directory instead of the legacy VPX 10.8 folder.
- Rewrites `<LogFilePattern>` to `{GlobalConfigDir}\DirectOutput.log` so VPX
  10.9 never writes logs into your legacy DirectOutput folder.
- Copies referenced `DirectOutputShapes.xml`, `DirectOutputShapes.png` (and
  custom referenced shape bitmaps), `tablemappings.*`, and custom table XMLs
  while skipping `.dll`, `.exe`, `.log`, `.bak`, and `.lnk` files.

---

## Supported controllers & limitations (`libdof`)

Static analysis of `Cabinet.xml` classifies controllers against `libdof`'s
implemented drivers (`src/cab/out/OutputControllerList.cpp`):

| Status | Controller families |
| --- | --- |
| **Upstream supported** | Pinscape (KL25Z), Pinscape Pico, Teensy Strip Controller, Wemos D1 Mini Pro Strip Controller, PacLED64, LED-Wiz, PinOne / PinOne Ultra, FTDI FT245R Bitbang |
| **Implemented — requires qualification** | DudesCab, UMXController (DudesCab MX), ArtNet / DMX, PinControl, PacDrive, PacUIO |
| **Unsupported in `libdof`** | Philips Hue (`PhilipsHueController`), DOF-controlled SSF / audio controllers, SainSmart, non-ArtNet OpenDMX |

- **PinOne Ultra note:** In `libdof`, PinOne Ultra and current-firmware PinOne
  boards use `<ComPort>HID</ComPort>` over USB HID rather than a COM port.
  SPIKE 2 VPX flags serial `ComPort` values with an advisory note without
  silently modifying your `Cabinet.xml`.
- **Unsupported controllers:** Migration never removes unsupported toys or
  controllers from `Cabinet.xml`. When an unsupported controller is detected,
  SPIKE 2 VPX displays a **Hardware compatibility warning** and allows using
  the **Legacy DirectOutput** backend if installed.
- Static XML parsing validates configuration structure only—it does not probe
  or fire physical cabinet hardware.

---

## Expression Lighting isolation

Native DOF uses the `libdof` library bundled with VPX 10.9. After setting it up,
you can use the same backend for SPIKE 2 desktop, cabinet or [VR play](User-Guide.md#play-in-vr) in VPX 10.8
or 10.9. In the **DOF** tab, set **DOF light strips** to **Automatic**.

Automatic mapping uses a recognized RGB source from the game, the strip toys
and their `LedWizEquivalent` output mappings in `Cabinet.xml`, and the
matching controller's `directoutputconfig*.ini` column layout. A game can
drive those outputs even if the DOF Config Tool export has no row for its ROM.
For example, a game that provides speaker RGB in place of blade RGB sends the
speaker colors to both configured playfield strips.

At launch, SPIKE 2 VPX adds a missing ROM row or updates the mapped outputs
in the matching row in a temporary session copy. Expression Lighting takes
priority on the mapped strips. The original native and legacy configuration
files remain intact. If the ROM profile or cabinet output mapping is ambiguous,
the affected automatic rules are skipped.

With **Legacy DirectOutput** active, shared INI writes require **Allow shared
legacy INI sync…** on the **DOF** tab.

When **Native DOF (`libdof`)** is active (on VPX 10.9, or on VPX 10.8 sharing
the VPX 10.9 `libdof` runtime), the **DOF** tab exposes **Native DOF cabinet
options**:

- **Enable Stern ROM cabinet, button, and matrix mappings** adds recognized
  Stern ROM output mappings for supported cabinet toys. It is on by default.
- **Enable Stern ROM matrix award captions (experimental)** adds timed matrix
  captions for supported games. It is a separate, off-by-default option.
- **Preserve existing speaker & matrix rules when syncing Expression Lighting**
  keeps existing rules in the speaker column instead of replacing that column
  during Expression Lighting synchronization. It is off by default.
- **Disable B2S backglass during Native DOF play** prevents B2S from starting
  during the SPIKE 2 session. This is off by default. VPX 10.8 launches instead
  stage a `B2STableSettings.xml` that disables B2S plugins for only that
  session, keeping the backglass visible while SPIKE 2 remains the sole DOF
  owner. Use the full B2S-disable option only when an unusual B2S installation
  ignores the staged plugin setting.

The per-session Native DOF overlay applies enabled Stern mappings without
changing the source configuration. To make those mappings and Expression
Lighting changes persistent, use **Apply to Native DOF INIs…**. It writes to
the active Native DOF INI files after creating a backup and reports the backup
location. VPX 10.9-only migration controls remain hidden when a VPX 10.8
executable is selected. **LED brightness (%)** is adjustable in the
**Expression lighting** section; **Side strips** defaults to `100%` and
**Speaker lights** to `25%`.

---

## Repair, Refresh, Rollback, and Uninstall

- **Existing custom native config:** Reused automatically and never overwritten
  without explicit user approval.
- **Incomplete native config:** Use **Repair / Refresh…** on the **DOF** tab to
  restore missing or invalid files without overwriting valid ones.
- **Updated legacy DOF config:** After updating your DOF Config Tool files in
  VPX 10.8, click **Repair / Refresh…** to pull updated rules into VPX 10.9
  while automatically preserving SPIKE 2 Expression Lighting rows.
- **Rollback:** Click **Roll back migration…** on the **DOF** tab to restore
  only files and `VPinballX.ini` settings touched by SPIKE 2 VPX migration
  (unrelated files in `directoutputconfig\` are kept).
- **Uninstall:** Uninstalling SPIKE 2 VPX removes app-owned files under
  `%LOCALAPPDATA%\Spike2Vpx` and **never** deletes your user-owned DOF
  configuration under `%APPDATA%\VPinballX\10.9\directoutputconfig\`.

---

## Troubleshooting & Diagnostics

Open the **DOF** tab and click **View diagnostics…** to inspect or copy a full
summary covering:

- Selected VPX executable & version, effective `VPinballX.ini`, and plugin/DLL
  dependency status (`dof64.dll`, `hidapi64.dll`, `libftdi164.dll`,
  `libserialport64-0.dll`, `libusb64-1.0.dll`).
- Legacy source discovery, native destination validation, controller
  compatibility, backend selection, hardware ownership, and last runtime
  initialization line from `controller.log`.

The same diagnostics (with user paths redacted) are automatically included in
**Settings → Preview support report…**.

For a game whose side strips stay dark with **Native DOF** and **Automatic**
enabled, launch it once and look for `Native DOF expression lighting:` in
`controller.log`. This line reports the generated plan or explains why the
controller skipped it. A `Native DOF configuration overlay skipped:` line
reports a failure to build the session copy. Check the **DOF** tab's cabinet
preview for the resolved configuration path and strip outputs.

---

## Physical PinCab Qualification Checklist

Automated CI tests validate configuration discovery, migration, rollback,
ownership isolation, Expression Lighting, and live `libdof` initialization with
a virtual `NullOutputController`. Physical cabinet qualification remains
required on real hardware for:

- Pinscape / Pinscape Pico / PinOne Ultra / Teensy / Wemos / LED-Wiz / PacLED64
  physical output firing and timing during SPIKE 2 gameplay.
- 24-segment Expression Lighting strips and Foo Fighters Pro shaker (`E126`).
- Clean physical output de-energization on normal VPX exit, forced VPX close,
  and forced Stern engine termination.
- Side-by-side play of conventional VPX 10.9 tables, SPIKE 2 VPX tables, and
  existing VPX 10.8 tables on the same cabinet.
