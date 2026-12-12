"""Passive JSON evidence audit. No navigation, request generation, or production DB writes."""
import argparse,base64,collections,datetime,gzip,hashlib,json,os,pathlib,threading,time
import place_detail_stream as original
ROOT=pathlib.Path.home()/'HITEL-NaverPlace-9999'
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_json(path,data):
    temp=path.with_suffix('.tmp')
    with temp.open('w',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
    os.chmod(temp,0o600);os.replace(temp,path)
def summarize(raw):
    types=collections.Counter();paths=collections.Counter();candidate=[];roots=[]
    def walk(v,p):
        if isinstance(v,dict):
            t=v.get('__typename')
            if isinstance(t,str):
                types[t]+=1;paths[(p,t)]+=1
                if t=='PlaceDetail':candidate.append(p)
            for k,x in v.items():walk(x,p+'.'+k)
        elif isinstance(v,list):
            for x in v:walk(x,p+'[]')
    for en in raw if isinstance(raw,list) else [raw]:
        if isinstance(en,dict) and isinstance(en.get('data'),dict):
            roots+=list(en['data'].keys())
    walk(raw,'$')
    return dict(roots=sorted(set(roots)),types=dict(types),typename_paths=[{'path':p,'typename':t,'count':n} for (p,t),n in paths.items()],place_detail_paths=sorted(set(candidate)))
class Audit:
    def __init__(self,base,target,resume=False):
        self.base=base;self.target=target;self.counts=collections.Counter();self.types=collections.Counter();self.path_types=collections.Counter();self.roots=collections.Counter();self.lock=threading.Lock();self.done=threading.Event()
        self.base.mkdir(mode=0o700,parents=True,exist_ok=resume);(base/'raw').mkdir(mode=0o700,exist_ok=resume)
        self.index=base/'index.jsonl';self.log=base/'observer-events.jsonl'
        if resume and self.index.exists():
            for line in self.index.read_text().splitlines():
                x=json.loads(line);self.counts['captured']+=1;self.counts[x['outcome']]+=1
                if x['outcome']=='excluded':
                    self.roots[tuple(x.get('roots',[]))]+=1;self.types.update(x.get('types',{}))
                    for p in x.get('typename_paths',[]):self.path_types[(p['path'],p['typename'])]+=p['count']
                    if x.get('place_detail_paths'):self.counts['excluded_with_place_detail_nested']+=1
        if self.counts['excluded']>=target:self.done.set()
        self.status()
    def status(self):
        write_json(self.base/'status.json',{'time':utc(),'counts':dict(self.counts),'excluded_target':self.target,'excluded_root_groups':[[list(k),v] for k,v in self.roots.most_common()],'excluded_typenames':dict(self.types),'excluded_typename_paths':[{'path':p,'typename':t,'count':n} for (p,t),n in self.path_types.most_common()]})
    def record(self,event,**kw):
        # Request metadata only, not user-facing response contents.
        with self.lock:
            self.counts[event]+=1
            with self.log.open('a') as f:f.write(json.dumps({'time':utc(),'event':event,**kw},ensure_ascii=False)+'\n')
            os.chmod(self.log,0o600)
    def submit(self,item):
        with self.lock:
            body=item['body'];sha=hashlib.sha256(body).hexdigest()
            seq=self.counts['captured']+1
            rawfile=self.base/'raw'/('%06d-%s.json.gz'%(seq,sha[:12]))
            with gzip.open(rawfile,'wb') as f:f.write(body)
            os.chmod(rawfile,0o600)
            try:
                raw=json.loads(body);summary=summarize(raw)
                found,reason=original.extract(raw,item['ops'],item['frame_id'])
                outcome='accepted' if found else 'excluded'
            except Exception as e:
                outcome='parse_error';reason=type(e).__name__;summary={}
            self.counts['captured']+=1;self.counts[outcome]+=1
            ops=item['ops'] if isinstance(item['ops'],list) else [item['ops']]
            names=[v.get('operationName') for v in ops if isinstance(v,dict)]
            if outcome=='excluded':
                self.roots[tuple(summary['roots'])]+=1;self.types.update(summary['types'])
                for x in summary['typename_paths']:self.path_types[(x['path'],x['typename'])]+=x['count']
                if summary['place_detail_paths']:self.counts['excluded_with_place_detail_nested']+=1
            record=dict(time=utc(),request_time=item['time'],audit_request_id=item['request_id'],frame_id=item['frame_id'],operation_names=names,outcome=outcome,reason=reason or ('NO_PLACEDETAIL_ENTITY' if outcome=='excluded' else None),raw_file=str(rawfile.relative_to(self.base)),sha256=sha,bytes=len(body),**summary)
            with self.index.open('a') as f:f.write(json.dumps(record,ensure_ascii=False)+'\n')
            os.chmod(self.index,0o600)
            self.status()
            if self.counts['excluded']>=self.target:self.done.set()
def history(base):
    # Preserve exact prior 146 metadata. The old raw diagnostic belongs to a different run.
    events=[json.loads(x) for x in (ROOT/'detail-stream-v1/events.jsonl').read_text().splitlines() if x.strip()]
    first=[x for x in events if x['event']=='RESPONSE_NO_DETAIL'][:146]
    write_json(base/'historical_first_146_metadata.json',first)
    prior=[]
    groups=collections.Counter()
    for f in sorted((ROOT/'diagnostics/detail-v1').glob('*/raw/*.json.gz')):
        try:
            data=gzip.open(f,'rb').read();raw=json.loads(data)
            info=summarize(raw);groups.update(info['types'])
            prior.append(dict(source=str(f.relative_to(ROOT)),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data),**info))
        except (OSError,ValueError):continue
    write_json(base/'earlier_raw_inventory.json',prior)
    return {'historical_metadata':len(first),'earlier_raw_bodies':len(prior),'earlier_raw_typenames':dict(groups)}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--target',type=int,default=146);p.add_argument('--seconds',type=int,default=720);p.add_argument('--resume',action='store_true');a=p.parse_args()
    base=ROOT/'diagnostics/excluded-json-audit'/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    if a.resume:
        dirs=sorted((ROOT/'diagnostics/excluded-json-audit').glob('20*'))
        if dirs:base=dirs[-1]
    audit=Audit(base,a.target,resume=a.resume)
    print('AUDIT_PATH',base,flush=True)
    print('HISTORICAL_EVIDENCE',history(base),flush=True)
    if audit.done.is_set():
        print('AUDIT_TARGET_ALREADY_MET',dict(audit.counts),flush=True);raise SystemExit(0)
    observer=original.BrowserObserver(audit,9999)
    deadline=time.monotonic()+a.seconds
    try:
        while not audit.done.wait(15) and time.monotonic()<deadline:
            print('AUDIT_PROGRESS',dict(audit.counts),flush=True)
            if observer.error:break
    finally:observer.close();audit.status()
    print('AUDIT_FINAL',dict(audit.counts),'observer_error',observer.error,flush=True)
    print('EXCLUDED_ROOT_GROUPS',audit.roots.most_common(),flush=True)
    print('EXCLUDED_TYPENAMES',audit.types.most_common(),flush=True)
    print('EXCLUDED_WITH_PLACEDETAIL',audit.counts['excluded_with_place_detail_nested'],flush=True)
    print('AUDIT_PATH',base,flush=True)
