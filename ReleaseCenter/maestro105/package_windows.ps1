$ErrorActionPreference = 'Stop'
$approved = (Resolve-Path approved).Path
$out = Join-Path (Get-Location) 'release-output'
$evidence = Join-Path (Get-Location) 'release-evidence'
New-Item -ItemType Directory -Force $out,$evidence | Out-Null
$iscc = 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
if (!(Test-Path $iscc)) {
    choco install innosetup -y --no-progress
    if ($LASTEXITCODE -ne 0) { throw 'Inno installation failed' }
}
& $iscc "/DApproved=$approved" "/DOutput=$out" "$PSScriptRoot\Maestro.iss"
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed' }
$name = 'LIBERTY-MAESTRO-Windows-x64-v1.0.5-UNSIGNED.exe'
$exe = Join-Path $out $name
$test = Start-Process -FilePath $exe -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/LANG=french' -Wait -PassThru
if ($test.ExitCode -ne 0) { throw 'Installation failed' }
$app = Join-Path $env:ProgramFiles 'Liberty Music Software\LIBERTY MAESTRO'
$vst = Join-Path $env:CommonProgramFiles 'VST3\LIBERTY MAESTRO.vst3'
$src = Join-Path $approved 'VST3\LIBERTY MAESTRO.vst3'
$log = @()
Get-ChildItem -LiteralPath $src -Recurse -File | ForEach-Object {
    $relative = $_.FullName.Substring($src.Length + 1)
    $target = Join-Path $vst $relative
    if (!(Test-Path -LiteralPath $target) -or (Get-FileHash -LiteralPath $target).Hash -ne (Get-FileHash -LiteralPath $_.FullName).Hash) { throw "Installed VST3 mismatch: $relative" }
    $log += "VST3 verified: $relative"
}
foreach ($file in @('LIBERTY MAESTRO.exe','MaestroScanner.exe')) {
    if ((Get-FileHash -LiteralPath (Join-Path $app $file)).Hash -ne (Get-FileHash -LiteralPath (Join-Path "$approved\Standalone" $file)).Hash) { throw "Standalone mismatch: $file" }
    $log += "Standalone verified: $file"
}
$uninstall = Start-Process -FilePath "$app\unins000.exe" -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait -PassThru
if ($uninstall.ExitCode -ne 0) { throw 'Uninstall failed' }
if ((Test-Path "$app\LIBERTY MAESTRO.exe") -or (Test-Path "$vst\Contents\x86_64-win\LIBERTY MAESTRO.vst3")) { throw 'Uninstall left binaries' }
$log += 'Install and uninstall verified; Authenticode unsigned.'
$log | Set-Content -Encoding utf8 "$evidence\windows-install.txt"
$hash = (Get-FileHash -LiteralPath $exe).Hash.ToLowerInvariant()
"$hash  $name" | Set-Content -Encoding ascii "$out\$name.sha256"
Copy-Item "$approved\source-manifest.json" $out

