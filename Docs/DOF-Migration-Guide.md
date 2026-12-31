# VPX 10.9 DOF setup and migration guide

SPIKE 2 VPX helps you set up DirectOutput Framework (DOF) for **VPX 10.9 BGFX
x64** (build **7092** or later) by importing an existing DirectOutput cabinet
configuration. DOF is optional for desktop play.

SPIKE 2 VPX does not drive cabinet hardware itself. VPX 10.9's own DOF plugin
does, using your configuration, for SPIKE 2 games as for other tables. SPIKE 2
VPX leaves the plugin setting in place when it launches a game. For SPIKE 2
games it adds
[lighting and toy rows](User-Guide.md#expression-lighting-and-toys-from-the-game)
to a temporary copy of the configuration. Which cabinet
effects a game produces depends on the table, the plugins and your DOF
configuration.

## Quick start

1. In **Setup**, open the **Visual Pinball X** list, select **Browse for VPX…** and pick `VPinballX_BGFX64.exe`.
2. When the **DirectOutput (DOF)** row reports **Legacy DOF detected**, click
   **Import existing configuration…** (or open the **DOF** tab).
3. Review the plan (import source, destination, file operations, VPX 10.9 INI
   updates and controller notes) and click **Apply migration**.
4. Check that the row reports **Ready — native DOF**.
5. Play a table from **Games**.

Migration reads your source files and does not modify them, the DirectOutput
COM registration or a VPX 10.8 `VPinballX.ini`.

If nothing is detected, use **Browse import source…** on the **DOF** tab and
select your DirectOutput or `Config` folder. The app otherwise looks at your
saved choice, DirectOutput and B2S registry entries, and common folders such as
`C:\DirectOutput` and `C:\vPinball\DirectOutput`.

## The DOF tab

| Button | Use |
| --- | --- |
| **Import existing configuration…** | Plan and apply an import into VPX 10.9. |
| **Browse import source…** | Choose the DirectOutput or `Config` folder to import from. |
| **Repair / Refresh…** | Repair an incomplete configuration, or refresh a migrated one from its source. |
| **Roll back migration…** | Undo a migration made by SPIKE 2 VPX. |
| **Open VPX 10.9 config** | Open the destination `directoutputconfig` folder. |
| **Open import source** | Open the detected or selected source configuration. |
| **View diagnostics…** | Show, copy or save a troubleshooting summary. |
| **Re-check DOF** | Run the checks again. |

The **Configuration status** panel shows the VPX executable and preferences
file, whether the DOF plugin and `libdof` are present and enabled, the
destination folder and its state, the import source and the controllers listed
in `Cabinet.xml`. The **Detected DOF cabinet** panel lists the configured toys
and draws detected left/right strips, speaker rings, topper, backboard and
undercab lighting on a simple cabinet diagram; selecting a toy highlights it and
shows its controller.

## Status messages

| State | Meaning |
| --- | --- |
| **Ready — native DOF** | The configuration, plugin and `libdof` were found and the plugin is enabled. Hardware is not tested until a table runs. |
| **Legacy DOF detected** | There is no VPX 10.9 configuration yet, and an existing one can be imported. |
| **Repair required** | The configuration is incomplete, or VPX's DOF plugin files or dependencies are missing. |
| **VPX update required** | The configuration is in a folder this VPX build does not read. Update to build 7339 or later. |
| **DOF plugin disabled** | The configuration is valid but `[Plugin.DOF]` is not enabled. |
| **Configuration conflict** | Settings in `VPinballX.ini` conflict, such as both B2S plugins being enabled, or, before VPX build 7339, a `DOFPath` pointing at `directoutputconfig` itself. |
| **Hardware compatibility warning** | `Cabinet.xml` names a controller `libdof` cannot drive. |
| **Native configuration missing** / **Native DOF plugin detected** | VPX has the plugin but there is no configuration. |
| **Not configured** | Nothing to set up yet. |

## Configuration paths

By default VPX 10.9 keeps preferences and DOF configuration in:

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

- With `DOFPath` empty, VPX 10.9 uses `%APPDATA%\VPinballX\10.9` as the base and
  `libdof` loads `directoutputconfig\GlobalConfig_B2SServer.xml` under it.
- From VPX build 7339, `libdof` uses the first of `directoutputconfig\`,
  `Config\` and `DOFPath` itself that holds `GlobalConfig_B2SServer.xml`, and
  the app follows the same order. `DOFPath` can therefore point at an existing
  DirectOutput folder or its `Config` folder.
- Before build 7339, `libdof` reads only `directoutputconfig\` under
  `DOFPath`, so a custom `DOFPath` must be its **parent**.
- Import, repair and refresh write only to `directoutputconfig\`. When VPX reads
  its configuration from `Config\` or from `DOFPath` itself, the app shows it and
  does not replace it.
- The app also reads a portable `VPinballX.ini` beside the player and an
  explicit `-Ini <path>` in **VPX launch arguments**.
- Migration changes only `[Plugin.DOF]` in the VPX INI.

The app keeps its own launch copy of your VPX settings in some cases, such as
after **Save launch profile** or with a standalone copy made by **Get VPX +
plugins**. Check the DOF plugin setting in **VPX & plugins...** for those
players. A standalone copy created without an existing profile starts with the
DOF plugin off.

## What migration rewrites

Only the destination copies are rewritten:

- `<CabinetConfigFilePatterns>` becomes the singular
  `<CabinetConfigFilePattern>` that `libdof` reads.
- `<IniFilesPath>` is cleared so INI files are read from the new folder.
- A log path that is missing, absolute or inside the old installation becomes
  `{GlobalConfigDir}\DirectOutput.log`.
- Referenced shape files and bitmaps, `tablemappings.*` and custom table XMLs
  are copied. Programs, DLLs, logs, backups and shortcuts are skipped.

## Repair, refresh and rollback

- **Existing custom configuration:** an import does not overwrite it unless you
  select **Overwrite existing custom native configuration files**. Replaced
  files are backed up under `.spike2vpx-dof-backup`.
- **Updated INI files are replaced whole.** Rows that exist only in the VPX 10.9
  copy, including SPIKE 2 side-strip rows an earlier release kept and your own
  edits, are not carried over. Copy them into your source files first, or take
  them from the backup. SPIKE 2 games do not need those rows: see
  [Expression lighting and toys from the game](User-Guide.md#expression-lighting-and-toys-from-the-game).
- **Repair** restores missing or invalid files and keeps valid ones.
- **Refresh** copies your updated source configuration over the migrated one,
  for example after a new DOF Config Tool export. Review the plan first.
- **Rollback** restores the files the migration replaced, removes the files it
  created, and leaves other files alone. If the migration changed
  `VPinballX.ini`, rollback restores the whole INI from the copy taken before
  the migration, so VPX settings changed since then are lost. Save a copy of the
  INI first if you need them.
- **Uninstall** does not remove `%APPDATA%\VPinballX\10.9\directoutputconfig\`.

## Supported controllers

The app classifies the controllers in `Cabinet.xml` against `libdof`:

| Status | Controller families |
| --- | --- |
| **Supported upstream** | Pinscape (KL25Z), Pinscape Pico, Teensy Strip Controller, Wemos D1 Mini Pro Strip Controller, PacLED64, LED-Wiz, PinOne / PinOne Ultra, FTDI FT245R Bitbang |
| **Needs cabinet qualification** | DudesCab, UMXController (DudesCab MX), ArtNet / DMX, PinControl, PacDrive, PacUIO |
| **Not supported by `libdof`** | Philips Hue, DOF-controlled SSF / audio controllers, SainSmart, non-ArtNet OpenDMX |

PinOne Ultra and current PinOne firmware use `<ComPort>HID</ComPort>`. The app
warns about serial port values without changing `Cabinet.xml`. Unsupported
controllers are not removed from your configuration. These checks parse the XML
only; they do not probe or fire hardware.

## Upstream baseline

- VPX 10.9 build `10.9.0.7092` (`vpinball/vpinball@0001745d2f3338b8fd14be5b464b79e17d4edbce`).
- `vpinball/libdof@f2a80bf4570ee4476eab36dff46607d92c1c1aa9`.

The plugin files are `plugins\dof\plugin-dof64.dll` and `dof64.dll` with its
`hidapi64.dll`, `libftdi164.dll`, `libserialport64-0.dll` and
`libusb64-1.0.dll` dependencies.

## Troubleshooting

Open the **DOF** tab and click **View diagnostics…**. The summary covers the
VPX executable and INI, plugin and dependency files, import sources,
destination validation and controller compatibility. The same diagnostics, with
paths redacted, are part of **Settings → Preview support report…**. For runtime
errors, check VPX's log and `DirectOutput.log` in the destination folder.

## Physical cabinet checklist

Automated tests cannot qualify hardware. On a real cabinet, check:

- output firing and timing for your controllers during play;
- that outputs release on normal exit and on a forced VPX close;
- your other VPX 10.9 tables, and any VPX 10.8 tables on the same cabinet.

Software cannot guarantee outputs de-energize after every crash, USB disconnect
or firmware fault. Use physical fuses and hardware watchdogs on high-current
solenoids and motors.
