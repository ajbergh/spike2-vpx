# SPIKE 2 VPX 1.2.0

SPIKE 2 VPX 1.2.0 adds support for VPMU 1.4.7, including new Stern and other
makers' ROM sets, plus per-table LED light levels and smoother cabinet strip
lighting. It remains VPMU-only, and the bundled catalog remains the offline
fallback.

## Requirements

- Windows 10 version 1809 (build 17763) or later, x64.
- Visual Pinball X 10.9 BGFX x64, build 7092 or later. VPX 10.8 is not supported.
- The VPMU plugin in that player, 1.4.7 or later recommended. The app can
  install or update VPMU and pins 1.4.7.
- Your own game software or prepared VPMU ROM ZIP, and a ready-made VPMU table
  for the same game, edition and code version.
- For Auto POV: a user-supplied `vpxtool.exe` (v0.40.x or compatible). NumPy
  2.6.0 is bundled with the Windows installer for this feature.

## Changes since 1.1.0

### VPMU 1.4.7

- The pinned VPMU plugin download and ROM builder source move from 1.4.5 to
  1.4.7. The plugin install includes the new `mpf/vpmu_mpf_bundle.py` runtime
  file, and the bundled ROM builder matches the release, including Predator
  1.0.2.
- The offline catalog now includes ten more sets:
  - Stern: Batman 66 SLE (`bm66_114s`).
  - Pinball Brothers: Predator 1.0.2 (`predator_102`) and Alien 4.14
    (`alien_414`).
  - Heighway Pinball: Alien 1.4 and 1.8 (`alienh_14`, `alienh_18`).
  - American Pinball: Oktoberfest (`okto_220919`), Legends of Valhalla
    (`lov_250827`) and Barry O's BBQ Challenge (`bbq_240704`).
  - HEXA Pinball: The 3 Musketeers (`t3m_1002`) and Space Hunt
    (`spacehunt_0998`).
- **Supported Tables** and the maker filters now include Heighway Pinball and
  HEXA Pinball, and the new American Pinball, HEXA Pinball and Heighway Pinball
  sets use their makers' names.
- **Same-card aliases** are supported: Batman 66 SLE (`bm66_114s`) uses the LE
  1.14 card and ROM files. Import, pairing review, script checks and DOF use the
  runtime set name while borrowing the parent set's files and DOF rules.
- Runtime VPMU discovery recognises the new driver source names and keeps
  bundled catalog entries authoritative when the installed plugin reports new
  sets.

### Cabinet lighting and DOF

- **LED light levels** for a paired table can be set under **Prepare table →
  LED light levels…**. Rail and speaker brightness each range from 0 to 100%;
  defaults remain rails 100% and speakers 25%. The levels are saved with the
  game in the library, included in backups and used by exported launch scripts.
  They affect the app's expression lighting and strip output only, not the
  game's lamp values or DirectOutput files.
- The **SPIKE 2 VPX cabinet strips** plugin now applies a quick attack and a
  slower fall-off to lamp-level changes, holds the selected hue briefly to avoid
  flicker when a transient colour does not persist, and uses a short fade when
  the hue changes.
- DOF rows for newly supported same-card aliases use the runtime set name and
  borrow the parent's row so cabinet outputs keep working for SLE tables.

### Documentation and cleanup

- Updated Supported Tables, the user guide and development notes for VPMU
  1.4.7, the new makers and sets, and per-table LED light levels.
- Removed unused legacy collection scanner and pairing-history code and fixed
  outdated documentation links.

## Upgrading

Run the 1.2.0 installer over 1.1.0 or an earlier native installation. Your
library, settings, cabinet layout, DOF configuration, VPX launch arguments,
table POV settings and per-table LED light levels are kept. Auto POV does not
change any table unless you run it from the UI.

VPMU 1.4.7 is the pinned download. If you install a newer VPMU plugin, SPIKE 2
VPX 1.2.0 discovers any additional ROM sets it reports at the next startup or
player/VPMU change. Coming from 0.9.2 or earlier, read the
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
- Some VPMU 1.4.7 machines need VPMU's **Add a game** and may ask to download
  parts VPMU does not ship, such as Godot, Python, MPF or Debian packages. In
  VPMU 1.4.7, Fathom Revisited, The 3 Musketeers and Space Hunt sets are made
  on Windows only. A listed set does not guarantee a published VPX table; in
  particular The 3 Musketeers and Space Hunt have no known VPX table yet.
- The hardware qualification limitations from 1.1.0 still apply. DOF lighting,
  toys and the cabinet strip plugin still need qualification on real cabinet
  hardware.

## Thanks

Thanks to Fulg for the DOF configuration folder lookup fix.

## Downloads

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v1.2.0/SPIKE2-VPX-Setup-1.2.0-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v1.2.0/SPIKE2-VPX-Setup-1.2.0-x64.exe.sha256))

There is no Linux package. Game software, card images and tables are not
included.
