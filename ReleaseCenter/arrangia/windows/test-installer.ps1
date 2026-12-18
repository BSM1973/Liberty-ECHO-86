#requires -Version 7.0
[CmdletBinding()]
param(
    [string]$ApprovedDir = (Join-Path $PWD 'approved'),
    [string]$OutputDir = (Join-Path $PWD 'release-output'),
    [string]$EvidenceDir = (Join-Path $PWD 'release-evidence/windows'),
    [string]$InstallerPath = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
# This script installs machine-wide prerequisites and is deliberately CI-only.
if (!$IsWindows -or ![Environment]::Is64BitProcess -or $env:GITHUB_ACTIONS -cne 'true' -or
    $env:RUNNER_ENVIRONMENT -cne 'github-hosted') { throw 'Installer testing is restricted to a disposable GitHub-hosted Windows runner.' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'The disposable Windows test runner must be elevated.' }
. (Join-Path $PSScriptRoot 'common.ps1')
$ApprovedDir = [IO.Path]::GetFullPath($ApprovedDir)
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
$EvidenceDir = [IO.Path]::GetFullPath($EvidenceDir)
if ([string]::IsNullOrWhiteSpace($InstallerPath)) { $InstallerPath = Join-Path $OutputDir 'LIBERTY-arrangia-Windows-x64-v0.5.0-UNSIGNED.exe' }
$InstallerPath = [IO.Path]::GetFullPath($InstallerPath)
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null
$reportPath = Join-Path $EvidenceDir 'installer-tests.json'
$report = [ordered]@{
    schema_version = 1; product = 'ARRANGIA'; version = '0.5.0'; status = 'running'
    runner_environment = $env:RUNNER_ENVIRONMENT; started_utc = [DateTime]::UtcNow.ToString('o')
    scenarios = @(); preserved_sentinels = @()
}
Write-ReleaseJson $reportPath $report
$uninstallKey = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6A2B0CB4-5420-492B-95EC-8194A41B2E32}_is1'
$appDirectory = Join-Path $env:ProgramFiles 'Liberty Music Software/ARRANGIA'
$vstDirectory = Join-Path $env:CommonProgramFiles 'VST3/ARRANGIA.vst3'
$shortcut = Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::CommonStartMenu)) 'Programs/Liberty Music Software/ARRANGIA/ARRANGIA.lnk'
$sentinels = @()

function Get-ArrangiaUninstallRecord {
    $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, [Microsoft.Win32.RegistryView]::Registry64)
    try {
        $key = $base.OpenSubKey($uninstallKey)
        if ($null -eq $key) { return $null }
        try {
            return [ordered]@{
                display_name = [string]$key.GetValue('DisplayName', '')
                display_version = [string]$key.GetValue('DisplayVersion', '')
                install_location = [string]$key.GetValue('InstallLocation', '')
                uninstall_string = [string]$key.GetValue('UninstallString', '')
            }
        } finally { $key.Dispose() }
    } finally { $base.Dispose() }
}

function Invoke-InstallerProcess {
    param([string]$Executable, [string[]]$Arguments, [string]$Operation)
    $info = [Diagnostics.ProcessStartInfo]::new($Executable)
    $info.UseShellExecute = $false
    foreach ($argument in $Arguments) { [void]$info.ArgumentList.Add($argument) }
    $process = [Diagnostics.Process]::Start($info)
    if ($null -eq $process) { throw "Could not start $Operation" }
    try {
        $seconds = 0
        while (!$process.WaitForExit(1000)) {
            $seconds++
            if (($seconds % 30) -eq 0) { Write-Host "$Operation still running ($seconds seconds)" }
            if ($seconds -ge 600) {
                # Only this CI-owned installer process is stopped; no application or DAW is searched for.
                $process.Kill()
                throw "$Operation timed out after 600 seconds."
            }
        }
        $exitCode = $process.ExitCode
        if ($exitCode -notin @(0, 3010)) { throw "$Operation failed with exit code $exitCode; inspect its Inno Setup log." }
        return $exitCode
    } finally { $process.Dispose() }
}

function Assert-SentinelsPreserved {
    foreach ($sentinel in $sentinels) {
        if (!(Test-Path -LiteralPath $sentinel.path -PathType Leaf) -or
            (Get-ReleaseHash $sentinel.path) -cne $sentinel.sha256) { throw "Unrelated file or user state was changed: $($sentinel.path)" }
    }
}

function Resolve-InstalledFile {
    param([string]$Relative)
    if ($Relative.StartsWith('ARRANGIA.vst3/', [StringComparison]::Ordinal)) {
        return [ordered]@{ component = 'vst3'; path = Join-Path $vstDirectory $Relative.Substring('ARRANGIA.vst3/'.Length) }
    }
    if ($Relative -ceq 'ArrangiaPluginScanner.exe') { return [ordered]@{ component = 'standalone'; path = Join-Path $appDirectory 'ArrangiaPluginScanner.exe' } }
    if ($Relative -ceq 'ARRANGIA.exe') { return [ordered]@{ component = 'standalone'; path = Join-Path $appDirectory 'ARRANGIA.exe' } }
    if ($Relative -cin @('INSTALLATION.md', 'JUCE-LICENSE.md', 'Inter-FONT-LICENSE.txt')) {
        return [ordered]@{ component = 'shared'; path = Join-Path $appDirectory ('Documentation/' + $Relative) }
    }
    throw "Approved file has no explicit installer destination: $Relative"
}

