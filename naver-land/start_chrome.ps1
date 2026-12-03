$ErrorActionPreference = 'Stop'
$chrome = Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
if (!(Test-Path $chrome)) { $chrome = Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe' }
if (!(Test-Path $chrome)) { throw 'CHROME_NOT_FOUND' }
if (Get-NetTCPConnection -LocalPort 7777 -State Listen -ErrorAction SilentlyContinue) { throw 'PORT_ALREADY_IN_USE: check existing Chrome' }
$profile = Join-Path $env:USERPROFILE 'HITEL-NaverLand\chrome-profile'
$args = '--remote-debugging-address=127.0.0.1 --remote-debugging-port=7777 --user-data-dir="' + $profile + '" --no-first-run https://new.land.naver.com/complexes'
$p = Start-Process -FilePath $chrome -ArgumentList $args -PassThru
Write-Host "CHROME_STARTED PID=$($p.Id)"
