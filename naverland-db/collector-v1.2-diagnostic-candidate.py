#!/usr/bin/env python3
"""Single sequential guest UI collector. No private API calls or auth; SQLite commits per response."""
import sys, json, sqlite3, datetime, hashlib, uuid, os, time, re, signal, threading
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import sync_playwright

ROOT=Path.home()/'HITEL-NaverLand'/'database-v1'
DB=ROOT/'naverland-research-v1.sqlite3'
STOP=ROOT/'collector-stop.json'
HEART=ROOT/'collector-heartbeat.json'
HOST='new.land.naver.com'
LABELS={'complexes':'아파트오피스텔','houses':'빌라주택','rooms':'원룸투룸','offices':'상가업무공장토지'}
LIST_FIELDS=set('articleNo articleName realEstateTypeName realEstateTypeCode tradeTypeName tradeTypeCode dealOrWarrantPrc rentPrc area1 area2 floorInfo direction articleConfirmYmd buildingName articleFeatureDesc tagList articleStatus articleRealEstateTypeCode articleRealEstateTypeName areaName isComplex isDirectTrade isSafeLessorOfHug verificationTypeCode'.split())
DETAIL_FIELDS=set('articleNo articleName realestateTypeName realestateTypeCode tradeTypeName tradeTypeCode floorLayerName roomCount bathroomCount duplexYN parkingCount parkingPossibleYN aptName aptHouseholdCount aptUseApproveYmd aptConstructionCompanyName aptParkingCount moveInPossibleYmd moveInTypeName monthlyManagementCost principalUse lawUsage buildingName articleFeatureDescription detailDescription tagList articleConfirmYMD articleStatusCode isSafeLessorOfHug moveInDiscussionPossibleYN aptHeatFuelTypeName aptHeatMethodTypeName parkingPerHouseholdCount walkingTimeToNearSubway'.split())
SAFE_SECTIONS={'articlePrice':'detail_price','articleSpace':'detail_space','articleFloor':'detail_floor','articleFacility':'detail_facility','articleOneroom':'detail_oneroom','administrationCostInfo':'detail_administration_cost_info','articleTax':'detail_tax','landPrice':'detail_land_price'}
last_beat=time.monotonic()
active_task=None
class Restricted(Exception):pass
class Incomplete(Exception):pass
def utc():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def J(o):return json.dumps(o,ensure_ascii=False,separators=(',',':'))
def emit(event,**kw): print(J({'time':utc(),'event':event,**kw}),flush=True)
def atomic(p,obj):
    t=p.with_suffix('.tmp');t.write_text(J(obj));os.chmod(t,0o600);t.replace(p)
def beat(state,**kw):
    global last_beat
    last_beat=time.monotonic()
    atomic(HEART,{'time':utc(),'pid':os.getpid(),'state':state,'task':active_task,**kw})
def connect():
    c=sqlite3.connect(DB,timeout=30);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA busy_timeout=30000')
    c.executescript("""
    CREATE TABLE IF NOT EXISTS capture_payload(response_id INTEGER PRIMARY KEY REFERENCES response(response_id), payload_json TEXT NOT NULL CHECK(json_valid(payload_json)));
    CREATE TABLE IF NOT EXISTS detail_task(article_no TEXT PRIMARY KEY REFERENCES article(article_no),status TEXT NOT NULL DEFAULT 'PENDING',attempt_count INTEGER NOT NULL DEFAULT 0,last_error TEXT,updated_at TEXT);
    CREATE TABLE IF NOT EXISTS collection_snapshot(snapshot_id TEXT PRIMARY KEY,task_id TEXT REFERENCES capture_task(task_id),started_at TEXT NOT NULL,finished_at TEXT,list_terminal INTEGER NOT NULL DEFAULT 0,scope_verified INTEGER NOT NULL DEFAULT 0,last_page INTEGER NOT NULL DEFAULT 0,error TEXT);
    CREATE INDEX IF NOT EXISTS idx_detail_task_status ON detail_task(status);
    CREATE TABLE IF NOT EXISTS complex_inventory(region_code TEXT REFERENCES region(region_code),marker_id TEXT,observed_at TEXT NOT NULL,marker_json TEXT NOT NULL CHECK(json_valid(marker_json)),viewport_json TEXT NOT NULL CHECK(json_valid(viewport_json)),PRIMARY KEY(region_code,marker_id));
    CREATE TABLE IF NOT EXISTS complex_collection(region_code TEXT REFERENCES region(region_code),complex_no TEXT,status TEXT NOT NULL,listing_terminal INTEGER NOT NULL DEFAULT 0,last_page INTEGER NOT NULL DEFAULT 0,error TEXT,updated_at TEXT,PRIMARY KEY(region_code,complex_no));

    """)
    c.execute("INSERT OR IGNORE INTO detail_task(article_no,status,updated_at) SELECT article_no,'PENDING',? FROM article",(utc(),))
    c.execute("UPDATE detail_task SET status='COMPLETED' WHERE article_no IN (SELECT article_no FROM detail_observation)")
    c.commit();return c
