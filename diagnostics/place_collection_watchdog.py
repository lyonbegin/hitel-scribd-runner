import datetime as dt
import json, os, sqlite3, time, subprocess
from pathlib import Path
import place_watchdog_recovery as recovery
ROOT=Path.home()/'HITEL-NaverPlace-9999'
DATA=ROOT/'database-v1'
DB=DATA/'place-research-v1.sqlite3'
OUT=ROOT/'monitor-v1'
STATE=OUT/'status.json'
EVENTS=OUT/'health-events.jsonl'
INTERVAL=15
STALE_SECONDS=600
def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def atomic(p,data):
    temp=p.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.flush();os.fsync(f.fileno())
    os.replace(temp,p)
def mtime(p):
    return p.stat().st_mtime if p.exists() else None
def read_stream(now):
    p=ROOT/'detail-stream-v1/status.json'
    if not p.exists():return None
    try:
        v=json.loads(p.read_text())
        pid=int(v['pid'])
        if pid<=1: raise ValueError('invalid pid')
        age=max(0,now-dt.datetime.fromisoformat(v['time']).timestamp())
        ps=subprocess.run(['ps','-p',str(pid),'-o','comm='],capture_output=True,text=True,timeout=3)
        alive=ps.returncode==0 and 'python' in ps.stdout.lower()
        counts=v.get('counts',{})
        return dict(pid=pid,process_alive=alive,age_seconds=round(age),state=v.get('state'),counts=counts,queue_size=v.get('queue_size'),error=v.get('error'),observer_ready=bool(counts.get('OBSERVER_READY')),last_event_time=v['time'])
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        return dict(error='STREAM_STATUS_READ_ERROR:'+type(exc).__name__,process_alive=False)
def stream_health(stream,marker=False):
    if marker:return 'ACCESS_STOP'
    if stream.get('error'):return 'STREAM_ERROR'
    if not stream.get('process_alive'):return 'COLLECTOR_EXITED'
    if stream.get('state')!='RUNNING' or stream.get('counts',{}).get('STREAM_STOP'):return 'STREAM_NOT_RUNNING'
    if stream.get('counts',{}).get('OBSERVER_ERROR'):return 'STREAM_ERROR'
    if stream.get('age_seconds',STALE_SECONDS)>=STALE_SECONDS:return 'STALLED'
    if not stream.get('observer_ready'):return 'STARTING'
    return 'RUNNING'
def inspect():
    now=time.time()
    with sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
        c.execute('PRAGMA query_only=ON')
        c.execute('BEGIN')
        queue=dict(c.execute('SELECT state,count(*) FROM collection_task GROUP BY state'))
        detail=dict(c.execute('SELECT state,count(*) FROM place_detail_task GROUP BY state'))
        counts={t:c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('place_identity','capture_response','search_page','search_page_member','place_detail_task')}
        current=[dict(task_id=k,updated_at=t) for k,t in c.execute("SELECT task_id,updated_at FROM collection_task WHERE state='RUNNING' ORDER BY updated_at DESC LIMIT 5")]
        errors=[dict(code=str(k).split(':')[0][:120],count=n) for k,n in c.execute("SELECT COALESCE(last_error,'UNKNOWN'),count(*) FROM collection_task WHERE state IN ('PARTIAL','FAILED','BLOCKED') GROUP BY 1 ORDER BY 2 DESC LIMIT 10")]
    observed=mtime(DATA/'collector-heartbeat.json')
    marker=(DATA/'site-probe-stop.json').exists()
    stream=read_stream(now)
    legacy_age=round(now-observed) if observed is not None else None
    progress_signature=[queue,detail,counts,current,observed] if stream is None else [queue,detail,counts,current,stream.get('pid'),stream.get('counts'),stream.get('last_event_time')]
    prior={}
    try:prior=json.loads(STATE.read_text())
    except (OSError,ValueError):pass
    last_change=prior.get('last_progress_unix',now) if prior.get('progress_signature')==progress_signature else now
    health='ACCESS_STOP' if marker else 'STALLED' if current and now-last_change>=STALE_SECONDS else 'RUNNING' if current else 'IDLE_OR_BETWEEN_TASKS' if queue.get('PENDING',0) or queue.get('PARTIAL',0) else 'QUEUE_DRAINED'
    if stream is not None:health=stream_health(stream,marker)
    return dict(timestamp=stamp(),monitor_pid=os.getpid(),interval_seconds=INTERVAL,health=health,queue=queue,detail=detail,counts=counts,current=current,errors=errors,access_stop=marker,heartbeat_age_seconds=stream.get('age_seconds') if stream is not None else legacy_age,legacy_heartbeat_age_seconds=legacy_age,heartbeat_source='detail-stream-v1/status.json' if stream is not None else 'database-v1/collector-heartbeat.json',detail_stream=stream,last_progress_unix=last_change,progress_age_seconds=round(now-last_change),progress_signature=progress_signature,collector_restart_policy='PLACE_ONLY_VERIFIED_RESTART',recovery=recovery.read(recovery.STATE,{}))
def run():
    last=None
    while True:
        try:
            data=inspect()
        except Exception as exc:
            data=dict(timestamp=stamp(),monitor_pid=os.getpid(),health='MONITOR_READ_ERROR',error=type(exc).__name__)
        atomic(STATE,data)
        health=data['health']
        if health!=last:
            with EVENTS.open('a',encoding='utf-8') as f:
                f.write(json.dumps(dict(timestamp=data['timestamp'],health=health,queue=data.get('queue'),counts=data.get('counts'),detail_stream=data.get('detail_stream')),ensure_ascii=False)+'\n')
            last=health
        try:recovery.recover(data)
        except Exception as exc:recovery.record('WATCHDOG_RECOVERY_ERROR',error=type(exc).__name__+':'+str(exc)[:250])
        time.sleep(INTERVAL)
if __name__=='__main__':run()

