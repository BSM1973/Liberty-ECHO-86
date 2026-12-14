# Liberty Spectral Studio — release from qualified binaries

The `spectral-studio` entry imports version **0.1.1** from qualified platform
artifacts pinned independently in `catalog.json`. The source repository is
`BSM1973/Liberty-Spectral-Studio`. Missing, expired, unqualified, wrong-branch
or wrong-source artifacts stop the release. There is no native compilation
fallback in either Spectral release job.

| Platform | Source SHA | Source run |
| --- | --- | --- |
| Windows x64 | `2544dc230b9672074dd831c374ab4ac71c4edf36` | `49286734667` |
| macOS universal | `9cdbf66f29204c7fb54d290f3ae79b32d1d1b0d4` | `49288498805` |

The Windows audio, UI and native jobs all succeeded. Its overall source run
failed only because the unrelated macOS packaging command used the wrong
`lipo` argument order. The exact successful job IDs and the failed Mac step
are pinned; the qualification gate checks those jobs and the exact reviewed
`lipo` error in its log. It does not generally allow failed source runs.
Windows artifact `16751885117` is preserved, without recompilation.
The next commit changes only `.github/workflows/build.yml`, correcting the
packaging command and running Mac alone. The Mac run must be globally green.
The gate compares both commits and the actual Git tree hashes to establish
that native, DSP, UI and other product source files are identical.
Updating these pins requires reviewing each platform's provenance together.

## Exact source contract

The macOS artifact is named `Liberty-Spectral-Studio-macOS-universal`; the
Windows artifact is named `Liberty-Spectral-Studio-Windows-x64`. Each contains
one same-named ZIP and `SHA256SUMS`. The ZIP contains the directory
`Liberty-Spectral-Studio`, with the complete native bundles, supporting
scripts/documentation, and `BUILD.json`:

```json
{
  "schema": 1,
  "product": "Liberty Spectral Studio",
  "version": "0.1.1",
  "source_repo": "BSM1973/Liberty-Spectral-Studio",
  "source_sha": "2544dc230b9672074dd831c374ab4ac71c4edf36",
  "build_run": 49286734667,
  "platform": "Windows",
  "architecture": "x64"
}
```

Mac uses its own SHA and run, `"platform": "macOS"` and `"architecture": "universal"`.
The importer checks the archive SHA256 and all provenance fields. On macOS
it additionally checks arm64 + x86_64, native version, strict local bundle
signatures, the AU identity (`aufx` / `Lssp` / `Lbms`), VST3 metadata and the
standalone microphone usage description. On Windows it checks real PE x64
headers; the packager checks native executable version resources.

## Central release behavior

Select `spectral-studio` in **LIBERTY RELEASE CENTER**, or use a reviewed
commit message containing `[release spectral-studio]`. A maintenance commit
contains `[release-center-maintenance]` and does not sign or notarize.
The existing global concurrency group serializes this release workflow.
Before launching, check that this same candidate is not already running or
available; do not launch a second notarization for the same candidate.
If the Windows packaging job fails after Apple has accepted the Mac package,
retry only the failed Windows job. Do not rerun the successful Mac job or the
entire workflow for that candidate.

One macOS job imports the qualified AU, VST3 and standalone app, then uses
the existing central Developer ID certificates and notarization secrets.
No product source is checked out or executed with Apple credentials.
The standard central signing script produces one signed PKG containing:

- AU in `/Library/Audio/Plug-Ins/Components`.
- VST3 in `/Library/Audio/Plug-Ins/VST3`.
- Standalone in `/Applications/Liberty Spectral Studio.app`.
- Documentation and the optional stem-engine installer in
  `/Library/Application Support/Liberty Music Software/Liberty Spectral Studio`.

The standalone uses the hardened runtime with its audio-input entitlement.
The PKG is published only after Apple returns `Accepted`, stapling succeeds,
and Gatekeeper and installer signature checks succeed. The downloaded
published PKG is checked again. This flow makes one Apple submission; it
does not add a separate DMG notarization circuit.

The Windows packaging job downloads the exact qualified x64 binaries. It
uses the central Inno Setup packager to install the VST3 and standalone,
French/English setup, Start Menu shortcuts, documentation and an uninstaller.
It embeds Microsoft-signed VC++ and WebView2 installers after verifying their
Authenticode signatures. WebView2 requires Internet only if its runtime is
missing. These shared Microsoft runtimes are not removed by uninstalling
Spectral Studio. The resulting Liberty EXE itself is **not Authenticode signed**.
An actual silent installation compares installed binary hashes with the
qualified inputs; a silent uninstall must remove the Spectral binaries.
The downloaded published installer is checked again by SHA256.

Both outputs include checksums and `RELEASE-PROVENANCE.json`: exact source
SHA and run URL, artifact ID, archive hash, source file hashes and delivery
hash. The macOS record includes the Apple submission ID and Accepted status;
the Windows record includes prerequisite versions/hashes and installation
test results. These are execution records, not an assurance of DAW behavior
on every customer system. The optional Demucs engine remains a separate
user installation; the package does not download model weights.

## Vendor references

- [Apple hardened runtime](https://developer.apple.com/documentation/security/hardened-runtime)
- [Apple audio-input entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.device.audio-input)
- [Microsoft WebView2 distribution](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
- [Microsoft Visual C++ redistributables](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
