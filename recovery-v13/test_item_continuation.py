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

import sys
mode=sys.argv[1]
assert mode in ('normal','restricted')
# Test actual direct main-frame navigation + native detail with synthetic HTTPS routes.
# Every allowed request is fulfilled in memory, other requests abort; no live network.
with tempfile.TemporaryDirectory(prefix='v13-scoped-fixture-') as d:
    db=Path(d)/'fixture.sqlite3';wc.init(db);m=wr.configure(db)
    query=m.region.scope('11110','호텔',1)['query']
    ids=['40000001','40000002','40000003']
    middle=ids[1];original_capture=pub.capture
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
                pid=v['businessId']
                if pid==middle:
                    if mode=='restricted':
                        route.fulfill(status=429,content_type='application/json',body='{}');return
                    data={'announcements':[]}
                else:data={'placeDetail':{'id':pid,'name':'Fixture '+pid}}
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
                with patch.object(wr,'guard_page',side_effect=guarded),patch.object(pub,'guard_page',side_effect=guarded),patch.object(wr,'source',side_effect=lambda c,m,fixture=False:original_source(c,m,True)),patch.object(pub,'capture',side_effect=lambda g,m,pid,log:original_capture(g,m,pid,log,timeout=1)):
                    try:
                        wr.task(c,m,context)
                    except wr.DetailPageIncomplete as exc:
                        assert mode=='normal' and '2/3' in str(exc),str(exc)
                    except m.AccessStop:
                        assert mode=='restricted'
                    else:raise AssertionError('expected partial or access stop')
            finally:
                context.close();browser.close()
        assert c.execute('SELECT count(*) FROM place_identity').fetchone()[0]==3
        actual={x[0] for x in c.execute("SELECT DISTINCT place_id FROM place_detail_section WHERE section_name='placeDetail'")}
        if mode=='normal':
            assert actual=={ids[0],ids[2]},actual
            assert c.execute('SELECT state FROM collection_task').fetchone()[0]=='PARTIAL'
            assert not m.STOP.exists()
            expected=ids
        else:
            assert actual=={ids[0]},actual
            assert m.STOP.exists()
            expected=ids[:2]
        assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        visited=[x[1].split('/')[2] for x in observed if x[1].endswith('/home')]
        assert visited==expected,(visited,expected)
        print('ITEM_CONTINUATION_TEST_OK mode='+mode+' visited='+str(visited)+' saved='+str(sorted(actual))+' synthetic_only=true')
