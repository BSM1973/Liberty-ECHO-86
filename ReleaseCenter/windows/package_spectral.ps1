[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$catalog = Get-Content -Raw (Join-Path $PSScriptRoot '../catalog.json') | ConvertFrom-Json -AsHashtable
$approved = $catalog['spectral-studio']
if ($env:LIBERTY_SLUG -ne 'spectral-studio' -or $env:LIBERTY_VERSION -ne $approved.version) {
  throw 'This adapter accepts only the registered Spectral Studio release'
}
$env:LIBERTY_BINARY_ROOT = [IO.Path]::GetFullPath('incoming/binaries')
$env:LIBERTY_EXTRA_FILES_DIR = [IO.Path]::GetFullPath('incoming/extras')
$env:LIBERTY_RUNTIME_DIR = [IO.Path]::GetFullPath('incoming/prerequisites')
New-Item -ItemType Directory -Force $env:LIBERTY_RUNTIME_DIR | Out-Null

$binaries = @(
  (Join-Path $env:LIBERTY_BINARY_ROOT 'VST3/Liberty Spectral Studio.vst3/Contents/x86_64-win/Liberty Spectral Studio.vst3'),
  (Join-Path $env:LIBERTY_BINARY_ROOT 'Standalone/Liberty Spectral Studio.exe')
)
foreach ($binary in $binaries) {
  $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($binary).ProductVersion
  $expectedVersion = '^{0}(?:\.0)?$' -f [regex]::Escape($approved.version)
  if ($version -notmatch $expectedVersion) { throw "Wrong native Windows version: $version" }
}

# Only Microsoft-signed redistributables are embedded, not executed at packaging time.
$dependencies = @(
  @{ Name='vc_redist.x64.exe'; Url='https://aka.ms/vc14/vc_redist.x64.exe' },
  @{ Name='MicrosoftEdgeWebview2Setup.exe'; Url='https://go.microsoft.com/fwlink/p/?LinkId=2124703' }
)
$dependencyRecords = @()
foreach ($dependency in $dependencies) {
  $path = Join-Path $env:LIBERTY_RUNTIME_DIR $dependency.Name
  Invoke-WebRequest -Uri $dependency.Url -OutFile $path
  $signature = Get-AuthenticodeSignature -LiteralPath $path
  if ($signature.Status -ne 'Valid' -or !$signature.SignerCertificate -or
      $signature.SignerCertificate.Subject -notmatch '(^|,\s*)O=Microsoft Corporation(,|$)') {
    throw "Untrusted prerequisite: $($dependency.Name)"
  }
  $dependencyRecords += @{
    name=$dependency.Name; url=$dependency.Url
    sha256=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    publisher=$signature.SignerCertificate.Subject
    version=[Diagnostics.FileVersionInfo]::GetVersionInfo($path).FileVersion
  }
}

& "$PSScriptRoot/build.ps1"
if ($LASTEXITCODE -ne 0) { throw 'Inno packaging failed' }
$installer = [IO.Path]::GetFullPath("release-output/LIBERTY-spectral-studio-Windows-x64-v$env:LIBERTY_VERSION-UNSIGNED.exe")
$name = [IO.Path]::GetFileName($installer)
$hash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  $name" | Set-Content -Encoding utf8 -NoNewline "${installer}.sha256"
$provenance = Get-Content -Raw 'incoming/SOURCE-PROVENANCE.json' | ConvertFrom-Json -AsHashtable
$provenance.delivery = @{ filename=$name; sha256=$hash; authenticode_signed=$false }
$provenance.prerequisites = $dependencyRecords
$provenance | ConvertTo-Json -Depth 30 | Set-Content -Encoding utf8 'release-output/RELEASE-PROVENANCE.json'
Write-Host 'PASS: qualified Windows binaries packaged with no recompilation'
