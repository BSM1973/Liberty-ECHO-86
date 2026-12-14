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
foreach ($file in @('BUILD.json','README.md','scripts/install-stem-engine.py','scripts/stem_engine.py')) {
  if (!(Test-Path -LiteralPath (Join-Path $installDir $file) -PathType Leaf)) {
    throw "Installed supporting file missing: $file"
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
}
$provenance | ConvertTo-Json -Depth 30 | Set-Content -Encoding utf8 $provenancePath
Write-Host 'PASS: installer, unchanged installed binaries and uninstaller verified'
