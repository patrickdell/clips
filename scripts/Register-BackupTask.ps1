# Creates the daily task Haven-ClipsBackup (07:06). No admin needed.
$pwsh = "$env:LOCALAPPDATA\Microsoft\WindowsApps\pwsh.exe"
$a = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless `"$pwsh`" -NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\Backup-Clips.ps1`""
$t = New-ScheduledTaskTrigger -Daily -At '07:06'
$s = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName 'Haven-ClipsBackup' -Action $a -Trigger $t -Settings $s -Description 'Writes a checked copy of the Clips database' -Force
