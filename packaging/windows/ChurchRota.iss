; Inno Setup script for the Church Rota Windows installer.
; build.bat compiles it with the version from pyproject.toml:
;   ISCC.exe /DAppVersion=0.1.0 /DSourceDir=...\dist\ChurchRota /O...\dist ChurchRota.iss
; Output: ChurchRotaSetup-<version>.exe. Unsigned.
;
; Installs for the current user only by default (no admin rights needed), into
; %LOCALAPPDATA%\Programs\Church Rota. Settings live in %APPDATA%\ChurchRota and
; are kept on uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\ChurchRota"
#endif

[Setup]
; Keep AppId the same for every version, so new versions upgrade the old one.
AppId={{6B0E3C1A-8F1D-4C55-9C1E-2E7B6C4F9A31}
AppName=Church Rota
AppVersion={#AppVersion}
AppVerName=Church Rota {#AppVersion}
AppPublisher=Church Rota
DefaultDirName={autopf}\Church Rota
DefaultGroupName=Church Rota
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=ChurchRotaSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\ChurchRota.exe
UninstallDisplayName=Church Rota
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Clear out the previous version's files, so nothing stale is left behind on upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\Church Rota"; Filename: "{app}\ChurchRota.exe"
Name: "{autodesktop}\Church Rota"; Filename: "{app}\ChurchRota.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ChurchRota.exe"; Description: "{cm:LaunchProgram,Church Rota}"; Flags: nowait postinstall skipifsilent
