[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$InstallerPath)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$installer = [IO.Path]::GetFullPath($InstallerPath)
$installDir = Join-Path $env:RUNNER_TEMP 'spectral-installer-verification'
$pluginDir = Join-Path $env:CommonProgramFiles 'VST3/Liberty Spectral Studio.vst3'
if ((Test-Path -LiteralPath $installDir) -or (Test-Path -LiteralPath $pluginDir)) {
  throw 'Installer verification requires fresh test directories'
}
$log = Join-Path $env:RUNNER_TEMP 'spectral-install.log'
$retiredHelpers = @('scripts/install-stem-engine.py', 'scripts/stem_engine.py')
$checkRetiredHelpers = $env:LIBERTY_VERSION -ne '0.1.1'
if ($checkRetiredHelpers) {
  # Simulate supporting files left by 0.1.1 and ensure the new installer removes
  # only those files, without deleting another file in the same directory.
  New-Item -ItemType Directory -Force (Join-Path $installDir 'scripts') | Out-Null
  foreach ($file in $retiredHelpers) {
    'retired installer fixture' | Set-Content -LiteralPath (Join-Path $installDir $file)
  }
  'keep this file' | Set-Content -LiteralPath (Join-Path $installDir 'scripts/keep.txt')
}
$arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', "/DIR=`"$installDir`"", "/LOG=`"$log`"")
$process = Start-Process -FilePath $installer -ArgumentList $arguments -PassThru -Wait
if ($process.ExitCode -notin @(0,3010)) {
  if (Test-Path $log) { Get-Content -Tail 100 $log }
  throw "Installer failed: $($process.ExitCode)"
}
$sourceBundle = [IO.Path]::GetFullPath('incoming/binaries/VST3/Liberty Spectral Studio.vst3')
$files = Get-ChildItem -LiteralPath $sourceBundle -File -Recurse
$installedFiles = Get-ChildItem -LiteralPath $pluginDir -File -Recurse
if ($files.Count -ne $installedFiles.Count) { throw 'Installed VST3 file set mismatch' }
foreach ($file in $files) {
  $relative = [IO.Path]::GetRelativePath($sourceBundle, $file.FullName)
  $destination = Join-Path $pluginDir $relative
  if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $destination).Hash) {
    throw "Installed VST3 changed: $relative"
  }
}
$sourceExe = [IO.Path]::GetFullPath('incoming/binaries/Standalone/Liberty Spectral Studio.exe')
$installedExe = Join-Path $installDir 'Liberty Spectral Studio.exe'
if ((Get-FileHash -LiteralPath $sourceExe).Hash -ne (Get-FileHash -LiteralPath $installedExe).Hash) {
  throw 'Installed standalone does not match the qualified executable'
}
foreach ($file in @('BUILD.json','README.md')) {
  if (!(Test-Path -LiteralPath (Join-Path $installDir $file) -PathType Leaf)) {
    throw "Installed supporting file missing: $file"
  }
}
$extras = [IO.Path]::GetFullPath('incoming/extras')
foreach ($file in (Get-ChildItem -LiteralPath $extras -File -Recurse)) {
  $relative = [IO.Path]::GetRelativePath($extras, $file.FullName)
  $destination = Join-Path $installDir $relative
  if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath $destination).Hash) {
    throw "Installed supporting file changed: $relative"
  }
}
if ($checkRetiredHelpers) {
  foreach ($file in $retiredHelpers) {
    if (Test-Path -LiteralPath (Join-Path $installDir $file)) {
      throw "Retired Demucs helper remained installed: $file"
    }
  }
  if ((Get-Content -Raw (Join-Path $installDir 'scripts/keep.txt')).Trim() -ne 'keep this file') {
    throw 'The installer changed an unrelated supporting file'
  }
}
$uninstaller = Join-Path $installDir 'unins000.exe'
if (!(Test-Path -LiteralPath $uninstaller -PathType Leaf)) { throw 'Uninstaller is missing' }
$process = Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') -PassThru -Wait
if ($process.ExitCode -notin @(0,3010)) { throw 'Uninstaller failed' }
if ((Test-Path -LiteralPath $installedExe) -or (Test-Path -LiteralPath $pluginDir)) {
  throw 'Uninstaller left installed Spectral binaries behind'
}
$provenancePath = 'release-output/RELEASE-PROVENANCE.json'
$provenance = Get-Content -Raw $provenancePath | ConvertFrom-Json -AsHashtable
$provenance.delivery.installer_test = @{
  installation_passed=$true; installed_binary_hashes_match=$true; uninstallation_passed=$true
  supporting_file_hashes_match=$true; retired_helpers_removed=$checkRetiredHelpers
}
$provenance | ConvertTo-Json -Depth 30 | Set-Content -Encoding utf8 $provenancePath
Write-Host 'PASS: installer, unchanged installed binaries and uninstaller verified'
