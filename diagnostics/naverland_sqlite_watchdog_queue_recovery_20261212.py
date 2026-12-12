import json,sqlite3,datetime,os,time
from pathlib import Path
d=Path.home()/'HITEL-NaverLand'/'database-v1'
db=d/'naverland-research-v1.sqlite3'
status=d/'sqlite-progress-watchdog.json'
events=d/'sqlite-progress-watchdog-events.jsonl'
prev=None
def utc():return datetime.datetime.now(datetime.timezone.utc)

import subprocess,socket,signal,sys,shutil
DOMAIN='gui/'+str(os.getuid())
COLLECTOR='com.hitel.naverland.sqlite-collector'
PROFILE=Path.home()/'Library/Application Support/HITEL-NaverLand-Chrome'
RECOVERY=d/'sqlite-watchdog-recovery.json'
RECOVERY_EVENTS=d/'sqlite-watchdog-recovery-events.jsonl'
STOP=d/'collector-stop.json'
def read_json(p):
    try:return json.loads(p.read_text())
    except (OSError,ValueError):return {}
def write_json(p,obj):
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False));os.chmod(tmp,0o600);tmp.replace(p)
def command(*args,timeout=20):
    return subprocess.run(args,capture_output=True,text=True,timeout=timeout)
def service_state():
    q=command('launchctl','print',DOMAIN+'/'+COLLECTOR)
    return 'running' if 'state = running' in q.stdout else 'stopped' if q.returncode==0 else 'unloaded'
def cdp_ready():
    try:
        with socket.create_connection(('127.0.0.1',9777),timeout=2):return True
    except OSError:return False
def owned_chrome_pids():
    rows=command('ps','-axo','pid=,command=').stdout.splitlines()
    return [int(x.strip().split(None,1)[0]) for x in rows if 'Google Chrome.app/Contents/MacOS/Google Chrome' in x and '--user-data-dir='+str(PROFILE) in x and 'ps -axo' not in x]
def recovery_decision(stop,worker_state,svc,age,pending,running,unchanged,cooldown):
    if stop or worker_state in ('BLOCKED','STOPPED'):return 'STOP_PRESERVED'
    if not pending and not running:return 'QUEUE_DRAINED'
    if cooldown:return 'COOLDOWN'
    if svc!='running':return 'LOCAL_PROCESS_STOPPED'
    if age>180:return 'LOCAL_HEARTBEAT_STALE'
    if running and unchanged>600:return 'LOCAL_PROGRESS_STALE'
    return 'HEALTHY'
def persist_interruption(c,task,reason,when):
    if not task:return False
    row=c.execute("SELECT status FROM capture_task WHERE task_id=?",(task,)).fetchone()
    if not row or row[0]!='RUNNING':return False
    c.execute("UPDATE capture_task SET status='PARTIAL',last_error=?,updated_at=? WHERE task_id=? AND status='RUNNING'",(reason,when,task))
    c.execute("UPDATE capture_attempt SET result='PARTIAL',error_code=?,error_message=?,finished_at=? WHERE task_id=? AND result='RUNNING'",(reason,reason,when,task))
    c.execute("UPDATE collection_snapshot SET error=?,finished_at=? WHERE task_id=? AND finished_at IS NULL",(reason,when,task))
    return True
def stop_owned_chrome():
    for pid in owned_chrome_pids():
        try:os.kill(pid,signal.SIGTERM)
        except ProcessLookupError:pass
    for i in range(15):
        if not owned_chrome_pids():return
        time.sleep(1)
    raise RuntimeError('DEDICATED_CHROME_DID_NOT_EXIT')
def log_recovery(event,**kw):
    with RECOVERY_EVENTS.open('a') as f:f.write(json.dumps(dict(time=utc().isoformat(),event=event,**kw),ensure_ascii=False)+'\n')
