# HITEL: run interactively on the Windows PC. No credentials are collected.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
Write-Progress -Activity 'HITEL 저장 준비' -Status '목록 파일 확인' -PercentComplete 0
$root = Join-Path $env:LOCALAPPDATA 'HITEL'
$work = Join-Path $root 'ScribdPC'
$profile = Join-Path $root 'ScribdCDPProfile'
$downloads = 'D:\Scribd'
# The CI self-test never downloads documents and may run without a D: drive.
if ($env:HITEL_CDP_SELFTEST -eq '1') { $downloads = Join-Path $root 'ScribdDownloads-SelfTest' }
New-Item -ItemType Directory -Force -Path $work,$profile,$downloads | Out-Null
$launcherMutex = New-Object System.Threading.Mutex($false, 'Local\HITEL_ScribdPC_Viewer')
$ownsMutex = $false
try {
    try { $ownsMutex = $launcherMutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
    if (-not $ownsMutex) { throw '이미 저장 프로그램이 실행 중입니다. 기존 창을 종료한 후 실행하십시오.' }
    $oldEngine = Join-Path $work 'download.py'
    $oldProcesses = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($oldEngine) })
    if ($oldProcesses.Count -gt 0) { throw '이전 버전 저장 프로그램이 실행 중입니다. 해당 프로그램을 중지한 뒤 실행하십시오.' }
    Write-Host '=== HITEL Scribd 화면 PDF 저장 ===' -ForegroundColor Cyan
    # PowerShell hosts that evaluate pasted text may not define PSScriptRoot.
    # Never pass an empty path to Join-Path. Accept only the pinned queue.
    $queue = $null
    $folders = @()
    if (-not [string]::IsNullOrWhiteSpace($PSScriptRoot)) { $folders += $PSScriptRoot }
    if (-not [string]::IsNullOrWhiteSpace($MyInvocation.MyCommand.Path)) {
        $folders += ([IO.Path]::GetDirectoryName($MyInvocation.MyCommand.Path))
    }
    $location = (Get-Location).ProviderPath
    if (-not [string]::IsNullOrWhiteSpace($location)) { $folders += $location }
    $folders += $work
    foreach ($folder in ($folders | Select-Object -Unique)) {
        if ([string]::IsNullOrWhiteSpace($folder)) { continue }
        $candidate = Join-Path $folder 'download_queue.csv'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            if ((Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash.ToLowerInvariant() -eq '07533a58ab96ab4e31cc53f7d6ad9d4a83f3c390e99c0a399b0cfaa7aa00b6f6') {
                $queue = $candidate; break
            }
        }
    }
    if (-not $queue) {
        Write-Host '목록 파일 위치를 자동으로 찾지 못했습니다. 파일 선택 창에서 압축을 푼 download_queue.csv를 선택하십시오.' -ForegroundColor Yellow
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'HITEL 다운로드 목록 선택'
        $dialog.Filter = 'Download queue (download_queue.csv)|download_queue.csv|CSV (*.csv)|*.csv'
        $dialog.CheckFileExists = $true
        $dialog.Multiselect = $false
        $dialog.InitialDirectory = [Environment]::GetFolderPath('Desktop')
        try {
            if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $queue = $dialog.FileName }
        } finally { $dialog.Dispose() }
        if ([string]::IsNullOrWhiteSpace($queue)) { throw '목록 선택이 취소되었습니다. ZIP 압축 해제 후 다시 실행하십시오.' }
    }
    Write-Host "목록 파일: $queue"
    $hash = (Get-FileHash -LiteralPath $queue -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne '07533a58ab96ab4e31cc53f7d6ad9d4a83f3c390e99c0a399b0cfaa7aa00b6f6') { throw '목록 파일 검증 실패. 원본 ZIP을 다시 압축 해제하십시오.' }
    $cachedQueue = Join-Path $work 'download_queue.csv'
    if ([IO.Path]::GetFullPath($queue) -ne [IO.Path]::GetFullPath($cachedQueue)) { Copy-Item -LiteralPath $queue -Destination $cachedQueue -Force }
    $queue = $cachedQueue
    Write-Host '[1/4] 목록 확인: 7,210건 (대상 1,725 / 판본검토 5,485)'
    $py = $null
    $pyArgs = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -c "import sys; print(sys.version)" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = 'py'; $pyArgs = @('-3') }
    }
    if (-not $py -and (Get-Command python -ErrorAction SilentlyContinue)) {
        & python -c "import sys; print(sys.version)" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = 'python' }
    }
    if (-not $py) {
        Write-Host 'Python이 설치되어 있지 않습니다. Python 공식 설치 화면을 열겠습니다.'
        Start-Process 'https://www.python.org/downloads/windows/'
        Read-Host 'Python을 설치하신 후 Enter를 누르십시오. 설치 시 Add Python to PATH를 선택하십시오'
        $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
        if (Get-Command py -ErrorAction SilentlyContinue) { $py = 'py'; $pyArgs = @('-3') }
        elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = 'python' }
        else { throw 'Python이 아직 확인되지 않습니다. 설치 후 이 파일을 다시 실행하십시오.' }
    }
    Write-Progress -Activity 'HITEL 저장 준비' -Status 'Python 환경 확인' -PercentComplete 25
    Write-Host '[2/4] Python 실행 환경 확인 및 준비'
    $venv = Join-Path $work 'venv'
    $venvPy = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path $venvPy)) {
        & $py @pyArgs -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 환경 생성 실패' }
    }
    & $venvPy -c "import importlib.util,sys; from PIL import features; sys.exit(0 if all(importlib.util.find_spec(n) for n in ('playwright','img2pdf','pypdf','httpx')) and features.check('avif') else 1)"
    if ($LASTEXITCODE -ne 0) {
        & $venvPy -m pip install --disable-pip-version-check playwright==1.56.0 img2pdf==0.6.3 pypdf==6.21.4 Pillow==13.0.0 httpx==0.28.1
        if ($LASTEXITCODE -ne 0) { throw 'PDF 실행 환경 설치 실패' }
    }
    $helper = $null
    foreach ($folder in ($folders | Select-Object -Unique)) {
        $candidate = Join-Path $folder 'scribd_viewer_pdf.py'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $helper = $candidate; break }
    }
    if (-not $helper) { throw '같은 폴더에 scribd_viewer_pdf.py가 필요합니다. 새 ZIP을 모두 압축 해제하십시오.' }
    $cachedHelper = Join-Path $work 'scribd_viewer_pdf.py'
    if ([IO.Path]::GetFullPath($helper) -ne [IO.Path]::GetFullPath($cachedHelper)) {
        Copy-Item -LiteralPath $helper -Destination $cachedHelper -Force
    }
    Write-Progress -Activity 'HITEL 저장 준비' -Status 'Chrome 연결 확인' -PercentComplete 50
    Write-Host '[3/4] 이미 실행된 전용 Chrome에 연결합니다.'
    # Probe CDP via Python with proxies explicitly disabled. A GUI window alone
    # is not proof of a live DevTools endpoint.
    $probeFile = Join-Path $work 'cdp-probe.py'
    $probeSource = @'
