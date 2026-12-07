# VPX 10.8 support progress

## Branch and review

- Created `feature/vpx-10.8-native` from `develop/0.8.x` at `1072191c3`.
- Reviewed the [research note](VPX-10.8-Support-Research.md) against the branch.
  Reused the Windows-native engine and its LCD window, the existing legacy
  launch flags and INI helpers, and the existing player discovery order.

## Implemented

- Setup and native launches accept x64 VPX 10.8 DirectX 9 and OpenGL. Setup
  prefers a supported 10.9 BGFX player when choosing a shared folder and
  honors an explicitly selected executable. The 10.9 build floor stays at 7092.
- VPX 10.8 launches the Windows-native runtime and displays the Stern LCD in
  its own topmost window. An assigned cabinet LCD display or region takes
  precedence. Desktop play defaults to the upper-right of the playfield or
  primary monitor and uses the existing VPX flag to disable exclusive fullscreen.
- Native launches prepare a disposable table copy for each player family.
  VPX 10.8 uses a legacy INI copy when applying B2S or OpenGL desktop overrides
  and writes VPX changes back to that session's source INI.
- VPX 10.8 uses registered 64-bit B2S Server for backglass output. The 10.9
  player retains the LCD plugin and OpenXR support. Selecting 10.8 uses
  desktop mode and keeps the saved VR preference available when switching
  back to 10.9.

## Verification

- Checked executable detection against installed VPX 10.8.0.2051 DirectX 9
  and VPX 10.9.0.7092 BGFX.
- Added automated coverage for side-by-side Setup selection, native 10.8
  launch arguments and INI write-back, table cache isolation, and legacy DOF
  routing.
- The full Windows suite passed 540 tests and 98 subtests with the packaged
  engine and Windows Script Host available. Eight tests were skipped because
  they require Linux, a C compiler in the test environment, or a specific
  local backglass fixture.
- Booted a local Avengers Infinity Quest LE card with temporary saves and
  muted audio. Confirmed the engine reached readiness and its visible
  `unspike-display` window matched the computed desktop bounds.
- Launched a prepared Godzilla 70th Anniversary table in VPX 10.8.0.2051
  DirectX 9 with the packaged Windows-native engine and registered controller.
  Confirmed the playfield opened, the controller attached to the native engine,
  and the LCD remained visible at the expected desktop bounds. The run used
  temporary VPX settings and saves, muted audio, and disabled backglass.
- Live OpenGL play, cabinet display placement, audio, B2S, and physical DOF
  remain unverified. Automated checks cover the OpenGL launch arguments and
  legacy DOF routing.

## DOF across both versions

- Both VPX choices use the same backend preference and cabinet configuration.
  Setup remembers the 10.9 installation and its DOF INI override when
  switching to 10.8, so the standalone libdof host can reuse that profile.
- The DOF tab, diagnostics, and Expression Lighting controls are available
  for both players. Migration actions are available with VPX 10.9 selected.
- Scripted tables use the standalone DOF host when the backglass does not
  supply DirectOutput. Classic backglass installations with a DirectOutput
  plugin retain the B2S route.
- Exercised the real libdof library with a virtual cabinet while switching
  from 10.9 to 10.8 and back. Added regression coverage for shared legacy
  DirectOutput and scripted-table routing. Physical cabinet hardware was
  outside this verification.
- The Windows suite passed 543 tests and 98 subtests, with eight
  environment-dependent skips.

## Table and player compatibility

- Added optional compatibility metadata per map and table release for 10.8
  DirectX 9, 10.8 OpenGL, and 10.9 BGFX. Supported Tables shows each status
  and any build or test scope notes.
- The app checks the selected player before preparing or launching a table.
  Standalone and exported launches also enforce known incompatibilities.
  Missing metadata means untested and does not prevent play.
- Recorded the Godzilla v2.6 result on 10.9 BGFX and the Godzilla 70th
  Anniversary result on 10.8 DirectX 9. Other player combinations remain
  untested pending evidence for their exact releases.
- The Windows suite passed 549 tests and 98 subtests, with eight
  environment-dependent skips.

## Local table test results

- Added **Mark working**, **Mark not working**, and **Clear result** to
  Supported Tables for releases with untested player compatibility.
- The app stores each result in the current user's settings for the exact
  map revision and VPX build. Bundled and imported map files remain intact.
  Local failures remain visible while allowing a retest.
- Verified mark, change, and clear in the desktop UI, plus persistence and
  isolation across map revisions, player types, and builds. The Windows
  suite passed 551 tests and 98 subtests, with eight environment-dependent
  skips.

## Node-board startup regression

- Reproduced empty node identities on fresh reads of Jurassic Park LE
  1.16.0, Deadpool Pro 1.16.0, and Teenage Mutant Ninja Turtles Pro 1.59.0.
  An unaligned byte match in the shared ELF reader could consume part of
  an aligned node record and cause the reader to miss the whole directory.
- Fixed the shared scan to resume at the next word boundary. Windows
  rebuilds profiles generated by the old reader and retries failed
  derivations on the next launch. The engine log records how many node
  identities came from the card. The profile rebuild preserves game saves.
- Fresh reads derived eight node identities each for Jurassic Park LE and
  Deadpool Pro, seven for Teenage Mutant Ninja Turtles Pro, and nine for
  Rush LE 1.19.0.
- Live Windows-native boots of Jurassic Park LE and Deadpool Pro loaded all
  eight card-derived identities and reached Guided Setup with temporary
  saves. The sampled LCD frames showed Guided Setup through 23 seconds
  after engine readiness.
- The Windows suite passed 557 tests and 98 subtests, with eight
  environment-dependent skips. The final focused parser and cache run
  passed 10 tests.
