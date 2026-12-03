"""Event-driven collection tests; no site or browser login required."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/zocbo'))
import scribd_viewer_pdf as viewer


class Collector(unittest.IsolatedAsyncioTestCase):
    async def test_scroll_can_reach_all_pages_before_any_response_finishes(self):
        release=asyncio.Event()
        received=[]; saved=[]
        async def collect(n,sources):
            received.append(n)
            await release.wait()
            return {'number':n}
        async def publish(n,record):saved.append(n)
        c=viewer.BackgroundCollector(collect,publish)
        c.start(40,[])
        # A sweep can announce every page, even though all response bodies are blocked.
        for n in range(1,41):c.notify(n,[str(n)])
        self.assertEqual(len(c.tasks),40)
        self.assertEqual(saved,[])
        release.set()
        self.assertEqual(await c.finish(2),[])
        self.assertEqual(sorted(saved),list(range(1,41)))
        self.assertEqual(sorted(received),list(range(1,41)))
        await c.close()

    async def test_out_of_order_responses_and_only_missing_page_retry(self):
        gates={1:asyncio.Event(),2:asyncio.Event(),3:asyncio.Event()}
        second_saved=asyncio.Event();saved=[];attempts={}
        async def collect(n,s):
            attempts[n]=attempts.get(n,0)+1
            await gates[n].wait()
            if n==3 and attempts[n]==1:raise RuntimeError('failed')
            return {'number':n}
        async def publish(n,r):
            saved.append(n)
            if n==2:second_saved.set()
        c=viewer.BackgroundCollector(collect,publish);c.start(3,[])
        for n in range(1,4):c.notify(n,[str(n)])
        gates[2].set();await asyncio.wait_for(second_saved.wait(),2)
        self.assertEqual(saved,[2])
        gates[1].set();gates[3].set()
        self.assertEqual(await c.finish(2),[3])
        c.retry(c.missing())
        self.assertEqual(await c.finish(2),[])
        self.assertEqual(attempts,{1:1,2:1,3:2})
        await c.close()

    async def test_reused_pages_and_duplicate_dom_events_do_not_resave(self):
        saved=[]
        async def collect(n,s):return {'number':n}
        async def publish(n,r):saved.append(n)
        c=viewer.BackgroundCollector(collect,publish)
        c.notify(1,['old-url']);c.start(2,[1])
        c.notify(1,['changed-url'])
        c.notify(2,['url']);c.notify(2,['url'])
        self.assertEqual(await c.finish(2),[])
        self.assertEqual(saved,[2])
        await c.close()

    async def test_changed_source_is_collected_before_completion(self):
        first=asyncio.Event();release=asyncio.Event();saved=[]
        async def collect(n,s):
            if s==['old']:first.set();await release.wait()
            return {'source':s}
        async def publish(n,r):saved.append(r['source'])
        c=viewer.BackgroundCollector(collect,publish);c.start(1,[]);c.notify(1,['old'])
        await first.wait();c.notify(1,['new']);release.set()
        self.assertEqual(await c.finish(2),[])
        self.assertEqual(saved,[['new']]);await c.close()

    async def test_cancel_drains_background_tasks(self):
        started=asyncio.Event();never=asyncio.Event();active=0
        async def collect(n,s):
            nonlocal active
            active+=1;started.set()
            try:await never.wait()
            finally:active-=1
        async def publish(n,r):raise AssertionError('unfinished data saved')
        c=viewer.BackgroundCollector(collect,publish);c.start(1,[]);c.notify(1,['url'])
        await started.wait();await c.close()
        self.assertEqual(active,0);self.assertFalse(c.tasks)

    async def test_checkpoint_failure_is_reported_and_not_unhandled(self):
        async def collect(n,s):return {}
        async def publish(n,r):raise OSError('disk full')
        c=viewer.BackgroundCollector(collect,publish);c.start(1,[]);c.notify(1,['url'])
        self.assertEqual(await c.finish(2),[1])
        self.assertIn('disk full',c.failures[1]);await c.close()


class Network(unittest.IsolatedAsyncioTestCase):
    async def test_network_events_wake_waiters_without_polling(self):
        class Page:
            def on(self,event,fn):pass
            def remove_listener(self,event,fn):pass
        class Request:
            url='https://example.test/page.jpg'
            resource_type='image'
        gate=asyncio.Event()
        class Response:
            url=Request.url
            request=Request()
            status=200
            headers={'content-type':'application/octet-stream'}
            async def body(self):
                await gate.wait()
                return b'original-response-body'
        with tempfile.TemporaryDirectory() as td:
            index=viewer.ImageResponseIndex(Page(),Path(td)/'responses')
            reader=asyncio.create_task(index.read(Request.url,2))
            index.on_request(Request());index.observe(Response());gate.set()
            result=await reader
            self.assertEqual(result['path'].read_bytes(),b'original-response-body')
            await index.close()

    async def test_failed_request_can_be_rearmed_for_viewer_retry(self):
        class Page:
            def on(self,*args):pass
            def remove_listener(self,*args):pass
        class Request:
            url='https://example.test/missing.jpg'
            resource_type='image'
        with tempfile.TemporaryDirectory() as td:
            index=viewer.ImageResponseIndex(Page(),Path(td)/'responses')
            index.on_failed(Request())
            with self.assertRaisesRegex(RuntimeError,'IMG_REQUEST_FAILED'):
                await index.read(Request.url,30)
            index.reset_failed([Request.url])
            self.assertNotIn(Request.url,index.errors)
            self.assertNotIn(Request.url,index.available)
            await index.close()

if __name__=='__main__':unittest.main()
