# ARRANGIA 0.5.0 — Windows installer

This package consumes the exact, API-qualified Windows artifact pinned in
`../approved-build.json`. It does not compile, patch, or sign ARRANGIA binaries.
The final EXE is explicitly unsigned.

## CI commands

Run from the repository root in 64-bit PowerShell 7 on the Windows 2022 runner,
after `import_validated.py` has created `approved`:

```powershell
./ReleaseCenter/arrangia/windows/build.ps1 -ApprovedDir approved -OutputDir release-output -EvidenceDir release-evidence/windows
./ReleaseCenter/arrangia/windows/test-installer.ps1 -ApprovedDir approved -OutputDir release-output -EvidenceDir release-evidence/windows
```

The build requires the runner's Inno Setup 6.3 or later in the 6.x series. Missing
approved sources, mismatched provenance, changed bytes, missing Inno Setup, or
an invalid Microsoft prerequisite signature are fatal errors. There is no
plugin rebuild or replacement-artifact fallback.

The scripts require release `0.5.0` and PE version `0.5.0.0`. The imported
manifest must also match the exact SHA256 of `approved-build.json`, its source
commit, version, and Windows artifact identity and archive hash. An older pin
or payload therefore stops packaging; update the complete approved pin only
after the new native and UI qualification runs have succeeded.

## Installed components

The first installer language is French; English is also available. Both
components are selected initially and can be selected independently:

| Component | Destination |
| --- | --- |
| Complete VST3 bundle | `%CommonProgramFiles%\VST3\ARRANGIA.vst3` (64-bit) |
| Standalone | `%ProgramFiles%\Liberty Music Software\ARRANGIA\ARRANGIA.exe` |
| Installation notes, licenses, provenance | `%ProgramFiles%\Liberty Music Software\ARRANGIA\Documentation` |

The stable application ID is `{6A2B0CB4-5420-492B-95EC-8194A41B2E32}`. The
uninstaller uses its own installation log; there are no recursive deletion
rules for product/shared folders, user sessions, presets, or WebView2 data.
Setup does not close or restart a DAW. Close applications using ARRANGIA before
installing or uninstalling it.

## First launch: language and musical browser

ARRANGIA starts in French for a new user profile. The visible **FR / EN**
buttons switch the interface language. The choice is remembered for the user,
including after the native window is closed and reopened, independently of
arrangement sessions and DAW projects.

The musical browser covers ten families of styles and sessions. Use its search
and filters to find an arrangement, inspect its details, and load it. The style
browser remains available alongside the eight workspaces.

## External instruments in ARRANGIA 0.5.0

The native Windows application and plug-in can host one compatible 64-bit
VST3 instrument for each of the six musicians. In the default French interface:

1. Click the global **Charger un plug-in…** button in the navigation bar. The
   same command is available on each musician’s strip and in the Groupe view.
2. Choose the target under **Musicien à remplacer**, for example **Piano**.
3. Click **Analyser les plug-ins**, or **Choisir un fichier ou un dossier…** to
   locate an installed VST3 instrument or a folder containing instruments.
4. Select an instrument in the list, then click **Charger pour Piano**. The
   button names the chosen musician. Wait until its status is **Prêt**.
5. Click **Ouvrir l’éditeur** to choose its sound in the plug-in’s own interface.
6. In standalone ARRANGIA, click **Lire** to play the arrangement. When ARRANGIA
   runs inside a DAW, start playback using the DAW’s transport.

Loading selects the local instrument route. A loaded assignment can be
bypassed, changed with **Changer de plug-in…**, or removed with **Utiliser
l’instrument interne**. A bypassed or missing assigned instrument is silent;
removing its assignment restores ARRANGIA’s internal instrument. If scanning
or loading fails, open **Détails de l’analyse** to inspect the reported reason.
Compatibility depends on the individual instrument; this package does not
claim validation of every third-party plug-in.

External instruments and their licenses are supplied by the user. This
installer does not install, update, register, scan, or remove those plug-ins.
Their opaque parameter state is saved with the DAW project; ARRANGIA session
JSON remains separate. Audio Unit hosting belongs to the macOS build and is
not included in this Windows package. The approved native qualification
evidence must cover the real VST3 hosting path; installation tests below check
packaging and preservation of the already-qualified bytes.

## Microsoft prerequisites

The package includes the unmodified Microsoft-signed VC++ x64 redistributable
and WebView2 Evergreen bootstrapper. Downloads and all redirects must use
Microsoft HTTPS domains. `Get-AuthenticodeSignature` must report `Valid`, with
Microsoft Corporation as signer, before either executable is embedded.

Setup checks the machine registry before installing files. It requires VC++ x64
at least `14.44.35207.0`, matching the qualified toolset, and a machine-wide
WebView2 Runtime. An HKCU-only WebView2 registration is insufficient for this
all-users install. Missing prerequisites are run elevated, and the registry is
checked again before ARRANGIA files are copied. Any prerequisite execution or
verification failure stops the installation. WebView2 bootstrap requires an
Internet connection when the machine runtime is absent. Shared prerequisites
are retained by the ARRANGIA uninstaller.

Official distribution references:

- [Microsoft Visual C++ redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
- [Microsoft WebView2 distribution and runtime detection](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

## Test evidence and delivery

`test-installer.ps1` refuses to run outside a disposable GitHub-hosted Windows
runner. It exercises complete French, VST3-only English, and standalone-only
French installs. Every selected payload file must match its approved SHA256
and length; both PE binaries must remain x64 version `0.5.0.0`. It checks the
machine prerequisites, correct uninstall registration and component shortcut,
then uninstalls each scenario. Unrelated marker files inside the product and
shared directories, plus user preset/WebView2 state, must survive byte-for-byte.
The shared Microsoft runtimes must remain installed.

Delivery: `release-output/LIBERTY-arrangia-Windows-x64-v0.5.0-UNSIGNED.exe`, plus
its `.sha256` sidecar. Evidence under `release-evidence/windows` contains
`package-build.json`, `installer-tests.json`, `source-manifest.json`,
`prerequisites-manifest.json`, the Inno compiler log, and each install/uninstall
log. The JSON reports distinguish running, passed and failed states; source
code review alone is not an installer validation.
