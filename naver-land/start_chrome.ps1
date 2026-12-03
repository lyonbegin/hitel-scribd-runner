param([ValidateRange(5,120)][int]$WaitSeconds = 35)
$ErrorActionPreference = 'Stop'
$port = 9777
$root = Join-Path $env:USERPROFILE 'HITEL-NaverLand'
$profile = Join-Path $root 'chrome-profile-9777'
$null = New-Item -ItemType Directory -Path $profile -Force
function Get-CdpVersion {
    try {
        $v = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -UseBasicParsing -TimeoutSec 2
        if ($v.Browser -match '^Chrome/' -and $v.webSocketDebuggerUrl) { return $v }
    } catch {}
    return $null
}
$v = Get-CdpVersion
if (-not $v) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $listener | Select-Object LocalAddress,LocalPort,OwningProcess | Format-Table
        throw 'PORT_9777_IN_USE_BUT_NOT_CHROME_CDP'
    }
    $candidates = @()
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
        if ($base) { $candidates += Join-Path $base 'Google\Chrome\Application\chrome.exe' }
    }
    foreach ($key in @('HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe','HKLM:\Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe')) {
        try { $candidates += (Get-Item -LiteralPath $key -ErrorAction Stop).GetValue('') } catch {}
    }
    $chrome = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
    if (-not $chrome) { throw 'CHROME_NOT_FOUND: install Google Chrome or verify installation path' }
    Write-Host "[CHROME] $chrome"
    Write-Host "[PROFILE] $profile"
    $chromeArguments = '--remote-debugging-address=127.0.0.1 --remote-debugging-port=9777 --user-data-dir="' + $profile + '" --no-first-run --no-default-browser-check https://new.land.naver.com/complexes'
    $p = Start-Process -FilePath $chrome -ArgumentList $chromeArguments -PassThru
    Write-Host "[CHROME_STARTED] PID=$($p.Id)"
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    do {
        Start-Sleep -Milliseconds 700
        $v = Get-CdpVersion
        if ($v) { break }
    } while ((Get-Date) -lt $deadline)
    if (-not $v) {
        Write-Host '[DIAGNOSTIC] Listening sockets and Chrome process IDs:'
        Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Format-Table LocalAddress,LocalPort,OwningProcess
        Get-Process chrome -ErrorAction SilentlyContinue | Select-Object Id,SessionId,MainWindowTitle | Format-Table
        throw 'CDP_9777_NOT_READY: Chrome did not answer /json/version'
    }
} else {
    Write-Host '[CDP] Reusing existing Chrome on 9777'
}
Write-Host "[CDP_READY] $($v.Browser) http://127.0.0.1:$port"
$tabs = @(Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/list" -UseBasicParsing -TimeoutSec 5 | Where-Object { $_.type -eq 'page' })
$tabs | Select-Object title,url | Format-Table -AutoSize
Write-Host '[CDP_CHECK_OK] Browser endpoint is responding. Verify the Naver Land page visually.'
