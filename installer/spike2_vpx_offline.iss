; Offline installer extension. Included by spike2_vpx.iss when the build
; defines OfflineRuntimeSource (the full path to the verified runtime tarball).
; build_spike2_vpx.ps1 -Offline fetches and verifies that file first.
;
; Setup verifies and imports this file directly via
; runtime.bundled_archive_path, so offline setup needs no runtime download.

[Files]
Source: "{#OfflineRuntimeSource}"; DestDir: "{app}\runtime"; Flags: ignoreversion