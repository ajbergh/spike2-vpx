# SPIKE 2 VPX 0.7.0-beta release notes

This beta reduces startup and Native Stern LCD overhead, improves cabinet
output recovery, and updates the Deadpool and Foo Fighters Pro table maps.

## Startup and Native Stern LCD

- The launcher batches WSL path lookups and can reuse a prepared Native Stern
  LCD table on later launches. Compatible prepared scripts can batch lamp,
  switch, and mechanism calls, with scalar calls available as a fallback.
  [Performance changes](https://github.com/ajbergh/spike2-vpx/pull/23)
- VPX 10.9 BGFX can receive Native Stern LCD frames over loopback TCP.
  The renderer uses asynchronous GPU readback when available, and shared
  files still carry frames when TCP is unavailable.
  [Native Stern LCD setup](User-Guide.md#native-stern-lcd-output-for-vpx-109) ·
  [WSL and LCD changes](https://github.com/ajbergh/spike2-vpx/pull/27)

## Cabinet outputs and table fixes

- Cabinet outputs retry transient delivery failures. A replacement B2S host
  clears affected outputs before replaying active levels. Recovery also clears
  affected coils when the bridge drops and avoids replaying scripted DOF
  switch events when WSL echoes them.
  [DOF recovery](https://github.com/ajbergh/spike2-vpx/pull/26) ·
  [Beta fixes](https://github.com/ajbergh/spike2-vpx/pull/32)
- **Deadpool Pro.** Fresh imports of JP Salas's 6.1.0, 7.0.0, and 7.0.1
  tables use the updated Hell House kick angle and power. The 7.0.1 download
  can appear as 7.0.0 in the app because its script declares `7.0.0`.
  [Deadpool changes](https://github.com/ajbergh/spike2-vpx/pull/31)
- **Foo Fighters Pro.** The shaker callback sends `E126` to DOF when the
  game drives the shaker. The controller releases the shaker if the bridge
  stops delivering updates. Your DOF configuration must map `E126` to the
  shaker for that callback to drive the hardware.
  [Foo Fighters changes](https://github.com/ajbergh/spike2-vpx/pull/28) ·
  [Beta fixes](https://github.com/ajbergh/spike2-vpx/pull/32)
- **Coilspy** monitors observed switch and coil activity from WSL. It can
  filter events by coil or save them to CSV. Events observed in the same poll
  have unknown order.
  [Coilspy usage](Development.md#monitor-coil-and-switch-activity) ·
  [Coilspy PR](https://github.com/ajbergh/spike2-vpx/pull/30)

## Install or upgrade

- Download `SPIKE2-VPX-Setup-0.7.0-beta-x64.exe` and its matching `.sha256`
  file from the release assets. The installer and desktop app title show
  `0.7.0-beta`. Requirements include Windows 10 build 19044 or later, WSL 2,
  VPX 10.8 or later, and your own SPIKE 2 SD-card image and compatible VPX table.
- Close the app and VPX before running the beta installer over `0.6.1`.
  Setup keeps the registered WSL runtime in place.
  [Upgrade guide](User-Guide.md#upgrade-an-existing-installation)
- To pick up the new Deadpool or Foo Fighters Pro map, select the original
  `.vpx` with **Choose table…**. Re-export front-end scripts that still point
  to the previous prepared table.
  [Supported tables](Supported-Tables.md)

## Contributors

- [@panterro](https://github.com/panterro) submitted the Foo Fighters Pro
  shaker integration and Coilspy. [PR #28](https://github.com/ajbergh/spike2-vpx/pull/28) ·
  [PR #30](https://github.com/ajbergh/spike2-vpx/pull/30)
- Thalamus ([@sverrewl](https://github.com/sverrewl)) submitted the Deadpool
  Hell House eject update based on JP Salas's v7.0.1 table.
  [PR #31](https://github.com/ajbergh/spike2-vpx/pull/31)
- Adam Bergh ([@ajbergh](https://github.com/ajbergh)) submitted the startup
  and LCD improvements, DOF delivery and recovery changes, and beta fixes.
  [PR #23](https://github.com/ajbergh/spike2-vpx/pull/23) ·
  [PR #26](https://github.com/ajbergh/spike2-vpx/pull/26) ·
  [PR #27](https://github.com/ajbergh/spike2-vpx/pull/27) ·
  [PR #32](https://github.com/ajbergh/spike2-vpx/pull/32)

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.6.1...v0.7.0-beta)
