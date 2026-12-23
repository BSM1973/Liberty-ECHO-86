[Setup]
AppId=LibertyMusicSoftware.LaBasse
AppName=LA BASSE
AppVersion=0.1.6.25
AppPublisher=Liberty Music Software
DefaultDirName={autopf}\Liberty Music Software\LA BASSE
DefaultGroupName=Liberty Music Software
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Output}
OutputBaseFilename=LIBERTY-LA-BASSE-G511-Windows-x64-v0.1.6.25-UNSIGNED
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\LA BASSE.exe
[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[Files]
Source: "{#Approved}\VST3\LA BASSE.vst3\*"; DestDir: "{commoncf64}\VST3\LA BASSE.vst3"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Approved}\Standalone\LA BASSE.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\LA BASSE"; Filename: "{app}\LA BASSE.exe"