def add(c,table,data):
    cols={r[1] for r in c.execute('PRAGMA table_info("'+table+'")')};d={k:v for k,v in data.items() if k in cols}
    keys=list(d);return c.execute('INSERT INTO "'+table+'" ('+','.join('"'+k+'"' for k in keys)+') VALUES ('+','.join('?' for k in keys)+')',[d[k] for k in keys]).lastrowid
def scalar(d):return {k:v for k,v in d.items() if v is None or isinstance(v,(str,int,float,bool))}
def identify(c,no,ts):
    c.execute('INSERT OR IGNORE INTO article VALUES(?,?,?)',(no,ts,ts))
    c.execute('UPDATE article SET last_seen_at=CASE WHEN last_seen_at IS NULL OR last_seen_at<? THEN ? ELSE last_seen_at END WHERE article_no=?',(ts,ts,no))
    c.execute("INSERT OR IGNORE INTO detail_task(article_no,status,updated_at) VALUES(?,'PENDING',?)",(no,ts))
def response(c,snapshot,kind,payload,meta,code,cat,seq=None):
    ts=utc();raw=J(payload);digest=hashlib.sha256(raw.encode()).hexdigest()
    ref='sqlite://capture/'+snapshot+'/'+kind+'/'+str(meta.get('complex_no','region'))+'/'+str(seq or uuid.uuid4())
    old=c.execute('SELECT r.response_id FROM source_file s JOIN response r USING(source_id) WHERE s.relative_path=? AND s.sha256=?',(ref,digest)).fetchone()
    if old:return old[0],False
    sid=add(c,'source_file',{'relative_path':ref,'sha256':digest,'size_bytes':len(raw.encode()),'source_kind':'live_sqlite_payload','guest_status':'verified','captured_at':ts})
    m=meta;f=m['filters']
    rid=add(c,'response',{'source_id':sid,'region_code':code,'category':cat,'endpoint_path':m['path'],'method':'GET','http_status':200,'captured_at':ts,'page_no':seq,'real_estate_filter':f.get('realEstateType'),'trade_filter':f.get('tradeType'),'price_filter':f.get('priceType'),'is_more_data':m.get('more'),'row_count':m.get('rows'),'metadata_json':J({**m,'snapshot_id':snapshot})})
    c.execute('INSERT INTO capture_payload VALUES(?,?)',(rid,raw));return rid,True
def store_list(c,snapshot,task,meta,rows):
    code,cat=task['region_code'],task['category'];seq=int(meta['filters']['page'])
    projected=[{k:v for k,v in row.items() if k in LIST_FIELDS} for row in rows if isinstance(row,dict)]
    if any(not isinstance(x.get('articleNo'),str) or not x['articleNo'].isdigit() for x in projected):raise Incomplete('INVALID_ARTICLE_ID')
    ts=utc()
    with c:
        rid,new=response(c,snapshot,'list',{'articleList':projected,'isMoreData':meta['more']},meta,code,cat,seq)
        if new:
            for i,row in enumerate(projected):
                no=row['articleNo'];identify(c,no,ts);oid=add(c,'listing_observation',{**scalar(row),'article_no':no,'response_id':rid,'row_no':i,'raw_row_json':J(row)})
                for j,tag in enumerate(row.get('tagList',[])):
                    if isinstance(tag,str):add(c,'listing_tag',{'observation_id':oid,'ordinal':j,'tag':tag})
        c.execute('UPDATE capture_task SET last_success_page=MAX(last_success_page,?),updated_at=? WHERE task_id=?',(seq,ts,task['task_id']))
        c.execute('UPDATE collection_snapshot SET last_page=? WHERE snapshot_id=?',(seq,snapshot))
    emit('SQL_LIST_COMMITTED',task=task['task_id'],page=seq,rows=len(projected),more=meta['more'],new_response=new)
    beat('RUNNING',page=seq)
    return projected
def clean_detail(obj,visible):
    d=obj.get('articleDetail',{});norm=lambda s:re.sub(r'\s+','',s)
    text=norm(visible)
    a={}
    for k,v in d.items():
        if k not in DETAIL_FIELDS:continue
        if k in ('detailDescription','articleFeatureDescription') and isinstance(v,str) and norm(v) not in text:continue
        a[k]=v
    sections={'articleDetail':a}
    for k in SAFE_SECTIONS:
        v=obj.get(k)
        if isinstance(v,dict):sections[k]=v
    # Do not copy hidden address, telephone, contact or third-party link fields.
    return sections
