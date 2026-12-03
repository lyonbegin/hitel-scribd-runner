$ErrorActionPreference = 'Stop'
$root = Join-Path $env:USERPROFILE 'HITEL-NaverLand'
$null = New-Item -ItemType Directory -Path $root -Force
$config = Join-Path $root 'config.json'
if (-not (Test-Path -LiteralPath $config)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'naver-land\local_config.example.json') -Destination $config }
$v = Invoke-RestMethod 'http://127.0.0.1:9777/json/version' -UseBasicParsing -TimeoutSec 5
if (-not $v.webSocketDebuggerUrl) { throw 'CDP_NOT_READY' }
Write-Host "[CDP_READY] $($v.Browser)"
$tabs = @(Invoke-RestMethod 'http://127.0.0.1:9777/json/list' -UseBasicParsing -TimeoutSec 5 | Where-Object { $_.type -eq 'page' })
$tabs | Select-Object title,url | Format-Table -AutoSize
$python = $null
$prefix = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 --version
    if ($LASTEXITCODE -eq 0) { $python = 'py'; $prefix = @('-3') }
}
if (-not $python -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python --version
    if ($LASTEXITCODE -eq 0) { $python = 'python' }
}
if (-not $python) { throw 'EXISTING_PYTHON_NOT_FOUND_ON_PATH' }
& $python @prefix -c "import importlib.util,sys; print(sys.executable); sys.exit(0 if importlib.util.find_spec('playwright') else 10)"
if ($LASTEXITCODE -eq 10) {
    Write-Host '[PLAYWRIGHT_MISSING] Existing Python works; no software has been installed.'
    Write-Host "Optional dependency command: $python $($prefix -join ' ') -m pip install playwright==1.56.0"
    exit 10
}
if ($LASTEXITCODE -ne 0) { throw 'PYTHON_CHECK_FAILED' }
& $python @prefix (Join-Path $PSScriptRoot 'naver-land\local_browser.py') --port 9777 --inspect
if ($LASTEXITCODE -ne 0) { throw 'PAGE_INSPECT_FAILED' }
Write-Host '[PAGE_INSPECT_OK]'
