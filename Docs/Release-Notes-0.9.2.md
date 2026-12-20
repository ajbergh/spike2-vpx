# SPIKE 2 VPX 0.9.2

SPIKE 2 VPX 0.9.2 is a maintenance update to the 0.9.1 dual-engine release.
It improves compatibility with VPX tables that have unusually deep compound
file directories or use a direct VPMU controller assignment.

## What's changed

- Read deeply nested VPX directory trees without exhausting Python's recursion
  limit, including when inspecting tables and running the VPMU patcher.
- Recognize VPMU tables that create a controller and assign its game name
  from a `cGameName` constant on the same line.
- Add the missing `PADSPIKE2.vbs` companion when pairing a prepared UnSpike
  table, without replacing an existing companion.
- Use Python-level pytest output capture to avoid intermittent Windows Tcl/Tk
  initialization errors in the test suite.

Table selection reads the source table without modifying it. A matching ROM
set and recognized table script do not guarantee gameplay compatibility.

## Downloads

Download each package and verify it with the matching SHA-256 file:

- [Windows x64 installer](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-Setup-0.9.2-x64.exe) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-Setup-0.9.2-x64.exe.sha256))
- [Linux x64 archive](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-0.9.2-Linux-x64.tar.gz) ([SHA-256](https://github.com/ajbergh/spike2-vpx/releases/download/v0.9.2/SPIKE2-VPX-0.9.2-Linux-x64.tar.gz.sha256))

The Windows installer is unsigned; game software, card images and tables are
not included.

## Upgrading

Close VPX and SPIKE 2 VPX and back up your library, saves and original cards
before upgrading. Install the Windows-native package over the existing native
installation. Existing engine choices and table pairings are retained.

For upgrades from the legacy WSL release, follow the backup and migration
instructions in the [user guide](https://github.com/ajbergh/spike2-vpx/blob/main/Docs/User-Guide.md#windows-native-public-release).
Physical cabinets, displays, VR and individual tables require local validation.

## Related changes

- [#86](https://github.com/ajbergh/spike2-vpx/pull/86): VPX directory reading,
  VPMU table recognition and Windows test capture.
