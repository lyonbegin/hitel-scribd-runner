"""Place detail diagnostics; preserves original collector logic and records local evidence."""
import ast, contextlib, datetime, functools, gzip, hashlib, inspect, json, os, pathlib, re, shutil, sys, time, traceback, types, uuid
from urllib.parse import urlsplit
def utc(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def shape(x, depth=0):
    if depth>3:return type(x).__name__
    if isinstance(x,dict):
        result={'type':'dict','keys':list(x.keys())[:80]}
        for k in ('id','placeId','businessId','operationName','root','code','status','message'):
            if k in x and isinstance(x[k],(str,int,float,bool,type(None))):result[k]=str(x[k])[:200]
        for k in ('data','errors','extensions','variables'):
            if k in x:result[k]=shape(x[k],depth+1)
        return result
    if isinstance(x,list):return {'type':'list','length':len(x),'first':[shape(v,depth+1) for v in x[:4]]}
    if isinstance(x,(int,float,bool,type(None))):return x
    if isinstance(x,str):return x[:400]
    return type(x).__name__
class Diagnostic:
    def __init__(self,root):
        self.root=pathlib.Path(root)/'diagnostics'/'detail-v1';self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.run=self.root/(datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+str(os.getpid()))
        self.run.mkdir(mode=0o700);self.raw=self.run/'raw';self.raw.mkdir(mode=0o700)
        self.events=self.run/'events.jsonl';self.page=None;self.attempt=None;self.total=0;self.failed=False;self.seq=0
    def write(self,event,**kw):
        try:
            obj={'time':utc(),'event':event,'page_trace_id':self.page['id'] if self.page else None,'attempt_id':self.attempt,**kw}
            fd=os.open(str(self.events),os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
            with os.fdopen(fd,'a',encoding='utf-8') as f:f.write(json.dumps(obj,ensure_ascii=False,default=str)+'\n')
        except Exception as e:
            if not self.failed:print('PLACE_DIAGNOSTIC_WRITE_ERROR',type(e).__name__,flush=True);self.failed=True
    def start(self,pid):
        self.attempt=uuid.uuid4().hex;self.write('ATTEMPT_START',place_id=pid)
    def req(self,req,r=None):
        try:
            u=urlsplit(req.url);f=urlsplit(req.frame.url)
            return {'host':u.hostname,'path':u.path,'method':req.method,'resource_type':req.resource_type,'frame_host':f.hostname,'frame_path':f.path,'frame_name':req.frame.name,'http_status':r.status if r else None,'content_type':r.headers.get('content-type') if r else None,'content_length':r.headers.get('content-length') if r else None}
        except Exception as e:return {'metadata_error':type(e).__name__}
    def observe(self,pid,req,r=None,decision=None):
        meta=self.req(req,r)
        if meta.get('resource_type') not in ('document','fetch','xhr') or (meta.get('resource_type')!='document' and meta.get('path')!='/graphql'):return
        self.write('DETAIL_HTTP_OBSERVED',place_id=pid,decision=decision,**meta)
    def payload(self,pid,r,req,raw):
        try:
            self.seq+=1
            ident=f'{self.attempt}-{self.seq:05d}'
            body=None;source='parsed_json'
            try:body=r.body();source='response_body_bytes'
            except Exception as e:self.write('RAW_BODY_UNAVAILABLE',place_id=pid,reason=type(e).__name__)
            if body is None:body=json.dumps(raw,ensure_ascii=False,separators=(',',':')).encode()
            post=req.post_data_json
            if self.total+len(body)>5*1024**3 or shutil.disk_usage(self.root).free<1024**3:
                self.write('RAW_STORAGE_LIMIT',place_id=pid,response_trace_id=ident,bytes=len(body));return ident
            file=self.raw/(ident+'.json.gz');out=gzip.compress(body,compresslevel=3)
            fd=os.open(str(file),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as f:f.write(out)
            self.total+=len(body)
            self.write('DETAIL_RAW_JSON',place_id=pid,response_trace_id=ident,file=str(file.relative_to(self.run)),bytes=len(body),sha256=hashlib.sha256(body).hexdigest(),source=source,request_shape=shape(post),response_shape=shape(raw),**self.req(req,r))
            return ident
        except Exception as e:self.write('RAW_BODY_WRITE_ERROR',place_id=pid,reason=type(e).__name__,message=str(e));return None
    def parser(self,fn,raw,body,pid,project):
        lines,start=inspect.getsourcelines(fn)
        target=fn.__code__
        def wrapped_project(*a,**kw):
            self.write('PROJECTION_INPUT',place_id=pid,args=[shape(v) for v in a],kwargs={k:shape(v) for k,v in kw.items()})
            try:r=project(*a,**kw)
            except Exception as e:self.write('PROJECTION_EXCEPTION',place_id=pid,error=type(e).__name__,message=str(e),stack=traceback.format_exc());raise
            self.write('PROJECTION_OUTPUT',place_id=pid,output=shape(r))
            return r
        old=sys.gettrace()
        def tracer(frame,event,arg):
            if frame.f_code is not target:return None
            if event in ('line','return','exception'):
                locals_view={k:shape(v) for k,v in frame.f_locals.items() if k not in ('raw','payload','data','body','project','projector') and isinstance(v,(str,int,float,bool,type(None),dict,list))}
                row={'place_id':pid,'line':frame.f_lineno,'code':lines[frame.f_lineno-start].strip() if 0<=frame.f_lineno-start<len(lines) else '', 'vars':locals_view}
                if event=='exception':row.update(error=arg[0].__name__,message=str(arg[1]))
                if event=='return':row['output']=shape(arg)
                self.write('PARSER_'+event.upper(),**row)
            return tracer
        try:
            if old is None:sys.settrace(tracer)
            result=fn(raw,body,pid,wrapped_project)
            self.write('PARSER_FINAL',place_id=pid,roots=list(result),root_shapes={k:shape(v) for k,v in result.items()})
            return result
        except Exception as e:self.write('PARSER_FAILURE',place_id=pid,error=type(e).__name__,message=str(e),stack=traceback.format_exc());raise
        finally:
            if old is None:sys.settrace(None)
def install(w,root):
    d=Diagnostic(root)
    pub=w.public_v13
    original=pathlib.Path(pub.__file__).read_text()
    assert hashlib.sha256(original.encode()).hexdigest()=='a5bd80a4102dd75912ec60dbd90a84f90616ffc4d0ff89dc4124be8c1f31f0bf','unexpected original public module'
    def replace(a,b):
        nonlocal original
        assert original.count(a)==1,('diagnostic hook mismatch',a)
        original=original.replace(a,b)
    replace("    g.check()\n    page=g.page.context.new_page();ctx=page.context","    _diag.start(pid)\n    g.check()\n    page=g.page.context.new_page();ctx=page.context")
    replace("        if u.hostname not in HOSTS:return\n        if r.status", "        if u.hostname not in HOSTS:return\n        _diag.observe(pid,r.request,r,'response')\n        if r.status")
    replace("        if u.hostname=='pcmap-api.place.naver.com' and u.path=='/graphql' and req.method=='POST' and frame_id(req.frame.url)==pid:pending.append(req)", "        if u.hostname=='pcmap-api.place.naver.com' and u.path=='/graphql':\n            _diag.observe(pid,req,None,'eligible' if req.method=='POST' and frame_id(req.frame.url)==pid else 'frame_or_method_mismatch')\n        if u.hostname=='pcmap-api.place.naver.com' and u.path=='/graphql' and req.method=='POST' and frame_id(req.frame.url)==pid:pending.append(req)")
    replace("                    if r is None or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():continue\n                    if int(r.headers.get('content-length','0') or 0)>2000000:continue\n                    data=project_batch(r.json(),req.post_data_json,pid,m.w.project)", "                    if r is None or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():\n                        _diag.write('BODY_REJECTED',place_id=pid,reason='RESPONSE_MISSING_HTTP_OR_CONTENT_TYPE',**_diag.req(req,r));continue\n                    if int(r.headers.get('content-length','0') or 0)>2000000:\n                        _diag.write('BODY_REJECTED',place_id=pid,reason='CONTENT_LENGTH_LIMIT',**_diag.req(req,r));continue\n                    try:raw=r.json()\n                    except Exception:\n                        _diag.payload(pid,r,req,None)\n                        raise\n                    _diag.payload(pid,r,req,raw)\n                    data=_diag.parser(project_batch,raw,req.post_data_json,pid,m.w.project)")
    replace("                    log('DETAIL_PUBLIC_BODY_ERROR',place_id=pid,error=type(exc).__name__)", "                    _diag.write('DETAIL_BODY_EXCEPTION',place_id=pid,error=type(exc).__name__,message=str(exc),stack=traceback.format_exc())\n                    log('DETAIL_PUBLIC_BODY_ERROR',place_id=pid,error=type(exc).__name__)")
    replace("            if time.monotonic()>=deadline:raise RuntimeError('PUBLIC_DETAIL_JSON_NOT_CONFIRMED')","            if time.monotonic()>=deadline:\n                _diag.write('DETAIL_VERIFICATION_TIMEOUT',place_id=pid,expected_id=pid,document_ids=sorted(docs),current_frames=[{'name':f.name,'host':urlsplit(f.url).hostname,'path':urlsplit(f.url).path,'id':frame_id(f.url)} for f in page.frames],roots=sorted(results),null_roots=[k for k,v in results.items() if v is None],pending=len(pending),denied=denied,elapsed_ms=round((time.monotonic()-started)*1000))\n                raise RuntimeError('PUBLIC_DETAIL_JSON_NOT_CONFIRMED')")
    # Preserve the unmodified module and its source on disk; instrument just this process.
    mod=types.ModuleType(pub.__name__+'_diagnostic');mod.__file__=pub.__file__;mod.__package__=pub.__package__
    mod.__dict__.update(_diag=d,traceback=traceback)
    exec(compile(original,pub.__file__,'exec'),mod.__dict__)
    w.public_v13=mod
    log_original=w.log
    def log(event,*a,**kw):
        if event.startswith('DETAIL_') or event.startswith('POST_') or event.startswith('PRODUCTION_SCOPE'):
            if d.page and event=='DETAIL_PROGRESS':d.page['attempted'].add(str(kw.get('place_id')))
            d.write(event,**kw)
        return log_original(event,*a,**kw)
    w.log=log
    evidence_original=w.detail_evidence
    def evidence(c,pid):
        ans=evidence_original(c,pid)
        if d.page:d.page['evidence'][str(pid)]=ans
        return ans
    w.detail_evidence=evidence
    page_original=w.detail_page
    def page(c,m,g,frame,sid,seq,event):
        rows=event['value']['businesses']['items']; ids=[m.w.pid(row.get('id') or row.get('placeId')) for row in rows]
        d.page={'id':uuid.uuid4().hex,'ids':list(dict.fromkeys(ids)),'attempted':set(),'evidence':{}};d.attempt=None
        d.write('DETAIL_TRACE_PAGE_START',target_ids=d.page['ids'],snapshot_id=sid,seq=seq)
        try:return page_original(c,m,g,frame,sid,seq,event)
        except Exception as e:
            d.write('DETAIL_TRACE_PAGE_EXCEPTION',error=type(e).__name__,message=str(e),stack=traceback.format_exc());raise
        finally:
            p=d.page
            d.write('DETAIL_TRACE_PAGE_END',targets=p['ids'],attempted=sorted(p['attempted']),not_attempted=[x for x in p['ids'] if x not in p['attempted'] and not p['evidence'].get(x,{}).get('resolved')],evidence=p['evidence'])
            d.page=None;d.attempt=None
    w.detail_page=page
    print('PLACE_DETAIL_DIAGNOSTICS_ACTIVE',str(d.run),flush=True)
    return d
