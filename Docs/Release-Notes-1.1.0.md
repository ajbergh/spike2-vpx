# SPIKE 2 VPX 1.1.0

SPIKE 2 VPX 1.1.0 adds optional **Auto POV** table fitting and automatic
support for ROM sets reported by the installed VPMU plugin. It remains
VPMU-only, and the bundled catalog remains the offline fallback.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player, 1.4.5 or later recommended. The app can
  install or update VPMU.
- Your own game software or prepared VPMU ROM ZIP, and a ready-made VPMU table
  for the same game, edition and code version.
- For Auto POV: a user-supplied `vpxtool.exe` (v0.40.x or compatible). NumPy
  2.6.0 is bundled with the Windows installer for this feature.

## Changes since 1.0.1

### Added

- **Auto POV…** under **Games → Prepare table** fits a table's cabinet view
  from the active VPX profile's cabinet dimensions, player position and
  playfield resolution (including fullscreen and portrait/vertical monitors). It reads the table geometry
  through `vpxtool.exe` and changes only the managed `Player` and
  `TableOverride` POV keys in `<table>.ini`.
  - Auto POV is strictly opt-in: nothing changes during launch or normal play.
    It asks for confirmation before applying a fit. It frames the playfield's
    back toys, side walls and apron/lockdown target to fill landscape, portrait
    and ultrawide cabinet resolutions instead of leaving empty frame borders.
  - The previous POV values are saved in the app data folder before the table
    is changed. **Revert POV** restores them, preserves unrelated or
    user-added `.ini` settings, and removes the `.ini` if Auto POV created it.
  - A second Auto POV run keeps the original pre-Auto-POV backup. A corrupt or
    mismatched backup blocks applying a new fit instead of losing the revert.
  - Uninstall restores saved POV values before removing Auto POV backups.
  - Add an **Auto POV vpxtool.exe** path in Settings with **Browse…**, or let
    the app detect a configured/common install or ask once.
  - Auto POV fits POV settings only. It does not hide table frame objects.
  - **Auto POV is experimental.** Its geometry prediction needs community feedback
    across more tables, cabinet dimensions and playfield resolutions; please report
    framing issues with the table and resolution used.
- **Installed VPMU library discovery.** At startup, after the player or VPMU
  plugin changes, and for exported front-end launches, the app queries the
  selected player's `vpmu64.dll` for its supported games and ROM metadata.
  - Sets a newer VPMU supports are added to **Supported Tables**, ROM
    inspection and pairing, collection scanning, and import cache validation
    without waiting for a new SPIKE 2 VPX build.
  - Bundled catalog entries always take precedence. If the DLL does not expose
    the API, the query fails or the cache is invalid, the app falls back to the
    bundled offline catalog.
  - Results are cached as `vpmu-library.json`, keyed by the plugin DLL SHA-256
    and the bundled catalog revision. The DLL and its DLL-directory handle are
    released after each query so VPMU can still be updated while the app stays
    open.
  - Sets reported by the installed VPMU library are trusted for ROM validation
    instead of being rejected by the older bundled file/CRC inventory; VPMU
    validates them at launch.
  - Dynamic SPIKE 2 and external sets invalidate verified ROM caches when the
    installed library changes. Uninstall removes the library cache.
- The Windows installer bundles NumPy 2.6.0, the Auto POV solver files, and
  their license/legal notices.

### Native DOF fixes

- Continuous 96-pixel Expression Lighting chains are split into left and right
  48-pixel sides.
- Classic SPIKE 2 tables without Expression Lighting lamps (Batman 66,
  Aerosmith, Guardians of the Galaxy, Iron Maiden, The Beatles, The Munsters,
  Black Knight: Sword of Rage, Stranger Things, Teenage Mutant Ninja Turtles,
  Avengers: Infinity Quest and The Mandalorian) generate temporary cabinet and
  speaker lighting from their playfield RGB lights or named table lamps. Left
  and right strips follow each side, all named lamps feed the combined show,
  other addressable strips (undercab, topper, backboard) follow it too, and
  addressable speaker rings are split into multiple zones. Every other SPIKE 2
  table also drives its addressable undercab/topper/backboard strips from the
  playfield lights while leaving its authored side and speaker rules alone.
