"""Independent native-click producer and asynchronous public PlaceDetail entity stream.
Original files and original region queue remain unchanged. No list-ID join for entity storage.
"""
import collections,contextlib,datetime,hashlib,inspect,json,os,pathlib,queue,re,sqlite3,threading,time,traceback,uuid
from urllib.parse import urlsplit
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def pid(x):
    return str(x) if isinstance(x,(str,int)) and not isinstance(x,bool) and re.fullmatch(r'[0-9]{4,20}',str(x)) else None
def ids(obj,keys=('id','placeId','businessId')):
    return {p for k in keys if (p:=pid(obj.get(k)))} if isinstance(obj,dict) else set()
def request_ids(op):
    v=op.get('variables',{}) if isinstance(op,dict) else {}
    return ids(v)|ids(v.get('input',{})) if isinstance(v,dict) else set()
def frame_id(url):
    path=urlsplit(url).path
    a=re.search(r'/[^/]+/([0-9]{4,20})(?:/|$)',path)
    return a.group(1) if a else None
EXCLUDED={'user','myprofile','userprofile','reviewer','reviewerprofile','userprofileimg','profileimage','authorization','cookie','password','token','accesstoken','refreshtoken','advertisement','advertisements','advertising','ad','ads','banner','banners','housebanners','noticehousebanners','coupon','coupons','unifiedcoupons','navertalk'}
def sanitize(x):
    if isinstance(x,dict):return {k:sanitize(v) for k,v in x.items() if str(k).replace('_','').lower() not in EXCLUDED}
    if isinstance(x,list):return [sanitize(v) for v in x]
    return x
def extract(raw,ops,frame):
    """Only genuine PlaceDetail entities. IDs are from this detail request/response, never list records."""
    arr=raw if isinstance(raw,list) else [raw]; req=ops if isinstance(ops,list) else [ops]
    if len(arr)!=len(req):return [],'BATCH_LENGTH_MISMATCH'
    out=[]
    for index,(en,op) in enumerate(zip(arr,req)):
        if not isinstance(en,dict) or en.get('errors') or not isinstance(en.get('data'),dict):continue
        for root,obj in en['data'].items():
            if not isinstance(obj,dict) or obj.get('__typename')!='PlaceDetail':continue
            eids=ids(obj);rids=request_ids(op)
            if len(eids)>1 or len(rids)>1 or (eids and rids and eids!=rids) or (frame and eids and frame not in eids) or (frame and rids and frame not in rids):
                identity=None;state='IDENTITY_CONFLICT'
            elif eids:identity=next(iter(eids));state='ENTITY_ID'
            elif rids and frame and frame in rids:identity=frame;state='REQUEST_FRAME_ID'
            else:identity=None;state='UNATTRIBUTED'
            cleaned=sanitize(obj); components={k:v for k,v in cleaned.items() if k not in ('__typename','id','placeId','businessId','apolloCacheId') and v is not None}
            if not components:state='EMPTY_ENTITY';identity=None
            out.append({'index':index,'operation':op.get('operationName') if isinstance(op,dict) else None,'root':root,'entity_id':identity,'identity_state':state,'entity_ids':sorted(eids),'request_ids':sorted(rids),'frame_id':frame,'payload':cleaned,'components':components})
    return out,None
def base_entity(entity,frame):
    if not isinstance(entity,dict) or entity.get('__typename')!='PlaceDetailBase':return None
    entity_id=pid(entity.get('id'))
    if not entity_id or entity_id!=frame:return None
    if not isinstance(entity.get('name'),str) or not entity['name'].strip():return None
    core=[key for key in ('address','roadAddress','category','coordinate','phone','openingHours') if entity.get(key) not in (None,'',[],{})]
    if not core:return None
    return entity_id,sanitize(entity),core

