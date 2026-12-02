# SPIKE 2 VPX 0.6.0 release notes

SPIKE 2 VPX 0.6.0 improves recovery when the WSL bridge drops during play,
adds a Deadpool Color Rush table map, and expands DirectOutput cabinet
lighting to 24 segments per side. It also includes fixes for John Wick LE,
James Bond, JAWS 50th Anniversary, and Guardians of the Galaxy.

## Table support and fixes

- **Deadpool v610 nfozzy Color Rush 1.0.0.** Prepare masonm's mod of JP
  Salas's table with a Deadpool **Pro** SD-card image. Its map preserves the nFozzy
  flipper behavior and adjusts the Hell House eject. Generated kickers remove
  balls from the ramp-roll sound list when the table provides the cleanup
  routine, so a held ball can stop playing its ramp sound. JP's Deadpool
  6.1.0 and 7.0.0 remain supported.
  [Supported tables](https://github.com/ajbergh/spike2-vpx/blob/v0.6.0/Docs/Supported-Tables.md) ·
  [PR #20](https://github.com/ajbergh/spike2-vpx/pull/20)
- **John Wick LE.** The Deconsecrated multiball lock post stays down for
  1.5 seconds after the coil turns off, giving the released ball time to
  clear it. The prepared table also suppresses the tribute's battle handler
  that could leave rain, dimmed lighting, and searchlights running.
  [PR #15](https://github.com/ajbergh/spike2-vpx/pull/15)
- **James Bond Pro and LE.** Right ramp, side ramp, and right orbit shots
  are tracked separately. The DB5 eject clears the scoop, mapped lights
  resync to the game, and the Launch key goes to the machine. The LE map
  emulates the Bird 1 diverter, VUK, and three-ball physical rocket lock.
  [PR #17](https://github.com/ajbergh/spike2-vpx/pull/17)
- **JAWS 50th Anniversary.** The patch supports Marty Burger's r2z2 LW mod
  when its center-post sleeve is absent. Shark attacks use the bridge's
  visibility state to prevent flickering.
  [PR #17](https://github.com/ajbergh/spike2-vpx/pull/17)
- **Guardians of the Galaxy.** JoeShmoee's Mod 1.0.3 can load when its
  script has removed the original PinUP player declaration. The standard
  2.1.1 table remains supported.
  [PR #17](https://github.com/ajbergh/spike2-vpx/pull/17)

## WSL recovery and front-end play history

- When the WSL link drops, the controller can use shared files for outputs
  and a fallback switch helper while reconnecting. It also retries when
  Windows cannot read the share. Boot and reconnect paths replay switch
  inputs in order and retire the old helper before live input goes to the
  replacement.
  [PR #19](https://github.com/ajbergh/spike2-vpx/pull/19) ·
  [PR #21](https://github.com/ajbergh/spike2-vpx/pull/21)
- Pause and resume requests wait for valid state from the runtime. The updated
  renderer acknowledges each attempt so a failed toggle can be retried.
  Pause status travels over the active WSL link without a separate
  `wsl.exe` read on the reconnect loop.
  [PR #21](https://github.com/ajbergh/spike2-vpx/pull/21)
- Games launched from exported front-end scripts retain their **Recently
  played** timestamps when an open desktop app saves settings.
  [PR #21](https://github.com/ajbergh/spike2-vpx/pull/21)

## Cabinet lighting and installer

- The **DOF** tab supports up to **24 segments per side**. A 48-pixel
  Expression Lighting blade can map one segment per pair. Games with a
  23-pixel speaker ring still supply every configured segment. The maximum
  configuration uses 384 consecutive DOF events across both sides. If you
  change the segment count, choose a free event block and regenerate the
  mapping lines for both sides.
  [DOF setup](https://github.com/ajbergh/spike2-vpx/blob/v0.6.0/Docs/User-Guide.md#cabinet-light-strips-through-dof) ·
  [PR #18](https://github.com/ajbergh/spike2-vpx/pull/18)
- The Windows installer wizard and desktop app title both show the full
  **0.6.0** version. The installer workflow checks the executable's version,
  the setup wizard's title, Windows' recorded installed version, and the
  installed app's title.
- The repository now includes a legal notice and updated developer
  documentation for the WSL bridge, table maps, and launch scripts.
  [Legal notice](https://github.com/ajbergh/spike2-vpx/blob/v0.6.0/LEGAL.md)

## Upgrading and known limits

- Download the Windows x64 installer and its matching SHA-256 file from the
  release assets. Windows 10 build 19044 or later, WSL 2, and VPX 10.8 or
  later are required. Bring your own Stern SD-card image and VPX table.
  [Setup guide](https://github.com/ajbergh/spike2-vpx/blob/v0.6.0/Docs/User-Guide.md#set-up)
- Prepare a new copy from the original VPX file to apply changes to an
  existing John Wick LE, James Bond, JAWS, or Guardians of the Galaxy
  pairing. Re-export a front-end launch script if it still points to the
  previous prepared copy.
- James Bond's virtual Bird 1 lock can leave most inserts lit under the
  emulator. This affects the Pro and the LE when virtual lock is enabled.
  The tribute table also lacks the left eject used by some features.
  [PR #17 testing notes](https://github.com/ajbergh/spike2-vpx/pull/17)
- WSL recovery is covered by simulated transport failures. A forced
  in-game disconnect on a live cabinet remains unverified.

## Contributors

- Josh Gdovin ([@jgdovin](https://github.com/jgdovin)) submitted the John
  Wick LE lock-post and tribute battle fixes.
  [PR #15](https://github.com/ajbergh/spike2-vpx/pull/15)
- Wick Creative ([@wickcreativeAdmin](https://github.com/wickcreativeAdmin))
  submitted the James Bond, JAWS, and Guardians of the Galaxy map and
  compatibility fixes.
  [PR #17](https://github.com/ajbergh/spike2-vpx/pull/17)
- Adam Bergh ([@ajbergh](https://github.com/ajbergh)) submitted the DOF
  expansion, WSL recovery changes, Deadpool Color Rush support, and the
  front-end history fix.
  [PR #18](https://github.com/ajbergh/spike2-vpx/pull/18) ·
  [PR #19](https://github.com/ajbergh/spike2-vpx/pull/19) ·
  [PR #20](https://github.com/ajbergh/spike2-vpx/pull/20) ·
  [PR #21](https://github.com/ajbergh/spike2-vpx/pull/21)
- David Vanderburgh's Pinball Asset Decryptor supplied the emulation
  foundation and upstream changes for the WSL link, 24-segment strips,
  and Deadpool Color Rush.
  [Pinball Asset Decryptor](https://github.com/davidvanderburgh/pinball-asset-decryptor)

[Full changelog](https://github.com/ajbergh/spike2-vpx/compare/v0.5.1...v0.6.0)
