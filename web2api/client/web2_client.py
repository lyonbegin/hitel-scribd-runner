"""Fly deployment client; public test HTTP interface."""
import base64, hashlib, json, os, urllib.request, urllib.error, urllib.parse
class Blocked(Exception): pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def http(path,body=None):
    base=os.environ['HITEL_FLY_API'].rstrip('/')
    u=urllib.parse.urlsplit(base)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment: raise Blocked('HTTPS API URL required')
    req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json','Accept':'application/json'},method='GET' if body is None else 'POST')
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=45) as r: return r.status,json.load(r)
def get(path):
    try: return http(path)[1]
    except urllib.error.HTTPError as e:
        if e.code==404: return None
        raise

def submit(p,b,text):
    code,obj=http('/isolated/tasks/'+p['task_id']+'/chat',{'request_id':b['request_id'],'room_name':b['room_name'],'text':text})
    if code!=202 or obj.get('accepted') is not True: raise Blocked('Not accepted')
    return obj

def result(job,r):
    if r.get('verified_live') is not True or r.get('source')!='authorized_web2': raise Blocked('Live Web2 evidence missing')
    n=r.get('result_length_bytes'); h=r.get('result_sha256')
    if type(n) is not int or not 0<n<=2_000_000 or not isinstance(h,str): raise Blocked('Result proof missing')
    raw=r['result_text'].encode() if isinstance(r.get('result_text'),str) else bytearray()
    while len(raw)<n and not isinstance(r.get('result_text'),str):
        c=get('/jobs/'+job+'/result?offset='+str(len(raw))+'&limit=65536')
        if not c or c.get('job_id')!=job or c.get('room_id')!=r.get('room_id') or c.get('offset')!=len(raw) or c.get('result_sha256')!=h or c.get('result_length_bytes')!=n: raise Blocked('Chunk identity')
        v=base64.b64decode(c['content_base64'],validate=True)
        if not v or len(v)!=c.get('bytes_returned') or c.get('next_offset')!=len(raw)+len(v) or len(raw)+len(v)>n: raise Blocked('Chunk size')
        raw.extend(v)
    if len(raw)!=n or hashlib.sha256(raw).hexdigest()!=h: raise Blocked('Result hash')
    return raw.decode()
