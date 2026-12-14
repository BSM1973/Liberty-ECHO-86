# Liberty Spectral Studio — release from qualified binaries

The `spectral-studio` entry imports exact qualified platform artifacts from
`BSM1973/Liberty-Spectral-Studio`. Missing, expired, unqualified, wrong-branch
or wrong-source artifacts stop the release. There is no native compilation
fallback in either Spectral release job. The product build and the central
installer/signing pipeline remain separate.

## Qualified 0.1.2 source pair

The 0.1.2 release removes the optional Demucs integration and adds standalone
fullscreen support on macOS and Windows. It preserves its completed Mac
build and imports Windows from the qualified Windows-only correction:

| Platform | Source commit | Source workflow |
| --- | --- | --- |
| macOS universal | [`f3c465740e721f4dd6d86f2bf1a87d1656edd473`](https://github.com/BSM1973/Liberty-Spectral-Studio/commit/f3c465740e721f4dd6d86f2bf1a87d1656edd473) | [49320016646](https://github.com/BSM1973/Liberty-Spectral-Studio/actions/runs/49320016646) |
| Windows x64 | [`1209c68c06e542a59c25e20f8d76551f1b9e22d0`](https://github.com/BSM1973/Liberty-Spectral-Studio/commit/1209c68c06e542a59c25e20f8d76551f1b9e22d0) | [49322869102](https://github.com/BSM1973/Liberty-Spectral-Studio/actions/runs/49322869102) |

`catalog.json` pins these exact source runs, artifact IDs and digests. The
corrected Windows run is globally successful. No artifact ID or digest is
inferred from the previous release. The central pipeline must still import
and verify the archives before packaging. This document does not record an
Apple notarization result for 0.1.2.

The original source run's audio job `151760365856`, UI job `151760745363`
and Mac native job `151764366792` succeeded. Windows job `151764378166`
failed only at `Build plugins and standalone editor`: JUCE's
`ScopedThreadDPIAwarenessSetter` was not exposed without its Windows opt-in
compile definition. The source run is therefore recorded as `failure`, not
as a globally green run. Its successful Mac artifact is preserved:

- Artifact ID: `16773606538`.
- Artifact digest: `sha256:78f5b9de71cd19ddb8a9e179f711f641f777e4f0975e00aa5a2be3d6eb98519b`.
- Inner distribution ZIP SHA256: `519e5fd22799530cd6ce91ddff4e8e6506339727cdae6fd0886d2d4b813ef529`.

The following correction adds only
`$<$<PLATFORM_ID:Windows>:JUCE_GUI_BASICS_INCLUDE_SCOPED_THREAD_DPI_AWARENESS_SETTER=1>`
to CMake's compile definitions and support for the `[windows-only]` CI
selection. It does not rebuild Mac. The corrected Windows source run must be
globally green and contain exactly three successful jobs: audio, UI and
`Windows x64 VST3 Standalone`.

That corrected run completed successfully with audio job `151770670722`,
UI job `151770838136` and Windows native job `151771561782`. Its artifact is
`16772548154`, named `Liberty-Spectral-Studio-Windows-x64`, with digest
`sha256:789697acfdca7c2af32082ca7d0c03d62ecee888e9fcaf765925bbd3569ccbff`.
The downloaded inner distribution ZIP has SHA256
`3687091785687662eaf3eaf80f690b6f86408bdd425c4256fee55ad5d746db69`.
Both downloaded source manifests match their platform pins and version
0.1.2; neither archive contains the two retired Demucs helper scripts.

The qualification gate checks the repository, `main` branch, push event,
workflow identity, exact SHA/run, artifact names, non-expiration and recorded
artifact digests. Its `reviewed-windows-only-fix` mode is restricted to this
exact 0.1.2 source pair. It verifies the original successful job IDs and the
specific failed Windows step/error, then the corrected Windows job IDs.
The GitHub comparison must contain exactly the reviewed `CMakeLists.txt`
and `.github/workflows/build.yml` blobs; CMake must contain only the single
Windows-conditional addition. A recursive tree comparison verifies that all
other file modes, types and hashes are unchanged. The native, DSP and UI
sources are identical; the complete source trees are not, because the two
reviewed build files differ. Imported provenance preserves the actual
per-platform run conclusions and describes this limited source difference.

For other new source pairs, the default path requires one common SHA/run,
global success and all four audio, UI, Mac and Windows jobs successful. The
reviewed 0.1.2 exception does not authorize an arbitrary failed source run.

## Historical 0.1.1 qualification

The independently pinned 0.1.1 platform artifacts were the previous release
inputs. They are retained here as historical evidence, not as the active
catalog entry:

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
The historical exception is restricted to these original 0.1.1 source pins;
it cannot authorize a newer release. Updating the catalog requires reviewing
the new source run and both platform artifacts together.

## Exact source contract

The macOS artifact is named `Liberty-Spectral-Studio-macOS-universal`; the
Windows artifact is named `Liberty-Spectral-Studio-Windows-x64`. Each contains
one same-named ZIP and `SHA256SUMS`. The ZIP contains the directory
`Liberty-Spectral-Studio`, with the complete native bundles, `README.md`,
documentation and `BUILD.json`. The verified Windows source manifest for
0.1.2 contains:

```json
{
  "schema": 1,
  "product": "Liberty Spectral Studio",
  "version": "0.1.2",
  "source_repo": "BSM1973/Liberty-Spectral-Studio",
  "source_sha": "1209c68c06e542a59c25e20f8d76551f1b9e22d0",
  "build_run": 49322869102,
  "platform": "Windows",
  "architecture": "x64"
}
```

The preserved 0.1.2 Mac manifest uses source SHA
`f3c465740e721f4dd6d86f2bf1a87d1656edd473`, run `49320016646`,
`"platform": "macOS"` and `"architecture": "universal"`.
The importer checks the archive SHA256 and all provenance fields. On macOS
it additionally checks arm64 + x86_64, native version, strict local bundle
signatures, the AU identity (`aufx` / `Lssp` / `Lbms`), VST3 metadata and the
standalone microphone usage description. On Windows it checks real PE x64
headers; the packager checks native executable version resources.

The 0.1.2 importer does not require or copy a `scripts` directory. It rejects
an otherwise qualified archive containing `install-stem-engine.py` or
`stem_engine.py`, rather than including a retired Demucs helper. The
historical 0.1.1 import path retains its original scripts contract.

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
- README, build provenance and documentation in
  `/Library/Application Support/Liberty Music Software/Liberty Spectral Studio`.

For 0.1.2, the package post-install script removes only the two retired
helpers from that system support directory's `scripts` subdirectory:
`install-stem-engine.py` and `stem_engine.py`. It leaves unrelated supporting
files, user projects and separately installed user Python environments alone.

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
qualified inputs and supporting-file hashes with the imported extras. For
0.1.2, the installer also removes the two retired helpers from `{app}/scripts`;
its installation test seeds those files and verifies that an unrelated file
in the same directory survives. A silent uninstall must remove the Spectral binaries.
The downloaded published installer is checked again by SHA256.

Both outputs include checksums and `RELEASE-PROVENANCE.json`: exact source
SHA and run URL, artifact ID, archive hash, source file hashes and delivery
hash. The macOS record includes the Apple submission ID and Accepted status;
the Windows record includes prerequisite versions/hashes and installation
test results. These are execution records, not an assurance of DAW behavior
on every customer system. Version 0.1.2 does not bundle, install or download
Demucs, Python dependencies or model weights. Existing user-installed Python
environments are not deleted by the upgrade.

## Vendor references

- [Apple hardened runtime](https://developer.apple.com/documentation/security/hardened-runtime)
- [Apple audio-input entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.device.audio-input)
- [Microsoft WebView2 distribution](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
- [Microsoft Visual C++ redistributables](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
