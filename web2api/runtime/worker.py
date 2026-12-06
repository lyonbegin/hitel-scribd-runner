"""Single authorized local adapter worker. Never replays a model POST."""
import json, logging, os, re, time, urllib.request, urllib.error
from pathlib import Path
from contextlib import contextmanager
LOG=logging.getLogger('hitel.worker')
LOCAL='http://127.0.0.1:8080'
UPSTREAM='http://127.0.0.1:18080'
class Uncertain(RuntimeError): pass
@contextmanager
def single_worker(root):
    """The Linux supervisor runs one send/recovery loop for this journal."""
    import fcntl
    with (Path(root)/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try: yield
        finally: fcntl.flock(lock,fcntl.LOCK_UN)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw): return None

def call(base,path,body=None,timeout=20,method=None):
    headers={'Accept':'application/json'}
    if body is not None: headers['Content-Type']='application/json'
    data=None if body is None else json.dumps(body,ensure_ascii=False).encode()
    req=urllib.request.Request(base+path,data=data,headers=headers,method=method)
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=timeout) as r:
        raw=r.read(10_000_001)
        if len(raw)>10_000_000: raise Uncertain('RESPONSE_LIMIT')
        return json.loads(raw)

def save(path,obj):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(obj,f,ensure_ascii=False); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,path)
    fd=os.open(path.parent,os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)

def evidence(obj):
    if not isinstance(obj,dict): raise Uncertain('INVALID_RESPONSE')
    cid=obj.get('conversation_id'); rid=obj.get('id'); choices=obj.get('choices')
    if not isinstance(cid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',cid): raise Uncertain('MISSING_CONVERSATION_ID')
    if not isinstance(rid,str) or not re.fullmatch(r'chatcmpl-[A-Za-z0-9_-]{8,128}',rid): raise Uncertain('MISSING_RESPONSE_ID')
    if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict): raise Uncertain('INVALID_CHOICES')
    c=choices[0]; m=c.get('message')
    if c.get('finish_reason')!='stop' or not isinstance(m,dict) or m.get('role')!='assistant': raise Uncertain('INCOMPLETE_RESPONSE')
    text=m.get('content')
    if not isinstance(text,str) or not text.strip() or text.startswith('[Non-text response generated') or len(text.encode())>2_000_000: raise Uncertain('INVALID_TEXT')
    return {'result_text':text,'source':'authorized_web2','chatgpt_send_confirmed':True,'assistant_reply_observed':True,'upstream_conversation_id':cid,'upstream_response_id':rid,'finish_reason':'stop'}

def ready(call_fn=call):
    try:
        h=call_fn(UPSTREAM,'/health')
        return h.get('status') in ('starting','healthy') and h.get('chrome_running') is True and h.get('driver_connected') is True and h.get('composer_ready') is True and h.get('request_admission_ready', True) is True and h.get('open_breakers')==[]
    except Exception: return False