def store_detail(c,snapshot,task,meta,obj,expected,visible):
    d=obj.get('articleDetail',{})
    if str(d.get('articleNo',''))!=expected:raise Incomplete('DETAIL_ARTICLE_MISMATCH')
    sections=clean_detail(obj,visible);ts=utc()
    with c:
        identify(c,expected,ts);rid,new=response(c,snapshot,'detail',sections,meta,task['region_code'],task['category'])
        did=add(c,'detail_observation',{'response_id':rid,'article_no':expected})
        for name,v in sections.items():
            add(c,'detail_section',{'detail_id':did,'section_name':name,'section_json':J(v)})
            table='detail_detail' if name=='articleDetail' else SAFE_SECTIONS[name]
            add(c,table,{'detail_id':did,**scalar(v)})
            def arrays(o,path):
                if isinstance(o,dict):
                    for k,x in o.items():arrays(x,path+'.'+k)
                elif isinstance(o,list):
                    for i,x in enumerate(o):add(c,'detail_array_item',{'detail_id':did,'json_path':path,'ordinal':i,'item_json':J(x)})
            arrays(v,name)
        c.execute("UPDATE detail_task SET status='COMPLETED',attempt_count=attempt_count+1,last_error=NULL,updated_at=? WHERE article_no=?",(ts,expected))
    emit('SQL_DETAIL_COMMITTED',task=task['task_id'],sections=len(sections))
    beat('RUNNING',detail=True)
def detail_fail(c,no,reason):
    with c:c.execute("UPDATE detail_task SET status='FAILED',attempt_count=attempt_count+1,last_error=?,updated_at=? WHERE article_no=? AND status!='COMPLETED'",(reason,utc(),no))
def list_wait_diagnostic(events,code,seq,signature):
    total=matched_region=missing_region=other_region=matched_page=wrong_filter=exact=0
    observed=set()
    for meta,rows in events:
        total+=1;f=meta.get('filters',{})
        region=f.get('cortarNo')
        if not region:missing_region+=1;continue
        if region!=code:other_region+=1;continue
        matched_region+=1
        if f.get('page') is not None:observed.add(str(f['page']))
        if f.get('page')!=str(seq):continue
        matched_page+=1
        got=tuple(f.get(k) for k in ('realEstateType','tradeType','priceType'))
        if signature is not None and got!=signature:wrong_filter+=1;continue
        exact+=1
    return dict(total_list_events=total,matching_region=matched_region,missing_region=missing_region,other_region=other_region,matching_page=matched_page,wrong_filter=wrong_filter,exact=exact,observed=sorted(observed),cause='NO_LIST_EVENT' if not total else 'REGION_NOT_MATCHED' if not matched_region else 'PAGE_NOT_MATCHED' if not matched_page else 'FILTER_NOT_MATCHED' if not exact else 'MATCH_PRESENT')
def marker_wait_diagnostic(events,code):
    total=matched=missing=other=empty=0
    for query,rows in events:
        total+=1;region=query.get('cortarNo')
        if not region:missing+=1
        elif region==[code]:
            matched+=1
            if not rows:empty+=1
        else:other+=1
    return dict(total_marker_events=total,matching_region=matched,missing_region=missing,other_region=other,matching_empty=empty,cause='NO_MARKER_EVENT' if not total else 'REGION_NOT_MATCHED' if not matched else 'MATCH_PRESENT')