import json,sys,urllib.request
from urllib.parse import urlparse
url=sys.argv[1]
try:
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url+"/json/version",timeout=2) as f:
        v=json.load(f)
    ws=urlparse(v.get("webSocketDebuggerUrl",""))
    if not v.get("Browser","").startswith("Chrome/") or ws.scheme!="ws" or ws.hostname not in ("localhost","127.0.0.1","::1") or ws.port!=urlparse(url).port:
        raise ValueError("Invalid local Chrome CDP response")
    print("CDP_READY "+url,flush=True)
except Exception as exc:
    print(type(exc).__name__+": "+str(exc),flush=True)
    sys.exit(1)
'@
    [IO.File]::WriteAllText($probeFile,$probeSource,(New-Object System.Text.UTF8Encoding($false)))
    $env:NO_PROXY = 'localhost,127.0.0.1,::1'
    $env:no_proxy = $env:NO_PROXY
    function Test-HitelCdp([string]$url) {
        $script:lastProbe = (& $venvPy $probeFile $url | Out-String).Trim()
        return ($LASTEXITCODE -eq 0)
    }
    function Get-HitelChrome([string]$dir) {
        @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
          Where-Object { $_.CommandLine -and $_.CommandLine.Contains($dir) -and $_.CommandLine -notmatch '--type=' })
    }
    $cdp = $null
    $lastProbe = ''
    $profiles = @($profile,(Join-Path $root 'ScribdCDPProfile-v3'))
    # User-started Chrome on the agreed local port; retain original fallback.
    if (Test-HitelCdp 'http://127.0.0.1:14055') {
        $cdp = 'http://127.0.0.1:14055'
        $profiles = @()
    }
    foreach ($dir in $profiles) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $owners = @(Get-HitelChrome $dir)
        # Reuse an existing HITEL session only after checking its ownership.
        if (@($owners | Where-Object {$_.CommandLine -match '--remote-debugging-port=9222(?:\s|$)'}).Count -gt 0) {
            if (Test-HitelCdp 'http://127.0.0.1:9222') { $cdp='http://127.0.0.1:9222'; break }
        }
        $activePort = Join-Path $dir 'DevToolsActivePort'
        if ($owners.Count -gt 0) {
            if ((Test-Path $activePort) -and @($owners | Where-Object {$_.CommandLine -match '--remote-debugging-port=0(?:\s|$)'}).Count -gt 0) {
                $portLine = Get-Content -LiteralPath $activePort -TotalCount 1
                if ($portLine -match '^\d+$' -and [int]$portLine -ge 1024 -and [int]$portLine -le 65535) {
                    $candidate = "http://127.0.0.1:$portLine"
                    if (Test-HitelCdp $candidate) { $cdp=$candidate; break }
                }
            }
            Write-Host "기존 HITEL Chrome이 연결 불가능한 상태입니다. 다른 전용 프로필을 확인합니다: $dir" -ForegroundColor Yellow
            continue
        }
        # Attach-only: never launch, close or modify a Chrome process here.
    }
    if (-not $cdp) {
        Write-Host "Chrome 진단 로그: $(Join-Path $work 'chrome-start.log')" -ForegroundColor Yellow
        Write-Host "마지막 연결 결과: $lastProbe"
        throw '1_Chrome_Start.ps1을 먼저 실행하고 Scribd에 로그인한 후 이 파일을 다시 실행하십시오.'
    }
    Write-Host "Chrome 연결 성공: $cdp" -ForegroundColor Green
    if ($env:HITEL_CDP_SELFTEST -eq '1') {
        Write-Host 'WINDOWS_REAL_CHROME_CDP_SELFTEST_OK'
        return
    }
    Write-Host ''
    Write-Host '열어 둔 HITEL Chrome에서 Scribd 로그인이 완료되었는지 확인하십시오.' -ForegroundColor Yellow
    Write-Host '문서 화면을 순서대로 수집하여 기존 폴더에 PDF로 저장합니다.'
    Write-Progress -Activity 'HITEL 저장 준비' -Completed
    Read-Host '문서 화면을 볼 수 있는 상태이면 Enter를 누르십시오'
    $engine = Join-Path $work 'download.py'
    $source = @'