class Stream:
    def __init__(self,root):
        self.dir=pathlib.Path(root)/'detail-stream-v1';self.dir.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.db=self.dir/'place-detail-stream.sqlite3';self.logfile=self.dir/'events.jsonl';self.status=self.dir/'status.json'
        self.q=queue.Queue(maxsize=1000);self.stop=object();self.stats=collections.Counter();self.lock=threading.Lock();self.failed=None
        self.worker=threading.Thread(target=self.work,daemon=True,name='place-detail-writer');self.worker.start()
        self.record('STREAM_START',pid=os.getpid())
        self.record('BASE_COLLECTION_ENABLED',source='APOLLO_STATE.PlaceDetailBase')
    def record(self,event,**kw):
        with self.lock:
            self.stats[event]+=1
            try:
                fd=os.open(str(self.logfile),os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
                with os.fdopen(fd,'a') as f:f.write(json.dumps({'time':utc(),'event':event,**kw},ensure_ascii=False,default=str)+'\n')
                if event in ('STREAM_START','BASE_COLLECTION_ENABLED','OBSERVER_READY','OBSERVER_ERROR','CLICK_SENT','CLICK_SKIPPED','ENTITY_STORED','BASE_STORED','BASE_ERROR','RESPONSE_NO_DETAIL','RESPONSE_ERROR','PAGE_PRODUCER_DONE','WRITER_ERROR','STREAM_STOP'):
                    tmp=self.status.with_suffix('.tmp')
                    with open(tmp,'w') as f:json.dump({'time':utc(),'pid':os.getpid(),'state':'ERROR' if self.failed else 'RUNNING','counts':dict(self.stats),'queue_size':self.q.qsize(),'error':self.failed},f,ensure_ascii=False)
                    os.chmod(tmp,0o600);os.replace(tmp,self.status)
            except OSError as exc:
                if not self.failed:self.failed=type(exc).__name__;print('DETAIL_STREAM_LOG_ERROR',self.failed,flush=True)
    def schema(self,c):
        c.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA busy_timeout=10000;
        CREATE TABLE IF NOT EXISTS detail_event(event_id TEXT PRIMARY KEY,request_id TEXT NOT NULL,observed_at TEXT,root TEXT,operation TEXT,entity_type TEXT NOT NULL,entity_id TEXT,identity_state TEXT NOT NULL,frame_id TEXT,entity_ids_json TEXT,request_ids_json TEXT,payload_json TEXT,sha256 TEXT);
        CREATE TABLE IF NOT EXISTS base_event(event_id TEXT PRIMARY KEY,entity_id TEXT NOT NULL,observed_at TEXT,source TEXT,frame_id TEXT,payload_json TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS place_base_entity(entity_id TEXT PRIMARY KEY,first_seen TEXT,last_seen TEXT,payload_json TEXT NOT NULL,sha256 TEXT NOT NULL,event_id TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS detail_event_entity ON detail_event(entity_id,observed_at);
        CREATE TABLE IF NOT EXISTS place_entity(entity_id TEXT PRIMARY KEY,first_seen TEXT,last_seen TEXT,observations INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS place_component(entity_id TEXT NOT NULL,component TEXT NOT NULL,value_json TEXT NOT NULL,last_seen TEXT,event_id TEXT NOT NULL,PRIMARY KEY(entity_id,component),FOREIGN KEY(entity_id) REFERENCES place_entity(entity_id));
        """)
    def work(self):
        try:
            with sqlite3.connect(self.db,timeout=15) as c:
                self.schema(c);os.chmod(self.db,0o600)
                while True:
                    item=self.q.get()
                    try:
                        if item is self.stop:return
                        self.process(c,item)
                    except Exception as exc:
                        self.record('WRITER_ERROR',error=type(exc).__name__,message=str(exc)[:300],request_id=item.get('request_id') if isinstance(item,dict) else None)
                    finally:self.q.task_done()
        except Exception as exc:self.failed=type(exc).__name__;self.record('WRITER_ERROR',error=self.failed,message=str(exc)[:300])
    def process(self,c,item):
        if item.get('kind')=='base':
            found=base_entity(item['entity'],item['frame_id'])
            if not found:self.record('BASE_ERROR',reason='INVALID_BASE_ENTITY');return
            entity_id,value,core=found
            payload=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
            sha=hashlib.sha256(payload.encode()).hexdigest()
            event_id=hashlib.sha256((entity_id+':'+sha).encode()).hexdigest()
            with c:
                c.execute('INSERT OR IGNORE INTO base_event VALUES(?,?,?,?,?,?,?)',(event_id,entity_id,item['time'],'APOLLO_STATE.PlaceDetailBase',item['frame_id'],payload,sha))
                c.execute('INSERT INTO place_base_entity VALUES(?,?,?,?,?,?) ON CONFLICT(entity_id) DO UPDATE SET last_seen=excluded.last_seen,payload_json=excluded.payload_json,sha256=excluded.sha256,event_id=excluded.event_id',(entity_id,item['time'],item['time'],payload,sha,event_id))
            self.record('BASE_STORED',entity_id=entity_id,fields=sorted(value),core=core,payload_sha256=sha)
            return
        raw=json.loads(item['body']);out,reason=extract(raw,item['ops'],item['frame_id'])
        if not out:
            rootnames=[]
            for e in raw if isinstance(raw,list) else [raw]:
                if isinstance(e,dict) and isinstance(e.get('data'),dict):rootnames.extend(e['data'])
            self.record('RESPONSE_NO_DETAIL',request_id=item['request_id'],reason=reason or 'NO_PLACEDETAIL_ENTITY',roots=sorted(set(rootnames)));return
        for x in out:
            payload=json.dumps(x['payload'],ensure_ascii=False,sort_keys=True,separators=(',',':'));sha=hashlib.sha256(payload.encode()).hexdigest()
            event_id=hashlib.sha256((item['request_id']+':'+str(x['index'])+':'+x['root']).encode()).hexdigest()
            with c:
                cur=c.execute('INSERT OR IGNORE INTO detail_event VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(event_id,item['request_id'],item['time'],x['root'],x['operation'],'PlaceDetail',x['entity_id'],x['identity_state'],x['frame_id'],json.dumps(x['entity_ids']),json.dumps(x['request_ids']),payload,sha))
                if cur.rowcount and x['entity_id']:
                    c.execute('INSERT INTO place_entity VALUES(?,?,?,1) ON CONFLICT(entity_id) DO UPDATE SET last_seen=excluded.last_seen,observations=observations+1',(x['entity_id'],item['time'],item['time']))
                    for k,v in x['components'].items():
                        c.execute('INSERT INTO place_component VALUES(?,?,?,?,?) ON CONFLICT(entity_id,component) DO UPDATE SET value_json=excluded.value_json,last_seen=excluded.last_seen,event_id=excluded.event_id',(x['entity_id'],k,json.dumps(v,ensure_ascii=False),item['time'],event_id))
            self.record('ENTITY_STORED',request_id=item['request_id'],event_id=event_id,entity_id=x['entity_id'],identity_state=x['identity_state'],components=sorted(x['components']),payload_sha256=sha)
    def submit_base(self,entity,frame):
        if self.failed:return False
        try:
            self.q.put_nowait({'kind':'base','entity':entity,'frame_id':frame,'time':utc()})
            return True
        except queue.Full:self.record('BASE_ERROR',reason='QUEUE_FULL');return False
    def submit(self,item):
        if self.failed:self.record('RESPONSE_ERROR',reason='WRITER_UNAVAILABLE');return
        try:self.q.put_nowait(item);self.record('RESPONSE_ENQUEUED',request_id=item['request_id'],bytes=len(item['body']))
        except queue.Full:self.record('RESPONSE_ERROR',reason='QUEUE_FULL',request_id=item['request_id'])
    def close(self):
        if self.worker.is_alive():
            self.q.put(self.stop,timeout=10);self.worker.join(timeout=30)
        self.record('STREAM_STOP',writer_alive=self.worker.is_alive())
def attach_listener(stream,ctx,page):
    requests={}
    def on_request(req):
        try:
            u=urlsplit(req.url);rf=req.frame
            if u.hostname!='pcmap-api.place.naver.com' or u.path!='/graphql' or req.method!='POST' or rf.page!=page or rf.name!='entryIframe':return
            x=uuid.uuid4().hex
            requests[req]={'request_id':x,'time':utc(),'frame_id':frame_id(rf.url),'ops':req.post_data_json}
            stream.record('DETAIL_REQUEST_STARTED',request_id=x,frame_id=requests[req]['frame_id'])
        except Exception as exc:stream.record('RESPONSE_ERROR',reason='REQUEST_METADATA',error=type(exc).__name__)
    def on_finished(req):
        item=requests.pop(req,None)
        if item is None:return
        try:
            resp=req.response()
            if resp is None or resp.status!=200 or 'json' not in resp.headers.get('content-type','').lower():
                stream.record('RESPONSE_ERROR',request_id=item['request_id'],reason='NON_JSON_OR_HTTP',status=resp.status if resp else None);return
            if int(resp.headers.get('content-length','0') or 0)>2000000:
                stream.record('RESPONSE_ERROR',request_id=item['request_id'],reason='BODY_SIZE_LIMIT');return
            item['body']=resp.body()
            if len(item['body'])>2000000:stream.record('RESPONSE_ERROR',request_id=item['request_id'],reason='BODY_SIZE_LIMIT');return
            stream.submit(item)
        except Exception as exc:stream.record('RESPONSE_ERROR',request_id=item['request_id'],reason='BODY_READ',error=type(exc).__name__)
    def on_failed(req):
        item=requests.pop(req,None)
        if item:stream.record('RESPONSE_ERROR',request_id=item['request_id'],reason='NATIVE_REQUEST_FAILED')
    ctx.on('request',on_request);ctx.on('requestfinished',on_finished);ctx.on('requestfailed',on_failed)
    def detach():
        ctx.remove_listener('request',on_request);ctx.remove_listener('requestfinished',on_finished);ctx.remove_listener('requestfailed',on_failed)
        if requests:stream.record('INFLIGHT_AT_OBSERVER_END',count=len(requests))
    return detach

class BrowserObserver:
    def __init__(self,stream,port):
        self.stream=stream;self.port=port;self.stop=threading.Event();self.ready=threading.Event();self.error=None
        self.thread=threading.Thread(target=self.run,daemon=True,name='place-browser-observer');self.thread.start()
        if not self.ready.wait(20) or self.error:raise RuntimeError('DETAIL_OBSERVER_START_FAILED:'+str(self.error))
    def run(self):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser=pw.chromium.connect_over_cdp('http://127.0.0.1:'+str(self.port),timeout=15000)
                candidates=[(ctx,p) for ctx in browser.contexts for p in ctx.pages if urlsplit(p.url).hostname=='map.naver.com']
                if len(candidates)!=1:raise RuntimeError('DETAIL_OBSERVER_PORTAL_NOT_UNIQUE')
                ctx,page=candidates[0];detach=attach_listener(self.stream,ctx,page)
                self.stream.record('OBSERVER_READY',port=self.port);self.ready.set()
                try:
                    last_digest=None
                    next_check=0.0
                    while not self.stop.is_set():
                        page.wait_for_timeout(250)
                        if not hasattr(self.stream,'submit_base') or time.monotonic()<next_check:continue
                        next_check=time.monotonic()+0.5
                        if (self.stream.dir.parent/'database-v1/site-probe-stop.json').exists():continue
                        try:
                            f=page.frame(name='entryIframe')
                            if not f or urlsplit(f.url).hostname!='pcmap.place.naver.com':continue
                            identity=frame_id(f.url)
                            if not identity:continue
                            value=f.evaluate("(id) => {const s=window.__APOLLO_STATE__;return s && s['PlaceDetailBase:'+id] || null}",identity)
                            if frame_id(f.url)!=identity or not base_entity(value,identity):continue
                            payload=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
                            digest=hashlib.sha256(payload.encode()).hexdigest()
                            if digest!=last_digest and self.stream.submit_base(value,identity):last_digest=digest
                        except Exception as exc:
                            self.stream.record('BASE_SNAPSHOT_READ_ERROR',error=type(exc).__name__)
                finally:detach()
                # Detach the Playwright client only; never close the browser, context or portal.
        except Exception as e:
            self.error=type(e).__name__+':'+str(e)[:180]
            self.stream.record('OBSERVER_ERROR',error=self.error);self.ready.set()
    def close(self):
        self.stop.set();self.thread.join(10)

def install(w,root,cadence=12.0,observer_port=None):
    stream=Stream(root)
    observer=BrowserObserver(stream,observer_port) if observer_port else None
    if observer:
        original_close=stream.close
        def close_stream():
            observer.close();original_close()
        stream.close=close_stream
    def producer(c,m,g,frame,sid,seq,event):
        rows=event['value']['businesses']['items'];targets={}
        for row in rows:
            x=m.w.pid(row.get('id') or row.get('placeId'));title=str(row.get('name') or '').strip()
            if x and title:targets[x]=title
        names=collections.Counter(targets.values());contract=m.CONTRACT.get(m.CURRENT_CATEGORY)
        clicked=0;errors=0;detach=None
        if observer is None:detach=attach_listener(stream,g.page.context,g.page)
        try:
            g.phase='detail'
            for i,(x,title) in enumerate(targets.items(),1):
                g.check()
                if observer and observer.error:raise RuntimeError('DETAIL_OBSERVER_FAILED:'+observer.error)
                if not contract:
                    stream.record('CLICK_SKIPPED',index=i,reason='NO_CATEGORY_UI_SELECTOR');errors+=1;continue
                try:
                    cur=g.page.frame(name='searchIframe')
                    if cur is None or urlsplit(cur.url).hostname not in m.ALLOWED:
                        stream.record('CLICK_SKIPPED',index=i,reason='SEARCH_FRAME_UNAVAILABLE');errors+=1;continue
                    selector,child=contract
                    link=w.resolve_detail_link(cur,selector,child,x,title,m,names[title]>1)
                    if link is None:
                        stream.record('CLICK_SKIPPED',index=i,reason='NO_UNIQUE_VISIBLE_LINK');errors+=1;continue
                    # UI locator identity is used only to open a visible row, never to associate response storage.
                    g.events.clear();g.shapes.clear();g.documents.clear()
                    t=time.monotonic();link.click(timeout=7000)
                    clicked+=1;stream.record('CLICK_SENT',index=i,ui_id=x,elapsed_ms=round((time.monotonic()-t)*1000))
                    # Fixed native-browser pacing; no response-completion, entity or database gate.
                    deadline=time.monotonic()+cadence
                    while time.monotonic()<deadline:
                        g.check();g.page.wait_for_timeout(min(500,round((deadline-time.monotonic())*1000)))
                except m.AccessStop:raise
                except Exception as exc:
                    errors+=1;stream.record('CLICK_SKIPPED',index=i,reason=type(exc).__name__,message=str(exc)[:180]);continue
            g.check()
        finally:
            if detach:detach()
        result={'target_rows':len(rows),'unique_targets':len(targets),'clicks_sent':clicked,'click_errors':errors}
        stream.record('PAGE_PRODUCER_DONE',**result);return result
    # Replace only the in-process task gate and old detail resume plan. Do not alter original source files.
    task=inspect.getsource(w.task)
    before="""        with stage('DETAIL_PAGE'):
            report=(fixture_click_detail_page if fixture else detail_page)(c,m,g,frame,sid,1,ev)
        log('DETAIL_PAGE_GATE_OK',page_id=pg,covered=report['covered'],resolved=report.get('resolved',report['covered']),review_null_only=report.get('review_null_only',0),partial=report['partial'],complete=report['complete'])"""
    after="""        with stage('DETAIL_CLICK_PRODUCER'):
            report=detail_page(c,m,g,frame,sid,1,ev)
        log('DETAIL_CLICKS_DISPATCHED',page_id=pg,**report)"""
    assert task.count(before)==1
    task=task.replace(before,"        log('DETAIL_CLICKS_DISPATCHED',page_id=pg,**report)")
    needle='        with stage("LIST_SQL_WRITE", rows=len(rows)):'
    assert task.count(needle)==1
    task=task.replace(needle,"        with stage('DETAIL_CLICK_PRODUCER'):\n            report=detail_page(c,m,g,frame,sid,1,ev)\n"+needle)
    run=inspect.getsource(w.run)
    start=run.index('        if jobs == 0:\n            candidates =')
    end=run.index('        i = 0',start)
    run=run[:start]+"        log('DETAIL_STREAM_MODE', legacy_detail_resume_disabled=True)\n"+run[end:]
    w.detail_page=producer
    exec(compile(task,w.__file__,'exec'),w.__dict__)
    exec(compile(run,w.__file__,'exec'),w.__dict__)
    print('DETAIL_STREAM_ACTIVE',stream.db,flush=True)
    return stream