class Worker:
    def __init__(self,root,task,call_fn=call):
        self.root=Path(root); self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.task=task; self.call=call_fn
    def local(self,path,body=None): return self.call(LOCAL,path,body)
    def wait_for_work(self):
        # The timeout is a heartbeat/recovery safety net, not a fixed poll delay.
        return self.local('/worker/wait?wait_seconds=15',{'task_id':self.task}).get('ready') is True
    def identity(self,j): return {k:j[k] for k in ('claim_id','request_id','room_id')}
    def path(self,j):
        if not re.fullmatch(r'job_[a-f0-9]{32}',j.get('job_id','')): raise Uncertain('INVALID_JOB_ID')
        return self.root/(j['job_id']+'.json')
    def archive(self,path):
        # Retain failed/corrupt journals for diagnosis, outside the active scan.
        folder=self.root/'history'; folder.mkdir(mode=0o700,exist_ok=True)
        if path.exists(): path.replace(folder/(path.stem+'-'+str(time.time_ns())+'.json'))
    def reconcile(self,path,rec):
        j=rec['job']; ident=self.identity(j); job=j['job_id']
        if rec['phase']=='result':
            # Re-deliver the stored result only, never re-send the model prompt.
            self.local('/worker/jobs/'+job+'/complete',ident|rec['evidence'])
            path.unlink(); LOG.info('result delivered %s',job)
        else:
            self.local('/worker/jobs/'+job+'/fail',ident|{'error_code':rec.get('error','WORKER_RESTART_FAILED')})
            self.archive(path); LOG.warning('failed job retired %s',job)
    def recover(self,room_id=None):
        for p in sorted(self.root.glob('job_*.json')):
            try:
                rec=json.loads(p.read_text(encoding='utf-8'))
                if room_id and rec['job'].get('room_id')!=room_id: continue
                if self.path(rec['job'])!=p: raise ValueError('Journal identity mismatch')
                current=self.local('/integrations/v1/public/jobs/'+rec['job']['job_id'])
                if current['status'] in ('failed','abandoned'):
                    self.archive(p)
                else:
                    self.reconcile(p,rec)
            except (ValueError,KeyError,TypeError,Uncertain) as exc:
                if room_id: continue  # Only startup recovery may retire unidentifiable journals.
                LOG.warning('invalid journal archived %s type=%s',p.name,type(exc).__name__)
                self.archive(p)
            except urllib.error.HTTPError as exc:
                LOG.warning('journal rejected %s status=%s',p.name,exc.code)
                if exc.code in (400,404,409,422): self.archive(p)
            except Exception as exc:
                LOG.warning('journal delivery failed %s type=%s',p.name,type(exc).__name__)
        # This worker is synchronous and owns the deployment's only send loop.
        # No worker POST is in progress here; the adapter serializes browser sends.
        # Retire leftover attempts without resending their prompts, then run
        # the next queued job.
        retired=self.local('/worker/recover',{'task_id':self.task}|({'room_id':room_id} if room_id else {}))
        for job in retired.get('failed_jobs',[]):
            self.archive(self.path({'job_id':job}))
    def once(self):
        self.recover()
        if not ready(self.call): return 'upstream_not_ready'
        j=self.local('/worker/claim',{'task_id':self.task}).get('job')
        if not j: return 'idle'
        LOG.info('queue claim job=%s queue_wait_ms=%s',j['job_id'],j.get('queue_wait_ms'))
        path=self.path(j)
        if path.exists(): raise Uncertain('JOURNAL_CONFLICT')
        rec={'phase':'attempted','job':{k:j[k] for k in ('job_id','claim_id','request_id','room_id')}}
        save(path,rec)
        try:
            # First request for a room must start fresh; later requests explicitly
            # target its proven conversation. Keep the independent-task instruction
            # and never rely on the adapter's implicit "last conversation".
            cid=j.get('upstream_conversation_id')
            body={'model':'auto','stream':False,'messages':[{'role':'system','content':'Treat this as an independent request. Follow the task in the user message.'},{'role':'user','content':j['text']}]}
            if cid:
                if not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',cid): raise Uncertain('INVALID_ROOM_CONVERSATION')
                body['conversation_id']=cid
            LOG.info('conversation route=%s room=%s', 'reuse' if cid else 'fresh', j['room_id'])
            obj=self.call(UPSTREAM,'/v1/chat/completions',body,timeout=1100)
            proof=evidence(obj)
            if cid and proof['upstream_conversation_id']!=cid:
                raise Uncertain('ROOM_CONVERSATION_MISMATCH')
        except Exception as exc:
            code='UPSTREAM_HTTP_'+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else (str(exc) if isinstance(exc,Uncertain) else 'UPSTREAM_SEND_UNCERTAIN')
            if not re.fullmatch(r'[A-Z0-9_]{3,80}',code): code='UPSTREAM_SEND_UNCERTAIN'
            rec['error']=code; save(path,rec)
            self.reconcile(path,rec); return 'failed'
        rec={'phase':'result','job':rec['job'],'evidence':proof};save(path,rec)
        self.reconcile(path,rec); return 'completed'

def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(name)s %(levelname)s %(message)s')
    worker=Worker(os.environ.get('HITEL_WORKER_STATE','/data/worker-journal'),os.environ['HITEL_TASK_ID'])
    with single_worker(worker.root):
        while True:
            try:
                outcome=worker.once()
                if outcome=='idle':
                    worker.wait_for_work()
                elif outcome=='upstream_not_ready':
                    # Browser health can change without an enqueue event.
                    time.sleep(1)
            except Exception as e:
                LOG.warning('Worker attempt failed: %s',type(e).__name__)
                # Bound error retries without delaying healthy idle workers.
                time.sleep(1)
if __name__=='__main__': main()
