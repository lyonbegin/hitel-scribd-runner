"""Reconstructed HITEL HTTP contract; new isolated deployment, not original production server."""
import base64, hashlib, json, os, re, sqlite3, time, uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, Annotated
from threading import Condition
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, HTMLResponse
from starlette.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict
from runtime.room_delete import schema as deletion_schema, consume as consume_delete

PREFIX='/integrations/v1/public'
TASK=re.compile(r'^[a-z][a-z0-9-]{2,63}$')
RID=re.compile(r'^[A-Za-z0-9_-]{8,128}$')
MAX_RESULT=2_000_000

def create_app(db_path=None, allow_fixture=False):
    path=Path(db_path or os.environ.get('HITEL_DB','/data/hitel.sqlite3'))
    path.parent.mkdir(parents=True,exist_ok=True)
    # Single API process: SQLite is the durable queue; condition signals committed changes.
    queue_changed=Condition()
    epoch=uuid.uuid4().hex
    revision=0
    max_rooms=max(1,int(os.environ.get('HITEL_MAX_ROOM_TABS','4')))
    def wake_worker():
        nonlocal revision
        with queue_changed:
            revision+=1
            queue_changed.notify_all()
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
        c.executescript("""CREATE TABLE IF NOT EXISTS rooms(
          room_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, room_name TEXT NOT NULL,
          lifecycle TEXT NOT NULL, runtime_state TEXT NOT NULL, target_id TEXT,
          error TEXT, updated REAL NOT NULL, UNIQUE(task_id,room_name));
          CREATE UNIQUE INDEX IF NOT EXISTS room_target_unique ON rooms(target_id) WHERE target_id IS NOT NULL;
          CREATE INDEX IF NOT EXISTS room_lifecycle ON rooms(lifecycle,task_id);
          CREATE TABLE IF NOT EXISTS room_bootstrap(
            room_id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL,
            state TEXT NOT NULL, conversation_id TEXT UNIQUE,
            message_id TEXT, updated REAL NOT NULL);""")
        if "request_context" not in {r[1] for r in c.execute("PRAGMA table_info(room_bootstrap)")}:
            c.execute("ALTER TABLE room_bootstrap ADD COLUMN request_context TEXT")
        deletion_schema(c)
        # History-only rooms remain closed until explicitly used. Preserve every
        # accepted pending job during migration and never pre-open old test tabs.
        c.execute("""INSERT OR IGNORE INTO rooms(room_id,task_id,room_name,lifecycle,runtime_state,updated)
            SELECT room_id,task_id,room_name,CASE WHEN SUM(status IN ('queued','running'))>0
              THEN 'open' ELSE 'closed' END, 'pending',? FROM jobs GROUP BY room_id""",(time.time(),))
    app=FastAPI(title='HITEL Web2 HTTP API reconstruction',version='3.0.0',docs_url=None,redoc_url=None,openapi_url=None)
    # The static dashboard is hosted separately; only its room and request API
    # routes are eligible for CORS. Worker/admin endpoints are not exposed by it.
    dashboard_origins=[x.strip() for x in os.environ.get('HITEL_PAGES_ORIGINS','https://lyonbegin.github.io').split(',') if x.strip()]
    dashboard_paths=re.compile(r'^/integrations/v1/public/(?:isolated/tasks/[a-z0-9-]+/(?:status|chat|rooms(?:/[A-Za-z0-9_-]+(?:/(?:queue|close|reopen|delete))?)?)|requests/[A-Za-z0-9_-]+)$')
    class DashboardCORS:
        def __init__(self,app):
            self.app=app
            self.cors=CORSMiddleware(app,allow_origins=dashboard_origins,allow_methods=['GET','POST'],allow_headers=['Content-Type'],allow_credentials=False,max_age=600)
        async def __call__(self,scope,receive,send):
            target=self.cors if scope['type']=='http' and dashboard_paths.fullmatch(scope.get('path','')) else self.app
            await target(scope,receive,send)
    app.add_middleware(DashboardCORS)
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
    def room_transition(c,r):
        # The most recent proved user turn supersedes the verified startup turn.
        old=c.execute("""SELECT upstream_conversation_id,upstream_response_id FROM jobs
          WHERE task_id=? AND room_id=? AND status='completed'
          AND source='authorized_web2' AND sent=1 AND observed=1
          AND upstream_conversation_id IS NOT NULL AND upstream_response_id IS NOT NULL
          ORDER BY created DESC,rowid DESC LIMIT 1""",(r['task_id'],r['room_id'])).fetchone()
        if old:
            return old[0],old[1].removeprefix('chatcmpl-'),'complete'
        b=c.execute('SELECT * FROM room_bootstrap WHERE room_id=?',(r['room_id'],)).fetchone()
        if b and b['state']=='complete':
            return b['conversation_id'],b['message_id'],'complete'
        return None,None,b['state'] if b else 'pending'
    def room_conversation(c,r):
        return room_transition(c,r)[0]
    def conversation_owned_elsewhere(c,cid,room_id):
        return bool(c.execute("""SELECT 1 FROM jobs WHERE status='completed'
                  AND upstream_conversation_id=? AND room_id!=? LIMIT 1""",(cid,room_id)).fetchone()
             or c.execute("""SELECT 1 FROM room_bootstrap WHERE state='complete'
                  AND conversation_id=? AND room_id!=? LIMIT 1""",(cid,room_id)).fetchone())
    def room_key(task,name):
        return 'room_'+hashlib.sha256(json.dumps([task,name],ensure_ascii=False).encode()).hexdigest()[:32]
    def get_room(c,task,room):
        row=c.execute('SELECT * FROM rooms WHERE task_id=? AND room_id=?',(task,room)).fetchone()
        if row is None: raise HTTPException(404,'Room not found')
        return row
    def bootstrap_context(c,room_id):
        captured=c.execute("SELECT request_context FROM room_bootstrap WHERE room_id=? AND state='complete'",(room_id,)).fetchone()
        return json.loads(captured[0]) if captured and captured[0] else None
    def room_view(c,row):
        out=dict(row)
        out['conversation_id'],out['last_message_id'],out['bootstrap_state']=room_transition(c,row)
        out['bootstrap_request_context']=bootstrap_context(c,row['room_id'])
        out['deletion_state']=None
        deletion=c.execute('SELECT state FROM room_deletions WHERE room_id=?',(row['room_id'],)).fetchone()
        if deletion:out['deletion_state']=deletion[0]
        out['counts']={r[0]:r[1] for r in c.execute('SELECT status,count(*) FROM jobs WHERE task_id=? AND room_id=? GROUP BY status',(row['task_id'],row['room_id']))}
        return out
    def ensure_room(c,task,name):
        room=room_key(task,name)
        row=c.execute('SELECT * FROM rooms WHERE room_id=?',(room,)).fetchone()
        if row and row['lifecycle'] in ('closing','deleting','deleted'): raise HTTPException(409,'Room is closing or deleted; use a new name')
        if row and room_transition(c,row)[2]=='uncertain':
            raise HTTPException(409,'Room bootstrap requires reconciliation')
        if not row or row['lifecycle']=='closed':
            if c.execute("SELECT count(*) FROM rooms WHERE lifecycle NOT IN ('closed','deleted')").fetchone()[0]>=max_rooms:
                raise HTTPException(429,'Room capacity reached; close an idle room first')
            c.execute("""INSERT INTO rooms(room_id,task_id,room_name,lifecycle,runtime_state,updated)
                VALUES(?,?,?,'open','pending',?) ON CONFLICT(room_id) DO UPDATE SET
                lifecycle='open',runtime_state='pending',target_id=NULL,error=NULL,updated=excluded.updated""",
                (room,task,name,time.time()))
        return room
    class RoomName(BaseModel):
        model_config=ConfigDict(extra='forbid')
        room_name:str=Field(min_length=1,max_length=160)
        create_only:bool=False
    class DeleteRoom(BaseModel):
        model_config=ConfigDict(extra='forbid')
        conversation_id:str=Field(pattern=r'^[A-Za-z0-9_-]{8,128}$')
        authorization:str=Field(min_length=40,max_length=80)
    class RoomUpdate(BaseModel):
        model_config=ConfigDict(extra='forbid')
        task_id:str
        room_id:str
        runtime_state:str=Field(pattern=r'^(pending|opening|ready|running|error|closing|closed)$')
        target_id:str|None=None
        error:str|None=None
    class BootstrapContext(BaseModel):
        model_config=ConfigDict(extra='forbid',strict=True)
        path:Literal['/backend-api/f/conversation','/backend-api/conversation','/unauth-mweb/conversation/updates']
        mime:str=Field(max_length=160,pattern=r'^[a-zA-Z0-9.+/-]+(?:;[^\r\n]{1,80})?$')
        body_observed:bool
        body_decoded:bool
        turn_trigger:Literal['composer']|None=None
        client_prepare_state:Literal['success','failure']|None=None
        supported_encodings:list[Annotated[str,Field(pattern=r'^v[0-9]{1,3}$')]]|None=Field(default=None,max_length=8)
        request_conversation_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{8,128}$')
        request_parent_message_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{8,128}$')
        request_user_message_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{8,128}$')
        action:Literal['next','variant','continue']|None=None
        model:str|None=Field(default=None,pattern=r'^(auto|gpt-[a-zA-Z0-9.\-]{1,40}|o[1-9][a-zA-Z0-9.\-]{0,30})$')
        timezone:str|None=Field(default=None,pattern=r'^[A-Za-z_]+(?:/[A-Za-z_+0-9-]+){0,3}$',max_length=80)
        timezone_offset_min:int|None=Field(default=None,ge=-840,le=840)
        is_do_not_remember:bool|None=None
    class Bootstrap(BaseModel):
        model_config=ConfigDict(extra='forbid')
        task_id:str
        room_id:str
        target_id:str
        attempt_id:str
        conversation_id:str|None=None
        message_id:str|None=None
        request_context:BootstrapContext|None=None
    class Submit(BaseModel):
        model_config=ConfigDict(extra='forbid')
        request_id:str=Field(min_length=8,max_length=128)
        room_name:str=Field(min_length=1,max_length=160)
        text:str=Field(min_length=1,max_length=24000)
        room_id:str|None=None
    class TaskState(BaseModel):
        model_config=ConfigDict(extra='forbid')
        enabled:bool
    class Claim(BaseModel):
        model_config=ConfigDict(extra='forbid')
        task_id:str
        room_id:str|None=None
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
    @app.get('/admin/rooms',response_class=HTMLResponse)
    def room_dashboard():
        return HTMLResponse(Path(__file__).with_name('rooms.html').read_text(encoding='utf-8'),
                            headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
                                     'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})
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
                if existing['fingerprint']!=fp or (b.room_id is not None and existing['room_id']!=b.room_id): raise HTTPException(409,'Request ID reused with different input')
                return {'accepted':True,**proof(existing)}
            if c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]>=1000: raise HTTPException(429,'Queue full')
            if b.room_id is not None:
                selected=get_room(c,task,b.room_id)
                if selected['room_name']!=b.room_name or selected['lifecycle']!='open':
                    raise HTTPException(409,'Selected room is not open or name changed')
                if room_transition(c,selected)[2]=='uncertain':
                    raise HTTPException(409,'Room bootstrap requires reconciliation')
                room=selected['room_id']
            else:
                room=ensure_room(c,task,b.room_name)
            job='job_'+uuid.uuid4().hex; now=time.time()
            c.execute('INSERT INTO jobs(job_id,request_id,task_id,room_id,room_name,text,fingerprint,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',(job,b.request_id,task,room,b.room_name,b.text,fp,'queued',now,now))
            reply={'accepted':True,**proof(fetch(c,'job_id',job))}
        # Do not notify before the transaction commits.
        wake_worker()
        return reply
    @app.get(PREFIX+'/isolated/tasks/{task}/rooms')
    def list_rooms(task:str):
        task_id(task)
        with db() as c:
            if not c.execute('SELECT 1 FROM tasks WHERE id=?',(task,)).fetchone(): raise HTTPException(404,'Task not registered')
            return {'rooms':[room_view(c,r) for r in c.execute('SELECT * FROM rooms WHERE task_id=? ORDER BY room_name',(task,))],'max_open_rooms':max_rooms}
    @app.post(PREFIX+'/isolated/tasks/{task}/rooms',status_code=202)
    def open_room(task:str,b:RoomName):
        task_id(task)
        if not b.room_name.strip(): raise HTTPException(422,'Invalid room name')
        with db(True) as c:
            t=c.execute('SELECT enabled FROM tasks WHERE id=?',(task,)).fetchone()
            if not t or not t[0]: raise HTTPException(403,'Task not enabled')
            if b.create_only and c.execute('SELECT 1 FROM rooms WHERE task_id=? AND room_name=?',(task,b.room_name)).fetchone():
                raise HTTPException(409,'Room already exists; select or reopen it')
            room=ensure_room(c,task,b.room_name)
            out=room_view(c,get_room(c,task,room))
        wake_worker()
        return out
    @app.post(PREFIX+'/isolated/tasks/{task}/rooms/{room}/reopen',status_code=202)
    def reopen_room(task:str,room:str):
        task_id(task)
        with db(True) as c:
            row=get_room(c,task,room)
            if not c.execute('SELECT enabled FROM tasks WHERE id=?',(task,)).fetchone()[0]:
                raise HTTPException(403,'Task not enabled')
            if room_key(task,row['room_name'])!=room:
                raise HTTPException(409,'Legacy room identity needs reconciliation')
            rid=ensure_room(c,task,row['room_name'])
            out=room_view(c,get_room(c,task,rid))
        wake_worker()
        return out
    @app.get(PREFIX+'/isolated/tasks/{task}/rooms/{room}')
    def room_status(task:str,room:str):
        task_id(task)
        with db() as c: return room_view(c,get_room(c,task,room))
    @app.get(PREFIX+'/isolated/tasks/{task}/rooms/{room}/queue')
    def room_queue(task:str,room:str):
        task_id(task)
        with db() as c:
            get_room(c,task,room)
            return {'jobs':[proof(r) for r in c.execute("SELECT * FROM jobs WHERE task_id=? AND room_id=? AND status IN ('queued','running') ORDER BY created,rowid",(task,room))]}
    @app.post(PREFIX+'/isolated/tasks/{task}/rooms/{room}/close',status_code=202)
    def close_room(task:str,room:str):
        task_id(task)
        with db(True) as c:
            row=get_room(c,task,room)
            if row['lifecycle']=='open':
                if not c.execute('SELECT enabled FROM tasks WHERE id=?',(task,)).fetchone()[0] and c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status IN ('queued','running')",(room,)).fetchone():
                    raise HTTPException(409,'Enable the task before draining pending requests')
                c.execute("UPDATE rooms SET lifecycle='closing',updated=? WHERE room_id=?",(time.time(),room))
            out=room_view(c,get_room(c,task,room))
        wake_worker()
        return out
    @app.post(PREFIX+'/isolated/tasks/{task}/rooms/{room}/delete',status_code=202)
    def delete_room(task:str,room:str,b:DeleteRoom):
        task_id(task)
        with db(True) as c:
            row=get_room(c,task,room)
            if (row['lifecycle'] not in ('open','closed') or room_conversation(c,row)!=b.conversation_id
                    or conversation_owned_elsewhere(c,b.conversation_id,room)):
                raise HTTPException(409,'Room or conversation changed')
            if c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status IN ('queued','running')",(room,)).fetchone():
                raise HTTPException(409,'Room has active work')
            if not consume_delete(c,room,b.conversation_id,b.authorization):
                raise HTTPException(403,'Room deletion authorization invalid or expired')
            c.execute("UPDATE rooms SET lifecycle='deleting',updated=? WHERE room_id=?",(time.time(),room))
            out=room_view(c,get_room(c,task,room))
        wake_worker()
        return out
    @app.post('/worker/manager/snapshot')
    def manager_snapshot(after:str='',wait_seconds:float=Query(15,ge=0,le=20)):
        # The manager is the only browser owner; one long wait for all rooms.
        with db(True) as c:
            c.execute('INSERT INTO worker_state VALUES(1,?) ON CONFLICT(id) DO UPDATE SET heartbeat=excluded.heartbeat',(time.time(),))
        deadline=time.monotonic()+wait_seconds
        with queue_changed:
            while after==f'{epoch}:{revision}' and deadline>time.monotonic():
                queue_changed.wait(max(0,deadline-time.monotonic()))
            with db() as c:
                rows=c.execute("""SELECT r.*,t.enabled FROM rooms r JOIN tasks t ON t.id=r.task_id
                    WHERE r.lifecycle NOT IN ('closed','deleted') ORDER BY r.updated,r.room_id""").fetchall()
                return {'revision':f'{epoch}:{revision}','rooms':[room_view(c,r) for r in rows]}
    @app.post('/worker/manager/room')
    def manager_room(b:RoomUpdate):
        task_id(b.task_id)
        if b.target_id and not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',b.target_id): raise HTTPException(422,'Invalid target')
        with db(True) as c:
            row=get_room(c,b.task_id,b.room_id)
            if b.runtime_state=='closed':
                if row['lifecycle']!='closing' or c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status IN ('queued','running')",(b.room_id,)).fetchone():
                    raise HTTPException(409,'Cannot close room with active work')
                c.execute("UPDATE rooms SET lifecycle='closed',runtime_state='closed',target_id=NULL,error=NULL,updated=? WHERE room_id=?",(time.time(),b.room_id))
            elif row['lifecycle'] not in ('closed','deleted'):
                try:
                    c.execute("UPDATE rooms SET runtime_state=?,target_id=?,error=?,updated=? WHERE room_id=?",
                        (b.runtime_state,b.target_id,b.error,time.time(),b.room_id))
                except sqlite3.IntegrityError: raise HTTPException(409,'Target already owned by another room')
            out=room_view(c,get_room(c,b.task_id,b.room_id))
        wake_worker()
        return out
    @app.post('/worker/manager/bootstrap/start')
    def bootstrap_start(b:Bootstrap):
        if not RID.fullmatch(b.attempt_id):raise HTTPException(422,'Invalid bootstrap attempt')
        with db(True) as c:
            room=get_room(c,b.task_id,b.room_id)
            if room['target_id']!=b.target_id or room['lifecycle']!='open':
                raise HTTPException(409,'Bootstrap target mismatch')
            cid,mid,state=room_transition(c,room)
            if state!='pending':raise HTTPException(409,'Bootstrap already started')
            if c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status='running'",(b.room_id,)).fetchone():
                raise HTTPException(409,'Active user job')
            c.execute("INSERT INTO room_bootstrap(room_id,attempt_id,state,conversation_id,message_id,updated) VALUES(?,?,'attempted',NULL,NULL,?)",
                      (b.room_id,b.attempt_id,time.time()))
        return {'ok':True}
    @app.post('/worker/manager/bootstrap/complete')
    def bootstrap_complete(b:Bootstrap):
        if not RID.fullmatch(b.conversation_id or '') or not RID.fullmatch(b.message_id or ''):
            raise HTTPException(422,'Missing verified startup identities')
        if b.request_context is None:raise HTTPException(422,'Missing startup request observation')
        context=b.request_context.model_dump(exclude_none=True)
        if context.get('request_conversation_id') and context['request_conversation_id']!=b.conversation_id:
            raise HTTPException(409,'Bootstrap request conversation mismatch')
        if context['body_decoded'] and not context['body_observed']:
            raise HTTPException(422,'Invalid startup body observation')
        if not ('event-stream' in context['mime'] or 'ndjson' in context['mime']):
            raise HTTPException(422,'Invalid startup response type')
        context_json=json.dumps(context,sort_keys=True,separators=(',',':'))
        with db(True) as c:
            room=get_room(c,b.task_id,b.room_id)
            row=c.execute('SELECT * FROM room_bootstrap WHERE room_id=?',(b.room_id,)).fetchone()
            if not row or row['attempt_id']!=b.attempt_id or room['target_id']!=b.target_id:
                raise HTTPException(409,'Bootstrap identity mismatch')
            if row['state']=='complete':
                if row['conversation_id']!=b.conversation_id or row['message_id']!=b.message_id or row['request_context']!=context_json:
                    raise HTTPException(409,'Immutable bootstrap mismatch')
                return room_view(c,room)
            if row['state']!='attempted' or conversation_owned_elsewhere(c,b.conversation_id,b.room_id):
                raise HTTPException(409,'Bootstrap conversation ownership conflict')
            c.execute("UPDATE room_bootstrap SET state='complete',conversation_id=?,message_id=?,request_context=?,updated=? WHERE room_id=?",
                      (b.conversation_id,b.message_id,context_json,time.time(),b.room_id))
            out=room_view(c,room)
        wake_worker()
        return out
    @app.post('/worker/manager/bootstrap/fail')
    def bootstrap_fail(b:Bootstrap):
        with db(True) as c:
            room=get_room(c,b.task_id,b.room_id)
            row=c.execute('SELECT * FROM room_bootstrap WHERE room_id=?',(b.room_id,)).fetchone()
            if not row or row['attempt_id']!=b.attempt_id:
                raise HTTPException(409,'Bootstrap identity mismatch')
            if row['state']=='attempted':
                c.execute("UPDATE room_bootstrap SET state='uncertain',updated=? WHERE room_id=?",(time.time(),b.room_id))
                c.execute("UPDATE jobs SET status='failed',error='ROOM_BOOTSTRAP_UNCERTAIN',updated=? WHERE room_id=? AND status='queued'",(time.time(),b.room_id))
            out=room_view(c,room)
        wake_worker()
        return out
    @app.post('/worker/manager/wake')
    def manager_wake():
        wake_worker()
        return {'ok':True}
    @app.post('/worker/manager/reset')
    def manager_reset():
        # On startup the driver registry, not stale SQLite target IDs, is the authority.
        with db(True) as c:
            c.execute("UPDATE rooms SET target_id=NULL,runtime_state='pending',error=NULL WHERE lifecycle NOT IN ('closed','deleted')")
            c.execute("UPDATE room_deletions SET state='uncertain',updated=? WHERE state='attempted'",(time.time(),))
            c.execute("UPDATE rooms SET runtime_state='error',error='ROOM_DELETE_UNCERTAIN' WHERE lifecycle='deleting' AND room_id IN (SELECT room_id FROM room_deletions WHERE state='uncertain')")
            c.execute("UPDATE room_bootstrap SET state='uncertain',updated=? WHERE state='attempted'",(time.time(),))
            c.execute("UPDATE jobs SET status='failed',error='ROOM_BOOTSTRAP_UNCERTAIN',updated=? WHERE status='queued' AND room_id IN (SELECT room_id FROM room_bootstrap WHERE state='uncertain')",(time.time(),))
            c.execute("UPDATE rooms SET runtime_state='error',error='ROOM_BOOTSTRAP_UNCERTAIN' WHERE lifecycle='open' AND room_id IN (SELECT room_id FROM room_bootstrap WHERE state='uncertain')")
        wake_worker()
        return {'ok':True}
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
            if b.room_id:
                room=get_room(c,b.task_id,b.room_id)
                if os.environ.get('HITEL_ROOM_MANAGER')=='1' and room_transition(c,room)[2]!='complete':
                    return {'job':None,'reason':'bootstrap_not_complete'}
                if room['lifecycle'] in ('closed','deleting','deleted'): return {'job':None,'reason':'room_closed'}
                if c.execute("SELECT 1 FROM jobs WHERE room_id=? AND status='running' LIMIT 1",(b.room_id,)).fetchone(): return {'job':None,'reason':'active_room'}
                r=c.execute("SELECT j.* FROM jobs j JOIN tasks t ON t.id=j.task_id WHERE j.status='queued' AND t.enabled=1 AND j.task_id=? AND j.room_id=? ORDER BY j.created,j.rowid LIMIT 1",(b.task_id,b.room_id)).fetchone()
            else:
                # Legacy single-worker test/client compatibility. Production manager always claims by room.
                if os.environ.get('HITEL_ROOM_MANAGER')=='1': raise HTTPException(422,'Room required')
                if c.execute("SELECT 1 FROM jobs WHERE status='running' LIMIT 1").fetchone(): return {'job':None,'reason':'active_job'}
                r=c.execute("SELECT j.* FROM jobs j JOIN tasks t ON t.id=j.task_id WHERE j.status='queued' AND t.enabled=1 AND j.task_id=? ORDER BY j.created,j.rowid LIMIT 1",(b.task_id,)).fetchone()
            if not r: return {'job':None}
            cid=uuid.uuid4().hex
            c.execute("UPDATE jobs SET status='running',claim_id=?,updated=? WHERE job_id=?",(cid,now,r['job_id']))
            return {'job':{k:r[k] for k in ('job_id','request_id','task_id','room_id','room_name','text')}|{'claim_id':cid,'upstream_conversation_id':room_conversation(c,r),'parent_message_id':room_transition(c,r)[1],'bootstrap_request_context':bootstrap_context(c,r['room_id']),'queue_wait_ms':max(0,round((now-r['created'])*1000))}}
    @app.post('/worker/recover')
    def recover(b:Claim):
        """Called by the single worker between attempts, never during a POST.

        Stored results are delivered first. Any remaining claim belongs to an
        interrupted/failed attempt, including crashes before its journal write.
        """
        task_id(b.task_id)
        with db(True) as c:
            where="task_id=? AND status IN ('running','stalled')"
            args=(b.task_id,)
            if b.room_id: where+=" AND room_id=?";args+=(b.room_id,)
            rows=c.execute("SELECT job_id FROM jobs WHERE "+where,args).fetchall()
            c.execute("UPDATE jobs SET status='failed',error=COALESCE(error,'WORKER_RECOVERY_FAILED'),updated=? WHERE "+where,(time.time(),)+args)
            result={'failed_jobs':[r['job_id'] for r in rows]}
        if rows: wake_worker()
        return result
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
                if conversation_owned_elsewhere(c,b.upstream_conversation_id,r['room_id']):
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
