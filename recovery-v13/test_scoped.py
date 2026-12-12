"""Offline regression: production path, native response callback, scoped transport.
All requests are intercepted; no provider traffic or production DB.
"""
import ast,json,shutil,sqlite3,tempfile
from pathlib import Path
from types import SimpleNamespace as N
from contextlib import closing
from unittest.mock import patch
from urllib.parse import urlsplit
import category_routes_v5 as r, windows_run as wr, windows_client as wc, detail_public_v13 as pub

assert r.DATA_HOSTS=={'pcmap.place.naver.com','pcmap-api.place.naver.com'}
for h in r.STATIC_HOSTS:
    assert r.allow_request('https://'+h+'/fixture.js','script','GET')
    assert not r.allow_request('https://'+h+'/fixture','fetch','GET')
    assert not r.allow_request('https://'+h+'/fixture.js','script','POST')
for url,kind,method in [('https://map.naver.com/p/search/x','document','GET'),('https://pcmap-api.place.naver.com/other','fetch','POST'),('https://pcmap-api.place.naver.com/graphql','fetch','PUT'),('http://pcmap.place.naver.com/place/list','document','GET'),('https://pcmap.place.naver.com.example.org/place/list','document','GET'),('https://pcmap.place.naver.com/captcha','document','GET')]:
    assert not r.allow_request(url,kind,method),(url,kind,method)
assert r.allow_request('https://pcmap-api.place.naver.com/graphql','fetch','POST')
assert r.allow_request('https://pcmap.place.naver.com/place/list','document','GET')
print('SCOPED_POLICY_OK')
# Validate the exact original list logic: an early non-list banner, then
# wrong-offset page, then the verified first page. No runtime function replacement.
capture=wr.capture_list
events=[]
scope={'query':'Fixture','start_offset':1}
def event(offset):
    return {'phase':'search','root':'placeList','meta':{'query':'Fixture','start':offset},'value':{'businesses':{'items':[{'id':'12345678'}],'total':2}}}
g=N(events=events,check=lambda:None)
clicks=[]
def click(g,frame,page):
    clicks.append(page);events.append(event(71 if page==2 else 1))
def wait(g,predicate,**kw):return predicate()
with patch.object(wr,'eligible_page_controls',return_value=[object()]),patch.object(wr,'click_page',side_effect=click),patch.object(wr,'wait_until',side_effect=wait):
    events.append({'root':'houseBanners','phase':'search','meta':{},'value':{}})
    assert capture(g,None,scope,1)==[event(1)] and clicks==[2,1]
assert wr.capture_list is capture
print('ORIGINAL_PAGE_ROUNDTRIP_OK')
# Test actual direct main-frame navigation + native detail with synthetic HTTPS routes.
# Every allowed request is fulfilled in memory, other requests abort; no live network.
with tempfile.TemporaryDirectory(prefix='v13-scoped-fixture-') as d:
    db=Path(d)/'fixture.sqlite3';wc.init(db);m=wr.configure(db)
    query=m.region.scope('11110','호텔',1)['query']
    ids=['40000001','40000002']
    observed=[]
    def send(op,variables):
        body=json.dumps({'operationName':op,'variables':variables},ensure_ascii=False)
        return "fetch('/graphql',{method:'POST',headers:{'Content-Type':'application/json'},body:"+json.dumps(body)+"});"
    list_html=('<button onclick="second()">2</button><button onclick="first()">1</button><script>'
        +'function second(){'+send('FixtureList',{'input':{'query':query,'start':71,'display':70}})+'}'
        +'function first(){'+send('FixtureList',{'input':{'query':query,'start':1,'display':70}})+'}'
        +send('FixtureBanner',{})+send('FixtureAds',{})+'</script>')
    def transport(route):
        req=route.request;u=urlsplit(req.url);observed.append((u.hostname,u.path,req.method))
        if u.hostname!=r.HOST:raise AssertionError('UNEXPECTED_FIXTURE_HOST')
        if u.path=='/place/list':
            route.fulfill(status=200,content_type='text/html',body=list_html);return
        if u.path.startswith('/place/') and u.path.endswith('/home'):
            pid=u.path.split('/')[2]
            assert pid in ids
            route.fulfill(status=200,content_type='text/html',body='<p>Fixture detail</p><script>'+send('FixtureDetail',{'businessId':pid})+'</script>');return
        if u.path=='/graphql':
            op=req.post_data_json;name=op['operationName'];v=op['variables']
            if name=='FixtureBanner':data={'houseBanners':[]}
            elif name=='FixtureAds':data={'adBusinesses':{}}
            elif name=='FixtureList':
                offset=v['input']['start']
                rows=[{'id':p,'name':'Fixture '+p} for p in ids] if offset==1 else [{'id':'40000003','name':'Wrong offset fixture'}]
                data={'placeList':{'businesses':{'items':rows,'total':2}}}
            elif name=='FixtureDetail':
                pid=v['businessId'];data={'placeDetail':{'id':pid,'name':'Fixture '+pid}}
            else:raise AssertionError(name)
            route.fulfill(status=200,content_type='application/json',body=json.dumps({'data':data}));return
        route.abort()
    def guarded(page):return r.guard_page(page,transport=transport)
    original_source=wr.source
    with closing(wr.connect(db)) as c:
        with c:c.execute('DELETE FROM collection_task WHERE task_id!=?',(m.region.key('11110','호텔',1),))
        m.q.schema(c);m.v7.schema(c);wr.migrate_test_scope(c,m)
        with m.sync_playwright() as pw:
            exe=shutil.which('chromium') or shutil.which('chromium-browser')
            browser=pw.chromium.launch(headless=True,executable_path=exe) if exe else pw.chromium.launch(channel='chrome',headless=True)
            context=browser.new_context(service_workers='block')
            context.route('**/*',lambda route:route.abort())
            try:
                with patch.object(wr,'guard_page',side_effect=guarded),patch.object(pub,'guard_page',side_effect=guarded),patch.object(wr,'source',side_effect=lambda c,m,fixture=False:original_source(c,m,True)):
                    assert wr.task(c,m,context)
            finally:
                context.close();browser.close()
        assert c.execute('SELECT count(*) FROM place_identity').fetchone()[0]==2
        assert c.execute('SELECT count(*) FROM search_page_member').fetchone()[0]==2
        assert {x[0] for x in c.execute("SELECT DISTINCT place_id FROM place_detail_section WHERE section_name='placeDetail'")}==set(ids)
        assert c.execute('SELECT count(*) FROM capture_response').fetchone()[0]==3
        assert {x[0] for x in c.execute('SELECT DISTINCT place_id FROM place_detail_section')}==set(ids)
        assert c.execute('SELECT state FROM collection_task').fetchone()[0]=='COMPLETED'
        assert c.execute("SELECT count(*) FROM capture_source WHERE mode!='fixture'").fetchone()[0]==0
        assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        assert len([x for x in observed if x[1].endswith('/home')])==2
        print('DIRECT_SCOPED_BROWSER_OK list=2 detail_ids=2 sections='+str(c.execute('SELECT count(*) FROM place_detail_section').fetchone()[0])+' queue=COMPLETED synthetic_only=true')