print("저장 프로그램 시작 · Python 모듈 로딩",flush=True)
import faulthandler
faulthandler.dump_traceback_later(45)
import asyncio,csv,json,re,sys,os,time
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
from scribd_viewer_pdf import EventEngine, SingleInstance, TabSafetyError, run_interruptible

queue, dest, work = map(Path, sys.argv[1:4])
cdp = sys.argv[4]
u=urlparse(cdp)
if u.scheme!="http" or u.hostname!="127.0.0.1" or not u.port:raise ValueError("Local CDP required")
dest.mkdir(parents=True,exist_ok=True)
log=work/"download-results.jsonl"
async def visible(loc):
    try:return await loc.count()>0 and await loc.first.is_visible()
    except Exception:return False
def pdf(p):
    try:
        with p.open("rb") as f:return f.read(5)==b"%PDF-"
    except OSError:return False
def emit(obj):
    with log.open("a",encoding="utf-8") as f:
        f.write(json.dumps(obj,ensure_ascii=False)+"\n");f.flush()
    print(json.dumps(obj,ensure_ascii=False),flush=True)
def load():
    with queue.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.DictReader(f))
    seen=set()
    for r in rows:
        d=r["document_id"];u=urlparse(r["original_url"])
        if (not d.isdecimal() or d in seen or r["download_decision"] not in ("대상","판본검토")
            or u.scheme!="https" or u.netloc.lower() not in ("scribd.com","www.scribd.com")
            or not re.match(r"^/document/"+re.escape(d)+r"(?:/|$)",u.path)):
            raise ValueError("목록 검증 실패: "+d)
        seen.add(d)
    if len(rows)!=7210:raise ValueError("목록 건수 불일치")
    return rows
