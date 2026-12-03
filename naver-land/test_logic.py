"""Offline unit test: no browser or network required."""
import json
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from local_browser import run_task, config_tasks, validate, safe_url, capture, LIST
from capture_store import init, summary, ingest

class FakePage:
    url = "https://new.land.naver.com/complexes"
    def __init__(self):
        self.actions = []
        self.next_response = None
    def locator(self, selector):
        page = self
        class Loc:
            def count(self): return 1
            def wait_for(self, **kw): pass
            def inner_text(self, **kw): return "fixture"
            def fill(self, value, **kw): page.actions.append(value)
            def click(self, **kw):
                page.actions.append(selector)
                x = {"#find":("articles?page=1",{"articleList":[{"articleNo":"101"}],"isMoreData":True}),
                     "#next":("articles?page=2",{"articleList":[{"articleNo":"102"}],"isMoreData":False})}
                if selector.startswith("#article-"):
                    no = selector.split("-")[-1]
                    path, data = "articles/"+no, {"articleDetail":{"articleNo":no}}
                elif selector in x: path, data = x[selector]
                else: return
                page.next_response = SimpleNamespace(url="https://new.land.naver.com/api/"+path,status=200,
                    json=lambda: data,request=SimpleNamespace(post_data=None,method="GET"))
        return Loc()
    def expect_response(self, pred, timeout):
        page = self
        class Wait:
            def __enter__(self): return self
            def __exit__(self,*args):
                assert pred(page.next_response)
                self.value = page.next_response
        return Wait()

def main():
    cfg={"authorized_use":True,"regions":["등촌동"],"property_types":["아파트"],"trade_types":["전세"],
         "search_steps":[{"op":"fill","selector":"#search","value":"{region}"},{"op":"click","selector":"#find"}],
         "detail_open":{"op":"click","selector":"#article-{article_no}"},"detail_close":{"op":"click","selector":"#close"},
         "next_page":{"op":"click","selector":"#next"},"max_pages_per_task":2,"delay_seconds":2}
    validate(cfg)
    task, vals=next(config_tasks(cfg))
    with tempfile.TemporaryDirectory() as tmp, patch("local_browser.time.sleep"):
        journal=Path(tmp)/"ajax.jsonl"
        db=sqlite3.connect(":memory:")
        init(db)
        page=FakePage()
        run_task(page,cfg,vals,task,journal,db)
        expected={"articles":2,"detail_done":2,"detail_pending":0,"list_pages":2,"pages_with_more":1}
        assert summary(db)==expected
        assert len(journal.read_text().splitlines())==4
        replay=sqlite3.connect(":memory:")
        init(replay)
        for line in journal.read_text().splitlines()*2: ingest(replay,json.loads(line))
        assert summary(replay)==expected
        run_task(page,cfg,vals,task,journal,db)
        assert page.actions.count("#article-101")==1 and page.actions.count("#article-102")==1
        assert "secret123" not in safe_url("https://new.land.naver.com/api/articles?token=secret123&page=1")
        # Non-200 response must not be stored or retried.
        page.next_response.status=429
        before=journal.read_bytes()
        try:
            capture(page,lambda:None,LIST,journal,db,task)
        except RuntimeError as e:
            assert "HTTP_429" in str(e)
        else: raise AssertionError("429 not blocked")
        assert journal.read_bytes()==before
        print("LOGIC_PASS",json.dumps(expected))
if __name__=="__main__": main()
