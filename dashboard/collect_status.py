#!/usr/bin/env python3
"""Read-only four-collector dashboard. No collector requests, process changes or private records."""
import datetime as dt, json, os, pathlib, re, sqlite3, subprocess, sys, time
HOME=pathlib.Path.home()
NOW=dt.datetime.now(dt.timezone.utc)
OUT=pathlib.Path(sys.argv[1])
OUT.mkdir(parents=True,exist_ok=True)
def read(p):
    try:
        o=json.loads(p.read_text())
        return o if isinstance(o,dict) else {}
    except (OSError,ValueError):return {}
def age(ts):
    try:return max(0,round((NOW-dt.datetime.fromisoformat(ts.replace('Z','+00:00'))).total_seconds()))
    except (TypeError,ValueError,AttributeError):return None
def ts(j):
    return next((j[k] for k in ('heartbeat_utc','time','timestamp') if isinstance(j.get(k),str)),None)
def enum(v):
    if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_ -]{1,70}',v):return v
    return None
def pid_live(pid):
    try:
        return isinstance(pid,int) and pid>1 and subprocess.run(['ps','-p',str(pid),'-o','pid='],capture_output=True,text=True,timeout=3).returncode==0
    except (OSError,subprocess.TimeoutExpired):return False
def beat(j): 
    return {'state':enum(j.get('state') or j.get('health') or j.get('worker_state')),'time':ts(j),'age_seconds':age(ts(j)),'process_live':pid_live(j.get('pid') or j.get('monitor_pid'))}
def launch():
    q=subprocess.run(['launchctl','list'],capture_output=True,text=True,timeout=10)
    result={}
    for line in q.stdout.splitlines():
        p=line.split()
        if len(p)==3 and p[2].startswith('com.hitel.'):
            result[p[2]]={'running':p[0].isdigit(),'last_exit':int(p[1]) if p[1].lstrip('-').isdigit() else None}
    return result
SERV=launch()
def service(label):return SERV.get(label,{'running':False,'last_exit':None,'not_loaded':True})
def counts(j):
    return {str(k):v for k,v in j.items() if isinstance(v,int) and not isinstance(v,bool) and k not in ('pid','monitor_pid') and re.fullmatch(r'[a-zA-Z0-9_ -]{1,60}',str(k))} if isinstance(j,dict) else {}
def dbread(path,tables,queues):
    out={'counts':{},'queues':{}}
    if not path.is_file():return dict(out,error='DB_MISSING')
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
            c.execute('PRAGMA query_only=ON')
            allnames={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            out['table_names']=sorted(n for n in allnames if re.fullmatch(r'[a-zA-Z0-9_]{1,60}',n))
            for n in tables:
                if n in allnames:out['counts'][n]=c.execute('SELECT count(*) FROM "'+n+'"').fetchone()[0]
            for n in queues:
                if n not in allnames:continue
                cols={r[1] for r in c.execute('PRAGMA table_info("'+n+'")')}
                col=next((v for v in ('status','state','job_state') if v in cols),None)
                if col:out['queues'][n]={enum(k) or 'OTHER':v for k,v in c.execute('SELECT "'+col+'",count(*) FROM "'+n+'" GROUP BY 1')}
                else:out['counts'][n]=c.execute('SELECT count(*) FROM "'+n+'"').fetchone()[0]
    except (sqlite3.Error,OSError):out['error']='DB_READ_ERROR'
    return out
def db_scalar(path,sql):
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5) as c:return c.execute(sql).fetchone()[0]
    except (sqlite3.Error,OSError,TypeError):return None
def health(worker,services,stopped=False):
    s=(worker.get('state') or '').upper()
    live=worker['process_live'] or any(x.get('running') for x in services)
    a=worker['age_seconds']
    if stopped or 'BLOCKED' in s or 'POLICY' in s or 'ACCESS_STOP' in s:return 'BLOCKED'
    if not live:return 'STOPPED'
    if a is None:return 'UNKNOWN'
    if a>300:return 'STALE'
    if any(v in s for v in ('ERROR','FAILED','STOPPED')):return 'ERROR'
    if any(v in s for v in ('PASS_FINISHED','DRAINED','COMPLETE','IDLE','DONE','WAIT','BETWEEN')):return 'IDLE'
    return 'RUNNING'
