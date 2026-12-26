# Daily: write a checked copy of the clips database to data\backup\clips.db. Sends nothing to anyone.
$log = 'C:\docker\logs\clips-backup.log'
docker exec clips python -m app.admin backup
$ok = $LASTEXITCODE -eq 0
"$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $($ok ? 'OK: backup written' : 'FAILED: backup')" | Add-Content $log -Encoding UTF8
exit ($ok ? 0 : 1)
