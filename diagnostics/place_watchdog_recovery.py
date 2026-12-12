"""Place-only recovery; never reset another service or clear a stop marker."""
import datetime as dt, fcntl, json, os, pathlib, signal, sqlite3, subprocess, time, urllib.request, re, hashlib
ROOT=pathlib.Path.home()/'HITEL-NaverPlace-9999'
OUT=ROOT/'monitor-v1'
DATA=ROOT/'database-v1'
PY=pathlib.Path.home()/'HITEL-NaverPlace-mac/.venv/bin/python'
SOURCE=ROOT/'source-v13-windows-exact-original-20261212'
STATE=OUT/'recovery-state.json'
SKIP=OUT/'recovery-skip-scopes.json'
LOG=OUT/'recovery-events.jsonl'
RESTART_REQUEST=OUT/'planned-restart.json'
FAILURES={'STALLED','COLLECTOR_EXITED','STREAM_ERROR','STREAM_NOT_RUNNING'}
def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def read(p,default):
    try:return json.loads(p.read_text())
    except FileNotFoundError:return default
def atomic(p,v):
    temp=p.with_suffix('.tmp')
    temp.write_text(json.dumps(v,ensure_ascii=False));os.chmod(temp,0o600);os.replace(temp,p)
def record(event,**kw):
    with LOG.open('a') as f:f.write(json.dumps({'time':utc(),'event':event,**kw},ensure_ascii=False)+'\n')
def stop_marker():
    return (DATA/'site-probe-stop.json').exists()
def table():
    out=subprocess.check_output(['ps','-ww','-axo','pid=,ppid=,lstart=,command='],text=True,env={**os.environ,'LC_ALL':'C'})
    a={}
    for line in out.splitlines():
        m=re.fullmatch(r'\s*(\d+)\s+(\d+)\s+(.+?\d{2}:\d{2}:\d{2}\s+\d{4})\s+(.*)',line)
        if m:a[int(m[1])]=(int(m[2]),m[3],m[4])
    return a
def same(pid,identity):
    found=table().get(pid)
    return found is not None and found[1:]==identity[1:]
def cwd(pid):
    q=subprocess.run(['/usr/sbin/lsof','-a','-p',str(pid),'-d','cwd','-Fn'],capture_output=True,text=True,timeout=8)
    return next((x[1:] for x in q.stdout.splitlines() if x.startswith('n')),None)
def collector_owned(pid,t):
    if pid not in t:return False
    q=subprocess.run(['ps','-p',str(pid),'-o','comm='],capture_output=True,text=True,timeout=3)
    return q.returncode==0 and 'python' in q.stdout.lower() and cwd(pid)==str(SOURCE)
def chrome_owned(pid,t):
    if pid not in t:return False
    cmd=t[pid][2]
    return '/Google Chrome.app/Contents/MacOS/Google Chrome ' in cmd and '--remote-debugging-port=9999' in cmd and '--user-data-dir='+str(ROOT/'chrome-profile') in cmd
def terminate_tree(pid,t):
    descendants={pid}
    while True:
        new={p for p,x in t.items() if x[0] in descendants}-descendants
        if not new:break
        descendants|=new
    # Verify process birth time and command before every signal; never target an unrelated/reused PID.
    for sig in (signal.SIGTERM,signal.SIGKILL):
        for p in sorted(descendants-{pid})+[pid]:
            if same(p,t[p]):
                try:os.kill(p,sig)
                except ProcessLookupError:pass
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if not any(same(p,t[p]) for p in descendants):return
            time.sleep(.3)
    if any(same(p,t[p]) for p in descendants):raise RuntimeError('OWNED_PROCESS_STILL_ALIVE')
def pid_listening():
    p=subprocess.run(['/usr/sbin/lsof','-nP','-t','-iTCP:9999','-sTCP:LISTEN'],text=True,capture_output=True,timeout=8)
    return {int(x) for x in p.stdout.splitlines() if x.isdigit()}
def wait_lock():
    with (DATA/'place-db-writer.lock').open('a+b') as f:
        deadline=time.monotonic()+20
        while True:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise RuntimeError('PLACE_WRITER_LOCK_BUSY')
                time.sleep(.5)
        fcntl.flock(f,fcntl.LOCK_UN)
def backup():
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    for src in (DATA/'place-research-v1.sqlite3',ROOT/'detail-stream-v1/place-detail-stream.sqlite3'):
        if src.exists():
            dest=src.with_name(src.stem+'-recovery-'+stamp+src.suffix)
            with sqlite3.connect(src.as_uri()+'?mode=ro',uri=True,timeout=5) as c,sqlite3.connect(dest) as d:
                c.backup(d,pages=500,sleep=.025)
                if d.execute('pragma quick_check').fetchone()[0]!='ok':raise RuntimeError('RECOVERY_BACKUP_INVALID')
            record('DB_BACKUP_VERIFIED',file=dest.name)
