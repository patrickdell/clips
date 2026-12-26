# Creates the daily task Haven-ClipsDigest (07:06, after the news briefing). No admin needed.
$pwsh = "$env:LOCALAPPDATA\Microsoft\WindowsApps\pwsh.exe"
$a = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless `"$pwsh`" -NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\Send-Digest.ps1`""
$t = New-ScheduledTaskTrigger -Daily -At '07:06'
$s = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName 'Haven-ClipsDigest' -Action $a -Trigger $t -Settings $s -Description 'Backs up Clips and emails the new ones to the owner' -Force
