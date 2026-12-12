#!/usr/bin/env python3
"""Observe user-initiated, public browser responses only. Never navigate, click, replay, retry or change the browser."""
import datetime, importlib.util, json, os, re, sys, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
HOST="pcmap.place.naver.com"
STOP=ROOT/"data"/"observer-access-stop"
PRIVATE=re.compile(r"(^|/)(login|logout|auth|oauth|account|session|token|my|mypage|payment|checkout)(/|$)",re.I)
ROOTS={"placeList","restaurants","openingRestaurants","placeDetail","visitorReviewStats","announcements","menu"}

# Stop signals are evaluated on existing browser responses; no new requests.
CHALLENGE_PATH=re.compile(r"/(?:captcha|challenge|blocked|access-denied)(?:/|$)",re.I)
CHALLENGE_TEXT=re.compile(r"자동\s*입력\s*방지|비정상적인\s*접근|접근이\s*제한|접근이\s*차단|서비스\s*이용이\s*제한|verify\s+(?:that\s+)?you\s+are\s+human|access\s+denied|too\s+many\s+requests|captcha\s+(?:required|verification|challenge)",re.I)
CHALLENGE_FORM=re.compile(r"<(?:input|iframe|form)\b[^>]*(?:name|id|src|action)\s*=\s*['\x22][^'\x22>]*(?:captcha|challenge)",re.I)
CHALLENGE_ACTIVE_FORM=re.compile(r"<(?:iframe|form)\b[^>]*\s(?:src|action)\s*=\s*['\x22][^'\x22>]*(?:captcha|challenge)",re.I)
def stop_reason(status,url,kind,body=None):
    u=urlsplit(url)
    if u.hostname!=HOST:return None
    if status in (401,403,404,429):return "HTTP_"+str(status)
    if kind in ("document","xhr","fetch") and status>=400:return "HTTP_"+str(status)
    if CHALLENGE_PATH.search(u.path):return "CHALLENGE_PATH"
    if body is not None:
        if isinstance(body,str):
            # Strip script/style bodies so mere references to captcha libraries do not count.
            cleaned=re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>"," ",body,flags=re.I|re.S)
            if CHALLENGE_TEXT.search(re.sub(r"<[^>]*>"," ",cleaned)):
                return "CHALLENGE_BODY"
            if CHALLENGE_ACTIVE_FORM.search(cleaned):
                return "CHALLENGE_BODY"
            if CHALLENGE_FORM.search(cleaned):
                # An attribute match is only an indicator, not proof of an active challenge.
                # Keep the existing stop behavior until independently verified.
                return "CHALLENGE_FORM_UNVERIFIED"
        elif isinstance(body,(dict,list)):
            for item in body if isinstance(body,list) else [body]:
                if not isinstance(item,dict):continue
                for key in ("captchaRequired","captcha_required","challengeRequired","blocked"):
                    if item.get(key) is True:return "CHALLENGE_JSON"
                for key in ("error","errors","message","errorMessage","code"):
                    if key in item and CHALLENGE_TEXT.search(json.dumps(item[key],ensure_ascii=False)):
                        return "CHALLENGE_JSON"
    return None
def self_test():
    u="https://"+HOST+"/restaurant/list"
    for code in (401,403,404,429,500,503):
        assert stop_reason(code,u,"document")=="HTTP_"+str(code)
    assert stop_reason(200,u,"document","<h1>자동입력 방지</h1>")=="CHALLENGE_BODY"
    assert stop_reason(200,u,"document",'<iframe src="/captcha/check"></iframe>')=="CHALLENGE_BODY"
    assert stop_reason(200,u,"document",'<iframe id="captcha-placeholder" style="display:none"></iframe>')=="CHALLENGE_FORM_UNVERIFIED"
    assert stop_reason(200,u,"document",'<input id="captcha" name="challenge">')=="CHALLENGE_FORM_UNVERIFIED"
    assert stop_reason(200,u,"document",'<form action="/challenge"><h1>보안 확인: 자동입력 방지</h1></form>')=="CHALLENGE_BODY"
    assert stop_reason(200,u,"xhr",{"captchaRequired":True})=="CHALLENGE_JSON"
    assert stop_reason(200,u,"xhr",{"errors":[{"message":"Access denied"}]})=="CHALLENGE_JSON"
    assert stop_reason(200,"https://"+HOST+"/captcha/check","document")=="CHALLENGE_PATH"
    assert stop_reason(200,u,"document","<script>captchaLib()</script><h1>음식점</h1>") is None
    assert stop_reason(200,u,"xhr",{"data":{"placeList":[]}}) is None
    assert stop_reason(404,"https://example.com/a","document") is None
    print("STOP_TEST_OK: HTTP, challenge URL, JSON, body, and unverified form evidence",flush=True)

