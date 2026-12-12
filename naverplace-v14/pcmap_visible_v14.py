#!/usr/bin/env python3
"""V14: visible public-page evidence -> original SQLite schema.
No provider navigation, hidden application state, POST replay, or other-host input.
Read an already-open scoped page once, or run an entirely mocked browser test.
Visible records are partial observations, never claimed as GraphQL or complete jobs.
"""
import argparse, contextlib, hashlib, json, re, tempfile
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import windows_client as wc
from category_routes_v5 import OBSERVED_ROUTES

HOST="pcmap.place.naver.com"
ROUTES=dict(OBSERVED_ROUTES, 음식점="/restaurant/list")
LIST_PATHS=set(ROUTES.values())
DETAIL=re.compile(r"/(?:place|restaurant|accommodation|hairshop|hospital|pharmacy|cvs|gas|attraction|popupstore)/([0-9]{4,20})(?:/home)?/?$")
DENIAL=re.compile(r"자동\s*입력\s*방지|비정상적인\s*접근|접근이\s*(?:제한|차단)|서비스\s*이용이\s*제한|access\s+denied|too\s+many\s+requests|verify\s+(?:that\s+)?you\s+are\s+human",re.I)
EMPTY=re.compile(r"검색\s*결과가\s*없습니다|검색된\s*(?:장소|업체)가\s*없습니다|일치하는\s*검색\s*결과가\s*없습니다")
NAME_SELECTORS=".place_bluelink,.TYaxT,.YwYLL,.O_Uah,.M4IMT,.LXDFi,.q2LdB,.moQ_p,.qZCfp"
TABLES=("place_identity","search_page","search_page_member","place_observation","capture_response","place_detail_section")

def scope(url):
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc.lower() not in (HOST,HOST+":443"):
        raise ValueError("OUTSIDE_HOST")
    if u.path in LIST_PATHS:return "list",None
    m=DETAIL.fullmatch(u.path)
    if m:return "detail",m.group(1)
    raise ValueError("OUTSIDE_PUBLIC_PATH")

def checked_id(url):
    try:
        kind,pid=scope(url)
        return pid if kind=="detail" else None
    except ValueError:return None

def normalize(s):
    return " ".join(s.split())[:150]

def stop_markers(db):
    home=Path.home()
    paths=[db.parent/"site-probe-stop.json",db.parent/"worker-v3-stop.json",
           home/"HITEL-NaverPlace-9999/database-v1/site-probe-stop.json",
           home/"HITEL-NaverPlace-mac/database-v1/site-probe-stop.json",
           home/"HITEL-NaverPlace-9666/data/observer-access-stop",
           home/"HITEL-NaverPlace-9666/data/worker-v3-stop.json"]
    if any(p.exists() for p in paths):raise RuntimeError("EXISTING_STOP_PRESERVED")

def snapshot(page):
    url=page.url;kind,pid=scope(url)
    status=page.evaluate("performance.getEntriesByType('navigation')[0]?.responseStatus ?? null")
    if status in (401,403,429):raise RuntimeError("HTTP_"+str(status))
    if status!=200:raise RuntimeError("DOCUMENT_STATUS_NOT_CONFIRMED")
    body=page.locator("body").inner_text(timeout=5000)
    if DENIAL.search(body):raise RuntimeError("VISIBLE_RESTRICTION")
    for node in page.locator("iframe[src],form[action]").all():
        if node.is_visible() and re.search(r"/(?:captcha|challenge)(?:/|$)",node.get_attribute("src") or node.get_attribute("action") or "",re.I):
            raise RuntimeError("VISIBLE_CHALLENGE")
    if page.url!=url:raise RuntimeError("PAGE_CHANGED")
    u=urlsplit(url)
    out={"url":url,"kind":kind,"status":status,"items":[]}
    if kind=="list":
        # Exact ID from a visible public anchor, not an index, hidden cache, or guessed ID.
        candidates={}
        for a in page.locator("li a[href]").all():
            if not a.is_visible():continue
            href=a.evaluate("(a)=>a.href")
            ident=checked_id(href)
            if not ident:continue
            titles=[normalize(n.inner_text(timeout=1000)) for n in a.locator(NAME_SELECTORS).all() if n.is_visible()]
            if not titles:
                if not a.evaluate("(a)=>a.matches('.place_bluelink,.YTJkH,.U70Fj')"):continue
                titles=[normalize(a.inner_text(timeout=1000).split("\n")[0])]
            titles=[t for t in titles if t]
            if len(set(titles))!=1:continue
            candidates.setdefault(ident,set()).add(titles[0])
        out["items"]=[{"id":k,"name":next(iter(v))} for k,v in candidates.items() if len(v)==1]
        out["query"]=parse_qs(u.query).get("query",[None])[0]
        out["result_state"]="OBSERVED" if out["items"] else ("VISIBLE_EMPTY" if EMPTY.search(body) else "UNCONFIRMED")
    else:
        headings={normalize(n.inner_text(timeout=1000)) for n in page.locator("h1,[role=heading][aria-level='1'],#_title .Fc1rA").all() if n.is_visible()}
        headings.discard("")
        if len(headings)==1:out["items"]=[{"id":pid,"name":headings.pop()}]
        out["result_state"]="OBSERVED" if out["items"] else "UNCONFIRMED"
    if page.url!=url:raise RuntimeError("PAGE_CHANGED")
    return out

