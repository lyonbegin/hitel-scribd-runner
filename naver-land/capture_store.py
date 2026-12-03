"""Offline processor for authorized browser CDP captures (no network requests)."""
import argparse
import csv
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

DDL = """
CREATE TABLE IF NOT EXISTS articles(
 article_no TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS detail_queue(
 article_no TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('pending','done')));
CREATE TABLE IF NOT EXISTS details(
 article_no TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS list_pages(
 capture_id TEXT PRIMARY KEY, path TEXT NOT NULL, item_count INTEGER NOT NULL,
 has_more INTEGER NOT NULL);
"""
def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",",":"))

def init(db):
    db.executescript(DDL)

def ingest(db, event):
    if event.get("event") != "AJAX_BODY" or event.get("status") != 200:
        return "ignored"
    u = urlsplit(event.get("url",""))
    if u.hostname not in {"new.land.naver.com","fin.land.naver.com"}:
        return "ignored"
    body = event.get("body")
    if not isinstance(body,dict):
        return "ignored"
    path = u.path
    if path == "/api/articles" or re.fullmatch(r"/api/articles/complex/\d+",path):
        rows = body.get("articleList")
        more = body.get("isMoreData")
        if not isinstance(rows,list) or not isinstance(more,bool):
            raise ValueError("invalid list schema")
        ids = [str(x.get("articleNo","")) for x in rows]
        if any(not x.isdigit() for x in ids):
            raise ValueError("invalid articleNo")
        with db:
            for no, row in zip(ids,rows):
                db.execute("INSERT INTO articles VALUES (?,?) ON CONFLICT(article_no) DO UPDATE SET payload=excluded.payload",(no,dump(row)))
                db.execute("INSERT OR IGNORE INTO detail_queue VALUES (?,'pending')",(no,))
            key = dump([event.get("time"),event.get("requestId"),event.get("url")])
            db.execute("INSERT OR IGNORE INTO list_pages VALUES (?,?,?,?)",(key,path,len(rows),int(more)))
        return "list"
    m = re.fullmatch(r"/api/articles/(\d+)",path)
    if m:
        d=body.get("articleDetail")
        if not isinstance(d,dict) or str(d.get("articleNo")) != m.group(1):
            raise ValueError("detail articleNo mismatch")
        no=m.group(1)
        with db:
            db.execute("INSERT INTO details VALUES (?,?) ON CONFLICT(article_no) DO UPDATE SET payload=excluded.payload",(no,dump(body)))
            db.execute("INSERT INTO detail_queue VALUES (?,'done') ON CONFLICT(article_no) DO UPDATE SET state='done'",(no,))
        return "detail"
    return "ignored"

def summary(db):
    return {k:db.execute(sql).fetchone()[0] for k,sql in {
        "articles":"SELECT count(*) FROM articles",
        "detail_done":"SELECT count(*) FROM detail_queue WHERE state='done'",
        "detail_pending":"SELECT count(*) FROM detail_queue WHERE state='pending'",
        "list_pages":"SELECT count(*) FROM list_pages",
        "pages_with_more":"SELECT count(*) FROM list_pages WHERE has_more=1"
    }.items()}

def export(db,path):
    with open(path,"w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["articleNo","name","trade","deposit","rent","area2","feature","detailDescription","parkingPossibleYN","roomCount","detail_state"])
        for no,payload,detail,state in db.execute("SELECT a.article_no,a.payload,d.payload,q.state FROM articles a JOIN detail_queue q USING(article_no) LEFT JOIN details d USING(article_no) ORDER BY a.article_no"):
            a=json.loads(payload)
            d=json.loads(detail)["articleDetail"] if detail else {}
            writer.writerow([no,a.get("articleName"),a.get("tradeTypeName"),a.get("dealOrWarrantPrc"),a.get("rentPrc"),a.get("area2"),a.get("articleFeatureDesc"),d.get("detailDescription"),d.get("parkingPossibleYN"),d.get("roomCount"),state])

def selftest():
    db=sqlite3.connect(":memory:")
    init(db)
    def event(path,body,rid):
        return {"event":"AJAX_BODY","status":200,"url":"https://new.land.naver.com"+path,"requestId":rid,"body":body}
    a=event("/api/articles",{"articleList":[{"articleNo":"101"},{"articleNo":"102"}],"isMoreData":True},"1")
    b=event("/api/articles/complex/1",{"articleList":[{"articleNo":"102"},{"articleNo":"103"}],"isMoreData":False},"2")
    d=event("/api/articles/102",{"articleDetail":{"articleNo":"102","detailDescription":"test"}},"3")
    for x in (a,b,d,a,b,d):
        ingest(db,x)
    assert summary(db)=={"articles":3,"detail_done":1,"detail_pending":2,"list_pages":2,"pages_with_more":1},summary(db)
    try:
        ingest(db,event("/api/articles/103",{"articleDetail":{"articleNo":"102"}},"4"))
    except ValueError:
        pass
    else:
        raise AssertionError("mismatch not rejected")
    assert summary(db)["detail_pending"]==2
    print("OFFLINE_FIXTURE_PASS",dump(summary(db)),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--selftest",action="store_true")
    p.add_argument("--input",type=Path)
    p.add_argument("--db",type=Path,default=Path("articles.sqlite"))
    p.add_argument("--csv",type=Path,default=Path("articles.csv"))
    a=p.parse_args()
    if a.selftest:
        selftest()
        return
    if not a.input:
        p.error("--input required")
    with sqlite3.connect(a.db) as db:
        init(db)
        with a.input.open(encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    ingest(db,json.loads(line))
        export(db,a.csv)
        print(dump(summary(db)))
if __name__=="__main__":
    main()

