"""Restore Windows-style map shell and searchIframe without replay or wider data capture."""
import ast,hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);original=Path(sys.argv[2])
def patch(rel,changes):
    p=root/rel;s=p.read_text()
    for old,new in changes:
        if s.count(old)!=1:raise RuntimeError(f'ANCHOR_MISMATCH:{rel}:{old[:80]}:{s.count(old)}')
        s=s.replace(old,new,1)
    compile(s,str(p),'exec')
    p.write_text(s)

# The map shell is normal browser navigation only. Existing approved data hosts,
# detail navigation, request restrictions and response projection stay unchanged.
patch('category_routes_v5.py',[
    ('def guard_page(page, transport=None):','''MAP_HOST='map.naver.com'
def map_shell_document_allowed(url):
    return host_is(url,MAP_HOST) and bool(re.fullmatch(r'/p/search/[^/]+/?',urlsplit(url).path))
def map_search_url(query,category):
    if not query.strip() or category not in ROUTES:raise ValueError('UNKNOWN_SEARCH_SCOPE')
    return 'https://'+MAP_HOST+'/p/search/'+quote(query,safe='')
def allow_map_shell_request(url,kind,method='GET'):
    if not host_is(url,MAP_HOST):return False
    if kind=='document':return method=='GET' and map_shell_document_allowed(url)
    return method in ('GET','HEAD') and kind in STATIC_TYPES
def guard_page(page, transport=None, map_shell=False):'''),
    ('        if allow_request(req.url,req.resource_type,req.method):','        if allow_request(req.url,req.resource_type,req.method) or (map_shell and allow_map_shell_request(req.url,req.resource_type,req.method)):'),
])
patch('windows_run.py',[
    ('from category_routes_v5 import OBSERVED_ROUTES, DATA_HOSTS, search_url, document_allowed, LIST_PATHS, guard_page','from category_routes_v5 import OBSERVED_ROUTES, DATA_HOSTS, map_search_url, map_shell_document_allowed, document_allowed, LIST_PATHS, guard_page'),
    ("""    if not fixture:
        f=page.main_frame
        return f if document_allowed(f.url) and urlsplit(f.url).path in LIST_PATHS else None
    f=page.frame(name='searchIframe')
    return f if f and urlsplit(f.url).hostname=='127.0.0.1' else None""",
     """    if not fixture and not map_shell_document_allowed(page.url):return None
    f=page.frame(name='searchIframe')
    if fixture:return f if f and urlsplit(f.url).hostname=='127.0.0.1' else None
    return f if f and document_allowed(f.url) and urlsplit(f.url).path in LIST_PATHS else None"""),
    ("url = fixture_base + '/p/search/' + quote(scope['query'], safe='') if fixture else search_url(scope['query'],scope['category'])","url = fixture_base + '/p/search/' + quote(scope['query'], safe='') if fixture else map_search_url(scope['query'],scope['category'])"),
    ('            guard_page(page)\n        diagnostics = BrowserTrace','            guard_page(page,map_shell=True)\n        diagnostics = BrowserTrace'),
    ("not document_allowed(response.url)):\n                raise RuntimeError('PCMAP_DOCUMENT_NOT_CONFIRMED')","not map_shell_document_allowed(response.url)):\n                raise RuntimeError('MAP_SHELL_DOCUMENT_NOT_CONFIRMED')"),
    ("        observed_path = urlsplit(frame.url).path","        log('MAP_SEARCH_IFRAME_CONFIRMED',frame_name=frame.name,parent_host=urlsplit(page.url).hostname,frame_host=urlsplit(frame.url).hostname)\n        observed_path = urlsplit(frame.url).path"),
])
# Access monitoring includes the restored parent and known challenge host.
# Browser.done and ALLOWED, which determine JSON processing, are unchanged.
p=root/'database-v1/collector-windows-v5.py'
before=p.read_text()
def method(s,name):
    b=next(n for n in ast.parse(s).body if isinstance(n,ast.ClassDef) and n.name=='Browser')
    return ast.dump(next(n for n in b.body if isinstance(n,ast.FunctionDef) and n.name==name))
patch('database-v1/collector-windows-v5.py',[
    ('ALLOWED={"pcmap.place.naver.com","pcmap-api.place.naver.com"}','ALLOWED={"pcmap.place.naver.com","pcmap-api.place.naver.com"}\nACCESS_HOSTS=ALLOWED|{"map.naver.com","ncpt.naver.com"}'),
    ('if urlsplit(r.url).hostname in ALLOWED:','if urlsplit(r.url).hostname in ACCESS_HOSTS:'),
    ('if urlsplit(r.url).hostname in ALLOWED and r.status in (401,403,429):','if urlsplit(r.url).hostname in ACCESS_HOSTS and r.status in (401,403,429):'),
    ('if urlsplit(f.url).hostname not in ALLOWED:continue','if urlsplit(f.url).hostname not in ACCESS_HOSTS:continue'),
])
after=p.read_text()
assert method(before,'done')==method(after,'done')
# Restore exact original tab matching and its verification, not its old detail replay.
for rel in ('cdp_attach.py','test_cdp_attach.py'):
    s=(original/rel).read_bytes();compile(s,rel,'exec');(root/rel).write_bytes(s)
manifest=root/'SOURCE_SHA256.txt';rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('MAP_SHELL_RESTORE_OK native_search_iframe no_descriptor_replay data_hosts_unchanged',flush=True)
