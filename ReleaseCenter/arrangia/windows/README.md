# ARRANGIA 0.3.1 — Windows installer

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
and length; both PE binaries must remain x64 version `0.3.1.0`. It checks the
machine prerequisites, correct uninstall registration and component shortcut,
then uninstalls each scenario. Unrelated marker files inside the product and
shared directories, plus user preset/WebView2 state, must survive byte-for-byte.
The shared Microsoft runtimes must remain installed.

Delivery: `release-output/LIBERTY-arrangia-Windows-x64-v0.3.1-UNSIGNED.exe`, plus
its `.sha256` sidecar. Evidence under `release-evidence/windows` contains
`package-build.json`, `installer-tests.json`, `source-manifest.json`,
`prerequisites-manifest.json`, the Inno compiler log, and each install/uninstall
log. The JSON reports distinguish running, passed and failed states; source
code review alone is not an installer validation.
