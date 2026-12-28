; Inno Setup script. build.py passes Version, Source and Root.
[Setup]
AppId={{6E0B3C52-6C0B-4B0E-9C39-7C6E5B0F2A11}
AppName=Perikit
AppVersion={#Version}
AppPublisher=Hasibur Rahman
AppPublisherURL=https://github.com/hasiiib/perikit
DefaultDirName={autopf}\Perikit
UsePreviousAppDir=yes
DisableDirPage=no
DisableProgramGroupPage=yes
DefaultGroupName=Perikit
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile={#Root}\LICENSE
OutputBaseFilename=Perikit-Windows
SetupIconFile={#Root}\build\perikit.ico
UninstallDisplayIcon={app}\perikit.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Perikit"; Filename: "{app}\perikit.exe"
Name: "{autodesktop}\Perikit"; Filename: "{app}\perikit.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Perikit"; Flags: dontcreatekey uninsdeletevalue

[UninstallRun]
Filename: "{app}\perikit.exe"; Parameters: "--quit"; RunOnceId: "Quit"; Flags: runhidden

[Run]
Filename: "{app}\perikit.exe"; Description: "Open Perikit"; Flags: nowait postinstall skipifsilent
Filename: "{app}\perikit.exe"; Flags: nowait skipifnotsilent
