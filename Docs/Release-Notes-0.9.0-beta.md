# SPIKE 2 VPX 0.9.0-beta

This Windows beta adds VPMU for VPX 10.9 while keeping UnSpike available
for existing games and VPX 10.8. Existing library entries keep their engine
selection. Back up your cards, tables, settings and saves before upgrading.

## Downloads

Look for the **v0.9.0-beta** prerelease on the
[releases page](https://github.com/ajbergh/spike2-vpx/releases).
Once published, the packages and their matching SHA-256 files will be listed
under Assets.

- Windows x64 installer — `SPIKE2-VPX-Setup-0.9.0-beta-x64.exe`
- Linux x64 archive — `SPIKE2-VPX-0.9.0-beta-Linux-x64.tar.gz`

Verify the matching `.sha256` before installing. The Windows installer is
unsigned. The Linux archive uses the separate native VPX 10.9 workflow.
Game software and tables are not included.

## Windows setup and upgrades

Close VPX before running the installer over a native 0.8.x installation.
For older WSL installations, follow the
[migration instructions](https://github.com/ajbergh/spike2-vpx/blob/v0.9.0-beta/Docs/User-Guide.md#windows-native-development-preview)
before uninstalling. The old uninstaller can remove private cards and saves.

- **VPX 10.9 BGFX x64 build 7092 or later** defaults to VPMU for compatible
  new SPIKE 2 cards. In **Setup → VPX & plugins**, check the selected player,
  compare installed files with the upstream release and review repairs.
- **VPX 10.8 x64** uses UnSpike. No VPMU plugin is required for this player.
- **Games → Add table** checks the game and table before saving. Use a
  ready-made VPMU table or preview a conversion from an unmodified VPX.
  Use the DIF tab to apply a trusted patch for the exact table revision.
- **Games → Review UnSpike conversions** helps find existing pairings to
  upgrade. Test a copy before switching. The engines keep separate saves.

## Experimental shared ROMs

In **Games → VPMU batch**, load your library cards and select **Share ROMs**
to prepare a standard VPMU ZIP and a private UnSpike companion. Automatic
sharing for future imports is opt-in. UnSpike needs temporary disk space
roughly equal to the ZIP size on each launch. Keep the original card until
you have verified play and save persistence. Standalone ROM ZIP imports
without a companion remain VPMU-only.

## Known limitations

- A matching ROM does not guarantee a compatible table revision. Check
  mapping warnings, especially missing lights, before switching.
- Iron Maiden LE 1.18.0 reached native engine readiness using a shared
  ROM. Full VPX 10.8 gameplay through the registered controller remains
  unverified. The VPX 10.9 desktop test logged audio underruns.
- Physical cabinet outputs and VR still need beta testing. Use an isolated
  setup before deploying to a working cabinet.
