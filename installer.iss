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
Source: "dist\CameraPro\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\CameraPro"; Filename: "{app}\CameraPro.exe"
Name: "{autodesktop}\CameraPro"; Filename: "{app}\CameraPro.exe"; Tasks: desktopicon

[Run]
; Phones and other computers reach CameraPro on port 8443.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""CameraPro"""; Flags: runhidden; Check: IsAdminInstallMode
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""CameraPro"" dir=in action=allow protocol=TCP localport=8443"; Flags: runhidden; Check: IsAdminInstallMode
Filename: "{app}\CameraPro.exe"; Description: "{cm:LaunchProgram,CameraPro}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM CameraPro.exe /F"; Flags: runhidden; RunOnceId: "StopCameraPro"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""CameraPro"""; Flags: runhidden; RunOnceId: "FirewallRule"; Check: IsAdminInstallMode

[Code]
// CameraPro shows its picture through OBS Studio's virtual camera driver.
function InitializeSetup(): Boolean;
begin
  if not RegKeyExists(HKLM64, 'SOFTWARE\Classes\CLSID\{A3FCE0F5-3493-419F-958A-ABA1250EC20B}') then
    MsgBox('CameraPro utilise la caméra virtuelle d''OBS Studio, qui n''est pas installé sur cet ordinateur.' + #13#10 + #13#10 +
           'Vous pouvez continuer, puis installer OBS Studio (obsproject.com) avant de lancer CameraPro.', mbInformation, MB_OK);
  Result := True;
end;

// An update replaces the program's files: stop the running copy first (it has no window to close).
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM CameraPro.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