class Guest:
    def __init__(self,b):
        self.cx=b.new_context();assert not self.cx.cookies();self.pg=self.cx.new_page();self.denied=[];self.lists=[];self.details=[];self.list_start=0;self.filter_signature=None;self.markers=[];self.overviews=[]
        self.cx.route('**/*',self.route);self.cx.on('response',self.on_response);self.cx.on('requestfinished',self.done)
    def route(self,r):
        u=urlsplit(r.request.url)
        if (r.request.is_navigation_request() and u.hostname!=HOST) or u.hostname in ('fin.land.naver.com','land.naver.com','m.land.naver.com'):r.abort()
        else:r.continue_()
    def on_response(self,r):
        if urlsplit(r.url).hostname==HOST and r.status in (401,403,429):self.denied.append(r.status)
    def done(self,req):
        u=urlsplit(req.url)
        if u.hostname!=HOST or req.resource_type not in ('xhr','fetch'):return
        try:
            r=req.response()
            if not r or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():return
            obj=r.json()
            q=parse_qs(u.query)
            if isinstance(obj,list) and u.path=='/api/complexes/single-markers/2.0':
                self.markers.append((q,obj));return
            if not isinstance(obj,dict):return
            if u.path.startswith('/api/complexes/overview/') and obj.get('complexNo') is not None:
                self.overviews.append(obj);return
            f={k:q[k][0] for k in ('cortarNo','realEstateType','tradeType','priceType','page') if k in q}
            meta={'path':re.sub(r'/\d{5,}(?=/|$)','/{id}',u.path),'filters':f}
            if isinstance(obj.get('articleList'),list):
                if u.path.startswith('/api/articles/complex/'):
                    meta['complex_no']=u.path.rsplit('/',1)[-1]
                meta.update(rows=len(obj['articleList']),more=obj.get('isMoreData'))
                self.lists.append((meta,obj['articleList']))
            elif isinstance(obj.get('articleDetail'),dict):
                self.details.append((meta,obj))
        except Exception:pass
    def check(self):
        if STOP.exists():raise Restricted('MANUAL_OR_ACCESS_STOP')
        if self.denied:raise Restricted('HTTP_ACCESS_RESTRICTION_'+str(self.denied[0]))
        if urlsplit(self.pg.url).hostname!=HOST:raise Restricted('NONPUBLIC_OR_REDIRECT_STOP')
        if re.search(r'captcha|자동입력 방지|비정상적인 접근|접근이 제한|로그인 후 이용해',self.pg.locator('body').inner_text(timeout=5000),re.I):raise Restricted('ACCESS_CHALLENGE_STOP')
    def find_list(self,start,code,seq):
        hit=[(m,r) for m,r in self.lists[start:] if m['filters'].get('cortarNo')==code and m['filters'].get('page')==str(seq) and (self.filter_signature is None or self.signature(m)==self.filter_signature)]
        return hit[-1] if hit else None
    def signature(self,m):
        return tuple(m['filters'].get(k) for k in ('realEstateType','tradeType','priceType'))
    def wait_list(self,start,code,seq,seconds=15):
        for _ in range(seconds):
            self.pg.wait_for_timeout(1000);self.check();beat('RUNNING',waiting_page=seq)
            hit=self.find_list(start,code,seq)
            if hit:return hit
        emit('PAGE_WAIT_DIAGNOSTIC',target=seq,region=code,**list_wait_diagnostic(self.lists[start:],code,seq,self.filter_signature))
        raise Incomplete('REGION_OR_PAGE_NOT_CONFIRMED')
    def dismiss_overlay(self):
        self.check()
        overlay=self.pg.locator('.dimmed[aria-hidden="false"]:visible')
        if overlay.count():
            close=self.pg.locator('button:visible,a:visible,[role=button]:visible').filter(has_text=re.compile(r'^\s*(닫기|나중에 보기|건너뛰기)\s*$'))
            aria=self.pg.locator('button[aria-label="닫기"]:visible,button[title="닫기"]:visible')
            if close.count()==1:close.click(timeout=5000)
            elif aria.count()==1:aria.click(timeout=5000)
            else:raise Incomplete('OPTIONAL_OVERLAY_CLOSE_NOT_IDENTIFIED')
            self.pg.wait_for_timeout(1000);self.check()
            emit('PUBLIC_OVERLAY_DISMISSED')
    def open(self,code,cat,x,y):
        lat,lon=(x,y) if 37<x<38 and 126<y<128 else (y,x)
        if not(37<lat<38 and 126<lon<128):raise Incomplete('INVALID_REGION_COORDINATE')
        nav=self.pg.goto(f'https://{HOST}/offices?ms={lat},{lon},17',wait_until='domcontentloaded',timeout=30000)
        self.check()
        if nav and nav.status>=400:raise Incomplete('PUBLIC_NAVIGATION_FAILED')
        # A non-office category must not depend on a successful office-list response.
        # Wait only for the ordinary public menu; every subsequent response still requires
        # the exact requested region, category filter and page.
        self.dismiss_overlay()
        if cat=='offices':
            first=self.wait_list(0,code,1)
            self.list_start=0;self.filter_signature=self.signature(first[0]);return first
        control=self.pg.locator('.lnb_item:visible').filter(has_text=re.compile('^'+LABELS[cat]+'$'))
        control.wait_for(state='visible',timeout=10000)
        self.check()
        if control.count()!=1:raise Incomplete('CATEGORY_CONTROL_NOT_UNIQUE')
        before=len(self.lists);control.click(timeout=5000)
        first=self.wait_list(before,code,1);self.list_start=before;self.filter_signature=self.signature(first[0]);return first
    def next(self,code,seq):
        self.pg.wait_for_timeout(2500);self.check()
        start=self.list_start
        hit=self.find_list(start,code,seq)
        if hit:
            emit('PREFETCHED_PAGE_USED',page=seq);return hit
        n=self.pg.evaluate("""() => [...document.querySelectorAll('div,ul,section')].filter(e=>e.getClientRects().length&&e.scrollHeight>e.clientHeight+30&&e.clientHeight>100&&/auto|scroll/.test(getComputedStyle(e).overflowY)&&e.querySelector('a.item_link')).length""")
        if n!=1:raise Incomplete('SCROLL_CONTAINER_NOT_UNIQUE')
        self.pg.evaluate("""() => {const e=[...document.querySelectorAll('div,ul,section')].filter(e=>e.getClientRects().length&&e.scrollHeight>e.clientHeight+30&&e.clientHeight>100&&/auto|scroll/.test(getComputedStyle(e).overflowY)&&e.querySelector('a.item_link'));if(e.length===1)e[0].scrollTop=e[0].scrollHeight;}""")
        return self.wait_list(start,code,seq)
    def open_complex(self,code,x,y):
        lat,lon=(x,y) if 37<x<38 and 126<y<128 else (y,x)
        if not(37<lat<38 and 126<lon<128):raise Incomplete('INVALID_REGION_COORDINATE')
        nav=self.pg.goto(f'https://{HOST}/complexes?ms={lat},{lon},17',wait_until='domcontentloaded',timeout=30000)
        self.check()
        if nav and nav.status>=400:raise Incomplete('COMPLEX_NAVIGATION_FAILED')
        for _ in range(15):
            self.pg.wait_for_timeout(1000);self.check();beat('RUNNING',phase='COMPLEX_MARKERS')
            matches=[(q,a) for q,a in self.markers if q.get('cortarNo')==[code]]
            if matches:
                self.dismiss_overlay()
                q,arr=matches[-1]
                dom=self.pg.locator('a.marker_complex--apart:visible,button.marker_complex--apart:visible').evaluate_all("es=>es.map(e=>e.id).filter(Boolean)")
                return q,arr,dom
        emit('COMPLEX_REGION_DIAGNOSTIC',region=code,**marker_wait_diagnostic(self.markers,code))
        raise Incomplete('COMPLEX_REGION_INVENTORY_NOT_CONFIRMED')
    def select_complex(self,dom_id,marker_ids):
        self.check()
        if not re.fullmatch(r'[\w:-]+',dom_id):raise Incomplete('MARKER_ID_NOT_SAFE')
        link=self.pg.locator('[id="'+dom_id+'"]:visible')
        if link.count()!=1:raise Incomplete('VISIBLE_MARKER_NOT_FOUND')
        before=len(self.lists);ov=len(self.overviews);link.click(timeout=5000)
        for _ in range(15):
            self.pg.wait_for_timeout(1000);self.check();beat('RUNNING',phase='COMPLEX_LIST')
            for m,rows in self.lists[before:]:
                no=m.get('complex_no')
                if m['filters'].get('page')=='1' and no in marker_ids and any(str(o.get('complexNo'))==no for o in self.overviews[ov:]):
                    self.list_start=before;self.filter_signature=self.signature(m)
                    return no,m,rows
        raise Incomplete('COMPLEX_ID_LIST_NOT_CONFIRMED')
    def next_complex(self,no,seq):
        def hit():
            matches=[(m,r) for m,r in self.lists[self.list_start:] if m.get('complex_no')==no and m['filters'].get('page')==str(seq) and self.signature(m)==self.filter_signature]
            return matches[-1] if matches else None
        if hit():return hit()
        self.pg.wait_for_timeout(2500);self.check()
        n=self.pg.evaluate("""() => [...document.querySelectorAll('div,ul,section')].filter(e=>e.getClientRects().length&&e.scrollHeight>e.clientHeight+30&&e.clientHeight>100&&/auto|scroll/.test(getComputedStyle(e).overflowY)&&e.querySelector('a.item_link')).length""")
        if n!=1:raise Incomplete('COMPLEX_SCROLL_CONTAINER_NOT_UNIQUE')
        self.pg.evaluate("""() => {const e=[...document.querySelectorAll('div,ul,section')].filter(e=>e.getClientRects().length&&e.scrollHeight>e.clientHeight+30&&e.clientHeight>100&&/auto|scroll/.test(getComputedStyle(e).overflowY)&&e.querySelector('a.item_link'));if(e.length===1)e[0].scrollTop=e[0].scrollHeight;}""")
        for _ in range(15):
            self.pg.wait_for_timeout(1000);self.check();beat('RUNNING',phase='COMPLEX_PAGE')
            if hit():return hit()
        raise Incomplete('COMPLEX_PAGE_NOT_CONFIRMED')
    def detail(self,idx,expected):
        beat('RUNNING',phase='DETAIL_CLICK');self.dismiss_overlay();links=self.pg.locator('a.item_link:visible')
        if idx>=links.count():raise Incomplete('VISIBLE_ROW_NOT_FOUND')
        start=len(self.details);links.nth(idx).click(timeout=5000)
        for _ in range(10):
            self.pg.wait_for_timeout(800);self.check()
            if len(self.details)>start:
                hit=[(m,o) for m,o in self.details[start:] if str(o['articleDetail'].get('articleNo',''))==expected]
                if not hit:raise Incomplete('DETAIL_ARTICLE_MISMATCH')
                self.pg.wait_for_timeout(1000);self.check()
                return (hit[-1][0],hit[-1][1],self.pg.locator('body').inner_text(timeout=5000))
        raise Incomplete('DETAIL_RESPONSE_NOT_OBSERVED')
    def close(self):self.cx.close()
