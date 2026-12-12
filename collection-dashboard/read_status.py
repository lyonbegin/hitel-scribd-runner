import json, datetime as dt, os, pathlib, sqlite3, re, urllib.request, urllib.error, base64, sys
UTC=dt.timezone.utc
NOW=dt.datetime.now(UTC)
H=pathlib.Path.home()
def stamp(): return dt.datetime.now(UTC).isoformat()
def read(p):
    for _ in range(3):
        try:
            x=json.loads(p.read_text())
            if isinstance(x,dict): return x
        except (OSError,ValueError): pass
    return {}
def age(t):
    try: return max(0,round((NOW-dt.datetime.fromisoformat(t.replace('Z','+00:00'))).total_seconds()))
    except (AttributeError,TypeError,ValueError): return None
def code(s):
    return str(s)[:64] if re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}',str(s)) else None
def counts(d):
    return {k:v for k,v in (d or {}).items() if code(k) and isinstance(v,int) and not isinstance(v,bool)}
def pid_alive(p):
    if not isinstance(p,int) or p<=1: return None
    try: os.kill(p,0); return True
    except ProcessLookupError: return False
    except PermissionError: return None
def sql(p,queries):
    if not p.is_file(): return {},'DB_MISSING'
    out={}
    try:
        with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2) as c:
            c.execute('PRAGMA query_only=ON')
            c.set_progress_handler(lambda: 0,100000)
            for k,q in queries.items():
                try: out[k]=c.execute(q).fetchone()[0]
                except sqlite3.Error: out[k]=None
        return out,None
    except sqlite3.Error: return out,'DB_READ_FAILED'
def record(name, raw, ts, state, metrics, queue=None, detail=None, errors=None, worker=None, alert=None, recovery=None, progress_time=None):
    a=age(ts)
    return dict(name=name,state=code(state) or 'UNKNOWN',observed_at=ts if a is not None else None,age_seconds=a,metrics=counts(metrics),queue=counts(queue),detail=counts(detail),errors=errors or [],worker_alive=worker,alert=alert,recovery=code(recovery),progress_time=progress_time if age(progress_time) is not None else None)
def land():
    d=H/'HITEL-NaverLand/database-v1'
    w=read(d/'sqlite-progress-watchdog.json'); hb=read(d/'collector-heartbeat.json'); p=w.get('progress') or {}
    metrics={k:p.get(k) for k in ('articles','list_rows','details','live_pages','complex_markers')}
    db,err=sql(d/'naverland-research-v1.sqlite3',{'articles':'SELECT count(*) FROM article','list_rows':'SELECT count(*) FROM listing_observation','details':'SELECT count(*) FROM detail_observation','last_response':'SELECT max(captured_at) FROM response'})
    metrics.update({k:v for k,v in db.items() if k!='last_response' and isinstance(v,int)})
    return record('네이버 부동산',w,hb.get('time') or w.get('time'),w.get('worker_state') or hb.get('state'),metrics,p.get('task_status'),p.get('detail_status'),worker=pid_alive(hb.get('pid') or (w.get('worker') or {}).get('pid')),alert='STOP_MARKER' if (d/'collector-stop.json').exists() else err,recovery=(w.get('recovery') or {}).get('last_result'),progress_time=db.get('last_response'))
def place():
    w=read(H/'HITEL-NaverPlace-9999/monitor-v1/status.json')
    es={}
    for e in w.get('errors',[]):
        k=code(e.get('code')) if isinstance(e,dict) else None
        if k: es[k]=es.get(k,0)+(e.get('count',1) if isinstance(e.get('count'),int) else 1)
    return record('네이버 플레이스',w,w.get('timestamp'),w.get('health'),w.get('counts'),w.get('queue'),w.get('detail'),[{'code':k,'count':v} for k,v in es.items()],alert='ACCESS_STOP' if w.get('access_stop') else None,progress_time=(dt.datetime.fromtimestamp(w['last_progress_unix'],UTC).isoformat() if isinstance(w.get('last_progress_unix'),(int,float)) else None))
def book():
    d=H/'HITEL-Kyobo-mac/domestic-db'
    w=read(d/'collector-status.json'); c=w.get('counts') or {}
    v=read(H/'HITEL-Kyobo-mac/recovery-v1/supervisor-state.json'); r=(v.get('workers') or {}).get('kyobo') or {}
    metrics={k:c.get(k) for k in ('books','rankings','pages','categories','edges','search_jobs')}
    db,err=sql(d/'kyobo.sqlite3',{'books':'SELECT count(*) FROM books','rankings':'SELECT count(*) FROM rankings','pages':'SELECT count(*) FROM catalog_pages','categories':'SELECT count(*) FROM categories'})
    metrics.update({k:v for k,v in db.items() if isinstance(v,int)})
    return record('교보문고',w,w.get('heartbeat_utc'),r.get('health') or w.get('state'),metrics,c.get('jobs'),worker=pid_alive(w.get('pid')),alert='STOP_MARKER' if r.get('stop_marker') else err,recovery=r.get('service'))
def scribd():
    d=H/'HITEL-Kyobo-mac/domestic-db'
    w=read(d/'ddg-search-status.json'); i=read(d/'scribd-ranked-ingest-status.json')
    v=read(H/'HITEL-Kyobo-mac/recovery-v1/supervisor-state.json'); r=(v.get('workers') or {}).get('scribd') or {}
    db,err=sql(d/'scribd.sqlite3',{'jobs':'SELECT count(*) FROM jobs','candidates':'SELECT count(*) FROM candidates','unique_documents':'SELECT count(DISTINCT document_id) FROM candidates','book_links':'SELECT count(*) FROM book_links'})
    metrics={'session_processed':w.get('processed'),'network_requests':i.get('network_requests'),**db}
    return record('Scribd',w,w.get('time') or i.get('time'),r.get('health') or w.get('state') or i.get('state'),metrics,{'pending':r.get('pending')},worker=pid_alive(w.get('pid')),alert='STOP_MARKER' if r.get('stop_marker') else err,recovery=r.get('service'))
systems={}
for k,f,n in [('land',land,'네이버 부동산'),('place',place,'네이버 플레이스'),('kyobo',book,'교보문고'),('scribd',scribd,'Scribd')]:
    try: systems[k]=f()
    except Exception as e: systems[k]=record(n,{},None,'UNKNOWN',{},alert='READ_'+type(e).__name__)
result={'schema':1,'sampled_at':stamp(),'systems':systems,'source':'mac-readonly'}
data=json.dumps(result,ensure_ascii=False,indent=2)
print(data)
if '--publish' in sys.argv:
    token=os.environ['STATUS_TOKEN'];url='https://api.github.com/repos/lyonbegin/hitel-scribd-runner/contents/status.json'
    hdr={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'HITEL-collection-dashboard','X-GitHub-Api-Version':'2022-11-28'}
    branch='collection-dashboard-data'; body={'message':'Update read-only collection status','content':base64.b64encode(data.encode()).decode(),'branch':branch}
    try:
        with urllib.request.urlopen(urllib.request.Request(url+'?ref='+branch,headers=hdr),timeout=15) as r: body['sha']=json.load(r)['sha']
    except urllib.error.HTTPError as e:
        if e.code!=404: raise
    with urllib.request.urlopen(urllib.request.Request(url,data=json.dumps(body).encode(),headers={**hdr,'Content-Type':'application/json'},method='PUT'),timeout=20) as r: print('PUBLISHED',r.status)
