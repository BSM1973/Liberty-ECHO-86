#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ApprovedDir = (Join-Path $PWD 'approved'),
    [string]$OutputDir = (Join-Path $PWD 'release-output'),
    [string]$EvidenceDir = (Join-Path $PWD 'release-evidence/windows'),
    [string]$WorkDir = (Join-Path $PWD 'release-work/windows')
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (!$IsWindows -or ![Environment]::Is64BitProcess) { throw 'Build this installer in 64-bit PowerShell 7 on Windows.' }
. (Join-Path $PSScriptRoot 'common.ps1')
$ApprovedDir = [IO.Path]::GetFullPath($ApprovedDir)
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
$EvidenceDir = [IO.Path]::GetFullPath($EvidenceDir)
$WorkDir = [IO.Path]::GetFullPath($WorkDir)
foreach ($directory in @($OutputDir, $EvidenceDir, $WorkDir)) {
    if ($directory.StartsWith($ApprovedDir.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $directory.Equals($ApprovedDir, [StringComparison]::OrdinalIgnoreCase)) { throw 'Output and work directories must be outside approved.' }
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
}
$reportPath = Join-Path $EvidenceDir 'package-build.json'
$report = [ordered]@{
    schema_version = 1; product = 'ARRANGIA'; version = '0.4.0'; status = 'running'
    native_compilation = $false; payload_modified = $false
    started_utc = [DateTime]::UtcNow.ToString('o')
}
Write-ReleaseJson $reportPath $report

function Download-OfficialMicrosoftFile {
    param([Parameter(Mandatory)][uri]$Uri, [Parameter(Mandatory)][string]$Destination)
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    $client = [Net.Http.HttpClient]::new($handler)
    $client.Timeout = [TimeSpan]::FromMinutes(10)
    $client.DefaultRequestHeaders.UserAgent.ParseAdd('ARRANGIA-Release-Center/0.4.0')
    $current = $Uri
    $redirects = @()
    try {
        for ($count = 0; $count -le 8; $count++) {
            if ($current.Scheme -cne 'https' -or
                !($current.Host -ieq 'aka.ms' -or $current.Host -ieq 'microsoft.com' -or $current.Host.EndsWith('.microsoft.com', [StringComparison]::OrdinalIgnoreCase))) {
                throw "Refusing a non-Microsoft HTTPS prerequisite download: $current"
            }
            $request = [Net.Http.HttpRequestMessage]::new([Net.Http.HttpMethod]::Get, $current)
            $response = $null
            try {
                $response = $client.SendAsync($request, [Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
                if ([int]$response.StatusCode -in @(301, 302, 303, 307, 308)) {
                    if ($null -eq $response.Headers.Location) { throw "Redirect without a Location header: $current" }
                    $redirects += $current.AbsoluteUri
                    $current = [uri]::new($current, $response.Headers.Location)
                    continue
                }
                [void]$response.EnsureSuccessStatusCode()
                $inputStream = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
                $outputStream = [IO.File]::Create($Destination)
                try { $inputStream.CopyTo($outputStream) }
                finally { $outputStream.Dispose(); $inputStream.Dispose() }
                return [ordered]@{ requested_url = $Uri.AbsoluteUri; final_url = $current.AbsoluteUri; redirects = $redirects }
            } finally {
                if ($null -ne $response) { $response.Dispose() }
                $request.Dispose()
            }
        }
        throw 'Microsoft prerequisite redirect limit exceeded.'
    } finally { $client.Dispose(); $handler.Dispose() }
}

function Get-MicrosoftPrerequisite {
    param([string]$Name, [string]$Filename, [uri]$Uri, [long]$MinimumSize)
    $destination = Join-Path $WorkDir $Filename
    Write-Host "Downloading official prerequisite: $Name"
    $download = Download-OfficialMicrosoftFile $Uri $destination
    $file = Get-Item -LiteralPath $destination
    if ($file.Length -lt $MinimumSize -or $file.Length -gt 100MB) { throw "Unexpected prerequisite size: $Filename ($($file.Length) bytes)" }
    $signature = Get-AuthenticodeSignature -LiteralPath $destination
    if ($signature.Status -ne [Management.Automation.SignatureStatus]::Valid -or $null -eq $signature.SignerCertificate -or
        $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false) -cne 'Microsoft Corporation') {
        throw "Prerequisite is not validly Authenticode-signed by Microsoft Corporation: $Filename ($($signature.Status))"
    }
    $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($destination)
    $numericVersion = '{0}.{1}.{2}.{3}' -f $version.FileMajorPart, $version.FileMinorPart, $version.FileBuildPart, $version.FilePrivatePart
    return [ordered]@{
        name = $Name; filename = $Filename; size = $file.Length; sha256 = Get-ReleaseHash $destination
        file_version = $numericVersion; download = $download
        signature = [ordered]@{
            status = [string]$signature.Status; subject = $signature.SignerCertificate.Subject
            thumbprint = $signature.SignerCertificate.Thumbprint
            issuer = $signature.SignerCertificate.Issuer
            timestamp_subject = if ($null -ne $signature.TimeStamperCertificate) { $signature.TimeStamperCertificate.Subject } else { $null }
        }
    }
}

try {
    $source = Read-ApprovedRelease $ApprovedDir
    $sourceManifestPath = Join-Path $ApprovedDir 'source-manifest.json'
    $sourceManifestHash = Get-ReleaseHash $sourceManifestPath
    $report['source_sha'] = $source.source_sha
    $report['source_manifest_sha256'] = $sourceManifestHash
    $report['payload_files'] = $source.files
    $report['binary_validation'] = [ordered]@{
        vst3 = Get-ApprovedBinaryInfo (Join-Path $ApprovedDir 'ARRANGIA.vst3/Contents/x86_64-win/ARRANGIA.vst3')
        standalone = Get-ApprovedBinaryInfo (Join-Path $ApprovedDir 'ARRANGIA.exe')
    }
    Copy-Item -LiteralPath $sourceManifestPath -Destination (Join-Path $EvidenceDir 'source-manifest.json')

    # These are the current permalinks in Microsoft's redistribution documentation.
    # Redirects must also stay on Microsoft HTTPS hosts, and Authenticode is mandatory.
    $vc = Get-MicrosoftPrerequisite 'Microsoft Visual C++ x64' 'vc_redist.x64.exe' 'https://aka.ms/vc14/vc_redist.x64.exe' 5MB
    if ([version]$vc.file_version -lt [version]'14.44.35207.0') { throw 'Downloaded VC++ redistributable is older than the qualified MSVC toolset.' }
    $webview = Get-MicrosoftPrerequisite 'Microsoft Edge WebView2 Evergreen Bootstrapper' 'MicrosoftEdgeWebview2Setup.exe' 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' 100KB
    $prerequisites = [ordered]@{
        schema_version = 1; product = 'ARRANGIA'; version = '0.4.0'
        required_vc_x64_version = '14.44.35207.0'; webview2_scope = 'per-machine'
        internet_required_if_webview2_missing = $true
        prerequisites = @($vc, $webview)
        documentation = @(
            'https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist',
            'https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution'
        )
    }
    Write-ReleaseJson (Join-Path $WorkDir 'prerequisites-manifest.json') $prerequisites
    Write-ReleaseJson (Join-Path $EvidenceDir 'prerequisites-manifest.json') $prerequisites
    $report['prerequisites'] = $prerequisites

    $compilerPaths = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe'),
        (Join-Path $env:ProgramFiles 'Inno Setup 6/ISCC.exe')
    )
    $iscc = $compilerPaths | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (!$iscc) { throw 'Inno Setup 6 is missing. Use the Windows 2022 release runner; do not rebuild the qualified plug-in.' }
    $compilerVersion = [Diagnostics.FileVersionInfo]::GetVersionInfo($iscc)
    # ISCC's launcher PE resource is diagnostic only; ARRANGIA.iss checks the actual engine's VER.
    $report['installer_compiler'] = [ordered]@{
        path = $iscc; launcher_file_version = $compilerVersion.FileVersion
        launcher_product_version = $compilerVersion.ProductVersion
        engine_version_guard = '6.3 <= VER < 7 (Inno Setup preprocessor)'
    }
    $report['app_id'] = '{6A2B0CB4-5420-492B-95EC-8194A41B2E32}'
    $env:ARRANGIA_APPROVED_DIR = $ApprovedDir
    $env:ARRANGIA_OUTPUT_DIR = $OutputDir
    $env:ARRANGIA_PREREQUISITE_DIR = $WorkDir
    $env:ARRANGIA_VC_SHA256 = $vc.sha256
    $env:ARRANGIA_WEBVIEW_SHA256 = $webview.sha256
    $installer = Join-Path $OutputDir 'LIBERTY-arrangia-Windows-x64-v0.4.0-UNSIGNED.exe'
    if (Test-Path -LiteralPath $installer) { throw "Refusing to overwrite an existing installer: $installer" }
    & $iscc (Join-Path $PSScriptRoot 'ARRANGIA.iss') 2>&1 | Tee-Object -FilePath (Join-Path $EvidenceDir 'iscc.log')
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed with exit code $LASTEXITCODE" }
    if (!(Test-Path -LiteralPath $installer -PathType Leaf) -or (Get-Item -LiteralPath $installer).Length -lt 5MB) { throw 'Inno Setup did not produce the expected complete installer.' }
    $installerSignature = Get-AuthenticodeSignature -LiteralPath $installer
    if ($installerSignature.Status -ne [Management.Automation.SignatureStatus]::NotSigned) { throw "Expected an explicitly unsigned installer; got $($installerSignature.Status)." }
    $null = Read-ApprovedRelease $ApprovedDir
    if ((Get-ReleaseHash $sourceManifestPath) -cne $sourceManifestHash) { throw 'Source manifest changed during packaging.' }
    $report['installer'] = [ordered]@{
        filename = [IO.Path]::GetFileName($installer); size = (Get-Item -LiteralPath $installer).Length
        sha256 = Get-ReleaseHash $installer; authenticode_status = [string]$installerSignature.Status
    }
    $report['status'] = 'passed'
    $report['completed_utc'] = [DateTime]::UtcNow.ToString('o')
    Write-ReleaseJson $reportPath $report
    ($report.installer.sha256 + '  ' + $report.installer.filename) | Set-Content -LiteralPath ($installer + '.sha256') -Encoding ascii
    Write-Host "Packaged qualified ARRANGIA bytes without recompilation: $installer"
} catch {
    $report['status'] = 'failed'
    $report['error'] = $_.Exception.Message
    $report['completed_utc'] = [DateTime]::UtcNow.ToString('o')
    Write-ReleaseJson $reportPath $report
    throw
}
