"""Reconstructed HITEL HTTP contract; new isolated deployment, not original production server."""
import base64, hashlib, json, os, re, sqlite3, time, uuid
from contextlib import contextmanager
from pathlib import Path
from threading import Condition
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ConfigDict

PREFIX='/integrations/v1/public'
TASK=re.compile(r'^[a-z][a-z0-9-]{2,63}$')
RID=re.compile(r'^[A-Za-z0-9_-]{8,128}$')
MAX_RESULT=2_000_000

def create_app(db_path=None, allow_fixture=False):
    path=Path(db_path or os.environ.get('HITEL_DB','/data/hitel.sqlite3'))
    path.parent.mkdir(parents=True,exist_ok=True)
    # Single API process: SQLite is the durable queue; condition signals committed changes.
    queue_changed=Condition()
    def wake_worker():
        with queue_changed: queue_changed.notify_all()
    @contextmanager
    def db(write=False):
        c=sqlite3.connect(path,timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            if write: c.execute('BEGIN IMMEDIATE')
            yield c
            if write: c.commit()
        except BaseException:
            if write: c.rollback()
            raise
        finally: c.close()
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('PRAGMA synchronous=FULL')
        c.executescript('''CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, enabled INTEGER NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, task_id TEXT NOT NULL,
          room_id TEXT NOT NULL, room_name TEXT NOT NULL, text TEXT NOT NULL, fingerprint TEXT NOT NULL,
          status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, claim_id TEXT, result TEXT, source TEXT,
          sent INTEGER NOT NULL DEFAULT 0, observed INTEGER NOT NULL DEFAULT 0, error TEXT);
        CREATE INDEX IF NOT EXISTS job_queue ON jobs(status,created);
        CREATE TABLE IF NOT EXISTS worker_state(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL NOT NULL);''')
        columns={r[1] for r in c.execute('PRAGMA table_info(jobs)')}
        for key in ('upstream_conversation_id','upstream_response_id'):
            if key not in columns: c.execute('ALTER TABLE jobs ADD COLUMN '+key+' TEXT')
        # Historical stalled rows are finished failures, not active queue entries.
        c.execute("UPDATE jobs SET status='failed',error=COALESCE(error,'LEGACY_STALLED'),updated=? WHERE status='stalled'",(time.time(),))
        c.execute("CREATE INDEX IF NOT EXISTS job_room_history ON jobs(task_id,room_id,status,created)")
    app=FastAPI(title='HITEL Web2 HTTP API reconstruction',version='3.0.0',docs_url=None,redoc_url=None,openapi_url=None)
    def task_id(t):
        if not TASK.fullmatch(t): raise HTTPException(422,'Invalid task ID')
    def fetch(c,key,value):
        r=c.execute('SELECT * FROM jobs WHERE '+key+'=?',(value,)).fetchone()
        if r is None: raise HTTPException(404,'Job not found')
        return r
    def proof(r):
        result=r['result']; ready=r['status']=='completed' and result is not None
        raw=result.encode('utf-8') if ready else b''
        obj={k:r[k] for k in ('job_id','request_id','task_id','room_id','status','source','error','upstream_conversation_id','upstream_response_id')}
        obj.update(result_ready=ready,chatgpt_send_confirmed=bool(r['sent']),assistant_reply_observed=bool(r['observed']),verified_live=ready and r['source']=='authorized_web2' and bool(r['sent']) and bool(r['observed']) and bool(r['upstream_conversation_id']) and bool(r['upstream_response_id']))
        if ready:
            obj.update(result_length_bytes=len(raw),result_sha256=hashlib.sha256(raw).hexdigest())
            if len(raw)<=65536: obj['result_text']=result
        return obj
    def room_conversation(c,r):
        # A successful, proved turn is the durable room binding. Never infer
        # it from whichever conversation happens to be open in the browser.
        old=c.execute("""SELECT upstream_conversation_id FROM jobs
          WHERE task_id=? AND room_id=? AND status='completed'
          AND source='authorized_web2' AND sent=1 AND observed=1
          AND upstream_conversation_id IS NOT NULL AND upstream_response_id IS NOT NULL
          ORDER BY created DESC,job_id DESC LIMIT 1""",(r['task_id'],r['room_id'])).fetchone()
        return old[0] if old else None
    class Submit(BaseModel):
        model_config=ConfigDict(extra='forbid')
        request_id:str=Field(min_length=8,max_length=128)
        room_name:str=Field(min_length=1,max_length=160)
        text:str=Field(min_length=1,max_length=24000)
    class TaskState(BaseModel):
        model_config=ConfigDict(extra='forbid')
        enabled:bool
    class Claim(BaseModel):
        model_config=ConfigDict(extra='forbid')
        task_id:str
    class Result(BaseModel):
        model_config=ConfigDict(extra='forbid')
        claim_id:str
        request_id:str
        room_id:str
        result_text:str=Field(min_length=1,max_length=MAX_RESULT)
        chatgpt_send_confirmed:bool
        assistant_reply_observed:bool
        source:str
        upstream_conversation_id:str|None=None
        upstream_response_id:str|None=None
        finish_reason:str|None=None
    class Failure(BaseModel):
        model_config=ConfigDict(extra='forbid')
        claim_id:str
        request_id:str
        room_id:str
        error_code:str=Field(pattern=r'^[A-Z0-9_]{3,80}$')
    def claim_check(r,b):
        if r['claim_id']!=b.claim_id or r['request_id']!=b.request_id or r['room_id']!=b.room_id:
            raise HTTPException(409,'Claim identity mismatch')
    @app.get('/health')
    def health():
        with db() as c: c.execute('SELECT 1').fetchone()
        return {'status':'ok','service':'hitel-web2-reconstructed','version':'3.0.0'}
    @app.put('/admin/tasks/{task}')
    def register(task:str, b:TaskState):
        task_id(task)
        with db(True) as c:
            c.execute('INSERT INTO tasks VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled',(task,int(b.enabled),time.time()))
        wake_worker()
        return {'task_id':task,'enabled':b.enabled}
    @app.get('/admin/tasks')
    def tasks():
        with db() as c: return {'tasks':[dict(r) for r in c.execute('SELECT * FROM tasks ORDER BY id')]}
    @app.get(PREFIX+'/isolated/tasks/{task}/status')
    def status(task:str):
        task_id(task)
        with db() as c:
            t=c.execute('SELECT * FROM tasks WHERE id=?',(task,)).fetchone()
            if t is None: raise HTTPException(404,'Task not registered')
            hb=c.execute('SELECT heartbeat FROM worker_state WHERE id=1').fetchone()
            counts={r[0]:r[1] for r in c.execute('SELECT status,count(*) FROM jobs WHERE task_id=? GROUP BY status',(task,))}
        return {'task_id':task,'enabled':bool(t['enabled']),'counts':counts,'worker_heartbeat_recent':bool(hb and time.time()-hb[0]<60)}
    @app.post(PREFIX+'/isolated/tasks/{task}/chat',status_code=202)
    def submit(task:str,b:Submit):
        task_id(task)
        if not RID.fullmatch(b.request_id) or not b.text.strip() or not b.room_name.strip(): raise HTTPException(422,'Invalid request')
        fp=hashlib.sha256(json.dumps([task,b.room_name,b.text],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        with db(True) as c:
            t=c.execute('SELECT enabled FROM tasks WHERE id=?',(task,)).fetchone()
            if not t or not t[0]: raise HTTPException(403,'Task not enabled')
            existing=c.execute('SELECT * FROM jobs WHERE request_id=?',(b.request_id,)).fetchone()
            if existing:
                if existing['fingerprint']!=fp: raise HTTPException(409,'Request ID reused with different input')
                return {'accepted':True,**proof(existing)}
            if c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]>=1000: raise HTTPException(429,'Queue full')
            room='room_'+hashlib.sha256(json.dumps([task,b.room_name],ensure_ascii=False).encode()).hexdigest()[:32]
            job='job_'+uuid.uuid4().hex; now=time.time()
            c.execute('INSERT INTO jobs(job_id,request_id,task_id,room_id,room_name,text,fingerprint,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',(job,b.request_id,task,room,b.room_name,b.text,fp,'queued',now,now))
            reply={'accepted':True,**proof(fetch(c,'job_id',job))}
        # Do not notify before the transaction commits.
        wake_worker()
        return reply
    @app.get(PREFIX+'/requests/{req}')
    def request(req:str):
        with db() as c: return proof(fetch(c,'request_id',req))
    @app.get(PREFIX+'/jobs/{job}')
    def job(job:str):
        with db() as c: return proof(fetch(c,'job_id',job))
    @app.get(PREFIX+'/jobs/{job}/result')
    def result(job:str,offset:int=Query(0,ge=0),limit:int=Query(65536,ge=1,le=65536)):
        with db() as c: r=fetch(c,'job_id',job); p=proof(r)
        if not p['result_ready']: raise HTTPException(409,'Result pending')
        raw=r['result'].encode('utf-8')
        if offset>=len(raw): raise HTTPException(416,'Offset out of range')
        part=raw[offset:offset+limit]
        return {k:p[k] for k in ('job_id','room_id','result_sha256','result_length_bytes')}|{'offset':offset,'bytes_returned':len(part),'next_offset':offset+len(part),'content_base64':base64.b64encode(part).decode()}
    @app.post('/worker/wait')
    def wait_for_work(b:Claim,wait_seconds:float=Query(15,ge=0,le=20)):
        task_id(b.task_id)
        deadline=time.monotonic()+wait_seconds
        with queue_changed:
            while True:
                # Predicate checked under the notification lock, preventing lost
                # wakeups. Release DB before sleeping; recheck all spurious wakes.
                with db() as c:
                    pending=c.execute("""SELECT 1 FROM jobs j JOIN tasks t ON t.id=j.task_id
                        WHERE j.status='queued' AND t.enabled=1 AND j.task_id=?
                        AND NOT EXISTS (SELECT 1 FROM jobs WHERE status='running') LIMIT 1""",(b.task_id,)).fetchone()
                if pending: return {'ready':True}
                remaining=deadline-time.monotonic()
                if remaining<=0: return {'ready':False}
                queue_changed.wait(remaining)
    @app.post('/worker/claim')
    def claim(b:Claim):
        task_id(b.task_id)
        with db(True) as c:
            now=time.time()
            c.execute('INSERT INTO worker_state VALUES(1,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat',(now,))
            # Only a currently executing job reserves the single browser slot.
            c.execute("UPDATE jobs SET status='failed',error=COALESCE(error,'LEGACY_STALLED'),updated=? WHERE status='stalled'",(now,))
            c.execute("UPDATE jobs SET status='failed',error='CLAIM_TIMEOUT',updated=? WHERE status='running' AND updated<?",(now,now-1200))
            if c.execute("SELECT 1 FROM jobs WHERE status='running' LIMIT 1").fetchone(): return {'job':None,'reason':'active_job'}
            r=c.execute("SELECT j.* FROM jobs j JOIN tasks t ON t.id=j.task_id WHERE j.status='queued' AND t.enabled=1 AND j.task_id=? ORDER BY j.created LIMIT 1",(b.task_id,)).fetchone()
            if not r: return {'job':None}
            cid=uuid.uuid4().hex
            c.execute("UPDATE jobs SET status='running',claim_id=?,updated=? WHERE job_id=?",(cid,now,r['job_id']))
            return {'job':{k:r[k] for k in ('job_id','request_id','task_id','room_id','room_name','text')}|{'claim_id':cid,'upstream_conversation_id':room_conversation(c,r),'queue_wait_ms':max(0,round((now-r['created'])*1000))}}
    @app.post('/worker/recover')
    def recover(b:Claim):
        """Called by the single worker between attempts, never during a POST.

        Stored results are delivered first. Any remaining claim belongs to an
        interrupted/failed attempt, including crashes before its journal write.
        """
        task_id(b.task_id)
        with db(True) as c:
            rows=c.execute("SELECT job_id FROM jobs WHERE task_id=? AND status IN ('running','stalled')",(b.task_id,)).fetchall()
            c.execute("UPDATE jobs SET status='failed',error=COALESCE(error,'WORKER_RECOVERY_FAILED'),updated=? WHERE task_id=? AND status IN ('running','stalled')",(time.time(),b.task_id))
            return {'failed_jobs':[r['job_id'] for r in rows]}
    @app.post('/worker/jobs/{job}/complete')
    def complete(job:str,b:Result):
        if b.source!='authorized_web2' and not (allow_fixture and b.source=='fixture'): raise HTTPException(422,'Unapproved result source')
        if b.source=='authorized_web2' and (b.finish_reason!='stop' or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',b.upstream_conversation_id or '') or not re.fullmatch(r'chatcmpl-[A-Za-z0-9_-]{8,128}',b.upstream_response_id or '')): raise HTTPException(422,'Upstream completion identity required')
        if not (b.chatgpt_send_confirmed and b.assistant_reply_observed) or not b.result_text.strip() or len(b.result_text.encode())>MAX_RESULT: raise HTTPException(422,'Incomplete or oversized result evidence')
        with db(True) as c:
            r=fetch(c,'job_id',job); claim_check(r,b)
            if r['status']=='completed':
                if r['result']!=b.result_text or r['source']!=b.source or r['upstream_conversation_id']!=b.upstream_conversation_id or r['upstream_response_id']!=b.upstream_response_id: raise HTTPException(409,'Immutable result mismatch')
                return proof(r)
            if r['status']!='running': raise HTTPException(409,'Job already terminated')
            if b.source=='authorized_web2':
                expected=room_conversation(c,r)
                if expected and b.upstream_conversation_id!=expected:
                    raise HTTPException(409,'Room conversation identity mismatch')
                if c.execute("""SELECT 1 FROM jobs WHERE status='completed'
                    AND upstream_conversation_id=? AND (task_id!=? OR room_id!=?) LIMIT 1""",
                    (b.upstream_conversation_id,r['task_id'],r['room_id'])).fetchone():
                    raise HTTPException(409,'Conversation belongs to another room')
            c.execute("UPDATE jobs SET status='completed',result=?,source=?,upstream_conversation_id=?,upstream_response_id=?,sent=1,observed=1,error=NULL,updated=? WHERE job_id=?",(b.result_text,b.source,b.upstream_conversation_id,b.upstream_response_id,time.time(),job))
            reply=proof(fetch(c,'job_id',job))
        wake_worker()
        return reply
    @app.post('/worker/jobs/{job}/fail')
    @app.post('/worker/jobs/{job}/uncertain')
    def uncertain(job:str,b:Failure):
        with db(True) as c:
            r=fetch(c,'job_id',job); claim_check(r,b)
            if r['status'] in ('failed','completed','abandoned'): return proof(r)
            if r['status'] not in ('running','stalled'): raise HTTPException(409,'Invalid job state')
            c.execute("UPDATE jobs SET status='failed',error=?,updated=? WHERE job_id=?",(b.error_code,time.time(),job))
            reply=proof(fetch(c,'job_id',job))
        wake_worker()
        return reply
    @app.post('/admin/jobs/{job}/abandon')
    def abandon(job:str):
        with db(True) as c:
            r=fetch(c,'job_id',job)
            if r['status'] not in ('failed','stalled'): raise HTTPException(409,'Only a failed job may be abandoned')
            c.execute("UPDATE jobs SET status='abandoned',error='OPERATOR_ABANDONED_NO_REPLAY',updated=? WHERE job_id=?",(time.time(),job))
            return proof(fetch(c,'job_id',job))
    return app
