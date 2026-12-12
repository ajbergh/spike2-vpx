[Setup]
AppId=SPIKE2-VPX
AppName=SPIKE 2 VPX
AppVersion={#AppVersion}
AppVerName=SPIKE 2 VPX {#AppVersion}
VersionInfoVersion={#Copy(AppVersion, 1, Pos("-", AppVersion + "-") - 1)}
VersionInfoProductTextVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\SPIKE 2 VPX
DisableDirPage=no
DefaultGroupName=SPIKE 2 VPX
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.19044
OutputBaseFilename=SPIKE2-VPX-Setup
Compression=lzma2
SolidCompression=yes
SetupIconFile={#ProjectDir}\assets\spike2_vpx.ico
UninstallDisplayIcon={app}\assets\spike2_vpx.ico

[Messages]
ConfirmUninstall=Remove %1 and its local settings and game library? Scores and settings in native saves will be deleted.

[Files]
Source: "{#ProjectDir}\catalogs\vpmu.json"; DestDir: "{app}\catalogs"; Flags: ignoreversion
Source: "{#ProjectDir}\catalogs\vpmu-drivers.json"; DestDir: "{app}\catalogs"; Flags: ignoreversion
Source: "{#ProjectDir}\catalogs\pad.json"; DestDir: "{app}\catalogs"; Flags: ignoreversion
Source: "{#ProjectDir}\catalogs\CommunityPatches-*.json"; DestDir: "{app}\catalogs"; Flags: ignoreversion
Source: "{#ProjectDir}\catalogs\VRRooms-*.json"; DestDir: "{app}\catalogs"; Flags: ignoreversion
Source: "{#VpmuBuilderDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "{#AppVersionFile}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectDir}\Spike2Vpx.pyw"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectDir}\spike2_vpx_setup.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectDir}\spike2_vpx_uninstall.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectDir}\Play-Spike2Vpx.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#NativeEngineDir}\*"; DestDir: "{app}\native-engine"; Flags: recursesubdirs ignoreversion
Source: "{#NativeInstallMarker}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PythonDir}\*"; DestDir: "{app}\python"; Flags: recursesubdirs ignoreversion; Excludes: "__pycache__,*.pyc"
Source: "{#ProjectDir}\spike2_vpx\*.py"; DestDir: "{app}\spike2_vpx"; Flags: ignoreversion
Source: "{#PluginDir}\spike2lcd\*"; DestDir: "{app}\plugins\spike2lcd"; Flags: ignoreversion
Source: "{#ProjectDir}\assets\spike2_vpx.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "{#ProjectDir}\assets\backglasses\*.png"; DestDir: "{app}\assets\backglasses"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\vpx\*"; DestDir: "{app}\tools\spike2_emu\vpx"; Flags: recursesubdirs ignoreversion; Excludes: "__pycache__,*.pyc,*.log,*.raw"
; Shared table preparation, cabinet, and native card readers.
Source: "{#ProjectDir}\tools\spike2_emu\cablights.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\coilmap.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\devicexy.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\gameinfo.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\mechguard.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\nbdir.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\nbobjs.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\nodecensus.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\padisplay.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\padpath.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\padsw.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\parts.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\swelf.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\swnames.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\swstruct.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\swtable.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion
Source: "{#ProjectDir}\tools\spike2_emu\valsite.py"; DestDir: "{app}\tools\spike2_emu"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Icons]
Name: "{group}\SPIKE 2 VPX"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Spike2Vpx.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\spike2_vpx.ico"
Name: "{autodesktop}\SPIKE 2 VPX"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Spike2Vpx.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\spike2_vpx.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\Spike2Vpx.pyw"" --setup"; WorkingDir: "{app}"; Description: "Open SPIKE 2 VPX and set up its requirements"; Flags: postinstall nowait runasoriginaluser skipifsilent; Check: CacheSetupReady

[InstallDelete]
Type: files; Name: "{app}\spike2_vpx\runtime.py"
Type: files; Name: "{app}\spike2_vpx\sessions.py"
Type: files; Name: "{app}\spike2_vpx\wsl_up.py"
Type: files; Name: "{app}\tools\spike2_emu\watch.sh"
Type: files; Name: "{app}\tools\spike2_emu\cardstore.ps1"

[UninstallDelete]
Type: files; Name: "{app}\storage.ini"
Type: files; Name: "{app}\cache-locations.txt"

[Code]

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Status: Integer;
  Report: String;
  Details: TArrayOfString;
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  UninstallProgressForm.StatusLabel.Caption := 'Removing SPIKE 2 VPX data and saves...';
  Report := ExpandConstant('{tmp}\spike2-vpx-cleanup.txt');
  if not Exec(ExpandConstant('{app}\python\python.exe'),
      ExpandConstant('-I -B "{app}\spike2_vpx_uninstall.py" "') + Report + '"',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Status) then
    RaiseException('Could not start SPIKE 2 VPX cleanup. ' + SysErrorMessage(Status));
  if Status <> 0 then
  begin
    if LoadStringsFromFile(Report, Details) and (GetArrayLength(Details) > 0) then
      RaiseException(Details[0]);
    RaiseException('SPIKE 2 VPX cleanup failed. Exit code ' + IntToStr(Status) + '.');
  end;
end;

var
  SetupUserSid: String;
  NativeCachePage: TInputDirWizardPage;
  PreviousNativeDir: String;
  CacheSetupFailed: Boolean;

const
  PreviousApp = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\SPIKE2-VPX_is1';
  WslRegistry = 'Software\Microsoft\Windows\CurrentVersion\Lxss';
  ControllerKey = 'Software\Classes\Spike2Vpx.Controller\CLSID';
  WslUninstallHelp = 'Finish uninstalling the previous SPIKE 2 VPX release, then retry. ' +
    'If WSL is disabled, re-enable it long enough to uninstall or run wsl --unregister SPIKE2-VPX yourself.';
  WslAccountHelp = 'The previous uninstaller needs administrator rights in the Windows account that owns the SPIKE2-VPX WSL distro. ' +
    'Sign in to that account, finish uninstalling the previous release, then retry Setup.';
  WrongWindowsAccount = 19766;
  PowerShellOptions = '-NoLogo -NoProfile -NonInteractive -Command ';
  UserSidExpression = '[Security.Principal.WindowsIdentity]::GetCurrent().User.Value';
  NativeCacheValue = 'SPIKE 2 VPX Cache Folder';

procedure InitializeWizard;
var
  Selection: String;
begin
  RegQueryStringValue(HKCU, PreviousApp, 'InstallLocation', PreviousNativeDir);
  if not FileExists(AddBackslash(PreviousNativeDir) + 'native-install.txt') then
    PreviousNativeDir := '';
  NativeCachePage := CreateInputDirPage(wpSelectDir, 'SD-card cache',
    'Choose where SPIKE 2 VPX stores RAW images extracted from ZIP files.',
    'Setup creates a SPIKE2-VPX-SD-Cache subfolder at a custom location and moves existing cached images there.',
    False, SetupMessage(msgNewFolderName));
  NativeCachePage.Add('SD-card cache location:');
  Selection := ExpandConstant('{param:CACHE|*}');
  if Selection = '*' then
    if not RegQueryStringValue(HKCU, PreviousApp, NativeCacheValue, Selection) then
      Selection := '';
  if Selection = '' then
    Selection := ExpandConstant('{localappdata}\Spike2Vpx\images');
  NativeCachePage.Values[0] := Selection;
end;

function InitializeUninstall: Boolean;
var
  InstalledApp: String;
begin
  Result := True;
  if RegQueryStringValue(HKCU, PreviousApp, 'InstallLocation', InstalledApp) then
    Result := CompareText(RemoveBackslashUnlessRoot(InstalledApp), ExpandConstant('{app}')) = 0;
  if not Result then
    SuppressibleMsgBox('Run the SPIKE 2 VPX uninstaller from the current installation folder.',
      mbError, MB_OK, IDOK);
end;

procedure ReadSetupUserSid(const Line: String; const Error, FirstLine: Boolean);
begin
  if FirstLine and not Error then
    SetupUserSid := Trim(Line);
end;

function PowerShellString(const Value: String): String;
var
  Index: Integer;
begin
  // Pass data as UTF-16 code units so paths cannot change the elevated command.
  Result := '(-join [char[]](';
  for Index := 1 to Length(Value) do
  begin
    if Index > 1 then
      Result := Result + ',';
    Result := Result + IntToStr(Ord(Value[Index]));
  end;
  Result := Result + '))';
end;

function RunMachineUninstaller(const Exe: String; var Code: Integer): Boolean;
var
  PowerShell, Params, SystemDir: String;
begin
  Result := False;
  SystemDir := ExpandConstant('{sys}');
  PowerShell := SystemDir + '\WindowsPowerShell\v1.0\powershell.exe';
  SetupUserSid := '';
  if not ExecAndLogOutput(PowerShell, PowerShellOptions + UserSidExpression, SystemDir,
    SW_HIDE, ewWaitUntilTerminated, Code, @ReadSetupUserSid) then
    Exit;
  if (Code <> 0) or (SetupUserSid = '') then
    Exit;
  Params := PowerShellOptions + '"$ErrorActionPreference=''Stop''; ' +
    'if ((' + UserSidExpression + ') -ne ' + PowerShellString(SetupUserSid) + ') { exit ' +
    IntToStr(WrongWindowsAccount) + ' }; ' +
    '$exe = ' + PowerShellString(Exe) + '; ' +
    '$process = Start-Process -FilePath $exe -NoNewWindow -Wait -PassThru; ' +
    'if ($null -eq $process.ExitCode) { exit 1 }; exit $process.ExitCode"';
  Result := ShellExec('runas', PowerShell, Params, SystemDir, SW_HIDE, ewWaitUntilTerminated, Code);
end;

function OldInstall(Root: Integer): Boolean;
var
  Folder, Version: String;
  Number: Int64;
  Suffix: Integer;
begin
  Result := False;
  if not RegKeyExists(Root, PreviousApp) then
    Exit;
  if RegQueryStringValue(Root, PreviousApp, 'DisplayVersion', Version) then
  begin
    Suffix := Pos('-', Version);
    if Suffix > 0 then
      Version := Copy(Version, 1, Suffix - 1);
    if (StrToVersion(Version, Number) or StrToVersion(Version + '.0', Number)) and (ComparePackedVersion(Number, PackVersionComponents(0, 8, 0, 0)) < 0) then
    begin
      Result := True;
      Exit;
    end;
  end;
  if not RegQueryStringValue(Root, PreviousApp, 'InstallLocation', Folder) then
    RegQueryStringValue(Root, PreviousApp, 'Inno Setup: App Path', Folder);
  Result := (Folder = '') or FileExists(AddBackslash(Folder) + 'installer\setup_spike2_wsl.ps1') or
    not FileExists(AddBackslash(Folder) + 'native-install.txt');
end;

function LegacyDistroRegistered: Boolean;
var
  Names: TArrayOfString;
  Index: Integer;
  Name: String;
begin
  Result := False;
  if RegGetSubkeyNames(HKCU, WslRegistry, Names) then
    for Index := 0 to GetArrayLength(Names) - 1 do
      if RegQueryStringValue(HKCU, WslRegistry + '\' + Names[Index], 'DistributionName', Name) and
        (CompareText(Name, 'SPIKE2-VPX') = 0) then
      begin
        Result := True;
        Exit;
      end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Root, Code: Integer;
  Command, Exe: String;
begin
  Result := '';
  Root := 0;
  if OldInstall(HKLM64) then
    Root := HKLM64
  else if OldInstall(HKLM32) then
    Root := HKLM32
  else if OldInstall(HKCU) then
    Root := HKCU;
  if Root <> 0 then
  begin
    Result := WslUninstallHelp;
    if WizardSilent then
      Exit;
    if SuppressibleMsgBox('The previous SPIKE 2 VPX release must be uninstalled. ' +
      'Its SPIKE2-VPX WSL distro, scores, settings, app caches and cards stored inside the distro ' +
      'or app-managed storage will be deleted. Keep your own card copies before continuing. ' +
      'Do you want to run the previous uninstaller now?', mbConfirmation, MB_YESNO, IDNO) <> IDYES then
      Exit;
    if not RegQueryStringValue(Root, PreviousApp, 'UninstallString', Command) then
      Exit;
    Exe := RemoveQuotes(Trim(Command));
    if not FileExists(Exe) or (CompareText(ExtractFileExt(Exe), '.exe') <> 0) then
      Exit;
    if Root <> HKCU then
    begin
      if not RunMachineUninstaller(Exe, Code) then
        Exit;
      if Code = WrongWindowsAccount then
      begin
        Result := WslAccountHelp;
        Exit;
      end;
    end
    else if not ShellExec('open', Exe, '', ExtractFileDir(Exe), SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then
      Exit;
    if (Code <> 0) or RegKeyExists(Root, PreviousApp) then
      Exit;
  end;
  if OldInstall(HKLM64) or OldInstall(HKLM32) or OldInstall(HKCU) or LegacyDistroRegistered then
    Result := WslUninstallHelp
  else if RegKeyExists(HKLM64, ControllerKey) or RegKeyExists(HKLM32, ControllerKey) or
    ((Root <> 0) and RegKeyExists(HKCU, ControllerKey)) then
    Result := 'Remove the previous Spike2Vpx.Controller registration and retry Setup.'
  else
    Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Selection, Report, Issue: String;
  Details: TArrayOfString;
  Status: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  WizardForm.StatusLabel.Caption := 'Preparing the SD-card cache...';
  Selection := ExpandConstant('{tmp}\spike2-vpx-cache-selection.txt');
  Report := ExpandConstant('{tmp}\spike2-vpx-cache-report.txt');
  SetArrayLength(Details, 2);
  Details[0] := Trim(NativeCachePage.Values[0]);
  Details[1] := PreviousNativeDir;
  Issue := '';
  if not SaveStringsToUTF8File(Selection, Details, False) then
    Issue := 'Could not save the SD-card cache choice.'
  else if not Exec(ExpandConstant('{app}\python\python.exe'),
      '-I -B -m spike2_vpx.native_cache "' + Selection + '" "' + Report + '"',
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Status) then
    Issue := 'Could not start SD-card cache setup. ' + SysErrorMessage(Status)
  else if Status <> 0 then
  begin
    if LoadStringsFromFile(Report, Details) and (GetArrayLength(Details) > 0) then
      Issue := Details[0]
    else
      Issue := 'SD-card cache setup failed. Exit code ' + IntToStr(Status) + '.';
  end
  else if LoadStringsFromFile(Report, Details) and (GetArrayLength(Details) > 0) then
  begin
    Log(Details[0]);
    SuppressibleMsgBox(Details[0], mbInformation, MB_OK, IDOK);
  end;
  CacheSetupFailed := Issue <> '';
  if CacheSetupFailed then
  begin
    Log(Issue);
    SuppressibleMsgBox(Issue, mbError, MB_OK, IDOK);
    Exit;
  end;
  if not RegWriteStringValue(HKCU, PreviousApp, NativeCacheValue, Trim(NativeCachePage.Values[0])) then
    Log('Could not save the cache folder as the default for the next installation.');
end;

function CacheSetupReady: Boolean;
begin
  Result := not CacheSetupFailed;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if CacheSetupFailed then
    Result := 10;
end;
