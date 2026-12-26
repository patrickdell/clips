# Turns on sorting. The key is typed hidden, stored only in .env (never in Git), and Clips is restarted with it.
$ErrorActionPreference = 'Stop'
$key = (Read-Host 'Anthropic API key (starts with sk-ant-)' -AsSecureString | ConvertFrom-SecureString -AsPlainText).Trim()
if ($key -notlike 'sk-ant-*') { throw 'That does not look like an Anthropic key. Nothing was changed.' }
Set-Content (Join-Path $PSScriptRoot '.env') "ANTHROPIC_API_KEY=$key" -Encoding utf8NoBOM
docker compose --project-directory $PSScriptRoot up -d --force-recreate
if ($LASTEXITCODE) { throw 'Clips did not restart.' }
Write-Host 'Saved. New clips, and the ones already waiting, get sorted within a minute.'
