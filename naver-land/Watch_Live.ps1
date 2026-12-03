param([int]$Tail = 40)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Join-Path $env:USERPROFILE 'HITEL-NaverLand'
$log = Join-Path $root 'live.log'
New-Item -ItemType Directory -Path $root -Force | Out-Null
if (!(Test-Path -LiteralPath $log)) { New-Item -ItemType File -Path $log | Out-Null }
Write-Host "Watching $log (Ctrl+C to stop viewer only)"
Get-Content -LiteralPath $log -Encoding UTF8 -Tail $Tail -Wait
