# SPIKE 2 VPX 0.7.2 release notes

SPIKE 2 VPX 0.7.2 improves game-session settings persistence, monitoring
visibility, and the Foo Fighters Limited Edition table mapping.

## Preserve player changes made in VPX

- Table INI settings changed in a temporary Native Stern LCD staging copy are
  written back beside the player's table when the game closes.
- Changes made to temporary global VPX INI copies are preserved in the
  player's preferences. Session-only app overrides remain temporary.
- Added documentation and regression coverage for table settings and global
  VPX preferences.

## Enhanced Coilspy monitoring

- Coilspy now reports LED channels and lamps with optional lamp filtering,
  level reporting, colour names, and VPX table-light mappings.
- Added support for one-shot LED fade pulses and improved coil, rule, switch,
  and short-fire reporting.

## Foo Fighters LE mapping

- Updated the Foo Fighters LE shadow map to match switch, coil, shaker, and
  light assignments.
- Corrected left-ramp and left-crossover light mappings and fixed the New York
  mode mapping.

## Install or upgrade

- Download `SPIKE2-VPX-Setup-0.7.2-x64.exe` and its matching `.sha256` file
  from the release assets.
- Close the app and VPX before running the installer over an earlier 0.7 or
  0.6.1 installation.
- Setup preserves registered WSL runtimes and saved settings.

## Contributors

Thanks to:

- Tony Zito ([@tonyrobots](https://github.com/tonyrobots)) for
  [PR #35](https://github.com/ajbergh/spike2-vpx/pull/35), preserving VPX
  player and table settings changed during a launch.
- Panterro ([@panterro](https://github.com/panterro)) for
  [PR #36](https://github.com/ajbergh/spike2-vpx/pull/36), enhancing Coilspy
  monitoring and LED/lamp reporting.
- Panterro ([@panterro](https://github.com/panterro)) for
  [PR #37](https://github.com/ajbergh/spike2-vpx/pull/37), updating the
  Foo Fighters LE switch and light mappings.

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.7.1...v0.7.2)
