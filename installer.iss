; Installer for CameraPro (Inno Setup 6). Built by build.py, which passes the version: ISCC /DAppVersion=1.0.0 installer.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F0C7C5E-3B7B-4E0E-9B47-2C9D2B7B8A11}
AppName=CameraPro
AppVersion={#AppVersion}
AppVerName=CameraPro {#AppVersion}
AppPublisher=CameraPro
AppPublisherURL=https://github.com/tomDeprez/CameraPro
AppSupportURL=https://github.com/tomDeprez/CameraPro/issues
AppUpdatesURL=https://github.com/tomDeprez/CameraPro/releases
DefaultDirName={autopf}\CameraPro
DefaultGroupName=CameraPro
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=CameraPro-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\CameraPro.exe
WizardStyle=modern
WizardImageFile=assets\installer-side.bmp
WizardSmallImageFile=assets\installer-small.bmp
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Administrator by default, so the firewall rule the phones need can be added.
; /CURRENTUSER on the command line installs for one user without it.
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\CameraPro\*"; DestDir: "{app}"; Excludes: "\virtualcam\*"; Flags: recursesubdirs ignoreversion
; The virtual camera's driver. Another program (Teams, Discord...) may have it loaded during an update:
; it is then replaced at the next restart of Windows.
Source: "dist\CameraPro\virtualcam\*"; DestDir: "{app}\virtualcam"; Flags: ignoreversion restartreplace uninsrestartdelete

[Icons]
Name: "{autoprograms}\CameraPro"; Filename: "{app}\CameraPro.exe"
Name: "{autodesktop}\CameraPro"; Filename: "{app}\CameraPro.exe"; Tasks: desktopicon
; Installed for one user, without admin rights, the virtual camera is not registered: this does it, asking for them.
Name: "{autoprograms}\CameraPro, caméra virtuelle"; Filename: "{app}\virtualcam\camera.cmd"; Check: not IsAdminInstallMode

[Run]
; Phones and other computers reach CameraPro on port 8443.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""CameraPro"""; Flags: runhidden; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""CameraPro"" dir=in action=allow protocol=TCP localport=8443"; Flags: runhidden; Check: IsAdminInstallMode
; The virtual camera other programs see, for 64-bit then 32-bit programs (the same commands as OBS Studio's own script).
Filename: "{sys}\regsvr32.exe"; Parameters: "/i /s ""{app}\virtualcam\obs-virtualcam-module64.dll"""; Flags: runhidden; Check: OwnsCamera
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/i /s ""{app}\virtualcam\obs-virtualcam-module32.dll"""; Flags: runhidden; Check: OwnsCamera
Filename: "{app}\CameraPro.exe"; Description: "{cm:LaunchProgram,CameraPro}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM CameraPro.exe /F"; Flags: runhidden; RunOnceId: "StopCameraPro"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""CameraPro"""; Flags: runhidden; RunOnceId: "FirewallRule"; Check: IsAdminInstallMode
Filename: "{sys}\regsvr32.exe"; Parameters: "/u /s ""{app}\virtualcam\obs-virtualcam-module64.dll"""; Flags: runhidden; RunOnceId: "Camera64"; Check: OwnsCamera
Filename: "{syswow64}\regsvr32.exe"; Parameters: "/u /s ""{app}\virtualcam\obs-virtualcam-module32.dll"""; Flags: runhidden; RunOnceId: "Camera32"; Check: OwnsCamera

[Code]
// CameraPro shows its picture through the virtual camera driver of OBS Studio, shipped in {app}\virtualcam.
// True when CameraPro must register it, or remove it: no camera is registered, or the one registered is
// CameraPro's. A camera registered by OBS Studio itself is the same driver and is left alone.
function OwnsCamera(): Boolean;
var
  Path: String;
begin
  Result := IsAdminInstallMode;
  if Result and RegQueryStringValue(HKLM64, 'SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}\InprocServer32', '', Path) then
    Result := Pos(Lowercase(ExpandConstant('{app}\')), Lowercase(Path)) = 1;
end;

// An update replaces the program's files: stop the running copy first (it has no window to close).
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM CameraPro.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