- SPIKE 2 strips keep the plugin-driven brightness scaling for smooth lamp-level
  fades, including speaker RGB and the 25% speaker ring. A direct Native DOF
  `L`-event condition fallback with a 120 ms fade is used if the strip plugin
  cannot be installed.
- DOF rows with empty RGB outputs (written as three `0` cells by the DOF Config
  Tool) now align every strip and toy with its real cabinet output, and filling
  an empty RGB output collapses its two filler cells so later outputs do not
  shift.
- Mechanical and button outputs keep configured power, pulse timing and DOF
  variables; condition polarity is preserved, explicit `0` entries remain
  disabled, and outputs without an authored row are mapped.
- The DOF tab again shows a **Detected DOF cabinet** panel with the configured
  toy list and a simple cabinet diagram highlighting detected strips, speaker
  rings, topper, backboard and undercab lighting. Selecting a toy shows its
  controller and highlights its position.
- Matrix words and lamp captions use the ROM's lamp positions/references and
  installed DOF letter shapes; the shapes XML and bitmap are staged for the
  launch. A new **Generate ROM-only DOF rules for SPIKE 2 games** option on the
  DOF tab builds a fresh row and drops table aliases/authored table XML effects
  from the temporary profile (off by default so existing authored rules are
  preserved).

### Changed

- The **B2S backglass screen** choice now writes a table-local `[Backglass]`
  override in `<table>.ini` for VPX's built-in B2S/B2S Pro plugin, in addition
  to the existing `.res` for B2S Server. Each table can therefore use the
  chosen screen without changing VPX's global backglass defaults for other
  tables; choosing **B2S default** removes the app-written overrides.
- VPX settings changed during play, including controller input mappings, are
  merged back into the active launch profile when the game exits instead of
  being discarded with the temporary launch INI.

### Startup improvements

- The Cabinet page no longer probes VPX/SDL displays while the window is opening;
  its preview is built when the tab is opened.
- Installed ROM discovery skips unrelated ZIPs and caches verified results by
  folder signature and catalog/library version, avoiding repeated ZIP opens on
  every startup.

## Upgrading

Run the 1.1.0 installer over 1.0.1 or an earlier native installation. Your
library, settings, cabinet layout, DOF configuration, VPX launch arguments and
existing table POV settings are kept. Auto POV does not change any table unless
you run it from the UI.

VPMU 1.4.5 remains the pinned download. If you install a newer VPMU plugin,
SPIKE 2 VPX 1.1.0 discovers any additional ROM sets it reports at the next
startup or player/VPMU change. Coming from 0.9.2 or earlier, read the
[1.0.1 release notes](Release-Notes-1.0.1.md) and
[Upgrade from an earlier release](User-Guide.md#upgrade-from-an-earlier-release)
first.

## Known limitations

- The installer is unsigned; verify its SHA-256 checksum before running it.
  The VPMU download is pinned to a release ZIP and verified by SHA-256.
- Auto POV requires a user-supplied `vpxtool.exe` and does not support
  exclusive-fullscreen playfield profiles (`PlayfieldFullScreen = 2`). The
  solver predicts framing, so verify the result on your cabinet. Frame-object
  hiding from the separate Auto POV add-on is not included.
- Runtime VPMU discovery depends on the installed plugin's libpinmame API. If
  it is unavailable or fails, only the bundled catalog is available. Newly
  discovered sets still need a matching table and a valid VPMU ROM set; VPMU
  itself validates the set at launch.
- The hardware qualification limitations from 1.0.1 still apply. DOF lighting,
  toys and the cabinet strip plugin still need qualification on real cabinet
  hardware.

## Thanks

Thanks to Goldshlager for the Auto POV and DOF fixes, and to Sebdu62 for the INI
bug report.

## Downloads

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.1.0/SPIKE2-VPX-Setup-1.1.0-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.1.0/SPIKE2-VPX-Setup-1.1.0-x64.exe.sha256))

There is no Linux package. Game software, card images and tables are not
included.
