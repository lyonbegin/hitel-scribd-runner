"""Persistent restart launcher for the verified production collector, used only by its watchdog."""
import sys, pathlib, hashlib, json, os
root=pathlib.Path.home()/'HITEL-NaverPlace-9999'
original=root/'source-v13-windows-exact-original-20261212'
for name,expected in {'windows_run.py':'68b546483bfff9bc7e4a0d633aa6dacb06adc618d6649a644e6f4ce8b7abaa75','detail_public_v13.py':'a5bd80a4102dd75912ec60dbd90a84f90616ffc4d0ff89dc4124be8c1f31f0bf'}.items():
    matches=list(original.rglob(name));assert len(matches)==1,name
    assert hashlib.sha256(matches[0].read_bytes()).hexdigest()==expected,name
if '--check' in sys.argv:
    print('RECOVERY_LAUNCH_SOURCE_VERIFIED',flush=True);raise SystemExit(0)
os.chdir(original)
import importlib.util,sqlite3,json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path.home()/'HITEL-NaverPlace-9999/source-v13-windows-exact-original-20261212'))
import windows_run as w
import place_detail_stream as stream_module
root=Path.home()/'HITEL-NaverPlace-9999'
detail_stream=stream_module.install(w,root,observer_port=9999)
db=root/'database-v1/place-research-v1.sqlite3'
p=root/'source-v13-seoul-map-shell-native-20261212/database-v1/region-queue-v1.py'
spec=importlib.util.spec_from_file_location('seoul_production_queue_external',p)
region=importlib.util.module_from_spec(spec);spec.loader.exec_module(region)
region.MAX_RESULTS=w.TEST_MAX_RESULTS
assert len(region.LEGAL_DONGS)==467 and len(region.CATEGORIES)==14 and len(region.DISTRICTS)==25
configure_original=w.configure
task_original=w.task
claim_original=region.claim
skipfile=root/'monitor-v1/recovery-skip-scopes.json'
excluded=set(json.loads(skipfile.read_text())) if skipfile.exists() else set()
print('RECOVERY_DEFERRED_SCOPES',sorted(excluded),flush=True)
active=[None]
def claim(c,exclude_tasks=()):
    job=claim_original(c,set(exclude_tasks)|excluded)
    active[0]=job['task_id'] if job else None
    return job
region.claim=claim
def validate(job):
    s=job['scope']
    assert s==region.scope(s['district_code'],s['category'],s['start_offset'],s['dong_code'])
    assert job['task_id']==region.key(s['district_code'],s['category'],s['start_offset'],s['dong_code'])
    return s
def configure(db):
    m=configure_original(db)
    m.region=region
    m.validate_region_job=validate
    return m
w.configure=configure
# No saved direct-request descriptors: ordinary browser-native public-page observations only.
w.post_v9.load_requests=lambda: {}
def task(c,m,context,*args,**kwargs):
    active[0]=None
    result=None
    try:
        result=task_original(c,m,context,*args,**kwargs)
    except m.AccessStop:
        raise
    except w.DetailPageIncomplete as exc:
        w.check_stop(m)
        key=active[0]
        reason=str(exc)
        if not reason.startswith('DETAIL_PAGE_INCOMPLETE:'):
            raise
        if kwargs.get('resume') is not None:
            w.log('PRODUCTION_RESUME_DEFERRED',task=kwargs['resume']['task_id'],reason=reason)
            return True
        if key is None: raise
        row=c.execute('SELECT state,last_error FROM collection_task WHERE task_id=?',(key,)).fetchone()
        if not row or row[0] not in ('PARTIAL','FAILED'): raise
        excluded.add(key)
        w.log('PRODUCTION_SCOPE_DEFERRED',task=key,state=row[0],reason=row[1])
        return True
    except Exception:
        key=active[0]
        if key:
            row=c.execute('SELECT state,last_error FROM collection_task WHERE task_id=?',(key,)).fetchone()
            if row and row[0] in ('PARTIAL','FAILED'):
                excluded.add(key)
        raise
    return result
w.task=task
print('PRODUCTION_START', 'mode=FULL_QUEUE', 'districts=25', 'legal_dongs=467', 'categories=14', 'initial_scopes=6538', 'original_files_modified=0', 'native_public_only=true',flush=True)
try:
    w.run(db,0,cdp_port=9999)
finally:
    detail_stream.close()
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
        print('PRODUCTION_FINAL_STATES',c.execute('SELECT state,count(*) FROM collection_task GROUP BY state').fetchall(),flush=True)
        print('PRODUCTION_DEFERRED_THIS_RUN',len(excluded),flush=True)