def reset_local(reason):
    if STOP.exists():return {'result':'STOP_PRESERVED'}
    if not (PROFILE/'Local State').is_file():return {'result':'ORIGINAL_PROFILE_MISSING'}
    if shutil.disk_usage(d).free<1024**3:return {'result':'LOW_DISK'}
    current=read_json(d/'collector-heartbeat.json')
    if current.get('state') in ('BLOCKED','STOPPED'):return {'result':'STOP_PRESERVED'}
    # Shutdown only the named collector; do not allow its launchd restart to race the DB update.
    target=DOMAIN+'/'+COLLECTOR
    if service_state()!='unloaded':
        q=command('launchctl','bootout',target)
        if q.returncode!=0:return {'result':'COLLECTOR_BOOTOUT_FAILED'}
    if service_state()!='unloaded':return {'result':'COLLECTOR_NOT_STOPPED'}
    if STOP.exists():return {'result':'STOP_PRESERVED_AFTER_STOP'}
    reason_code='WATCHDOG_SKIP_'+reason
    with sqlite3.connect(db,timeout=30) as c:
        c.execute('PRAGMA busy_timeout=30000');c.execute('BEGIN IMMEDIATE')
        rows=c.execute("SELECT task_id FROM capture_task WHERE status='RUNNING'").fetchall()
        if len(rows)>1:raise RuntimeError('MULTIPLE_RUNNING_TASKS')
        skipped=rows[0][0] if rows else None
        if skipped:
            if STOP.exists():c.rollback();return {'result':'STOP_PRESERVED'}
            persist_interruption(c,skipped,reason_code,utc().isoformat())
        pending=c.execute("SELECT count(*) FROM capture_task WHERE status='PENDING' AND attempt_count<3").fetchone()[0]
        c.commit()
    log_recovery('FAILED_TASK_DEFERRED',task=skipped,reason=reason_code,next_pending=pending)
    if STOP.exists():return {'result':'STOP_PRESERVED','skipped':skipped}
    stop_owned_chrome()
    if not pending:return {'result':'QUEUE_WAITING_REFILL_AFTER_SKIP','skipped':skipped,'pending':pending}
    if cdp_ready():return {'result':'PORT_9777_OCCUPIED','skipped':skipped}
    if STOP.exists():return {'result':'STOP_PRESERVED','skipped':skipped}
    q=command('/usr/bin/open','-na','Google Chrome','--args','--remote-debugging-address=127.0.0.1','--remote-debugging-port=9777','--user-data-dir='+str(PROFILE),'--no-first-run','--no-default-browser-check','about:blank')
    if q.returncode!=0:return {'result':'CHROME_START_FAILED','skipped':skipped}
    for i in range(30):
        if cdp_ready() and owned_chrome_pids():break
        time.sleep(1)
    else:return {'result':'CHROME_NOT_READY','skipped':skipped}
    if STOP.exists():return {'result':'STOP_PRESERVED','skipped':skipped}
    plist=Path.home()/'Library/LaunchAgents'/(COLLECTOR+'.plist')
    q=command('launchctl','bootstrap',DOMAIN,str(plist))
    return {'result':'START_REQUESTED' if q.returncode==0 else 'BOOTSTRAP_FAILED','skipped':skipped,'pending':pending}

# Refill only when the original worker has stopped. Preserve every transition.
import re
RETRY_BATCH=24
RETRY_DELAY=3600
DENIAL=re.compile(r'BLOCK|CAPTCHA|ROBOTS|POLICY|FORBIDDEN|DENIED|UNAUTH|429|403|RATE.?LIMIT|ACCESS.?RESTRICT|LOGIN|SECURITY',re.I)
def logged_task_errors():
    errors={}
    p=d/'collector.stdout.log'
    if p.exists():
        with p.open(errors='replace') as f:
            for line in f:
                try:x=json.loads(line)
                except ValueError:continue
                if x.get('event') in ('TASK_SKIPPED','COMPLEX_TASK_SKIPPED') and x.get('task'):
                    errors[x['task']]=(x.get('time',''),x.get('reason',''))
    return errors