def recovery(j):
    return {k:enum(j.get(k)) for k in ('decision','phase','state','health','reason') if enum(j.get(k))}
def land():
    p=HOME/'HITEL-NaverLand/database-v1'
    w=beat(read(p/'collector-heartbeat.json')); wd=beat(read(p/'sqlite-progress-watchdog.json')); wd['state']='RUNNING' if wd['process_live'] and wd['age_seconds'] is not None and wd['age_seconds']<=120 else 'STALE'
    sv={'collector':service('com.hitel.naverland.sqlite-collector'),'watchdog':service('com.hitel.naverland.sqlite-progress-watchdog')}
    db=dbread(p/'naverland-research-v1.sqlite3',['article','listing_observation','detail_observation','region','complex_inventory','watchdog_retry_history'],['capture_task','detail_task'])
    try:
        with sqlite3.connect((p/'naverland-research-v1.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=5) as c:
            db['counts']['legal_dongs']=c.execute("SELECT count(distinct region_code) FROM capture_task").fetchone()[0]
            db['counts']['districts']=c.execute("SELECT count(distinct substr(region_code,1,5)) FROM capture_task").fetchone()[0]
    except sqlite3.Error:pass
    r=read(p/'sqlite-watchdog-recovery.json')
    detail_time=db_scalar(p/'naverland-research-v1.sqlite3',"select max(updated_at) from detail_task where status='COMPLETED'")
    list_time=db_scalar(p/'naverland-research-v1.sqlite3',"select max(captured_at) from response")
    warnings=[]
    recent_detail=db_scalar(p/'naverland-research-v1.sqlite3',"select count(*) from detail_task where status='COMPLETED' and julianday(updated_at)>=julianday('now','-30 minutes')")
    if isinstance(recent_detail,int):db['counts']['detail_recent_30m']=recent_detail
    unresolved=sum(db.get('queues',{}).get('detail_task',{}).get(s,0) for s in ('PENDING','FAILED','SKIPPED'))
    detail_stalled=bool(unresolved and (age(detail_time) is None or age(detail_time)>900 or (isinstance(recent_detail,int) and recent_detail<=1)))
    if age(detail_time) is not None and age(detail_time)>900 and sum(db.get('queues',{}).get('detail_task',{}).get(s,0) for s in ('PENDING','FAILED','SKIPPED')):warnings.append('상세 데이터 정체: 마지막 저장 후 15분 이상 경과')
    if detail_stalled and not warnings:warnings.append('상세 수집 저속: 최근 30분 '+str(recent_detail)+'건 · 미완료 '+str(unresolved)+'건')
    current_health=health(w,[sv['collector']],(p/'collector-stop.json').exists())
    if detail_stalled and current_health in ('RUNNING','IDLE'):current_health='DEGRADED'
    return {'health':current_health,'worker':w,'watchdog':wd,'services':sv,'database':db,'recovery':{'decision':enum(r.get('decision')),'result':enum((r.get('last_result') or {}).get('result')),'recent_technical_faults':len(r.get('fault_streak') or [])},'progress':[{'metric':'detail_observation','last_increase_at':detail_time},{'metric':'listing_observation','last_increase_at':list_time}],'warnings':warnings}
def place():
    p=HOME/'HITEL-NaverPlace-9999'; b=p/'database-v1'; m=read(p/'monitor-v1/status.json')
    w=beat(read(b/'collector-heartbeat.json')); wd=beat(m)
    sv={'watchdog':service('com.hitel.naverplace.collection-watchdog-v1'),'legacy_collector':service('com.hitel.naverplace.live-collector')}
    stream=read(p/'detail-stream-v1/status.json'); sw=beat(stream)
    actual=sw if sw['process_live'] and sw['age_seconds'] is not None and sw['age_seconds']<=300 else w
    db=dbread(b/'place-research-v1.sqlite3',['place_identity','capture_response','search_page','search_page_member','place_observation','detail_observation','region'],['capture_task','detail_task','search_task','list_task','task_queue','queue','collection_task','place_detail_task'])
    stream_db=dbread(p/'detail-stream-v1/place-detail-stream.sqlite3',['place_entity','place_base_entity','detail_event','base_event','place_component','excluded_response'],[])
    for key,val in stream_db.get('counts',{}).items():db['counts']['stored_'+key]=val
    warnings=[]
    sc=stream.get('counts',{})
    if sc.get('OBSERVER_READY',0) and not (sc.get('CLICK_SENT',0) or sc.get('BASE_STORED',0) or sc.get('ENTITY_STORED',0)) and sc.get('CLICK_SKIPPED',0):warnings.append('현재 실행에서 클릭 대상 확인 실패: '+str(sc['CLICK_SKIPPED']))
    if stream.get('counts',{}).get('BASE_SNAPSHOT_READ_ERROR',0):warnings.append('기본 데이터 읽기 오류 누적: '+str(stream['counts']['BASE_SNAPSHOT_READ_ERROR']))
    if stream.get('counts',{}).get('RESPONSE_ERROR',0):warnings.append('응답 오류 누적: '+str(stream['counts']['RESPONSE_ERROR']))
    rec=recovery(read(p/'monitor-v1/recovery-state.json'))
    detail_db=p/'detail-stream-v1/place-detail-stream.sqlite3'
    detail_time=db_scalar(detail_db,'select max(observed_at) from detail_event')
    base_time=db_scalar(detail_db,'select max(observed_at) from base_event')
    recent_detail=db_scalar(detail_db,"select count(*) from detail_event where julianday(observed_at)>=julianday('now','-30 minutes')")
    if isinstance(recent_detail,int):db['counts']['detail_recent_30m']=recent_detail
    detail_pending=sum(db.get('queues',{}).get('place_detail_task',{}).get(s,0) for s in ('PENDING','PARTIAL','FAILED'))
    detail_stalled=bool(detail_pending and (age(detail_time) is None or age(detail_time)>900))
    if detail_stalled:warnings.append('상세 데이터 정체: 마지막 전체 상세 저장 '+str(age(detail_time)//60 if age(detail_time) is not None else '미확인')+'분 전 · 미완료 '+str(detail_pending)+'건')
    if sc.get('RESPONSE_NO_DETAIL',0) and not sc.get('ENTITY_STORED',0):warnings.append('현재 실행에서 전체 상세 엔티티 없는 응답 '+str(sc['RESPONSE_NO_DETAIL'])+'건')
    current_health=health(actual,[sv['legacy_collector']],m.get('access_stop') is True)
    if detail_stalled and current_health in ('RUNNING','IDLE'):current_health='DEGRADED'
    if current_health in ('STOPPED','STALE','UNKNOWN') and rec.get('phase')=='RECOVERY_STARTED':current_health='RECOVERING'
    return {'warnings':warnings,'health':current_health,'worker':actual,'legacy_worker':w,'watchdog':wd,'services':sv,'database':db,'monitor_counts':counts(m.get('counts')),'queue':counts(m.get('queue')),'detail_queue':counts(m.get('detail')),'detail_stream':{'worker':beat(stream),'counts':counts(stream.get('counts')),'queue_size':stream.get('queue_size') if isinstance(stream.get('queue_size'),int) else None},'progress':[{'metric':'stored_detail_event','last_increase_at':detail_time},{'metric':'stored_base_event','last_increase_at':base_time}],'recovery':recovery(read(p/'monitor-v1/recovery-state.json'))}
def kyobo():
    p=HOME/'HITEL-Kyobo-mac'; b=p/'domestic-db'; j=read(b/'collector-status.json')
    w=beat(j); wd=beat(read(p/'recovery-v1/supervisor-state.json'))
    sv={'collector':service('com.hitel.kyobo.catalog-collector-v3'),'watchdog':service('com.hitel.kyobo.independent-recovery-v1')}
    db=dbread(b/'kyobo.sqlite3',['books','book','rankings','ranking','catalog_pages','categories','category_edges','book_detail','book_details'],['jobs','catalog_jobs','capture_task','collection_jobs','job_queue'])
    locked=db_scalar(b/'kyobo.sqlite3',"select count(*) from jobs where status='failed' and last_error='database is locked'")
    return {'warnings':['SQLite 잠금 실패 누적: '+str(locked)] if locked else [],'health':health(w,[sv['collector']]),'worker':w,'watchdog':wd,'services':sv,'database':db,'monitor_counts':counts(j.get('counts')),'controller':beat(read(b/'controller-status.json'))}
def scribd():
    p=HOME/'HITEL-Kyobo-mac';b=p/'domestic-db'
    search=read(b/'ddg-search-status.json'); ingest=read(b/'scribd-ranked-ingest-status.json')
    w=beat(search); wi=beat(ingest); wd=beat(read(p/'recovery-v1/supervisor-state.json'))
    sv={'search':service('com.hitel.kyobo.ddg-search-v1'),'ingest':service('com.hitel.kyobo.scribd-result-ingest-v1'),'watchdog':service('com.hitel.kyobo.independent-recovery-v1')}
    db=dbread(b/'scribd.sqlite3',['documents','document','candidates','candidate','search_results','search_queries','books','scribd_documents','ranked_candidates','book_links'],['jobs','search_jobs','scribd_jobs','query_jobs','job_queue'])
    hs=health(w,[sv['search']]);hi=health(wi,[sv['ingest']])
    overall='RUNNING' if (hs in ('RUNNING','IDLE') and hi in ('RUNNING','IDLE') and 'RUNNING' in (hs,hi)) else 'DEGRADED' if hs=='RUNNING' or hi=='RUNNING' else 'IDLE' if hs=='IDLE' and hi=='IDLE' else hs
    locked=db_scalar(b/'scribd.sqlite3',"select count(*) from jobs where status='partial' and last_error='database is locked'")
    return {'warnings':['SQLite 잠금으로 부분 완료: '+str(locked)] if locked else [],'health':overall,'worker':w,'watchdog':wd,'services':sv,'database':db,'search_health':hs,'ingest_health':hi,'ingest_worker':wi,'monitor_counts':counts(ingest),'search_counts':counts(search)}
NAMES={'land':'네이버 부동산','place':'네이버 플레이스','kyobo':'교보문고','scribd':'Scribd'}
results=[]
for key,fn in [('land',land),('place',place),('kyobo',kyobo),('scribd',scribd)]:
    try:r=fn()
    except Exception as e:r={'health':'UNKNOWN','error':type(e).__name__}
    results.append({'id':key,'name':NAMES[key],**r})
snapshot={'schema':1,'sampled_at':NOW.isoformat(),'run_id':os.environ.get('GITHUB_RUN_ID'),'projects':results}
(OUT/'status.json').write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+'\n')
labels={'RUNNING':'🟢 실행 중','IDLE':'🟡 대기','STOPPED':'🔴 중지','ERROR':'🔴 오류','BLOCKED':'🔴 접근 제한','STALE':'🟠 상태 지연','DEGRADED':'🟠 일부 장애','UNKNOWN':'⚪ 확인 불가'}
lines=['# 수집기 4종 통합 현황','',f"갱신 시각 (KST): **{NOW.astimezone(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S')}**",'','[실제 맥 상태 재조회 (Run workflow)](https://github.com/lyonbegin/hitel-scribd-runner/actions/workflows/collector-dashboard.yml) · [원본 상태 JSON](status.json)','','| 수집기 | 상태 | 마지막 heartbeat (UTC) | 왓치독 상태 | 서비스 실행 |','|---|---|---|---|---|']
for r in results:
    w=r.get('worker',{}); wd=r.get('watchdog',{}); sv=r.get('services',{})
    lines.append('| '+r['name']+' | '+labels.get(r['health'],r['health'])+' | '+str(w.get('time') or '없음')+' | '+str(wd.get('state') or ('실행 중' if wd.get('process_live') else '확인 불가'))+' | '+', '.join(k+': '+('실행' if v.get('running') else '중지') for k,v in sv.items())+' |')
for r in results:
    lines.extend(['','## '+r['name'],''])
    for k,v in r.get('database',{}).get('counts',{}).items():lines.append(f'- {k}: **{v:,}**')
    for k,v in r.get('database',{}).get('queues',{}).items():lines.append(f'- {k}: '+', '.join(f'{a} {b:,}' for a,b in v.items()))
    for k,v in r.get('monitor_counts',{}).items():lines.append(f'- {k}: {v:,}')
    if r.get('recovery'):lines.append('- 복구: '+', '.join(f'{k}={v}' for k,v in r['recovery'].items() if v))
lines.extend(['','이 데이터는 현재 상태 및 집계만 공개하는 읽기 전용 스냅샷입니다. 자동 갱신은 GitHub Actions 일정 및 맥 실행기 가용성에 따라 지연될 수 있습니다.'])
(OUT/'README.md').write_text('\n'.join(lines)+'\n')
print(json.dumps(snapshot,ensure_ascii=False))