def run_task(c,b,t,smoke=False):
    global active_task
    task=t['task_id'];active_task=task;sid=uuid.uuid4().hex;ts=utc()
    with c:
        c.execute("UPDATE capture_task SET status='RUNNING',attempt_count=attempt_count+1,updated_at=?,last_error=NULL WHERE task_id=?",(ts,task))
        ai=add(c,'capture_attempt',{'task_id':task,'started_at':ts,'result':'RUNNING'})
        add(c,'collection_snapshot',{'snapshot_id':sid,'task_id':task,'started_at':ts})
    beat('RUNNING',phase='NAVIGATE');emit('TASK_START',task=task,snapshot=sid)
    g=None;done=False;err=None;blocked=False;count=0;scope=False;seq=0
    try:
        g=Guest(b)
        m,rows=g.open(t['region_code'],t['category'],float(t['map_x_raw']),float(t['map_y_raw']))
        # No trade filter on the request means default all; explicit filters are not accepted as full coverage.
        scope=not bool(m['filters'].get('tradeType'))
        offset=0;seen=set();stagnant=0
        while True:
            seq=int(m['filters']['page'])
            if m['filters'].get('cortarNo')!=t['region_code']:raise Incomplete('REGION_MISMATCH')
            saved=store_list(c,sid,t,m,rows);count+=len(saved)
            new={r['articleNo'] for r in saved}-seen;seen.update(r['articleNo'] for r in saved)
            stagnant=0 if new or not m['more'] else stagnant+1
            # Detail clicks verify response ID; no guessed or replayed API URLs.
            for i,r in enumerate(saved):
                no=r['articleNo'];d=c.execute('SELECT status,attempt_count FROM detail_task WHERE article_no=?',(no,)).fetchone()
                if d['status']=='COMPLETED' or d['attempt_count']>=2:continue
                if smoke and i>0:break
                try:
                    dm,obj,visible=g.detail(offset+i,no);store_detail(c,sid,t,dm,obj,no,visible)
                except Restricted:raise
                except Exception as e:
                    reason=str(e).split('\n')[0][:120] if isinstance(e,Incomplete) else type(e).__name__
                    detail_fail(c,no,reason);emit('DETAIL_FAILED',task=task,reason=reason)
                g.pg.wait_for_timeout(1500);g.check()
            offset+=len(saved)
            if m['more'] is False:done=True;break
            if smoke and (not '--smoke-page2' in sys.argv or seq>=2):err='SMOKE_ONLY';break
            if m['more'] is not True or stagnant>=3:raise Incomplete('PAGINATION_NO_PROGRESS')
            m,rows=g.next(t['region_code'],seq+1)
    except Restricted as e:
        blocked=True;err=str(e);atomic(STOP,{'time':utc(),'reason':err,'task':task})
    except Exception as e:
        err=str(e).split('\n')[0][:120] if isinstance(e,Incomplete) else type(e).__name__
    finally:
        if g:
            try:g.close()
            except Exception:pass
    # List terminal alone is not overall completeness; incomplete coverage remains PARTIAL.
    pending=c.execute("""SELECT COUNT(DISTINCT o.article_no) FROM listing_observation o JOIN response r USING(response_id) JOIN detail_task d ON d.article_no=o.article_no WHERE r.region_code=? AND r.category=? AND d.status!='COMPLETED'""",(t['region_code'],t['category'])).fetchone()[0]
    status='BLOCKED' if blocked else ('COMPLETED' if done and scope and pending==0 and t['category']!='complexes' else ('PARTIAL' if count or t['last_success_page'] else 'FAILED'))
    with c:
        c.execute('UPDATE collection_snapshot SET finished_at=?,list_terminal=?,scope_verified=?,error=? WHERE snapshot_id=?',(utc(),int(done),int(scope),err,sid))
        c.execute('UPDATE capture_task SET status=?,terminal_observed=?,last_error=?,updated_at=? WHERE task_id=?',(status,int(done),err,utc(),task))
        c.execute('UPDATE capture_attempt SET finished_at=?,page_no=?,result=?,error_code=? WHERE attempt_id=?',(utc(),seq,status,err,ai))
    emit('TASK_END',task=task,status=status,list_terminal=done,scope_verified=scope,rows=count,detail_pending=pending,error=err)
    beat('BLOCKED' if blocked else 'IDLE')
    active_task=None
    if blocked:raise Restricted(err)
    return status,err
