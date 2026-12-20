[Setup]
AppId=LibertyMusicSoftware.Maestro
AppName=LIBERTY MAESTRO
AppVersion=1.0.5
AppPublisher=Liberty Music Software
DefaultDirName={autopf}\Liberty Music Software\LIBERTY MAESTRO
DefaultGroupName=Liberty Music Software
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Output}
OutputBaseFilename=LIBERTY-MAESTRO-Windows-x64-v1.0.5-UNSIGNED
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\LIBERTY MAESTRO.exe
[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[Files]
Source: "{#Approved}\VST3\LIBERTY MAESTRO.vst3\*"; DestDir: "{commoncf64}\VST3\LIBERTY MAESTRO.vst3"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Approved}\Standalone\LIBERTY MAESTRO.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Approved}\Standalone\MaestroScanner.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\LIBERTY MAESTRO"; Filename: "{app}\LIBERTY MAESTRO.exe"

