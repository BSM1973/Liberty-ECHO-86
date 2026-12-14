#define ProductName GetEnv("LIBERTY_PRODUCT_NAME")
#define ProductSlug GetEnv("LIBERTY_SLUG")
#define ProductVersion GetEnv("LIBERTY_VERSION")
#define Vst3Source GetEnv("LIBERTY_VST3_BUNDLE")
#define StandaloneExe GetEnv("LIBERTY_STANDALONE_EXE")
#define InstallerOutput GetEnv("LIBERTY_OUTPUT_DIR")
#define ExtrasSource GetEnv("LIBERTY_EXTRA_FILES_DIR")
#define RuntimeSource GetEnv("LIBERTY_RUNTIME_DIR")

[Setup]
AppId=LibertyMusicSoftware.ReleaseCenter.{#ProductSlug}
AppName={#ProductName}
AppVersion={#ProductVersion}
AppPublisher=Liberty Music Software
AppPublisherURL=https://libertymusicsoftware.com
DefaultDirName={autopf}\Liberty Music Software\{#ProductName}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
OutputDir={#InstallerOutput}
OutputBaseFilename=LIBERTY-{#ProductSlug}-Windows-x64-v{#ProductVersion}-UNSIGNED
Compression=lzma2
SolidCompression=yes
Uninstallable=yes
UninstallDisplayIcon={app}\{#ProductName}.exe
SetupLogging=yes
UsePreviousAppDir=no
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
french.DependencyError=Impossible d'installer %1 (code %2). Vérifiez la connexion Internet et relancez l'installation.
english.DependencyError=Unable to install %1 (code %2). Check the Internet connection and run setup again.
french.RuntimeNotice=Le moteur d'affichage Microsoft WebView2 nécessite Internet pour sa première installation s'il est absent. Les composants Microsoft déjà présents sont conservés.
english.RuntimeNotice=Microsoft WebView2 needs an Internet connection for its first installation if missing. Existing Microsoft components are preserved.
french.LaunchApp=Lancer Liberty Spectral Studio
english.LaunchApp=Launch Liberty Spectral Studio

[Files]
Source: "{#Vst3Source}\*"; DestDir: "{commoncf64}\VST3\{#ProductName}.vst3"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StandaloneExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ExtrasSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#RuntimeSource}\vc_redist.x64.exe"; Flags: dontcopy
Source: "{#RuntimeSource}\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy

#if ProductVersion != "0.1.1"
[InstallDelete]
Type: files; Name: "{app}\scripts\install-stem-engine.py"
Type: files; Name: "{app}\scripts\stem_engine.py"
#endif

[Icons]
Name: "{autoprograms}\Liberty Music Software\{#ProductName}"; Filename: "{app}\{#ProductName}.exe"
Name: "{autoprograms}\Liberty Music Software\Uninstall {#ProductName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#ProductName}.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent; Check: CanLaunchApp

[Code]
var
  DependencyRestartRequired: Boolean;

function NeedRestart: Boolean;
begin
  Result := DependencyRestartRequired;
end;

function CanLaunchApp: Boolean;
begin
  Result := not DependencyRestartRequired;
end;

function WebView2Installed: Boolean;
var
  Version: String;
  Key: String;
begin
  Key := 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  Result := RegQueryStringValue(HKLM32, Key, 'pv', Version) and
    (Version <> '') and (Version <> '0.0.0.0');
  if not Result then
    Result := RegQueryStringValue(HKCU, Key, 'pv', Version) and
      (Version <> '') and (Version <> '0.0.0.0');
end;

procedure InitializeWizard;
begin
  WizardForm.WelcomeLabel2.Caption := WizardForm.WelcomeLabel2.Caption + #13#10#13#10 + CustomMessage('RuntimeNotice');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  Code := -1;
  ExtractTemporaryFile('vc_redist.x64.exe');
  if not Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '', SW_HIDE, ewWaitUntilTerminated, Code) then
    Result := FmtMessage(CustomMessage('DependencyError'), ['Microsoft Visual C++', IntToStr(Code)])
  else if (Code <> 0) and (Code <> 1638) and (Code <> -2147023258) and (Code <> 3010) then
    Result := FmtMessage(CustomMessage('DependencyError'), ['Microsoft Visual C++', IntToStr(Code)]);
  if Result <> '' then exit;
  if Code = 3010 then DependencyRestartRequired := True;
  if not WebView2Installed then begin
    Code := -1;
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
    if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := FmtMessage(CustomMessage('DependencyError'), ['Microsoft WebView2', IntToStr(Code)])
    else if (Code <> 0) and (Code <> 3010) then
      Result := FmtMessage(CustomMessage('DependencyError'), ['Microsoft WebView2', IntToStr(Code)])
    else if (Code = 0) and not WebView2Installed then
      Result := FmtMessage(CustomMessage('DependencyError'), ['Microsoft WebView2', 'runtime missing']);
    if Code = 3010 then DependencyRestartRequired := True;
  end;
end;
