"""No-click fallback: ordinary public page navigation and passive response observation.
No fabricated request signatures, private profile data, or retry on a restriction.
"""
import re,time
from urllib.parse import urlsplit

ROOTS={'visitorReviewStats','placeDetail','announcements','noticeHouseBanners'}
HOSTS={'map.naver.com','pcmap.place.naver.com','pcmap-api.place.naver.com'}


def frame_id(url):
    u=urlsplit(url)
    if u.scheme!='https' or u.hostname!='pcmap.place.naver.com':return None
    m=re.search(r'/(\d{4,20})(?:/|$)',u.path)
    return m.group(1) if m else None


def request_id(op,root):
    v=op.get('variables') if isinstance(op,dict) else None
    if not isinstance(v,dict):return None
    inp=v.get('input');inp=inp if isinstance(inp,dict) else {}
    ids=[str(x) for x in (v.get('businessId'),inp.get('businessId'),v.get('id') if root in ('visitorReviewStats','placeDetail') else None) if x is not None]
    return ids[0] if ids and len(set(ids))==1 else None


def project_batch(raw,ops,pid,project):
    """Only roots from the exact native operation, never account/profile/reviewer payloads."""
    raw=raw if isinstance(raw,list) else [raw]
    ops=ops if isinstance(ops,list) else [ops]
    if len(raw)!=len(ops):return {}
    out={}
    for e,op in zip(raw,ops):
        if not isinstance(e,dict) or e.get('errors') or not isinstance(e.get('data'),dict):continue
        for root,value in e['data'].items():
            if root not in ROOTS or request_id(op,root)!=pid:continue
            if root in ('visitorReviewStats','placeDetail'):
                if value is None and root=='visitorReviewStats':out.setdefault(root,None);continue
                if not isinstance(value,dict) or str(value.get('id') or value.get('placeId'))!=pid:continue
                if root=='visitorReviewStats' and not any(k in value for k in ('review','visitorReviewsTotal','ratingReviewsTotal')):continue
            elif not isinstance(value,(list,dict)):continue
            val=project(value)
            if isinstance(val,(list,dict)) and val:out[root]=val
    return out


def capture(g,m,pid,log,timeout=25):
    if not re.fullmatch(r'\d{4,20}',pid):raise ValueError('INVALID_PLACE_ID')
    g.check()
    page=g.page.context.new_page();ctx=page.context
    docs=set();pending=[];denied=[];results={};started=time.monotonic()
    def scoped(req):
        try:return req.frame.page==page
        except Exception:return False
    def on_response(r):
        if not scoped(r.request):return
        u=urlsplit(r.url)
        if u.hostname not in HOSTS:return
        if r.status in (401,403,429):denied.append(r.status)
        if r.request.resource_type=='document' and r.status==200 and frame_id(r.url)==pid:docs.add(pid)
    def on_finished(req):
        if not scoped(req):return
        u=urlsplit(req.url)
        if u.hostname=='pcmap-api.place.naver.com' and u.path=='/graphql' and req.method=='POST' and frame_id(req.frame.url)==pid:pending.append(req)
    ctx.on('response',on_response);ctx.on('requestfinished',on_finished)
    def check():
        reason='HTTP_'+str(denied[0]) if denied else None
        if not reason:
            for f in page.frames:
                if urlsplit(f.url).hostname not in HOSTS:continue
                if re.search(r'captcha|challenge',f.url,re.I):reason='CHALLENGE';break
                try:t=f.locator('body').inner_text(timeout=150)
                except Exception:t=''
                if re.search(r'자동입력 방지|비정상적인 접근|접근이 제한|보안 확인',t):reason='VISIBLE_RESTRICTION';break
        if reason:
            m.w.atomic(m.STOP,{'time':m.utc(),'reason':reason});raise m.AccessStop(reason)
        g.check()
    try:
        log('DETAIL_PUBLIC_NAVIGATION_START',place_id=pid)
        nav=page.goto('https://map.naver.com/p/entry/place/'+pid,wait_until='commit',timeout=15000)
        check()
        if nav is None or nav.status!=200:raise RuntimeError('PUBLIC_DOCUMENT_NOT_200')
        deadline=time.monotonic()+timeout
        while True:
            check()
            while pending:
                req=pending.pop(0)
                try:
                    r=req.response()
                    if r is None or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():continue
                    if int(r.headers.get('content-length','0') or 0)>2000000:continue
                    data=project_batch(r.json(),req.post_data_json,pid,m.w.project)
                    for k,v in data.items():
                        if v is not None or k not in results:results[k]=v
                except Exception as exc:
                    log('DETAIL_PUBLIC_BODY_ERROR',place_id=pid,error=type(exc).__name__)
            # Actual iframe document and current identity must agree. No extra wait after accepted data.
            if pid in docs and any(frame_id(f.url)==pid for f in page.frames) and results:
                check();elapsed=round((time.monotonic()-started)*1000)
                log('DETAIL_PUBLIC_JSON_RECEIVED',place_id=pid,roots=sorted(results),null_roots=[k for k,v in results.items() if v is None],elapsed_ms=elapsed)
                return results,elapsed
            if time.monotonic()>=deadline:raise RuntimeError('PUBLIC_DETAIL_JSON_NOT_CONFIRMED')
            page.wait_for_timeout(100)
    finally:
        ctx.remove_listener('response',on_response);ctx.remove_listener('requestfinished',on_finished)
        page.close()