def complex_status(blocked,inventory_observed,verified,count):
    # Exact-region empty inventory is observed but not proof of entire-region completeness.
    return 'BLOCKED' if blocked else ('PARTIAL' if inventory_observed or verified or count else 'FAILED')
def run_complex_task(c,b,t,smoke=False):
    global active_task
    task=t['task_id'];code=t['region_code'];active_task=task;sid=uuid.uuid4().hex;ts=utc()
    with c:
        c.execute("UPDATE capture_task SET status='RUNNING',attempt_count=attempt_count+1,updated_at=? WHERE task_id=?",(ts,task))
        ai=add(c,'capture_attempt',{'task_id':task,'started_at':ts,'result':'RUNNING'})
        add(c,'collection_snapshot',{'snapshot_id':sid,'task_id':task,'started_at':ts})
    g=None;error=None;blocked=False;count=0;verified=0;inventory_observed=False
    try:
        g=Guest(b);q,arr,dom=g.open_complex(code,float(t['map_x_raw']),float(t['map_y_raw']))
        inventory_observed=True
        markers={str(r['markerId']):r for r in arr if isinstance(r,dict) and r.get('markerId') is not None}
        allowed={'markerId','markerType','latitude','longitude','complexName','realEstateTypeCode','realEstateTypeName','completionYearMonth','totalDongCount','totalHouseholdCount','minArea','maxArea','dealCount','leaseCount','rentCount','shortTermRentCount','totalArticleCount'}
        with c:
            for mid,r in markers.items():
                c.execute("INSERT INTO complex_inventory VALUES(?,?,?,?,?) ON CONFLICT(region_code,marker_id) DO UPDATE SET observed_at=excluded.observed_at,marker_json=excluded.marker_json,viewport_json=excluded.viewport_json",(code,mid,utc(),J({k:v for k,v in r.items() if k in allowed}),J(q)))
        emit('COMPLEX_INVENTORY_COMMITTED',task=task,markers=len(markers),visible_controls=len(dom),coverage='viewport_only')
        if not markers:raise Incomplete('NO_COMPLEX_MARKERS_IN_VIEWPORT')
        visited=set()
        for idx,domid in enumerate(dom):
            if smoke and (verified>=1 or idx>=3):break
            g.check();no=None;seq=0;offset=0
            try:
                no,m,rows=g.select_complex(domid,set(markers))
                if no in visited:continue
                visited.add(no);verified+=1
                existing=c.execute('SELECT status FROM complex_collection WHERE region_code=? AND complex_no=?',(code,no)).fetchone()
                if existing and existing[0]=='LIST_TERMINAL' and not smoke:continue
                terminal=False
                while True:
                    seq=int(m['filters']['page']);m={**m,'verified_region_code':code,'region_proof':'guest marker inventory response'}
                    saved=store_list(c,sid,t,m,rows);count+=len(saved)
                    for i,r in enumerate(saved):
                        article=r['articleNo'];d=c.execute('SELECT status,attempt_count FROM detail_task WHERE article_no=?',(article,)).fetchone()
                        if d['status']=='COMPLETED' or d['attempt_count']>=2:continue
                        if smoke and i>0:break
                        try:dm,obj,visible=g.detail(offset+i,article);store_detail(c,sid,t,dm,obj,article,visible)
                        except Restricted:raise
                        except Exception as e:detail_fail(c,article,str(e)[:100] if isinstance(e,Incomplete) else type(e).__name__)
                        g.pg.wait_for_timeout(1500);g.check()
                    offset+=len(saved)
                    if m['more'] is False:terminal=True;break
                    if smoke:break
                    if m['more'] is not True:raise Incomplete('COMPLEX_TERMINAL_FLAG_UNKNOWN')
                    m,rows=g.next_complex(no,seq+1)
                with c:c.execute("INSERT INTO complex_collection VALUES(?,?,?,?,?,?,?) ON CONFLICT(region_code,complex_no) DO UPDATE SET status=excluded.status,listing_terminal=excluded.listing_terminal,last_page=excluded.last_page,error=excluded.error,updated_at=excluded.updated_at",(code,no,'LIST_TERMINAL' if terminal else 'PARTIAL',int(terminal),seq,None,utc()))
                emit('COMPLEX_LIST_COMMITTED',task=task,pages=seq,terminal=terminal,rows=offset)
            except Restricted:raise
            except Exception as e:
                reason=str(e)[:100] if isinstance(e,Incomplete) else type(e).__name__
                if no:
                    with c:c.execute("INSERT INTO complex_collection VALUES(?,?,?,?,?,?,?) ON CONFLICT(region_code,complex_no) DO UPDATE SET status=excluded.status,error=excluded.error,updated_at=excluded.updated_at",(code,no,'PARTIAL',0,seq,reason,utc()))
                emit('COMPLEX_MARKER_FAILED',task=task,error=reason)
        error='MAP_VIEWPORT_COVERAGE_UNVERIFIED'
    except Restricted as e:
        blocked=True;error=str(e);atomic(STOP,{'time':utc(),'reason':error,'task':task})
    except Exception as e:error=str(e)[:100] if isinstance(e,Incomplete) else type(e).__name__
    finally:
        if g:
            try:g.close()
            except Exception:pass
    status=complex_status(blocked,inventory_observed,verified,count)
    with c:
        c.execute('UPDATE collection_snapshot SET finished_at=?,error=? WHERE snapshot_id=?',(utc(),error,sid))
        c.execute('UPDATE capture_task SET status=?,last_error=?,updated_at=? WHERE task_id=?',(status,error,utc(),task))
        c.execute('UPDATE capture_attempt SET finished_at=?,result=?,error_code=? WHERE attempt_id=?',(utc(),status,error,ai))
    emit('COMPLEX_TASK_END',task=task,status=status,verified_markers=verified,rows=count,error=error)
    beat('BLOCKED' if blocked else 'IDLE');active_task=None
    if blocked:raise Restricted(error)
    return status,error
