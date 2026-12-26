# Daily: back up the clips database, then email the new clips to the owner only. No new clips, no email.
# Clips are marked as sent only after the email went out, so a failed day is included in the next one.
param([switch]$NoSend)
$ErrorActionPreference = 'Stop'
$log = 'C:\docker\logs\clips-digest.log'
function Log($text) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $text" | Add-Content $log -Encoding UTF8; Write-Output $text }
function Admin { $out = $args[1] | docker exec -i clips python -m app.admin $args[0]; if ($LASTEXITCODE) { throw "clips admin $($args[0]) failed" }; $out }

try {
    Admin backup | Out-Null
    $digest = Admin digest | ConvertFrom-Json
    if (-not $digest.ids) { Log 'OK: no new clips, no email'; exit 0 }
    $file = Join-Path $PSScriptRoot "..\data\digest\$($digest.file)" | Resolve-Path
    $n = $digest.ids.Count
    if ($NoSend) { Log "DRY RUN: would email $n clip(s) from $file"; exit 0 }
    # -OwnerOnly is essential: without it this script mails the whole briefing list.
    & 'C:\Code\briefing\send_email.ps1' -OwnerOnly -Subject "Your clips: $n new" -BodyFile $file | Out-Null
    Admin sent ($digest.ids -join ' ') | Out-Null
    Log "OK: emailed $n clip(s)"
} catch {
    Log "FAILED: $($_.Exception.Message)"
    exit 1
}
