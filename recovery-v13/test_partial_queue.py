"""Offline test of the actual run loop and real persistent queue claim/fail."""
import contextlib,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
import windows_run as wr,windows_client as wc
import cdp_attach

with tempfile.TemporaryDirectory() as tmp:
    db=Path(tmp)/'fixture.sqlite3'
    wc.init(db);m=wr.configure(db)
    with sqlite3.connect(db) as c:
        ids=[r[0] for r in c.execute("SELECT task_id FROM collection_task WHERE kind=? AND state='PENDING' ORDER BY task_id LIMIT 2",(m.region.KIND,))]
        assert len(ids)==2
        c.execute('DELETE FROM collection_task WHERE task_id NOT IN (?,?)',ids)
    visits=[]
    def simulated_task(c,m,context,existing_page=None,exclude_tasks=(),**kw):
        assert not kw
        job=m.region.claim(c,exclude_tasks)
        if job is None:return False
        visits.append(job['task_id'])
        assert m.region.fail(c,job,'DETAIL_PAGE_INCOMPLETE:2/3')=='PARTIAL'
        exc=wr.DetailPageItemPartial('DETAIL_PAGE_INCOMPLETE:2/3');exc.task_id=job['task_id']
        raise exc
    with patch.object(wr,'configure',return_value=m),patch.object(m,'sync_playwright',side_effect=lambda:contextlib.nullcontext(None)),patch.object(cdp_attach,'attach',return_value=(None,None,None)),patch.object(wr,'task',side_effect=simulated_task),patch.object(wr.time,'sleep'):
        wr.run(db,0)
    assert visits==ids,visits
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM collection_task WHERE state='PARTIAL' AND attempt_count=1").fetchone()[0]==2
        assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    print('QUEUE_PARTIAL_CONTINUATION_OK distinct_tasks=2 attempts_each=1 retained_partial=2 synthetic_only=true')
