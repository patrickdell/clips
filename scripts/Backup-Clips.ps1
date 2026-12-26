# Daily: a checked copy of the database (data\backup\clips.db), then one zip on Bunker with that copy, all pictures and
# the code with its history. Keeps the newest 14. Sends nothing to anyone. To restore, see README.md.
$ErrorActionPreference = 'Stop'
$log  = 'C:\docker\logs\clips-backup.log'
$root = Split-Path $PSScriptRoot
$name = "clips-$(Get-Date -Format 'yyyy-MM-dd_HHmm')"
$work = Join-Path $env:TEMP $name
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Add-Content $log -Encoding UTF8 }
try {
    . 'C:\Code\haven\scripts\Bunker-Backup.ps1'
    docker exec clips python -m app.admin backup
    if ($LASTEXITCODE -ne 0) { throw 'the database copy failed' }
    New-Item -ItemType Directory -Force "$work\in\images" | Out-Null
    Copy-Item "$root\data\backup\clips.db" "$work\in\clips.db"
    Copy-Item "$root\data\images\*.jpg" "$work\in\images"
    git -C $root bundle create "$work\in\code.bundle" --all --quiet
    if ($LASTEXITCODE -ne 0) { throw 'the code copy failed' }
    & "$env:SystemRoot\System32\tar.exe" -a -c -f "$work\$name.zip" -C "$work\in" .
    if ($LASTEXITCODE -ne 0) { throw 'the zip failed' }
    $dir = Open-BunkerFolder 'clips'
    Send-BunkerFile "$work\$name.zip" $dir | Out-Null      # checks the SHA-256 on Bunker
    Remove-OldBunkerFile $dir 'clips-*.zip' 14 | Out-Null
    Log ('OK: backup written, {0}.zip on Bunker ({1:N1} MB, sha256 verified)' -f $name, ((Get-Item "$work\$name.zip").Length / 1MB))
} catch {
    Log "FAILED: $_"
    exit 1
} finally {
    if (Test-Path $work) { Remove-Item $work -Recurse -Force }
}