def document_progress(done, total):
    fraction = done / total if total else 1
    filled = int(fraction * 20)
    return f"[{'#' * filled}{'-' * (20 - filled)}] {fraction:.1%} ({done}/{total})"

def existing_pdf_candidates(folder, valid_ids):
    import threading
    scanned = 0
    stopped = threading.Event()

    def display():
        tick = 0
        while not stopped.is_set():
            offset = tick % 32
            pos = min(offset, 32 - offset)
            print(f"\r기존 파일 확인 [{' ' * pos}####{' ' * (16 - pos)}] {scanned}개 항목", end="", flush=True)
            tick += 1
            stopped.wait(0.25)

    def scan_names():
        nonlocal scanned
        # Index names without opening thousands of files before the first document.
        candidates = {}
        for index, path in enumerate(folder.rglob("*"), 1):
            scanned = index
            if path.suffix.lower() in (".part", ".crdownload", ".tmp"):
                continue
            for name in [path.name, *reversed(path.relative_to(folder).parts[:-1])]:
                suffix = re.search(r"[_-](\d+)(?:\s*\(\d+\))*\.pdf$", name, re.I)
                prefix = re.match(r"^(\d+)(?:[_ .-]|$)", name)
                match = next((m for m in (suffix, prefix) if m and m.group(1) in valid_ids), None)
                if match:
                    if path.is_file():
                        candidates.setdefault(match.group(1), []).append(path)
                    break
        return candidates

    indicator = threading.Thread(target=display, daemon=True)
    indicator.start()
    try:
        result = scan_names()
    finally:
        stopped.set()
        indicator.join()
        print(flush=True)
    print(f"기존 파일 확인 완료 | {scanned}개 항목", flush=True)
    return result

def has_existing_pdf(paths):
    return any(pdf(path) for path in paths)

async def run_worker_pool(pending, worker, limit=3):
    # One consumer per slot; after its current item finishes, immediately
    # take the next unassigned item. No batch barrier.
    items=iter(enumerate(pending,1))
    async def slot():
        for index,row in items:
            await worker(row,index)
    tasks=[asyncio.create_task(slot()) for _ in range(min(limit,len(pending)))]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)

def confirmed_deleted_ids():
    latest={}
    if log.exists():
        with log.open(encoding="utf-8",errors="replace") as f:
            for line in f:
                try:
                    r=json.loads(line)
                    latest[str(r["document_id"])]=r
                except (ValueError,KeyError,TypeError):continue
    return {d for d,r in latest.items() if r.get("status")=="document_deleted" and r.get("error")=="DOCUMENT_DELETED: visible deletion notice"}

