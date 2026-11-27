; Inno Setup script for the Windows installer.
; Built by .github/workflows/desktop.yml after PyInstaller has made dist\OpenPnID\:
;   iscc /DAppVersion=0.1.0 packaging\windows\OpenPnID.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6D7C2F1E-4C1B-4B8E-9C1A-0F3E5A7B9D21}
AppName=OpenPnID
AppVersion={#AppVersion}
AppPublisher=OpenPnID contributors
AppPublisherURL=https://github.com/DravenYe/OpenPnID
AppSupportURL=https://github.com/DravenYe/OpenPnID/issues
DefaultDirName={autopf}\OpenPnID
DefaultGroupName=OpenPnID
; No administrator rights needed: installs for the current user.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile=..\..\LICENSE
OutputDir=..\..\dist
OutputBaseFilename=OpenPnID-{#AppVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayName=OpenPnID

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\OpenPnID\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\OpenPnID"; Filename: "{app}\OpenPnID.exe"
Name: "{group}\{cm:UninstallProgram,OpenPnID}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OpenPnID"; Filename: "{app}\OpenPnID.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\OpenPnID.exe"; Description: "{cm:LaunchProgram,OpenPnID}"; Flags: nowait postinstall skipifsilent