def queue_refill(c,now,stamp,logged,limit=RETRY_BATCH):
    c.execute("""CREATE TABLE IF NOT EXISTS watchdog_retry_history(
      id INTEGER PRIMARY KEY, kind TEXT NOT NULL, item_id TEXT NOT NULL,
      scope_id TEXT NOT NULL, prior_status TEXT NOT NULL, prior_attempt_count INTEGER NOT NULL,
      prior_error TEXT, log_reason TEXT, requeued_at REAL NOT NULL, requeued_iso TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS watchdog_retry_item ON watchdog_retry_history(kind,item_id,requeued_at)")
    ready=c.execute("SELECT count(*) FROM capture_task WHERE status='PENDING' AND attempt_count<3").fetchone()[0]
    running=c.execute("SELECT count(*) FROM capture_task WHERE status='RUNNING'").fetchone()[0]
    if ready or running:return dict(ready=ready,running=running,requeued=0,details=0)
    rows=c.execute("""SELECT t.task_id,t.region_code,t.category,t.status,t.attempt_count,t.last_error,t.updated_at,
      (SELECT max(h.requeued_at) FROM watchdog_retry_history h WHERE h.kind='scope' AND h.item_id=t.task_id) last_retry
      FROM capture_task t WHERE t.status IN ('PARTIAL','SKIPPED','FAILED','COMPLETED','PENDING')
      ORDER BY last_retry IS NOT NULL,last_retry,t.region_code,t.category""").fetchall()
    detail_scope={}
    for row in c.execute("""SELECT DISTINCT t.task_id,d.article_no,d.status,d.attempt_count,d.last_error,
        (SELECT max(h.requeued_at) FROM watchdog_retry_history h WHERE h.kind='detail' AND h.item_id=d.article_no)
       FROM capture_task t JOIN response r ON r.region_code=t.region_code AND r.category=t.category
       JOIN listing_observation o ON o.response_id=r.response_id JOIN detail_task d ON d.article_no=o.article_no
       WHERE d.status IN ('PENDING','SKIPPED','FAILED')"""):
        detail_scope.setdefault(row[0],[]).append(row[1:])
    # Start each new rotation with known list-producing scopes carrying unresolved details.
    rows.sort(key=lambda row:(row[7] is not None, not bool(detail_scope.get(row[0])),row[7] or 0,row[1],row[2]))
    selected=[];remaining=0;deferred=0;restricted=0;detail_count=0
    for task,region,category,st,attempt,last_error,updated,last_retry in rows:
        details=detail_scope.get(task,[])
        if st=='COMPLETED' and not details:continue
        remaining+=1
        log_time,log_reason=logged.get(task,('',''))
        # Old success is not evidence of a current error. For failed scopes, retain actual logged reason.
        if st=='COMPLETED':log_reason=''
        reason=' '.join(str(v or '') for v in (last_error,log_reason))
        if DENIAL.search(reason):restricted+=1;continue
        if last_retry is not None and now-last_retry<RETRY_DELAY:deferred+=1;continue
        if st=='COMPLETED' and not any(not DENIAL.search(str(err or '')) and (dt_last is None or now-dt_last>=RETRY_DELAY) for _,_,_,err,dt_last in details):deferred+=1;continue
        if len(selected)>=limit:continue
        c.execute("INSERT INTO watchdog_retry_history(kind,item_id,scope_id,prior_status,prior_attempt_count,prior_error,log_reason,requeued_at,requeued_iso) VALUES('scope',?,?,?,?,?,?,?,?)",(task,task,st,attempt,last_error,log_reason or None,now,stamp))
        c.execute("UPDATE capture_task SET status='PENDING',attempt_count=CASE WHEN attempt_count>=3 THEN 0 ELSE attempt_count END,updated_at=? WHERE task_id=?",(stamp,task))
        selected.append(task)
        for no,ds,da,err,dt_last in details:
            if DENIAL.search(str(err or '')) or (dt_last is not None and now-dt_last<RETRY_DELAY):continue
            if ds=='PENDING' and da<2:continue
            current=c.execute("SELECT status,attempt_count,last_error FROM detail_task WHERE article_no=?",(no,)).fetchone()
            if current!=(ds,da,err):continue
            c.execute("INSERT INTO watchdog_retry_history(kind,item_id,scope_id,prior_status,prior_attempt_count,prior_error,log_reason,requeued_at,requeued_iso) VALUES('detail',?,?,?,?,?,?,?,?)",(no,task,ds,da,err,None,now,stamp))
            c.execute("UPDATE detail_task SET status='PENDING',attempt_count=CASE WHEN attempt_count>=2 THEN 0 ELSE attempt_count END,updated_at=? WHERE article_no=?",(stamp,no))
            detail_count+=1
    return dict(ready=len(selected),running=0,requeued=len(selected),details=detail_count,remaining=remaining,deferred=deferred,restricted=restricted,selected=selected)
def refill_stopped_queue():
    if STOP.exists() or service_state()=='running':return {}
    if read_json(d/'collector-heartbeat.json').get('state') in ('STOPPED','BLOCKED'):return {}
    with sqlite3.connect(db,timeout=30) as c:
        c.execute('PRAGMA busy_timeout=30000');c.execute('BEGIN IMMEDIATE')
        result=queue_refill(c,time.time(),utc().isoformat(),logged_task_errors())
        if STOP.exists() or service_state()=='running':c.rollback();return {}
        c.commit()
    if result.get('requeued'):log_recovery('QUEUE_REARMED',**result)
    return result
def retry_selftest():
    c=sqlite3.connect(':memory:')
    c.executescript("""CREATE TABLE capture_task(task_id TEXT,region_code TEXT,category TEXT,status TEXT,attempt_count INTEGER,last_error TEXT,updated_at TEXT);
    CREATE TABLE response(region_code TEXT,category TEXT,response_id INTEGER);
    CREATE TABLE listing_observation(response_id INTEGER,article_no TEXT);
    CREATE TABLE detail_task(article_no TEXT,status TEXT,attempt_count INTEGER,last_error TEXT,updated_at TEXT);
    INSERT INTO capture_task VALUES('a','1','rooms','SKIPPED',3,NULL,NULL),('b','2','rooms','FAILED',1,'HTTP 403',NULL),('c','3','rooms','COMPLETED',1,NULL,NULL);
    INSERT INTO response VALUES('1','rooms',1),('3','rooms',2);
    INSERT INTO listing_observation VALUES(1,'x'),(2,'y');
    INSERT INTO detail_task VALUES('x','SKIPPED',2,NULL,NULL),('y','PENDING',0,NULL,NULL);""")
    r=queue_refill(c,10000,'test',{'a':('','TimeoutError')},1)
    assert r['selected']==['a'] and r['details']==1 and r['restricted']==1
    assert c.execute("SELECT status,attempt_count FROM capture_task WHERE task_id='a'").fetchone()==('PENDING',0)
    assert c.execute("SELECT status,attempt_count FROM detail_task WHERE article_no='x'").fetchone()==('PENDING',0)
    assert c.execute("SELECT log_reason,prior_attempt_count FROM watchdog_retry_history WHERE kind='scope'").fetchone()==('TimeoutError',3)
    c.execute("UPDATE capture_task SET status='SKIPPED' WHERE task_id='a'")
    r=queue_refill(c,10001,'test2',{},1)
    assert r['selected']==['c'] and r['restricted']==1 and r['deferred']==1
    print('WATCHDOG_QUEUE_REFILL_SELFTEST_OK')

def recent_transport_faults(now,last_attempt):
    # Scope transitions themselves do not demonstrate collection progress.
    path=d/'collector.stdout.log'
    streak=[]
    try:
        with path.open('rb') as f:
            f.seek(max(0,path.stat().st_size-262144))
            lines=f.read().decode(errors='replace').splitlines()
        for line in lines:
            try:
                obj=json.loads(line)
                ts=datetime.datetime.fromisoformat(obj['time']).timestamp()
            except (ValueError,KeyError,TypeError):continue
            if ts<max(now-600,last_attempt):continue
            event=obj.get('event','')
            if event in ('SQL_LIST_COMMITTED','SQL_DETAIL_COMMITTED','COMPLEX_INVENTORY_COMMITTED'):
                streak=[];continue
            if event in ('TASK_SKIPPED','COMPLEX_TASK_SKIPPED'):
                reason=str(obj.get('reason',''))
                if DENIAL.search(reason):return []
                if reason in ('TimeoutError','TargetClosedError','NO_LIST_RESPONSE_WITHIN_WAIT','CATEGORY_CONTROL_NOT_UNIQUE','OPTIONAL_OVERLAY_CLOSE_NOT_IDENTIFIED','Error'):
                    streak.append({'task':obj.get('task'),'reason':reason,'time':obj['time']})
    except OSError:pass
    return streak[-20:]

def recover_if_needed(h,counts,age,stop):
    old=read_json(RECOVERY);now=time.time()
    sig=[h.get('task'),counts.get('last_sql_commit'),counts.get('task_status')]
    since=old.get('stable_since',now) if old.get('signature')==sig else now
    tasks=counts.get('task_status',{})
    svc=service_state()
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=10) as c:
        pending=c.execute("SELECT count(*) FROM capture_task WHERE status='PENDING' AND attempt_count<3").fetchone()[0]
    running=tasks.get('RUNNING',0)
    refill={}
    if not stop and h.get('state') not in ('BLOCKED','STOPPED') and svc!='running' and not pending and not running:
        refill=refill_stopped_queue()
        pending=refill.get('ready',pending)
    decision=recovery_decision(stop,h.get('state'),svc,age,pending,running,now-since,now-float(old.get('last_attempt',0))<300)
    if decision=='QUEUE_DRAINED' and (refill.get('remaining',0) or (svc=='running' and (tasks.get('PARTIAL',0) or tasks.get('FAILED',0) or tasks.get('SKIPPED',0)))):
        decision='QUEUE_WAITING_RETRY'

    faults=recent_transport_faults(now,float(old.get('last_attempt',0))) if not stop and h.get('state') not in ('BLOCKED','STOPPED') else []
    if decision=='HEALTHY' and svc=='running' and len(faults)>=5:
        decision='LOCAL_REPEATED_TRANSPORT_FAILURE'
    obj=dict(time=utc().isoformat(),fault_streak=faults,signature=sig,stable_since=since,decision=decision,service=svc,last_attempt=old.get('last_attempt',0),last_result=old.get('last_result'),queue_refill=refill,eligible_pending=pending)
    if decision.startswith('LOCAL_'):
        obj['last_attempt']=now;write_json(RECOVERY,obj)
        try:obj['last_result']=reset_local(decision)
        except Exception as e:obj['last_result']={'result':'RECOVERY_ERROR','error':type(e).__name__,'message':str(e)[:500]}
        log_recovery('RECOVERY_RESULT',reason=decision,**obj['last_result'])
    write_json(RECOVERY,obj)
    return {k:v for k,v in obj.items() if k not in ('signature','stable_since')}
def selftest():
    assert recovery_decision(False,'RUNNING','running',5,5,1,5,False)=='HEALTHY'
    assert recovery_decision(False,'RUNNING','running',200,5,1,5,False)=='LOCAL_HEARTBEAT_STALE'
    assert recovery_decision(False,'RUNNING','running',15,5,1,601,False)=='LOCAL_PROGRESS_STALE'
    assert recovery_decision(False,'QUEUE_PASS_FINISHED','stopped',1000,0,0,1000,False)=='QUEUE_DRAINED'
    assert recovery_decision(True,'RUNNING','stopped',1000,5,1,1000,False)=='STOP_PRESERVED'
    assert recovery_decision(False,'BLOCKED','stopped',1000,5,1,1000,False)=='STOP_PRESERVED'
    assert recovery_decision(False,'RUNNING','stopped',1000,5,1,1000,True)=='COOLDOWN'
    c=sqlite3.connect(':memory:')
    c.executescript("CREATE TABLE capture_task(task_id TEXT,status TEXT,last_error TEXT,updated_at TEXT);CREATE TABLE capture_attempt(task_id TEXT,result TEXT,error_code TEXT,error_message TEXT,finished_at TEXT);CREATE TABLE collection_snapshot(task_id TEXT,error TEXT,finished_at TEXT);INSERT INTO capture_task VALUES('failed-current','RUNNING',NULL,NULL),('next','PENDING',NULL,NULL);INSERT INTO capture_attempt VALUES('failed-current','RUNNING',NULL,NULL,NULL);INSERT INTO collection_snapshot VALUES('failed-current',NULL,NULL);")
    assert persist_interruption(c,'failed-current','WATCHDOG_SKIP_TEST','t')
    assert c.execute("SELECT task_id,status,last_error FROM capture_task ORDER BY task_id").fetchall()==[('failed-current','PARTIAL','WATCHDOG_SKIP_TEST'),('next','PENDING',None)]
    assert c.execute("SELECT result,error_code FROM capture_attempt").fetchone()==('PARTIAL','WATCHDOG_SKIP_TEST')
    assert not persist_interruption(c,'next','WRONG','t')
    print('WATCHDOG_RECOVERY_SELFTEST_OK')
if '--selftest' in sys.argv:selftest();retry_selftest();sys.exit(0)

while True:
    try:
        with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=10) as c:
            counts={'articles':c.execute('select count(*) from article').fetchone()[0],'list_rows':c.execute('select count(*) from listing_observation').fetchone()[0],'details':c.execute('select count(*) from detail_observation').fetchone()[0],'live_pages':c.execute("select count(*) from response r join source_file s using(source_id) where s.source_kind='live_sqlite_payload' and page_no is not null").fetchone()[0],'task_status':dict(c.execute('select status,count(*) from capture_task group by status')),'detail_status':dict(c.execute('select status,count(*) from detail_task group by status')),'last_sql_commit':c.execute("select max(r.captured_at) from response r join source_file s using(source_id) where s.source_kind='live_sqlite_payload'").fetchone()[0]}
            names={r[0] for r in c.execute("select name from sqlite_master where type='table'")}
            if 'complex_inventory' in names:counts['complex_markers']=c.execute('select count(*) from complex_inventory').fetchone()[0]
        h=json.loads((d/'collector-heartbeat.json').read_text())
        age=(utc()-datetime.datetime.fromisoformat(h['time'])).total_seconds()
        stop=(d/'collector-stop.json').exists()
        state='STOPPED' if stop else ('ACTIVE' if age<=120 and h.get('state')=='RUNNING' else ('STALE' if age>120 else h.get('state')))
        o={'time':utc().isoformat(),'pid':os.getpid(),'worker_state':state,'worker_heartbeat_age':age,'worker':h,'progress':counts}
        o['recovery']=recover_if_needed(h,counts,age,stop)
        p=status.with_suffix('.tmp');p.write_text(json.dumps(o,ensure_ascii=False));os.chmod(p,0o600);p.replace(status)
        if counts!=prev:
            with events.open('a') as f:f.write(json.dumps(o,ensure_ascii=False)+'\n')
            prev=counts
    except Exception as e:
        with events.open('a') as f:f.write(json.dumps({'time':utc().isoformat(),'error':type(e).__name__,'message':str(e)[:500]})+'\n')
    time.sleep(15)

