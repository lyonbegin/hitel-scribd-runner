#!/usr/bin/env python3
"""Mac-native isolated authorized-file ingestion, using original worker-v3 storage.
No provider automation, no resetting of blocked jobs. Local browser fixture only."""
import argparse, contextlib, datetime, fcntl, hashlib, importlib.util, json, os, sqlite3, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DB=ROOT/"data"/"place-research-v1.sqlite3"
INBOX=ROOT/"authorized-inbox"
OLD=Path.home()/"HITEL-NaverPlace-mac"/"database-v1"
EXPECTED_WORKER="5003e0ecef3d95597f06914fa01e759d40797db7960171543b46918f2272efd3"
EXPECTED_QUEUE="4d17d3ef0c039d425e8fcfd37d7700c833b6368991c059177c1e9d84896a8b32"
TABLES=("place_identity","search_page","search_page_member","place_observation","place_detail_section","capture_response","collection_task")
def module(name,file,expected):
    p=ROOT/file
    if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
        raise RuntimeError("Source mismatch: "+file)
    spec=importlib.util.spec_from_file_location(name,p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    return m
def modules():
    w=module("worker_v3","worker-v3.py",EXPECTED_WORKER)
    q=module("region_queue","region-queue-v1.py",EXPECTED_QUEUE)
    w.STOP=ROOT/"data"/"worker-v3-stop.json"
    return w,q
def init(db):
    if db.exists():raise FileExistsError(db)
    db.parent.mkdir(parents=True,exist_ok=True)
    w,q=modules()
    try:
        with sqlite3.connect((OLD/"place-research-v1.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=10) as old:
            ddl=[r[0] for r in old.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'view' THEN 2 ELSE 3 END,name")]
        with sqlite3.connect(db) as c:
            c.executescript(";\n".join(ddl)+";")
            c.execute("PRAGMA foreign_keys=ON")
            with c:
                for d in q.DISTRICTS:
                    for category in q.CATEGORIES:q.seed_page(c,d,category,1)
            w.verify(c)
    except BaseException:
        db.unlink(missing_ok=True);raise
def status(db):
    with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=10) as c:
        return {"counts":{t:c.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in TABLES},"integrity":c.execute("PRAGMA quick_check").fetchone()[0],"foreign_key_errors":len(c.execute("PRAGMA foreign_key_check").fetchall()),"queue":dict(c.execute("SELECT state,count(*) FROM collection_task GROUP BY state"))}
def ingest(db,path,mode="authorized_input"):
    if not path.is_file() or path.is_symlink() or path.stat().st_size>30*1024*1024:
        raise ValueError("Invalid local input")
    w,_=modules()
    if w.STOP.exists():raise RuntimeError("Local import stop marker")
    with (db.parent/"ingest.lock").open("a+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with contextlib.closing(w.conn(db)) as c:
            n=w.ingest(c,path,mode);w.verify(c)
    return n
def fixture():
    with tempfile.TemporaryDirectory(prefix="place9666-fixture-") as d:
        p=Path(d);db=p/"fixture.sqlite3";init(db)
        before=status(db)
        f=p/"fixture.jsonl"
        f.write_text(json.dumps({"event":"AJAX_BODY","status":200,"body":{"data":{"placeList":{"businesses":{"items":[{"id":"1234567890","name":"Synthetic fixture"}],"total":1}},"placeDetail":{"id":"1234567890","name":"Synthetic fixture"}}}})+"\n",encoding="utf-8")
        n=ingest(db,f,"fixture")
        after=status(db)
        assert n==2 and after["counts"]["place_identity"]==1 and after["counts"]["place_detail_section"]>=2 and after["counts"]["search_page"]==1
        assert ingest(db,f,"fixture")==0
        print("MAC9666_SQL_FIXTURE "+json.dumps({"before":before,"after":after,"roots":n,"duplicate_import_roots":0}),flush=True)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=DB)
    s=p.add_subparsers(dest="command",required=True)
    for name in ("init","status","self-test"):s.add_parser(name)
    i=s.add_parser("import-local");i.add_argument("input",type=Path)
    a=p.parse_args();db=a.db.resolve()
    if a.command=="self-test":fixture();return
    if a.command=="init":init(db)
    elif a.command=="import-local":print("IMPORTED_ROOTS",ingest(db,a.input.resolve()))
    print("MAC9666_STATUS "+json.dumps(status(db)),flush=True)
if __name__=="__main__":main()
