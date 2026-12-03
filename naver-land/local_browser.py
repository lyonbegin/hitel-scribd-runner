"""Drive an authorized, visible Naver Land page on a local Chrome via CDP.

The browser's existing UI issues requests. No direct remote HTTP fetch,
credential injection, stealth, proxy, or block-evasion behavior.
"""
import argparse
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit
from uuid import uuid4

from capture_store import init, ingest, summary, export
from live_log import LiveLog

HOSTS = {"new.land.naver.com", "fin.land.naver.com"}
LIST = re.compile(r"/api/articles(?:/complex/\d+)?$")
DETAIL = re.compile(r"/api/articles/(\d+)$")
DENIED = {401, 403, 429}
SECRET = re.compile(r"token|cookie|authorization|password|session|secret|signature|credential|api.?key", re.I)
CHALLENGE = re.compile(r"captcha|자동입력 방지|비정상적인 접근|접근이 제한|access denied|too many requests", re.I)

def stamp():
    return datetime.now(timezone.utc).isoformat()

def append(path, value):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(value, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())

def clean(value):
    if isinstance(value, dict):
        return {k: "[REDACTED]" if SECRET.search(k) else clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value

def safe_url(url):
    u = urlsplit(url)
    query = urlencode([(k, "[REDACTED]" if SECRET.search(k) else v)
                       for k, v in parse_qsl(u.query, keep_blank_values=True)])
    return urlunsplit((u.scheme, u.netloc, u.path, query, ""))

def endpoint(response, matcher):
    u = urlsplit(response.url)
    return u.scheme == "https" and u.hostname in HOSTS and bool(matcher.fullmatch(u.path))

def check_page(page):
    u = urlsplit(page.url)
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise RuntimeError("UNEXPECTED_PAGE: " + u.hostname if u.hostname else "UNEXPECTED_PAGE")
    if CHALLENGE.search(page.locator("body").inner_text(timeout=5000)[:5000]):
        raise RuntimeError("SITE_CHALLENGE: stop without retry")

def action(page, step, values):
    # Selectors and text are supplied by the operator from the visible UI.
    selector = step["selector"].format_map(values)
    loc = page.locator(selector)
    loc.wait_for(state="visible", timeout=8000)
    if loc.count() != 1:
        raise RuntimeError("UI_SELECTOR_NOT_UNIQUE: " + selector)
    op = step["op"]
    if op == "click":
        loc.click(timeout=8000)
    elif op == "fill":
        loc.fill(step["value"].format_map(values), timeout=8000)
    elif op == "press":
        loc.press(step["value"].format_map(values), timeout=8000)
    else:
        raise ValueError("invalid action: " + op)

def capture(page, trigger, matcher, journal, db, task_id):
    log = LiveLog(journal.parent)
    check_page(page)
    log.emit("AJAX_WAIT", task=task_id, endpoint=matcher.pattern)
    with page.expect_response(lambda r: endpoint(r, matcher), timeout=20000) as waiting:
        trigger()
    r = waiting.value
    log.emit("AJAX_RESPONSE", task=task_id, status=r.status, method=r.request.method, path=urlsplit(r.url).path)
    if r.status != 200:
        raise RuntimeError(f"HTTP_{r.status}: stop without retry")
    body = r.json()
    req = r.request
    payload = None
    if req.post_data:
        try:
            payload = clean(req.post_data_json)
        except Exception:
            payload = "[non-JSON body not retained]"
    event = {"event": "AJAX_BODY", "time": stamp(), "requestId": str(uuid4()),
             "status": r.status, "url": safe_url(r.url), "method": req.method,
             "postData": payload, "task": task_id, "body": clean(body)}
    # Durable journal first; database is reconstructable if a write is interrupted.
    append(journal, event)
    result = ingest(db, event)
    if result not in ("list", "detail"):
        raise RuntimeError("UNRECOGNIZED_RESPONSE")
    check_page(page)
    log.emit("LIST_SAVED" if result == "list" else "DETAIL_SAVED", task=task_id, **summary(db))
    return body

def config_tasks(cfg):
    for region in cfg["regions"]:
        for prop in cfg["property_types"]:
            for trade in cfg["trade_types"]:
                vals = {"region": region, "property_type": prop, "trade_type": trade}
                yield json.dumps([region, prop, trade], ensure_ascii=False), vals

def run_task(page, cfg, vals, task_id, journal, db):
    log = LiveLog(journal.parent)
    steps = cfg["search_steps"]
    if not steps:
        raise ValueError("search_steps required")
    for index, step in enumerate(steps[:-1], 1):
        log.emit("SEARCH_STEP", task=task_id, step=index, op=step["op"])
        action(page, step, vals)
    data = capture(page, lambda: action(page, steps[-1], vals), LIST, journal, db, task_id)
    for n in range(cfg["max_pages_per_task"]):
        log.emit("PAGE_BEGIN", task=task_id, page=n+1, count=len(data["articleList"]))
        for article in data["articleList"]:
            no = str(article["articleNo"])
            if db.execute("SELECT state FROM detail_queue WHERE article_no=?", (no,)).fetchone() == ("done",):
                log.emit("DETAIL_SKIP", article_no=no, reason="already_saved")
                continue
            log.emit("DETAIL_BEGIN", article_no=no, task=task_id)
            # Match only a visible list result, not a fabricated detail URL.
            local = dict(vals, article_no=no)
            matcher = re.compile(r"/api/articles/" + re.escape(no) + "$")
            capture(page, lambda: action(page, cfg["detail_open"], local),
                    matcher, journal, db, task_id)
            if cfg.get("detail_close"):
                action(page, cfg["detail_close"], local)
            time.sleep(cfg["delay_seconds"])
        if not data["isMoreData"]:
            return
        if n + 1 >= cfg["max_pages_per_task"]:
            raise RuntimeError("PAGE_LIMIT: task not marked complete")
        time.sleep(cfg["delay_seconds"])
        data = capture(page, lambda: action(page, cfg["next_page"], vals),
                       LIST, journal, db, task_id)
    raise RuntimeError("PAGE_LIMIT")

def validate(cfg):
    if cfg.get("authorized_use") is not True:
        raise ValueError("Confirm permitted use in the local config.")
    for name in ("regions", "property_types", "trade_types"):
        if not isinstance(cfg.get(name), list) or not cfg[name] or any(not isinstance(s, str) or not s.strip() for s in cfg[name]):
            raise ValueError(name + " must contain strings")
    if not 1 <= cfg["max_pages_per_task"] <= 20 or cfg["delay_seconds"] < 2:
        raise ValueError("Use bounded pages and a minimum two-second delay.")
    if not cfg.get("search_steps") or not cfg.get("detail_open") or not cfg.get("next_page"):
        raise ValueError("Record actual visible UI selectors first.")
    for step in cfg["search_steps"] + [cfg["detail_open"], cfg["next_page"]] + ([cfg["detail_close"]] if cfg.get("detail_close") else []):
        if not step.get("selector") or step.get("op") not in {"click", "fill", "press"}:
            raise ValueError("invalid UI step")

def inspect(page):
    check_page(page)
    # JavaScript executes inside the existing browser page, without requesting data.
    print(json.dumps(page.evaluate("""() => Array.from(document.querySelectorAll(
       'input,button,select,[role=button],a[href]')).filter(e => e.getClientRects().length)
       .slice(0,250).map(e => ({tag:e.tagName,id:e.id,role:e.getAttribute('role'),
       label:e.getAttribute('aria-label'),placeholder:e.getAttribute('placeholder'),
       text:(e.innerText||'').trim().slice(0,100)}))"""), ensure_ascii=False, indent=2))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=9777)
    p.add_argument("--config", type=Path)
    p.add_argument("--output", type=Path, default=Path.home()/"HITEL-NaverLand")
    p.add_argument("--inspect", action="store_true")
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--region")
    p.add_argument("--property-type")
    p.add_argument("--trade-type")
    args = p.parse_args()
    if not 1 <= args.port <= 65535 or args.limit < 1:
        p.error("invalid port or limit")
    log = LiveLog(args.output)
    log.emit("RUN_BEGIN", mode="inspect" if args.inspect else "collect", port=args.port)
    cfg = None
    if not args.inspect:
        if not args.config:
            p.error("--config required for collection")
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
        validate(cfg)
        for field, value in (("regions", args.region), ("property_types", args.property_type),
                             ("trade_types", args.trade_type)):
            if value:
                if value not in cfg[field]:
                    p.error(f"{field}: requested value not in verified local configuration")
                cfg[field] = [value]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{args.port}", timeout=10000)
        pages = [p for c in browser.contexts for p in c.pages if urlsplit(p.url).hostname in HOSTS]
        if len(pages) != 1:
            raise RuntimeError("Open exactly one Naver Land tab before running.")
        page = pages[0]
        check_page(page)
        log.emit("CDP_READY", naver_tabs=len(pages))
        if args.inspect:
            inspect(page)
            log.emit("RUN_END", mode="inspect")
            return
        args.output.mkdir(parents=True, exist_ok=True)
        journal = args.output/"ajax.jsonl"
        progress = args.output/"progress.jsonl"
        db_path = args.output/"articles.sqlite"
        with sqlite3.connect(db_path) as db:
            init(db)
            if journal.exists():
                with journal.open(encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            ingest(db, json.loads(line))
            completed = set()
            if progress.exists():
                for line in progress.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    if row["status"] == "complete":
                        completed.add(row["task"])
            count = 0
            try:
                for task_id, vals in config_tasks(cfg):
                    if task_id in completed:
                        continue
                    if count >= args.limit:
                        break
                    count += 1
                    append(progress, {"task":task_id,"status":"running","time":stamp()})
                    log.emit("TASK_BEGIN", task=task_id, **vals, **summary(db))
                    try:
                        run_task(page, cfg, vals, task_id, journal, db)
                    except Exception as exc:
                        append(progress, {"task":task_id,"status":"incomplete","time":stamp(),
                                         "reason":type(exc).__name__})
                        log.emit("TASK_ERROR", task=task_id, error=type(exc).__name__)
                        raise
                    append(progress, {"task":task_id,"status":"complete","time":stamp()})
                    log.emit("TASK_COMPLETE", task=task_id, **summary(db))
            finally:
                export(db, args.output/"articles.csv")
                log.emit("SUMMARY", **summary(db))
        log.emit("RUN_END", mode="collect")

if __name__ == "__main__":
    main()
