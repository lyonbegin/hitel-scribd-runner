"""Stable request ID, GET-first reconciliation, no automatic uncertain re-send."""
import hashlib, os, pathlib, re, time
import web2_client as upstream
class ContractError(ValueError): pass
class JobFailed(ContractError):
    def __init__(self,req,error):
        self.request_id=req; self.error_code=error
        super().__init__('Failed: '+req+'; '+str(error))
class ProjectPending(TimeoutError):
    def __init__(self,req): self.request_id=req; super().__init__('Pending: '+req+'; resume with identical request ID and prompt')
def approved_task():
    task=os.environ.get('HITEL_TASK_ID','artemis-web2-20261129')
    if not re.fullmatch(r'[a-z][a-z0-9-]{2,63}',task): raise ContractError('Invalid task ID')
    status=upstream.get('/isolated/tasks/'+task+'/status')
    if not status or status.get('task_id')!=task or status.get('enabled') is not True: raise ContractError('Task is not enabled by the new server administrator')
    return task

def complete(prompt,*,timeout=1200,transport=upstream,sleep=time.sleep,clock=time.monotonic):
    task=os.environ.get('HITEL_TASK_ID','artemis-web2-20261129')
    run=os.environ.get('ARTEMIS_REQUEST_ID','')
    if not re.fullmatch(r'[a-z][a-z0-9-]{2,63}',task) or not re.fullmatch(r'[A-Za-z0-9-]{8,64}',run): raise ContractError('Valid task and stable ARTEMIS_REQUEST_ID required')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>24000: raise ContractError('Invalid prompt')
    key=hashlib.sha256((task+'\0'+run+'\0'+prompt).encode()).hexdigest()
    req='hitel-artemis-'+key[:40]
    p=pathlib.Path(os.environ.get('HITEL_CLIENT_STATE',str(pathlib.Path.home()/'.hitel-web2-client')));p.mkdir(mode=0o700,parents=True,exist_ok=True)
    server_scope=hashlib.sha256(os.environ.get('HITEL_FLY_API','fixture').rstrip('/').encode()).hexdigest()[:16]
    marker=p/(server_scope+'-'+key+'.attempted')
    j=transport.get('/requests/'+req)
    if j is None:
        status=transport.get('/isolated/tasks/'+task+'/status')
        if not status or status.get('task_id')!=task or status.get('enabled') is not True: raise ContractError('Task not enabled')
        try:
            with marker.open('x',encoding='utf-8') as f: f.write(req);f.flush();os.fsync(f.fileno())
        except FileExistsError: raise ProjectPending(req)
        try: j=transport.submit({'task_id':task},{'request_id':req,'room_name':'HITEL-ARTEMIS-'+key[:24]},prompt)
        except Exception as exc: raise ProjectPending(req) from exc
    if not j or j.get('request_id')!=req or not str(j.get('job_id','')).startswith('job_') or not str(j.get('room_id','')).startswith('room_'): raise ContractError('Request identity mismatch')
    job,room=j['job_id'],j['room_id'];deadline=clock()+timeout
    while clock()<deadline:
        r=transport.get('/jobs/'+job)
        if not r or r.get('request_id')!=req or r.get('job_id')!=job or r.get('room_id')!=room: raise ContractError('Job identity mismatch')
        if r.get('status')=='completed':
            if not all(r.get(k) is True for k in ('result_ready','chatgpt_send_confirmed','assistant_reply_observed','verified_live')): raise ContractError('Completion evidence missing')
            return transport.result(job,r)
        if r.get('status') in ('failed','stalled','abandoned'): raise JobFailed(req,r.get('error') or r['status'])
        if r.get('status') not in ('queued','running'): raise ContractError('Unknown state')
        sleep(min(10,max(0,deadline-clock())))
    raise ProjectPending(req)