def emit(event,**kw):
    print(event+" "+json.dumps({"time":datetime.datetime.now(datetime.timezone.utc).isoformat(),**kw},ensure_ascii=False),flush=True)
def main():
    os.umask(0o077)
    if STOP.exists():emit("STOP_PRESENT");return 2
    spec=importlib.util.spec_from_file_location("local_collector",ROOT/"collector-mac.py")
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    worker,_=m.modules()
    if not m.DB.is_file():raise RuntimeError("DB missing")
    stopped=False; accepted=0; counts={"response":0,"finished":0,"json":0,"matched":0,"commits":0,"error":0}
    with sync_playwright() as pw:
        b=pw.chromium.connect_over_cdp("http://127.0.0.1:9566",timeout=10000)
        if len(b.contexts)!=1:raise RuntimeError("Expected isolated browser context")
        context=b.contexts[0]
        def scope(url):
            u=urlsplit(url)
            return u.scheme=="https" and u.hostname==HOST and not PRIVATE.search(u.path)
        def halt(reason,status=None):
            nonlocal stopped
            if stopped:return
            stopped=True
            with STOP.open("a",encoding="utf-8") as f:
                f.write(reason+"\n");f.flush();os.fsync(f.fileno())
            emit("ACCESS_STOP",reason=reason,status=status)
        def on_response(r):
            if scope(r.url) and r.request.resource_type in ("document","xhr","fetch"):
                counts["response"]+=1
                emit("RESPONSE_SEEN",kind=r.request.resource_type,status=r.status,content_type=r.headers.get("content-type","").split(";")[0])
            reason=stop_reason(r.status,r.url,r.request.resource_type)
            if reason:halt(reason,r.status)
        def on_finished(req):
            nonlocal accepted
            if stopped or STOP.exists() or not scope(req.url) or req.resource_type not in ("document","xhr","fetch"):return
            counts["finished"]+=1
            emit("REQUEST_FINISHED",kind=req.resource_type)
            try:
                resp=req.response()
                if not resp or not scope(resp.url):return
                reason=stop_reason(resp.status,resp.url,req.resource_type)
                if reason:halt(reason,resp.status);return
                if resp.status!=200:return
                ctype=resp.headers.get("content-type","").lower()
                if "html" in ctype or req.resource_type=="document":
                    reason=stop_reason(resp.status,resp.url,req.resource_type,resp.text())
                    if reason:halt(reason,resp.status)
                    return
                if "json" not in ctype:
                    emit("NON_JSON_RESPONSE",content_type=ctype.split(";")[0]);return
                body=resp.json()
                counts["json"]+=1
                reason=stop_reason(resp.status,resp.url,req.resource_type,body)
                if reason:halt(reason,resp.status);return
                rows=[]
                for entry in body if isinstance(body,list) else [body]:
                    if not isinstance(entry,dict) or entry.get("errors") or not isinstance(entry.get("data"),dict):continue
                    clean={k:worker.project(v) for k,v in entry["data"].items() if k in ROOTS}
                    if clean:rows.append({"data":clean})
                if not rows:
                    emit("JSON_NO_SUPPORTED_ROOT",entries=len(body) if isinstance(body,list) else 1);return
                if stopped or STOP.exists():return
                counts["matched"]+=1
                emit("JSON_MATCHED",entries=len(rows))
                # Temporary projected payload only, no retained raw capture file.
                with tempfile.TemporaryDirectory(prefix="place9666-") as t:
                    f=Path(t)/"public-response.jsonl"
                    f.write_text(json.dumps({"event":"AJAX_BODY","status":200,"body":rows},ensure_ascii=False)+"\n",encoding="utf-8")
                    n=m.ingest(m.DB,f)
                counts["commits"]+=1
                accepted+=n;emit("SQL_COMMITTED",roots=n,total_roots=accepted)
            except Exception as e:
                counts["error"]+=1
                emit("INGEST_ERROR",type=type(e).__name__)
        context.on("response",on_response);context.on("requestfinished",on_finished)
        emit("OBSERVER_READY",pid=os.getpid(),port=9566,host=HOST,mode="passive",counts=m.status(m.DB)["counts"])
        last=time.monotonic()
        # Playwright dispatches browser events while a wait_for_event is pending.
        from playwright.sync_api import TimeoutError as PWTimeout
        while b.is_connected() and not stopped and not STOP.exists():
            try:context.wait_for_event("page",timeout=3000)
            except PWTimeout:pass
            if time.monotonic()-last>=15:
                emit("HEARTBEAT",roots=accepted,stages=counts);last=time.monotonic()
        emit("OBSERVER_END",roots=accepted,restricted=stopped)
        return 2 if stopped else 0
if __name__=="__main__":
    if sys.argv[1:]==["--self-test"]:self_test()
    else:sys.exit(main())