def reset_browser():
    if stop_marker():raise RuntimeError('ACCESS_STOP')
    t=table();pids=pid_listening()
    if pids and not all(chrome_owned(p,t) for p in pids):raise RuntimeError('PORT_9999_OWNER_UNVERIFIED')
    for p in pids:terminate_tree(p,t)
    if pid_listening():raise RuntimeError('PORT_9999_STILL_BUSY')
    if stop_marker():raise RuntimeError('ACCESS_STOP')
    subprocess.run(['/bin/bash',str(ROOT/'start-chrome.sh')],check=True,timeout=20)
    for _ in range(40):
        try:
            with urllib.request.urlopen('http://127.0.0.1:9999/json/version',timeout=2) as r:json.load(r)
            t=table()
            if pid_listening() and all(chrome_owned(p,t) for p in pid_listening()):break
        except (OSError,ValueError):pass
        time.sleep(.5)
    else:raise RuntimeError('BROWSER_START_TIMEOUT')
    # Initialize the original map portal through its normal public UI.
    if stop_marker():raise RuntimeError('ACCESS_STOP')
    from playwright.sync_api import sync_playwright
    from urllib.parse import urlsplit
    with sync_playwright() as pw:
        b=pw.chromium.connect_over_cdp('http://127.0.0.1:9999',timeout=15000)
        ctx=b.contexts[0]
        pages=[p for p in ctx.pages if urlsplit(p.url).hostname=='map.naver.com']
        if len(pages)>1:raise RuntimeError('AMBIGUOUS_PORTAL_TABS')
        page=pages[0] if pages else next((p for p in ctx.pages if p.url=='about:blank'),None)
        if page is None:page=ctx.new_page()
        page.goto('https://map.naver.com/p/',wait_until='domcontentloaded',timeout=60000)
        if urlsplit(page.url).hostname!='map.naver.com':raise RuntimeError('PORTAL_NOT_READY')
    record('BROWSER_9999_INITIALIZED')
def launch():
    if stop_marker():raise RuntimeError('ACCESS_STOP')
    wait_lock()
    with (OUT/'recovery-collector.log').open('ab') as output:
        p=subprocess.Popen([str(PY),'-u',str(OUT/'place_recovery_launcher.py')],cwd=str(SOURCE),stdout=output,stderr=subprocess.STDOUT,start_new_session=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
    record('COLLECTOR_LAUNCHED',pid=p.pid)
    return p.pid
def defer_scope(data):
    skipped=set(read(SKIP,[]))
    for task in data.get('current',[]):
        if task.get('task_id'):
            skipped.add(task['task_id']);record('SCOPE_DEFERRED',task=task['task_id'])
    atomic(SKIP,sorted(skipped))
    with sqlite3.connect((DATA/'place-research-v1.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=5) as c:
        eligible=any(k not in skipped for (k,) in c.execute("select task_id from collection_task where state in ('PENDING','PARTIAL','RUNNING')"))
    return eligible
def recover(data):
    # A one-shot operator-authorized reload is fenced by the exact old PID and installed module hash.
    request=read(RESTART_REQUEST,{})
    planned=bool(request)
    if data.get('health')=='RUNNING' and not planned:
        old=read(STATE,{})
        if old.get('phase')=='COLLECTOR_LAUNCHED' and old.get('new_pid')==(data.get('detail_stream') or {}).get('pid'):
            old.update(phase='RECOVERED',verified_at=utc());atomic(STATE,old);record('RECOVERED',pid=old['new_pid'])
        return
    if (not planned and data.get('health') not in FAILURES) or data.get('access_stop') or stop_marker():return
    with (OUT/'recovery.lock').open('a+b') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        old=read(STATE,{})
        now=time.time()
        if not planned and now-old.get('attempt_unix',0)<180:return
        v=data.get('detail_stream') or {}
        pid=v.get('pid')
        # Re-evaluate newest stream status immediately before acting.
        current=read(ROOT/'detail-stream-v1/status.json',{})
        if current.get('pid')!=pid or current.get('time')!=v.get('last_event_time'):return
        if stop_marker():return
        if planned:
            actual=hashlib.sha256((OUT/'place_detail_stream.py').read_bytes()).hexdigest()
            if request.get('pid')!=pid or request.get('module_sha256')!=actual:
                record('PLANNED_RESTART_STALE',requested_pid=request.get('pid'),actual_pid=pid)
                RESTART_REQUEST.unlink(missing_ok=True);return
            if (current.get('counts') or {}).get('BASE_COLLECTION_ENABLED'):
                RESTART_REQUEST.unlink(missing_ok=True);record('PLANNED_RESTART_ALREADY_ACTIVE',pid=pid);return
        t=table()
        pending=old.get('new_pid') if old.get('phase')=='COLLECTOR_LAUNCHED' else None
        if pending and pending!=pid and pending in t:
            if not collector_owned(pending,t):
                record('RECOVERY_REFUSED',reason='PREVIOUS_LAUNCH_IDENTITY_UNVERIFIED',pid=pending);return
            if stop_marker():return
            terminate_tree(pending,t);t=table()
        if pid is None:
            record('RECOVERY_REFUSED',reason='STREAM_PID_UNKNOWN');return
        if pid in t and not collector_owned(pid,t):
            record('RECOVERY_REFUSED',reason='COLLECTOR_IDENTITY_UNVERIFIED',pid=pid);return
        reason='OPERATOR_BASE_MODULE_ACTIVATION' if planned else data['health']
        state={'attempt_unix':now,'time':utc(),'phase':'RECOVERY_STARTED','old_pid':pid,'reason':reason}
        atomic(STATE,state);record('RECOVERY_STARTED',old_pid=pid,reason=reason)
        if planned:RESTART_REQUEST.unlink(missing_ok=True)
        try:
            if not planned and not defer_scope(data):
                state.update(phase='NO_ELIGIBLE_SCOPE');atomic(STATE,state);record('NO_ELIGIBLE_SCOPE');return
            if stop_marker():raise RuntimeError('ACCESS_STOP')
            if pid in t:terminate_tree(pid,t)
            wait_lock();backup()
            reset_browser()
            newpid=launch()
            state.update(phase='COLLECTOR_LAUNCHED',new_pid=newpid);atomic(STATE,state)
        except Exception as exc:
            state.update(phase='RECOVERY_FAILED',error=type(exc).__name__+':'+str(exc)[:250]);atomic(STATE,state);record('RECOVERY_FAILED',error=state['error'])
