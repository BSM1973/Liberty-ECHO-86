# Shared validation only. These functions never rebuild, patch, or sign a payload.
Set-StrictMode -Version Latest

function Write-ReleaseJson {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)]$Value)
    $Value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Path -Encoding utf8
}

function Get-ReleaseHash {
    param([Parameter(Mandatory)][string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Read-ApprovedRelease {
    param([Parameter(Mandatory)][string]$ApprovedDir)
    $root = [IO.Path]::GetFullPath($ApprovedDir).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $manifestPath = Join-Path $root 'source-manifest.json'
    if (!(Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Missing approved source manifest: $manifestPath" }
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $pinPath = Join-Path $PSScriptRoot '../approved-build.json'
    $pin = Get-Content -LiteralPath $pinPath -Raw | ConvertFrom-Json
    if ($manifest.schema_version -ne 1 -or $manifest.product -cne 'ARRANGIA' -or
        $manifest.version -cne '0.5.0' -or $manifest.platform -cne 'windows' -or
        $manifest.source_repository -cne 'BSM1973/Liberty-Arrangia' -or
        $manifest.source_sha -notmatch '^[0-9a-f]{40}$' -or
        $manifest.validation.api_qualified -ne $true) {
        throw 'The approved source manifest does not describe the API-qualified ARRANGIA 0.5.0 Windows release.'
    }
    if ($manifest.approved_build_sha256 -cne (Get-ReleaseHash $pinPath) -or
        $manifest.source_sha -cne $pin.source_sha -or $manifest.source_repository -cne $pin.source_repository -or
        $manifest.version -cne $pin.version -or $manifest.artifact.id -ne $pin.artifacts.windows.id -or
        $manifest.artifact.name -cne $pin.artifacts.windows.name -or $manifest.artifact.filename -cne $pin.artifacts.windows.filename -or
        $manifest.artifact.sha256 -cne $pin.artifacts.windows.sha256) {
        throw 'Approved sources no longer match the exact frozen build and Windows artifact in approved-build.json.'
    }
    $expected = [Collections.Generic.Dictionary[string, object]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $manifest.files) {
        $relative = [string]$entry.path
        if ([string]::IsNullOrWhiteSpace($relative) -or [IO.Path]::IsPathRooted($relative) -or
            $relative.Contains(':') -or ($relative -split '[/\\]' | Where-Object { $_ -eq '..' -or $_ -eq '.' -or $_ -eq '' }) -or
            $relative -eq 'source-manifest.json' -or $entry.sha256 -notmatch '^[0-9a-fA-F]{64}$') {
            throw "Invalid approved manifest entry: $relative"
        }
        $relative = $relative.Replace('\', '/')
        if ($expected.ContainsKey($relative)) { throw "Duplicate approved manifest entry: $relative" }
        $expected.Add($relative, $entry)
    }
    $required = @('ARRANGIA.exe', 'ARRANGIA.vst3/Contents/x86_64-win/ARRANGIA.vst3',
        'INSTALLATION.md', 'JUCE-LICENSE.md', 'Inter-FONT-LICENSE.txt')
    foreach ($relative in $required) {
        if (!$expected.ContainsKey($relative)) { throw "The approved manifest omits $relative" }
    }
    $rootItem = Get-Item -LiteralPath $root
    if (($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Approved root must not be a reparse point.' }
    $items = @(Get-ChildItem -LiteralPath $root -Recurse -Force)
    foreach ($item in $items) {
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw "Reparse point in approved payload: $($item.FullName)" }
    }
    $files = @($items | Where-Object { !$_.PSIsContainer -and $_.FullName -ne $manifestPath })
    if ($files.Count -ne $expected.Count) { throw 'Approved directory and manifest file counts differ.' }
    foreach ($file in $files) {
        $relative = [IO.Path]::GetRelativePath($root, $file.FullName).Replace('\', '/')
        if (!$expected.ContainsKey($relative)) { throw "Unmanifested approved file: $relative" }
        $entry = $expected[$relative]
        if ($file.Length -ne [long]$entry.size -or (Get-ReleaseHash $file.FullName) -cne $entry.sha256.ToLowerInvariant()) {
            throw "Approved source hash or size mismatch: $relative"
        }
    }
    return $manifest
}

function Get-ApprovedBinaryInfo {
    param([Parameter(Mandatory)][string]$Path)
    $stream = [IO.File]::OpenRead($Path)
    $reader = [IO.BinaryReader]::new($stream)
    try {
        if ($stream.Length -lt 100000 -or $reader.ReadUInt16() -ne 0x5a4d) { throw "Not a complete PE binary: $Path" }
        [void]$stream.Seek(0x3c, [IO.SeekOrigin]::Begin)
        $peOffset = $reader.ReadUInt32()
        if ($peOffset -gt ($stream.Length - 24)) { throw "Invalid PE header offset: $Path" }
        [void]$stream.Seek($peOffset, [IO.SeekOrigin]::Begin)
        if ($reader.ReadUInt32() -ne 0x00004550 -or $reader.ReadUInt16() -ne 0x8664) { throw "Expected an x64 PE binary: $Path" }
    } finally { $reader.Dispose(); $stream.Dispose() }
    $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    $numericVersion = '{0}.{1}.{2}.{3}' -f $version.FileMajorPart, $version.FileMinorPart, $version.FileBuildPart, $version.FilePrivatePart
    if ($numericVersion -cne '0.5.0.0') { throw "Expected PE version 0.5.0.0, found $numericVersion in $Path" }
    return [ordered]@{
        architecture = 'x64'; file_version = $numericVersion
        product_version = $version.ProductVersion; sha256 = Get-ReleaseHash $Path
        authenticode_status = [string](Get-AuthenticodeSignature -LiteralPath $Path).Status
    }
}

function Get-MachinePrerequisiteState {
    $vcMinimum = [version]'14.44.35207.0'
    $vcCandidates = @()
    $webCandidates = @()
    foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64, [Microsoft.Win32.RegistryView]::Registry32)) {
        $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, $view)
        try {
            $vc = $base.OpenSubKey('SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64')
            if ($null -ne $vc) {
                try {
                    $raw = [string]$vc.GetValue('Version', '')
                    $parsed = [version]'0.0.0.0'
                    if ([version]::TryParse($raw.TrimStart([char[]]'vV'), [ref]$parsed)) {
                        $vcCandidates += [ordered]@{ view = [string]$view; version = $parsed.ToString(); installed = ($vc.GetValue('Installed', 0) -eq 1) }
                    }
                } finally { $vc.Dispose() }
            }
            $web = $base.OpenSubKey('SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}')
            if ($null -ne $web) {
                try {
                    $parsed = [version]'0.0.0.0'
                    if ([version]::TryParse([string]$web.GetValue('pv', ''), [ref]$parsed)) {
                        $webCandidates += [ordered]@{ view = [string]$view; version = $parsed.ToString() }
                    }
                } finally { $web.Dispose() }
            }
        } finally { $base.Dispose() }
    }
    return [ordered]@{
        vc_x64_minimum = $vcMinimum.ToString()
        vc_x64_adequate = @($vcCandidates | Where-Object { $_.installed -and [version]$_.version -ge $vcMinimum }).Count -gt 0
        vc_x64_hklm = $vcCandidates
        webview2_machine_installed = @($webCandidates | Where-Object { [version]$_.version -gt [version]'0.0.0.0' }).Count -gt 0
        webview2_hklm = $webCandidates
    }
}
