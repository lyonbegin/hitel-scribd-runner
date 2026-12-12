"""Reproducible minimal Mac recovery, derived only from pinned V13 source.
No provider traffic or production DB writes during build.
"""
import argparse, ast, hashlib, os, shutil, tempfile
from pathlib import Path
MANIFEST='7713a34ec502e208b95be53b271813459ce1cffbd02d85792f655f544f21e3b2'
SCHEMA='1fd0af7747e014f1c1d1073a1ef1963415d93721eddab7e7f8eb541a83962d58'
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def replace(s, old, new):
    if s.count(old)!=1: raise ValueError('SOURCE_ANCHOR_MISMATCH: '+old[:90])
    return s.replace(old,new,1)
def function(s,name):
    return ast.dump(next(n for n in ast.parse(s).body if isinstance(n,ast.FunctionDef) and n.name==name))
def build(src,dst):
    src=src.resolve();dst=dst.resolve()
    if dst.exists(): raise FileExistsError(dst)
    if digest(src/'SOURCE_SHA256.txt')!=MANIFEST or digest(src/'schema-only.sql')!=SCHEMA:
        raise RuntimeError('ORIGINAL_MANIFEST_OR_SCHEMA_MISMATCH')
    rows=[line.split('  ',1) for line in (src/'SOURCE_SHA256.txt').read_text().splitlines()]
    if len(rows)!=18:raise RuntimeError('ORIGINAL_SOURCE_COUNT')
    dst.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        stage=Path(tmp)/'candidate';stage.mkdir()
        for h,rel in rows:
            p=src/rel
            if digest(p)!=h: raise RuntimeError('ORIGINAL_HASH_MISMATCH: '+rel)
            q=stage/rel;q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
        shutil.copy2(src/'schema-only.sql',stage/'schema-only.sql')
        def edit(rel,f):
            p=stage/rel;s=p.read_text();p.write_text(f(s),encoding='utf-8')
        edit('category_routes_v5.py', lambda s:s+"""
# Separate approved response data from browser transport. Unknown requests fail closed.
import re
from urllib.parse import quote, urlsplit
HOST='pcmap.place.naver.com'
API='pcmap-api.place.naver.com'
DATA_HOSTS={HOST,API}
STATIC_HOSTS={'g-place.pstatic.net','ncpt.naver.com','ntm.pstatic.net','ssl.pstatic.net','wtm.pstatic.net','search.pstatic.net'}
STATIC_TYPES={'script','stylesheet','image','font'}
ROUTES=dict(OBSERVED_ROUTES, 음식점='/restaurant/list')
LIST_PATHS=frozenset(ROUTES.values())
DETAIL_PATH=re.compile(r'/(?:place|restaurant|accommodation)/[0-9]{4,20}(?:/home)?/?$')
def host_is(url, host):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and u.netloc.lower() in (host,host+':443')
    except ValueError:return False
def same_host(url):return host_is(url,HOST)
def document_allowed(url):
    if not same_host(url):return False
    path=urlsplit(url).path
    return path in LIST_PATHS or bool(DETAIL_PATH.fullmatch(path))
def search_url(query,category):
    if not query.strip() or category not in ROUTES:raise ValueError('UNKNOWN_SEARCH_SCOPE')
    return 'https://'+HOST+ROUTES[category]+'?query='+quote(query,safe='')
def detail_url(pid):
    if not re.fullmatch(r'[0-9]{4,20}',pid):raise ValueError('INVALID_PLACE_ID')
    return 'https://'+HOST+'/place/'+pid+'/home'
def allow_request(url,kind,method='GET'):
    if same_host(url):
        if kind=='document':return method=='GET' and document_allowed(url)
        return method in ('GET','HEAD','POST') and kind in STATIC_TYPES|{'xhr','fetch'}
    if host_is(url,API):
        return urlsplit(url).path=='/graphql' and kind in {'xhr','fetch'} and method in ('GET','POST')
    return method in ('GET','HEAD') and kind in STATIC_TYPES and any(host_is(url,h) for h in STATIC_HOSTS)
def guard_page(page, transport=None):
    # transport is only for synthetic tests; normal mode never replays a request.
    def route_request(route):
        req=route.request
        host=urlsplit(req.url).hostname
        if allow_request(req.url,req.resource_type,req.method):
            if transport is None:route.continue_()
            else:transport(route)
        else:
            print('SCOPE_EXCLUDED_REQUEST host='+str(host)+' kind='+req.resource_type+' method='+req.method,flush=True)
            route.abort('blockedbyclient')
    page.route('**/*',route_request)
    return route_request
""")
        def runner(s):
            old=s
            s=replace(s,'from category_routes_v5 import OBSERVED_ROUTES','from category_routes_v5 import OBSERVED_ROUTES, DATA_HOSTS, search_url, document_allowed, LIST_PATHS, guard_page')
            s=replace(s,"    f = page.frame(name='searchIframe')\n    return f if f and urlsplit(f.url).hostname == ('127.0.0.1' if fixture else 'pcmap.place.naver.com') else None","    if not fixture:\n        f=page.main_frame\n        return f if document_allowed(f.url) and urlsplit(f.url).path in LIST_PATHS else None\n    f=page.frame(name='searchIframe')\n    return f if f and urlsplit(f.url).hostname=='127.0.0.1' else None")
            s=replace(s,"        url = (fixture_base if fixture else 'https://map.naver.com') + '/p/search/' + quote(scope['query'], safe='')","        url = fixture_base + '/p/search/' + quote(scope['query'], safe='') if fixture else search_url(scope['query'],scope['category'])")
            s=replace(s,'        diagnostics = BrowserTrace(page, log, m.ALLOWED)','        if not fixture:\n            guard_page(page)\n        diagnostics = BrowserTrace(page, log, m.ALLOWED)')
            s=replace(s,"            log('NAVIGATION_HTTP', status=response.status if response else None, wait_until=\"commit\")","            log('NAVIGATION_HTTP', status=response.status if response else None, wait_until=\"commit\")\n            g.check()\n            if not fixture and (response is None or response.status!=200 or not document_allowed(response.url)):\n                raise RuntimeError('PCMAP_DOCUMENT_NOT_CONFIRMED')")
            # Keep the original detail loop, ID checks and SQL. Native-only policy,
            # no replay of stored descriptors (including built-in descriptor).
            s=replace(s,'    requests=post_v9.load_requests()','    requests={}\n    log("DETAIL_TRANSPORT_POLICY", mode="NATIVE_PUBLIC_ONLY", descriptor_replay=False)')
            # Do not permit automatic continuation after unconfirmed page evidence.
            start=s.index("                except Exception as exc:",s.index("result = task(c, m, context, existing_page=page)"))
            end=s.index("            log('CDP_DISCONNECTED'",start)
            s=s[:start]+"                except Exception:\n                    raise  # stop on unresolved page evidence\n"+s[end:]
            s=replace(s,"def run(db, jobs, cdp_port=9555):","def run(db, jobs, cdp_port=9566):")
            s=replace(s,"    from cdp_attach import attach\n    with stage('CONFIGURE', db=db):","    from cdp_attach import attach\n    if sys.platform=='darwin':\n        home=Path.home()\n        marks=(home/'HITEL-NaverPlace-9999/database-v1/site-probe-stop.json',home/'HITEL-NaverPlace-mac/database-v1/site-probe-stop.json',home/'HITEL-NaverPlace-9666/data/observer-access-stop',home/'HITEL-NaverPlace-9666/data/worker-v3-stop.json')\n        if any(p.exists() for p in marks):raise RuntimeError('EXISTING_STOP_PRESERVED')\n    with stage('CONFIGURE', db=db):")
            s=replace(s,"p.add_argument('--cdp-port', type=int, default=9555)","p.add_argument('--cdp-port', type=int, default=9566)")
            s=replace(s,"version='2026-12-11-v9-post-detail'","version='2026-12-12-v13-recovery'")
            # Remove unreachable original replay execution from the scoped candidate,
            # not the reference archive or its tested descriptor/SQL functions.
            start=s.index("        current=g.page.frame(name='searchIframe')",s.index('def detail_page('))
            end=s.index('    outcomes=',start)
            s=s[:start]+s[end:]
            for name in ('capture_list','reach_page','matching','list_reasons','wait_until','limit_event','detail_evidence','migrate_test_scope'):
                assert function(old,name)==function(s,name),name
            return s
        edit('windows_run.py',runner)
        edit('database-v1/collector-windows-v5.py',lambda s:replace(s,'ALLOWED={"map.naver.com","pcmap.place.naver.com","pcmap-api.place.naver.com","porta.place.naver.com"}','ALLOWED={"pcmap.place.naver.com","pcmap-api.place.naver.com"}'))
        def detail(s):
            s=replace(s,'from urllib.parse import urlsplit','from urllib.parse import urlsplit\nfrom category_routes_v5 import DATA_HOSTS, host_is, API, same_host, detail_url, guard_page, document_allowed')
            s=replace(s,"HOSTS={'map.naver.com','pcmap.place.naver.com','pcmap-api.place.naver.com'}","HOSTS=DATA_HOSTS")
            s=replace(s,'    page=g.page.context.new_page();ctx=page.context','    page=g.page.context.new_page();ctx=page.context\n    guard_page(page)')
            s=replace(s,"u.hostname=='pcmap-api.place.naver.com'","(same_host(req.url) or host_is(req.url,API))")
            s=replace(s,"nav=page.goto('https://map.naver.com/p/entry/place/'+pid,wait_until='commit',timeout=15000)","nav=page.goto(detail_url(pid),wait_until='commit',timeout=15000)")
            s=replace(s,"if nav is None or nav.status!=200:raise RuntimeError('PUBLIC_DOCUMENT_NOT_200')","if nav is None or nav.status!=200 or not document_allowed(nav.url):raise RuntimeError('PUBLIC_DOCUMENT_NOT_200')")
            return s
        edit('detail_public_v13.py',detail)
        def attach(s):
            s=replace(s,'import argparse','import argparse\nfrom category_routes_v5 import document_allowed, LIST_PATHS')
            s=replace(s,"if u.scheme == 'https' and u.hostname == 'map.naver.com' and u.port in (None, 443):","if document_allowed(page.url) and u.path in LIST_PATHS:")
            return s.replace('Naver Map tab','PCMAP list tab')
        edit('cdp_attach.py',attach)
        edit('test_cdp_attach.py',lambda s:s.replace('https://map.naver.com/p/','https://pcmap.place.naver.com/place/list').replace('https://map.naver.com.example.test/','https://pcmap.place.naver.com.example.test/place/list'))
        def diagnostics(s):
            s=replace(s,"'callback_errors': 0}","'callback_errors': 0, 'js_errors': 0}")
            s=replace(s,"return req.resource_type in ('document', 'xhr', 'fetch') or urlsplit(req.url).hostname in self.allowed","return req.resource_type in ('document','xhr','fetch','script','stylesheet','image','font') or urlsplit(req.url).hostname in self.allowed")
            s=replace(s,"    def page_error(self, err): self.log('BROWSER_JS_ERROR', error_type=type(err).__name__)","    def page_error(self, err):\n        self.counts['js_errors'] += 1\n        # Log only standardized JS error names, never arbitrary messages or URLs.\n        msg=str(err)\n        kind=next((k for k in ('TypeError','ReferenceError','SyntaxError','RangeError','NetworkError','SecurityError') if k in msg),'Error')\n        self.log('BROWSER_JS_ERROR', error_type=type(err).__name__, category=kind)")
            return s
        edit('trace_diagnostics.py',diagnostics)
        changed=[];manifest=[]
        for h,rel in rows:
            p=stage/rel;compile(p.read_bytes(),str(p),'exec');new=digest(p)
            if new!=h:changed.append(rel)
            manifest.append(new+'  '+rel)
        expected={'category_routes_v5.py','windows_run.py','database-v1/collector-windows-v5.py','detail_public_v13.py','cdp_attach.py','test_cdp_attach.py','trace_diagnostics.py'}
        assert set(changed)==expected,changed
        (stage/'SOURCE_SHA256.txt').write_text('\n'.join(manifest)+'\n')
        shutil.copy2(src/'SOURCE_SHA256.txt',stage/'ORIGINAL_SOURCE_SHA256.txt')
        os.replace(stage,dst)
    print('RECOVERY_BUILD_OK changed='+','.join(changed))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('original',type=Path);p.add_argument('destination',type=Path);a=p.parse_args();build(a.original,a.destination)
