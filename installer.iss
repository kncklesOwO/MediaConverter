; Built by build.ps1, which passes Version and AppDir.
[Setup]
AppId={{6C0B5A0B-1F0E-4B7B-9F43-0D6B6E3E6A51}
AppName=Media Converter
AppVersion={#Version}
AppVerName=Media Converter {#Version}
AppPublisher=Media Converter contributors
DefaultDirName={autopf}\Media Converter
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=MediaConverter-{#Version}-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\MyAudioConverter.exe
WizardStyle=modern
; The large dictionary lets ffmpeg.exe and ffprobe.exe share their common code.
Compression=lzma2/max
SolidCompression=yes
LZMADictionarySize=131072
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Media Converter"; Filename: "{app}\MyAudioConverter.exe"; AppUserModelID: "MediaConverter.App"
Name: "{autodesktop}\Media Converter"; Filename: "{app}\MyAudioConverter.exe"; AppUserModelID: "MediaConverter.App"; Tasks: desktopicon

[Run]
Filename: "{app}\MyAudioConverter.exe"; Description: "Start Media Converter"; Flags: nowait postinstall skipifsilent
