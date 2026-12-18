; Package the qualified bytes only. build.ps1 validates every approved SHA256 first.
#if VER < EncodeVer(6,3,0) || VER >= EncodeVer(7,0,0)
  #error Inno Setup 6.3 or later in the 6.x series is required.
#endif
#define ApprovedDir GetEnv("ARRANGIA_APPROVED_DIR")
#define OutputDirectory GetEnv("ARRANGIA_OUTPUT_DIR")
#define PrerequisiteDir GetEnv("ARRANGIA_PREREQUISITE_DIR")
#define VcSha256 GetEnv("ARRANGIA_VC_SHA256")
#define WebViewSha256 GetEnv("ARRANGIA_WEBVIEW_SHA256")
#if ApprovedDir == "" || OutputDirectory == "" || PrerequisiteDir == "" || VcSha256 == "" || WebViewSha256 == ""
  #error Run build.ps1 so approved payload and Microsoft prerequisite validation are mandatory.
#endif

[Setup]
AppId={{6A2B0CB4-5420-492B-95EC-8194A41B2E32}
AppName=ARRANGIA
AppVersion=0.5.0
AppVerName=ARRANGIA 0.5.0
AppPublisher=Liberty Music Software
AppPublisherURL=https://libertymusicsoftware.com
AppSupportURL=https://github.com/BSM1973/Liberty-Arrangia
DefaultDirName={autopf}\Liberty Music Software\ARRANGIA
DefaultGroupName=Liberty Music Software\ARRANGIA
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UsePreviousAppDir=no
LanguageDetectionMethod=none
ShowLanguageDialog=yes
WizardStyle=modern
OutputDir={#OutputDirectory}
OutputBaseFilename=LIBERTY-arrangia-Windows-x64-v0.5.0-UNSIGNED
VersionInfoVersion=0.5.0.0
VersionInfoProductName=ARRANGIA
VersionInfoProductVersion=0.5.0
VersionInfoCompany=Liberty Music Software
Compression=lzma2
SolidCompression=yes
Uninstallable=yes
UninstallDisplayName=ARRANGIA 0.5.0
UninstallDisplayIcon={uninstallexe}
SetupLogging=yes
; Never terminate or restart a DAW, including during silent installation.
CloseApplications=no
RestartApplications=no
AlwaysRestart=no
AllowNoIcons=yes

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
french.FullInstallation=VST3 et application autonome
english.FullInstallation=VST3 and standalone application
french.CustomInstallation=Choisir les composants
english.CustomInstallation=Choose components
french.Vst3Component=Plug-in VST3 64 bits pour votre station audio
english.Vst3Component=64-bit VST3 plug-in for your DAW
french.StandaloneComponent=Application autonome ARRANGIA
english.StandaloneComponent=ARRANGIA standalone application
french.DesktopShortcut=Créer un raccourci sur le Bureau
english.DesktopShortcut=Create a desktop shortcut
french.ComponentRequired=Sélectionnez le plug-in VST3 ou l'application autonome pour continuer.
english.ComponentRequired=Select the VST3 plug-in or the standalone application to continue.
french.PrerequisiteFailed=Le prérequis %1 n'a pas pu être installé ou vérifié (code %2). ARRANGIA n'a pas été installé. Vérifiez votre connexion Internet et les autorisations Windows, puis relancez cet installateur.
english.PrerequisiteFailed=The %1 prerequisite could not be installed or verified (code %2). ARRANGIA has not been installed. Check your Internet connection and Windows permissions, then run this installer again.
french.PrerequisiteIntegrity=Le fichier du prérequis %1 est endommagé. Téléchargez de nouveau l'installateur ARRANGIA.
english.PrerequisiteIntegrity=The %1 prerequisite file is damaged. Download the ARRANGIA installer again.
french.ReadyNotice=Fermez ARRANGIA et les stations audio qui l'utilisent avant de continuer. L'installateur ne les fermera pas automatiquement.%n%nLes prérequis Microsoft manquants seront installés pour tous les comptes. Une connexion Internet est nécessaire si WebView2 doit être installé. Les prérequis partagés et vos sessions seront conservés lors de la désinstallation.
english.ReadyNotice=Close ARRANGIA and DAWs that use it before continuing. This installer will not close them automatically.%n%nMissing Microsoft prerequisites will be installed for all accounts. An Internet connection is required if WebView2 must be installed. Shared prerequisites and your sessions are retained when ARRANGIA is uninstalled.

[Types]
Name: "full"; Description: "{cm:FullInstallation}"
Name: "custom"; Description: "{cm:CustomInstallation}"; Flags: iscustom

[Components]
Name: "vst3"; Description: "{cm:Vst3Component}"; Types: full custom
Name: "standalone"; Description: "{cm:StandaloneComponent}"; Types: full custom

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopShortcut}"; Components: standalone; Flags: unchecked

[Files]
; The originals remain Microsoft signed. They are extracted only when required.
Source: "{#PrerequisiteDir}\vc_redist.x64.exe"; Flags: dontcopy
Source: "{#PrerequisiteDir}\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#ApprovedDir}\ARRANGIA.vst3\*"; DestDir: "{commoncf64}\VST3\ARRANGIA.vst3"; Components: vst3; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#ApprovedDir}\ARRANGIA.exe"; DestDir: "{app}"; Components: standalone; Flags: ignoreversion
Source: "{#ApprovedDir}\ArrangiaPluginScanner.exe"; DestDir: "{app}"; Components: standalone; Flags: ignoreversion
Source: "{#ApprovedDir}\INSTALLATION.md"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "{#ApprovedDir}\JUCE-LICENSE.md"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "{#ApprovedDir}\Inter-FONT-LICENSE.txt"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "{#ApprovedDir}\source-manifest.json"; DestDir: "{app}\Documentation"; Flags: ignoreversion
Source: "{#PrerequisiteDir}\prerequisites-manifest.json"; DestDir: "{app}\Documentation"; Flags: ignoreversion

[Icons]
Name: "{group}\ARRANGIA"; Filename: "{app}\ARRANGIA.exe"; Components: standalone
Name: "{autodesktop}\ARRANGIA"; Filename: "{app}\ARRANGIA.exe"; Components: standalone; Tasks: desktopicon

; No InstallDelete, UninstallDelete, prerequisite uninstaller or user-data cleanup.
; Inno's installation log removes only the files and shortcuts installed above.
[Code]
const
  VcRuntimeKey = 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  VcMinimum = '14.44.35207.0';
  WebViewKey = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

var
  PrerequisiteRestart: Boolean;

function VersionAtLeast(Version, Minimum: String): Boolean;
var
  ParsedVersion, ParsedMinimum: Int64;
begin
  if (Length(Version) > 0) and (LowerCase(Copy(Version, 1, 1)) = 'v') then
    Delete(Version, 1, 1);
  Result := StrToVersion(Version, ParsedVersion) and
    StrToVersion(Minimum, ParsedMinimum) and
    (ComparePackedVersion(ParsedVersion, ParsedMinimum) >= 0);
end;

function VcRuntimeInView(RootKey: Integer): Boolean;
var
  Installed: Cardinal;
  Version: String;
begin
  Result := RegQueryDWordValue(RootKey, VcRuntimeKey, 'Installed', Installed) and
    (Installed = 1) and RegQueryStringValue(RootKey, VcRuntimeKey, 'Version', Version) and
    VersionAtLeast(Version, VcMinimum);
  if Result then Log('Verified machine VC++ x64 runtime: ' + Version);
end;

function VcRuntimeReady: Boolean;
begin
  Result := VcRuntimeInView(HKLM64) or VcRuntimeInView(HKLM32);
end;

function WebViewInView(RootKey: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, WebViewKey, 'pv', Version) and
    VersionAtLeast(Version, '0.0.0.1');
  if Result then Log('Verified machine WebView2 runtime: ' + Version);
end;

function WebViewReady: Boolean;
begin
  { HKCU alone cannot satisfy an installation made for every Windows account. }
  Result := WebViewInView(HKLM32) or WebViewInView(HKLM64);
end;

function InstallPrerequisite(const Filename, Parameters, Name, ExpectedHash: String): String;
var
  Path: String;
  ExitCode: Integer;
begin
  Result := '';
  ExtractTemporaryFile(Filename);
  Path := ExpandConstant('{tmp}\') + Filename;
  if LowerCase(GetSHA256OfFile(Path)) <> LowerCase(ExpectedHash) then begin
    Result := FmtMessage(CustomMessage('PrerequisiteIntegrity'), [Name]);
    Exit;
  end;
  WizardForm.StatusLabel.Caption := Name;
  Log('Installing Microsoft prerequisite: ' + Name);
  if not Exec(Path, Parameters, '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then begin
    Result := FmtMessage(CustomMessage('PrerequisiteFailed'), [Name, IntToStr(ExitCode)]);
    Exit;
  end;
  Log('Prerequisite exit code: ' + IntToStr(ExitCode));
  if ExitCode = 3010 then PrerequisiteRestart := True
  else if ExitCode <> 0 then
    Result := FmtMessage(CustomMessage('PrerequisiteFailed'), [Name, IntToStr(ExitCode)]);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Attempts: Integer;
begin
  Result := '';
  if not WizardIsComponentSelected('vst3') and not WizardIsComponentSelected('standalone') then begin
    Result := CustomMessage('ComponentRequired');
    Exit;
  end;
  if not VcRuntimeReady then begin
    Result := InstallPrerequisite('vc_redist.x64.exe', '/install /quiet /norestart',
      'Microsoft Visual C++ x64', '{#VcSha256}');
    if Result <> '' then Exit;
    if not VcRuntimeReady then begin
      NeedsRestart := PrerequisiteRestart;
      Result := FmtMessage(CustomMessage('PrerequisiteFailed'), ['Microsoft Visual C++ x64', 'verification']);
      Exit;
    end;
  end;
  if not WebViewReady then begin
    Result := InstallPrerequisite('MicrosoftEdgeWebview2Setup.exe', '/silent /install',
      'Microsoft Edge WebView2 Runtime', '{#WebViewSha256}');
    if Result <> '' then Exit;
    Attempts := 0;
    while (not WebViewReady) and (Attempts < 15) do begin
      Sleep(1000);
      Attempts := Attempts + 1;
    end;
    if not WebViewReady then begin
      Result := FmtMessage(CustomMessage('PrerequisiteFailed'), ['Microsoft Edge WebView2 Runtime', 'verification']);
      Exit;
    end;
  end;
  Log('ARRANGIA prerequisites verified for all users; payload installation may begin.');
end;

function NeedRestart: Boolean;
begin
  Result := PrerequisiteRestart;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoComponentsInfo + NewLine + NewLine + MemoDirInfo + NewLine +
    NewLine + CustomMessage('ReadyNotice');
end;
