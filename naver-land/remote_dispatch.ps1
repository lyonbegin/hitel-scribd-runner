param(
    [ValidateSet('probe','chrome_start','inspect','collect','status','export','selftest')]
    [string]$Mode = 'probe',
    [ValidateRange(1,5)][int]$Limit = 1,
    [string]$Region = '',
    [string]$PropertyType = '',
    [string]$TradeType = ''
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Join-Path $env:USERPROFILE 'HITEL-NaverLand'
Write-Host "[REMOTE_BEGIN] mode=$Mode time=$([DateTimeOffset]::Now.ToString('o'))"
function Check-CDP {
    $version = Invoke-RestMethod 'http://127.0.0.1:9777/json/version' -UseBasicParsing -TimeoutSec 5
    if ($version.Browser -notmatch '^Chrome/' -or -not $version.webSocketDebuggerUrl) { throw 'CDP_INVALID' }
    $tabs = @(foreach ($tab in (Invoke-RestMethod 'http://127.0.0.1:9777/json/list' -UseBasicParsing -TimeoutSec 5)) {
        if ($tab.type -eq 'page' -and $tab.url -match '^https://(new|fin)\.land\.naver\.com(?:/|$)') { $tab }
    })
    Write-Host "[CDP_READY] $($version.Browser) port=9777 naver_tabs=$($tabs.Count)"
}
if ($Mode -in @('probe','chrome_start','inspect','collect')) {
    if ((Get-Process -Id $PID).SessionId -eq 0) { throw 'INTERACTIVE_SESSION_REQUIRED' }
    if ($Mode -eq 'chrome_start') {
        & (Join-Path $PSScriptRoot 'start_chrome.ps1')
    }
    Check-CDP
}
if ($Mode -notin @('probe','chrome_start')) {
    $py = @(Get-Command python.exe -CommandType Application -All | Where-Object { $_.Source -notlike '*WindowsApps*' }) | Select-Object -First 1
    if (!$py) { throw 'EXISTING_PYTHON_NOT_FOUND' }
    & $py.Source -c "import sys; print('PYTHON_EXECUTABLE',sys.executable)"
    if ($LASTEXITCODE -ne 0) { throw 'EXISTING_PYTHON_FAILED' }
    switch ($Mode) {
        'selftest' {
            & $py.Source -u (Join-Path $PSScriptRoot 'test_logic.py')
        }
        'status' {
            & $py.Source -u (Join-Path $PSScriptRoot 'remote_status.py') --output $root
        }
        'export' {
            & $py.Source -u (Join-Path $PSScriptRoot 'remote_status.py') --output $root --export
        }
        default {
            & $py.Source -c "from playwright.sync_api import sync_playwright"
            if ($LASTEXITCODE -ne 0) { throw 'PLAYWRIGHT_NOT_IN_EXISTING_PYTHON' }
            $script = Join-Path $PSScriptRoot 'local_browser.py'
            if ($Mode -eq 'inspect') {
                & $py.Source -u $script --port 9777 --inspect
            } else {
                $config = Join-Path $root 'config.json'
                if (!(Test-Path -LiteralPath $config)) { throw 'VERIFIED_LOCAL_CONFIG_REQUIRED' }
                $cli = @($script,'--port','9777','--config',$config,'--output',$root,'--limit',"$Limit")
                if ($Region) { $cli += @('--region',$Region) }
                if ($PropertyType) { $cli += @('--property-type',$PropertyType) }
                if ($TradeType) { $cli += @('--trade-type',$TradeType) }
                & $py.Source -u @cli
            }
        }
    }
    if ($LASTEXITCODE -ne 0) { throw "REMOTE_COMMAND_FAILED exit=$LASTEXITCODE" }
}
Write-Host "[REMOTE_OK] mode=$Mode time=$([DateTimeOffset]::Now.ToString('o'))"