async def main():
    print("저장 프로그램 단일 실행 확인", flush=True)
    with SingleInstance(work):
        print("문서 목록 검증 중", flush=True)
        rows=load()
        print(f"기존 파일 이름 확인 중 | {dest}", flush=True)
        candidates=existing_pdf_candidates(dest,{r["document_id"] for r in rows})
        print("삭제 문서 기록 확인 중", flush=True)
        deleted=confirmed_deleted_ids()
        pending=[r for r in rows if r["document_id"] not in deleted]
        # Start the first missing documents immediately, then continue in CSV order.
        first=[r for r in pending if r["document_id"] not in candidates][:3]
        first_ids={r["document_id"] for r in first}
        pending=first+[r for r in pending if r["document_id"] not in first_ids]
        print(f"전체 {len(rows)}건 / 기존 파일 후보 {len(candidates)}건 / 삭제 제외 {len(rows)-len(pending)}건",flush=True)
        faulthandler.cancel_dump_traceback_later()
        print("V8 이벤트 저장: 전체 탭 한도 3개(기존 탭 포함), 이미지 수신 최대 2개, PDF 생성 최대 1개",flush=True)
        print("전체 문서", document_progress(0,len(pending)),flush=True)
        if not pending:return
        async with async_playwright() as p:
            browser=await p.chromium.connect_over_cdp(cdp,timeout=15000)
            if not browser.contexts:raise RuntimeError("Chrome 로그인 창을 확인하십시오.")
            engine=EventEngine(browser.contexts[0],work)
            ok=fail=deleted_now=0
            try:
                slots=await engine.start()
                existing_count=0
                async def worker(r,index):
                    nonlocal ok,fail,deleted_now,existing_count
                    paths=candidates.get(r["document_id"])
                    if paths and await asyncio.to_thread(has_existing_pdf,paths):
                        existing_count+=1
                        if existing_count % 100 == 0 or existing_count+ok+fail+deleted_now == len(pending):
                            print(f"전체 문서 {document_progress(existing_count+ok+fail+deleted_now,len(pending))} | 기존 PDF 확인 {existing_count}건",flush=True)
                        return
                    started=time.monotonic()
                    print(f"시작 {index}/{len(pending)} | 문서 {r['document_id']}",flush=True)
                    detail=await engine.save(r,dest)
                    saved=(detail.get("status")=="pdf_saved_on_pc"
                           and detail.get("pdf_signature_valid") is True
                           and detail.get("expected_pages",0)>0
                           and detail.get("captured_pages")==detail.get("expected_pages")
                           and detail.get("pdf_pages")==detail.get("expected_pdf_pages"))
                    if detail.get("status")=="document_deleted":deleted_now+=1
                    elif saved:ok+=1
                    else:fail+=1
                    emit({**detail,"document_id":r["document_id"],"decision":r["download_decision"],"success":ok,"failed":fail,"skipped_deleted_count":deleted_now,"duration_seconds":round(time.monotonic()-started,2)})
                    print(f"전체 문서 {document_progress(existing_count+ok+fail+deleted_now,len(pending))} | 저장 {ok} | 삭제 제외 {deleted_now} | 미완료 {fail}",flush=True)
                await run_worker_pool(pending,worker,limit=slots)
            finally:
                await engine.close()
            print(f"이번 실행 완료: 저장 {ok}건, 삭제 제외 {deleted_now}건, 미완료 {fail}건.",flush=True)
if __name__=="__main__":
    run_interruptible(main)
'@
    [IO.File]::WriteAllText($engine,$source,(New-Object System.Text.UTF8Encoding($false)))
    Write-Host '[4/4] 화면 PDF 저장 실행' -ForegroundColor Green
    & $venvPy $engine $queue $downloads $work $cdp
    if ($LASTEXITCODE -ne 0) { throw "다운로드 프로그램 종료 코드 $LASTEXITCODE" }
} catch {
    Write-Host ("오류: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host ("오류 위치: " + $_.InvocationInfo.PositionMessage) -ForegroundColor Yellow
    Write-Host ("오류 코드: " + $_.FullyQualifiedErrorId) -ForegroundColor Yellow
    if ($env:HITEL_CDP_SELFTEST -eq '1') { throw }
} finally {
    Write-Progress -Activity 'HITEL 저장 준비' -Completed
    if ($ownsMutex) { $launcherMutex.ReleaseMutex() }
    $launcherMutex.Dispose()
    Write-Host "PDF 저장 폴더: $downloads"
    Write-Host "실행 기록: $work\download-results.jsonl"
    if ($env:HITEL_CDP_SELFTEST -ne '1') { Read-Host '종료하려면 Enter를 누르십시오' }
}

