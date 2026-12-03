"""Offline end-to-end test; route every request locally, never contact Naver."""
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from local_browser import run_task, validate, config_tasks
from capture_store import init, summary
from playwright.sync_api import sync_playwright

HTML = """<!doctype html><body><input id="search"><button id="find">Find</button>
<div id="list"></div><button id="next">Next</button><button id="close">Close</button>
<script>
let p=0;
function list(n){
  fetch('/api/articles?page='+n).then(r=>r.json()).then(d=>{
    document.querySelector('#list').innerHTML=d.articleList.map(a=>
      '<button id="article-'+a.articleNo+'" onclick="detail('+a.articleNo+')">article '+a.articleNo+'</button>').join('');
  });
}
function detail(n){fetch('/api/articles/'+n).then(r=>r.json());}
document.querySelector('#find').onclick=()=>{p=1;list(p)};
document.querySelector('#next').onclick=()=>list(++p);
</script></body>"""
def main():
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_EXECUTABLE"), headless=True)
        page = browser.new_page()
        def route(r):
            path = r.request.url.split("?",1)[0]
            if path.endswith("/complexes"):
                r.fulfill(content_type="text/html",body=HTML)
            elif path.endswith("/api/articles"):
                first=r.request.url.endswith("page=1")
                r.fulfill(json={"articleList":[{"articleNo":"101" if first else "102"}],"isMoreData":first})
            elif "/api/articles/" in path:
                no=path.rsplit("/",1)[1]
                r.fulfill(json={"articleDetail":{"articleNo":no,"detailDescription":"fixture"}})
            else:
                r.abort()
        page.route("**/*",route)
        page.goto("https://new.land.naver.com/complexes")
        cfg={"authorized_use":True,"regions":["서울 강서구 등촌동"],"property_types":["아파트"],"trade_types":["전세"],
             "search_steps":[{"op":"fill","selector":"#search","value":"{region}"},{"op":"click","selector":"#find"}],
             "detail_open":{"op":"click","selector":"#article-{article_no}"},
             "detail_close":{"op":"click","selector":"#close"},
             "next_page":{"op":"click","selector":"#next"},"max_pages_per_task":2,"delay_seconds":2}
        validate(cfg)
        task,vals=next(config_tasks(cfg))
        db=sqlite3.connect(":memory:")
        init(db)
        journal=Path(tmp)/"ajax.jsonl"
        run_task(page,cfg,vals,task,journal,db)
        assert summary(db)=={"articles":2,"detail_done":2,"detail_pending":0,"list_pages":2,"pages_with_more":1},summary(db)
        assert len(journal.read_text().splitlines())==4
        print("BROWSER_FIXTURE_PASS",json.dumps(summary(db)))
        browser.close()
if __name__=="__main__":
    main()
