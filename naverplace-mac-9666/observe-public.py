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
def emit(event,**kw):
    print(event+" "+json.dumps({"time":datetime.datetime.now(datetime.timezone.utc).isoformat(),**kw},ensure_ascii=False),flush=True)
def main():
    os.umask(0o077)
    if STOP.exists():emit("STOP_PRESENT");return 2
    spec=importlib.util.spec_from_file_location("local_collector",ROOT/"collector-mac.py")
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    worker,_=m.modules()
    if not m.DB.is_file():raise RuntimeError("DB missing")
    stopped=False; accepted=0
    with sync_playwright() as pw:
        b=pw.chromium.connect_over_cdp("http://127.0.0.1:9666",timeout=10000)
        if len(b.contexts)!=1:raise RuntimeError("Expected isolated browser context")
        context=b.contexts[0]
        def scope(url):
            u=urlsplit(url)
            return u.scheme=="https" and u.hostname==HOST and not PRIVATE.search(u.path)
        def on_response(r):
            nonlocal stopped
            if urlsplit(r.url).hostname!=HOST:return
            if r.status in (401,403,429):
                STOP.write_text(str(r.status)+"\n",encoding="utf-8")
                stopped=True;emit("ACCESS_STOP",status=r.status)
        def on_finished(req):
            nonlocal accepted
            if stopped or STOP.exists() or not scope(req.url) or req.resource_type not in ("xhr","fetch"):return
            try:
                resp=req.response()
                if not resp or resp.status!=200 or not scope(resp.url) or "json" not in resp.headers.get("content-type","").lower():return
                body=resp.json()
                rows=[]
                for entry in body if isinstance(body,list) else [body]:
                    if not isinstance(entry,dict) or entry.get("errors") or not isinstance(entry.get("data"),dict):continue
                    clean={k:worker.project(v) for k,v in entry["data"].items() if k in ROOTS}
                    if clean:rows.append({"data":clean})
                if not rows or stopped or STOP.exists():return
                # Temporary projected payload only, no retained raw capture file.
                with tempfile.TemporaryDirectory(prefix="place9666-") as t:
                    f=Path(t)/"public-response.jsonl"
                    f.write_text(json.dumps({"event":"AJAX_BODY","status":200,"body":rows},ensure_ascii=False)+"\n",encoding="utf-8")
                    n=m.ingest(m.DB,f)
                accepted+=n;emit("SQL_COMMITTED",roots=n,total_roots=accepted)
            except Exception as e:emit("INGEST_ERROR",type=type(e).__name__)
        context.on("response",on_response);context.on("requestfinished",on_finished)
        emit("OBSERVER_READY",pid=os.getpid(),port=9666,host=HOST,mode="passive",counts=m.status(m.DB)["counts"])
        last=time.monotonic()
        # Playwright dispatches browser events while a wait_for_event is pending.
        from playwright.sync_api import TimeoutError as PWTimeout
        while b.is_connected() and not stopped and not STOP.exists():
            try:context.wait_for_event("page",timeout=3000)
            except PWTimeout:pass
            if time.monotonic()-last>=15:
                emit("HEARTBEAT",roots=accepted);last=time.monotonic()
        emit("OBSERVER_END",roots=accepted,restricted=stopped)
        return 2 if stopped else 0
if __name__=="__main__":sys.exit(main())