def counts(c):
    return {t:c.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in TABLES}

def persist(db,s,fixture=False):
    kind,pid=scope(s["url"])
    if s["kind"]!=kind or s["status"]!=200 or s["result_state"]!="OBSERVED" or not s["items"]:
        raise ValueError("NO_CONFIRMED_ROWS")
    ids=set()
    for row in s["items"]:
        if set(row)!={"id","name"} or not re.fullmatch(r"[0-9]{4,20}",row["id"]) or not row["name"] or len(row["name"])>150 or row["id"] in ids:
            raise ValueError("INVALID_VISIBLE_ROW")
        ids.add(row["id"])
    if kind=="detail" and ids!={pid}:raise ValueError("DETAIL_ID_MISMATCH")
    stop_markers(db)
    w=wc.original_worker()
    root="placeList" if kind=="list" else "placeDetail"
    val={"businesses":{"items":s["items"]}} if kind=="list" else s["items"][0]
    canonical=json.dumps(s,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    digest=hashlib.sha256(("v14-visible:"+str(fixture)+":"+canonical).encode()).hexdigest()
    ts=w.utc();path=urlsplit(s["url"]).path
    import fcntl
    with (db.parent/"worker-v3.lock").open("a+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with contextlib.closing(wc.connect(db)) as c:
            before=counts(c)
            with c:
                stop_markers(db)
                w.ins(c,"capture_source",sha256=digest,filename="v14-visible:"+path,mode="fixture" if fixture else "authorized_input",imported_at=ts)
                sid=c.execute("SELECT source_id FROM capture_source WHERE sha256=?",(digest,)).fetchone()[0]
                existing=c.execute("SELECT response_id FROM capture_response WHERE source_id=? AND source_line=1 AND batch_index=0 AND root=?",(sid,root)).fetchone()
                if not existing:
                    rid=w.response(c,sid,1,0,root,val,ts)
                    c.execute("UPDATE capture_response SET operation='RenderedPublicDOM',endpoint_path=? WHERE response_id=?",(path,rid))
                    if kind=="list":
                        w.store(c,rid,root,val,ts)
                        c.execute("UPDATE search_page SET query_text=? WHERE response_id=?",(s.get("query"),rid))
                    else:
                        # No invented hours, review statistics, or verified/full-detail state.
                        w.identity(c,pid)
                        w.ins(c,"place_observation",response_id=rid,place_id=pid,kind="detail",name=val["name"],observed_at=ts,public_fields_json=w.J(val))
                        w.ins(c,"place_detail_section",place_id=pid,response_id=rid,section_name="visible_name",public_value_json=w.J(val["name"]))
                    w.verify(c)
            after=counts(c)
            w.verify(c)
    print("V14_SQL_DELTA",json.dumps({k:after[k]-before[k] for k in TABLES}),flush=True)
    return after

def self_test(db):
    from playwright.sync_api import sync_playwright
    assert len(ROUTES)==17 and len(LIST_PATHS)==11
    for url in ("https://map.naver.com/p/","https://pcmap-api.place.naver.com/graphql","https://pcmap.place.naver.com.example.org/place/list","https://pcmap.place.naver.com/login"):
        try:scope(url)
        except ValueError:pass
        else:raise AssertionError("scope accepted")
    wc.init(db)
    listurl="https://"+HOST+"/place/list?query=fixture"
    detailurl="https://"+HOST+"/accommodation/1234567890/home"
    emptyurl="https://"+HOST+"/hospital/list?query=empty"
    blockedurl="https://"+HOST+"/place/list?query=blocked"
    docs={listurl:"<ul><li><a href='/accommodation/1234567890/home'><span class='place_bluelink'>Fixture A</span></a></li><li><a href='/place/1234567891/home'><span class='TYaxT'>Fixture B</span></a></li><li style='display:none'><a href='/place/1234567892/home'><span class='place_bluelink'>Hidden</span></a></li><li><a href='https://example.org/place/1234567893/home'><span class='place_bluelink'>Off host</span></a></li></ul>",
          detailurl:"<h1>Fixture A</h1>",emptyurl:"<p>검색 결과가 없습니다</p>",blockedurl:"<h1>접근이 제한되었습니다</h1>"}
    with sync_playwright() as p:
        browser=p.chromium.launch(channel="chrome",headless=True)
        context=browser.new_context(service_workers="block")
        # All requests fulfilled or aborted in-process. Never reaches provider.
        context.route("**/*",lambda r:r.fulfill(status=200,content_type="text/html; charset=utf-8",body=docs[r.request.url]) if r.request.url in docs else r.abort())
        page=context.new_page()
        page.goto(listurl);s=snapshot(page);assert len(s["items"])==2
        a=persist(db,s,True);assert a["place_identity"]==2 and a["search_page_member"]==2
        assert persist(db,s,True)==a
        page.goto(detailurl);d=snapshot(page);b=persist(db,d,True)
        assert b["place_detail_section"]==1 and b["place_observation"]==3
        page.goto(emptyurl);assert snapshot(page)["result_state"]=="VISIBLE_EMPTY"
        page.goto(blockedurl)
        try:snapshot(page)
        except RuntimeError as e:assert str(e)=="VISIBLE_RESTRICTION"
        else:raise AssertionError("restriction accepted")
        browser.close()
    with contextlib.closing(wc.connect(db)) as c:
        assert c.execute("SELECT count(*) FROM collection_task WHERE state='COMPLETED'").fetchone()[0]==0
        assert c.execute("SELECT count(*) FROM place_detail_task WHERE state='COMPLETED'").fetchone()[0]==0
        assert c.execute("SELECT count(*) FROM capture_response WHERE operation='RenderedPublicDOM'").fetchone()[0]==2
    print("V14_FIXTURE_OK list=2 detail=1 duplicates=0 empty=recognized restriction=rejected queue_completion=0",flush=True)

def current_page(db,port):
    from playwright.sync_api import sync_playwright
    stop_markers(db)
    wc.init(db)
    with sync_playwright() as p:
        browser=p.chromium.connect_over_cdp("http://127.0.0.1:"+str(port),timeout=10000)
        pages=[]
        for c in browser.contexts:
            for page in c.pages:
                try:scope(page.url)
                except ValueError:continue
                pages.append(page)
        if len(pages)!=1:raise RuntimeError("EXPECTED_ONE_SCOPED_OPEN_PAGE count="+str(len(pages)))
        s=snapshot(pages[0])
        print("V14_CURRENT_PAGE",s["kind"],urlsplit(s["url"]).path,s["result_state"],"rows="+str(len(s["items"])),flush=True)
        if s["result_state"]=="OBSERVED":persist(db,s)
    wc.status(db)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--port",type=int,default=9566)
    m=p.add_mutually_exclusive_group(required=True)
    m.add_argument("--self-test",action="store_true")
    m.add_argument("--current-page",action="store_true")
    a=p.parse_args()
    if a.self_test:self_test(a.db.resolve())
    else:current_page(a.db.resolve(),a.port)

if __name__=="__main__":main()