try {
    $source = Read-ApprovedRelease $ApprovedDir
    $sourceManifestHash = Get-ReleaseHash (Join-Path $ApprovedDir 'source-manifest.json')
    $build = Get-Content -LiteralPath (Join-Path $EvidenceDir 'package-build.json') -Raw | ConvertFrom-Json
    if ($build.status -cne 'passed' -or $build.source_manifest_sha256 -cne $sourceManifestHash -or
        $build.installer.sha256 -cne (Get-ReleaseHash $InstallerPath)) { throw 'Installer or approved sources differ from the successful packaging evidence.' }
    $report['installer_sha256'] = $build.installer.sha256
    $report['source_manifest_sha256'] = $sourceManifestHash
    $report['source_sha'] = $source.source_sha
    $report['prerequisites_before'] = Get-MachinePrerequisiteState
    $installerVersion = [Diagnostics.FileVersionInfo]::GetVersionInfo($InstallerPath)
    if ($installerVersion.FileMajorPart -ne 0 -or $installerVersion.FileMinorPart -ne 5 -or
        $installerVersion.FileBuildPart -ne 0 -or $installerVersion.FilePrivatePart -ne 0) { throw 'Installer PE version is not 0.5.0.0.' }
    if ($null -ne (Get-ArrangiaUninstallRecord) -or (Test-Path -LiteralPath $appDirectory) -or
        (Test-Path -LiteralPath $vstDirectory) -or (Test-Path -LiteralPath $shortcut)) {
        throw 'ARRANGIA already exists on this runner. Refusing to modify a pre-existing installation.'
    }
    $token = [Guid]::NewGuid().ToString('N')
    $sentinelPaths = @(
        (Join-Path $env:CommonProgramFiles "VST3/ARRANGIA-CI-unrelated-$token.txt"),
        (Join-Path $env:ProgramFiles "Liberty Music Software/ARRANGIA-CI-unrelated-$token.txt"),
        (Join-Path $appDirectory "CI-preserve-$token.json"),
        (Join-Path $appDirectory "Documentation/CI-preserve-$token.txt"),
        (Join-Path $vstDirectory "CI-preserve-$token.txt"),
        (Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::ApplicationData)) "Liberty Music Software/ARRANGIA/Presets/CI-preserve-$token.json"),
        (Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)) "Liberty Music Software/ARRANGIA/WebView2/CI-preserve-$token.json")
    )
    foreach ($path in $sentinelPaths) {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
        [IO.File]::WriteAllText($path, "Preserve unrelated file and user state: $token")
        $sentinels += [ordered]@{ path = $path; sha256 = Get-ReleaseHash $path }
    }
    $report['preserved_sentinels'] = $sentinels
    $scenarios = @(
        @{ name = 'complete-french'; components = @('vst3', 'standalone'); language = 'french' },
        @{ name = 'vst3-only-english'; components = @('vst3'); language = 'english' },
        @{ name = 'standalone-only-french'; components = @('standalone'); language = 'french' }
    )
    foreach ($scenario in $scenarios) {
        $evidence = [ordered]@{ name = $scenario.name; components = $scenario.components; status = 'running'; files = @() }
        $report.scenarios += $evidence
        Write-ReleaseJson $reportPath $report
        $installLog = Join-Path $EvidenceDir ($scenario.name + '-install.log')
        $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/SP-', '/NORESTART', '/RESTARTEXITCODE=3010',
            '/NOCLOSEAPPLICATIONS', '/NORESTARTAPPLICATIONS', '/TASKS=',
            ('/LANG=' + $scenario.language), ('/COMPONENTS=' + ($scenario.components -join ',')), ('/LOG=' + $installLog))
        Write-Host "Installing scenario $($scenario.name)"
        $evidence['install_exit_code'] = Invoke-InstallerProcess $InstallerPath $arguments ('Install ' + $scenario.name)
        $prerequisites = Get-MachinePrerequisiteState
        if (!$prerequisites.vc_x64_adequate -or !$prerequisites.webview2_machine_installed) { throw 'Installer reported success without both required machine-wide Microsoft runtimes.' }
        $evidence['prerequisites_after'] = $prerequisites
        $record = Get-ArrangiaUninstallRecord
        if ($null -eq $record -or $record.display_version -cne '0.5.0' -or
            $record.install_location.TrimEnd('\') -ine $appDirectory.TrimEnd('\')) { throw 'Missing or incorrect 64-bit ARRANGIA uninstall registration.' }
        $evidence['uninstall_registration'] = $record
        foreach ($entry in $source.files) {
            $destination = Resolve-InstalledFile $entry.path
            $expected = $destination.component -eq 'shared' -or $destination.component -in $scenario.components
            if (!$expected) {
                if (Test-Path -LiteralPath $destination.path -PathType Leaf) { throw "Unselected component was installed: $($entry.path)" }
                continue
            }
            if (!(Test-Path -LiteralPath $destination.path -PathType Leaf) -or
                (Get-Item -LiteralPath $destination.path).Length -ne $entry.size -or
                (Get-ReleaseHash $destination.path) -cne $entry.sha256) { throw "Installed bytes differ from qualified source: $($entry.path)" }
            $evidence.files += [ordered]@{ source = $entry.path; installed = $destination.path; size = $entry.size; sha256 = $entry.sha256 }
        }
        foreach ($doc in @('source-manifest.json', 'prerequisites-manifest.json')) {
            $expectedPath = if ($doc -eq 'source-manifest.json') { Join-Path $ApprovedDir $doc } else { Join-Path $EvidenceDir $doc }
            $installedPath = Join-Path $appDirectory ('Documentation/' + $doc)
            if (!(Test-Path -LiteralPath $installedPath -PathType Leaf) -or
                (Get-ReleaseHash $installedPath) -cne (Get-ReleaseHash $expectedPath)) { throw "Installed provenance differs: $doc" }
        }
        if ('standalone' -in $scenario.components) {
            $evidence['standalone'] = Get-ApprovedBinaryInfo (Join-Path $appDirectory 'ARRANGIA.exe')
            if (!(Test-Path -LiteralPath $shortcut -PathType Leaf)) { throw 'Standalone Start Menu shortcut is missing.' }
        } elseif (Test-Path -LiteralPath $shortcut) { throw 'A standalone shortcut was created for a VST3-only installation.' }
        if ('vst3' -in $scenario.components) { $evidence['vst3'] = Get-ApprovedBinaryInfo (Join-Path $vstDirectory 'Contents/x86_64-win/ARRANGIA.vst3') }
        Assert-SentinelsPreserved
        $uninstaller = Join-Path $appDirectory 'unins000.exe'
        if (!(Test-Path -LiteralPath $uninstaller -PathType Leaf)) { throw 'Own ARRANGIA uninstaller is missing.' }
        $uninstallLog = Join-Path $EvidenceDir ($scenario.name + '-uninstall.log')
        $evidence['uninstall_exit_code'] = Invoke-InstallerProcess $uninstaller @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', ('/LOG=' + $uninstallLog)) ('Uninstall ' + $scenario.name)
        for ($attempt = 0; $attempt -lt 100 -and (Test-Path -LiteralPath $uninstaller); $attempt++) { Start-Sleep -Milliseconds 100 }
        if ($null -ne (Get-ArrangiaUninstallRecord) -or (Test-Path -LiteralPath $uninstaller) -or (Test-Path -LiteralPath $shortcut)) { throw 'ARRANGIA uninstall registration, uninstaller or shortcut remains.' }
        foreach ($entry in $source.files) {
            $destination = Resolve-InstalledFile $entry.path
            if (Test-Path -LiteralPath $destination.path -PathType Leaf) { throw "Installed ARRANGIA file remains after uninstall: $($destination.path)" }
        }
        foreach ($doc in @('source-manifest.json', 'prerequisites-manifest.json')) {
            if (Test-Path -LiteralPath (Join-Path $appDirectory ('Documentation/' + $doc))) { throw "Installed provenance remains after uninstall: $doc" }
        }
        Assert-SentinelsPreserved
        $afterUninstall = Get-MachinePrerequisiteState
        if (!$afterUninstall.vc_x64_adequate -or !$afterUninstall.webview2_machine_installed) { throw 'Uninstall removed a shared Microsoft prerequisite.' }
        $evidence['prerequisites_retained'] = $true
        $evidence['unrelated_files_and_user_state_preserved'] = $true
        $evidence['status'] = 'passed'
        Write-ReleaseJson $reportPath $report
    }
    $null = Read-ApprovedRelease $ApprovedDir
    if ((Get-ReleaseHash (Join-Path $ApprovedDir 'source-manifest.json')) -cne $sourceManifestHash) { throw 'Approved source manifest was modified.' }
    $report['status'] = 'passed'
    $report['completed_utc'] = [DateTime]::UtcNow.ToString('o')
    Write-ReleaseJson $reportPath $report
    Write-Host 'PASS: full and selective installation, exact qualified bytes, x64/version, machine prerequisites, clean uninstall, unrelated files and user state retained.'
} catch {
    $report['status'] = 'failed'
    $report['error'] = $_.Exception.Message
    $report['completed_utc'] = [DateTime]::UtcNow.ToString('o')
    Write-ReleaseJson $reportPath $report
    throw
}