def main():
    if STOP.exists():beat('STOPPED');return
    c=connect();smoke=('--smoke' in sys.argv or '--smoke-page2' in sys.argv or '--complex-smoke' in sys.argv)
    # Interrupted work remains recoverable; no duplicate identity rows.
    with c:c.execute("UPDATE capture_task SET status='PARTIAL',last_error='INTERRUPTED',updated_at=? WHERE status='RUNNING'",(utc(),))
    beat('STARTING')
    query="""SELECT t.*,r.map_x_raw,r.map_y_raw FROM capture_task t JOIN region r ON r.region_code=t.region_code WHERE t.status IN ('PENDING','PARTIAL','FAILED') AND t.attempt_count<3 ORDER BY CASE WHEN t.task_id='1150010100:offices' THEN 0 ELSE 1 END,t.region_code,t.category"""
    with sync_playwright() as p:
        b=p.chromium.connect_over_cdp('http://127.0.0.1:9777',timeout=10000)
        for round_no in range(1 if smoke else 3):
            if STOP.exists():break
            tasks=c.execute("SELECT t.*,r.map_x_raw,r.map_y_raw FROM capture_task t JOIN region r ON r.region_code=t.region_code WHERE t.task_id='1150010100:complexes'" if '--complex-smoke' in sys.argv else "SELECT t.*,r.map_x_raw,r.map_y_raw FROM capture_task t JOIN region r ON r.region_code=t.region_code WHERE t.task_id='1150010100:offices'" if smoke else query).fetchall()
            emit('QUEUE_READY',tasks=len(tasks),smoke=smoke,round=round_no+1)
            if not tasks:break
            fails=0
            for task in tasks:
                if STOP.exists():break
                try:status,err=(run_complex_task(c,b,task,smoke) if task['category']=='complexes' else run_task(c,b,task,smoke))
                except Restricted:break
                fails=fails+1 if status=='FAILED' else 0
                if fails>=5:
                    atomic(STOP,{'time':utc(),'reason':'REPEATED_TECHNICAL_FAILURE_REVIEW_REQUIRED'});break
                beat('BETWEEN_TASKS');time.sleep(3)
            if not smoke and not STOP.exists():beat('BETWEEN_PASSES');time.sleep(30)
    beat('STOPPED' if STOP.exists() else ('SMOKE_FINISHED' if smoke else 'QUEUE_PASS_FINISHED'))
    emit('WORKER_FINISHED',stop=STOP.exists(),smoke=smoke)
if __name__=='__main__':
    os.umask(0o077)
    # A hung controller exits nonzero so launchd can restart; never restart a recorded access stop.
    def watchdog():
        while True:
            time.sleep(15)
            if not STOP.exists() and time.monotonic()-last_beat>120:
                emit('WATCHDOG_STALE_EXIT',age=round(time.monotonic()-last_beat));os._exit(70)
    threading.Thread(target=watchdog,daemon=True).start()
    main()
