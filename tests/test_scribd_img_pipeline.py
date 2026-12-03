"""Event/pipeline regressions; no external site or browser required."""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/zocbo'))
import scribd_viewer_pdf as viewer


class Pipeline(unittest.IsolatedAsyncioTestCase):
    async def test_slow_first_page_does_not_block_other_pages_and_slots_refill(self):
        gates = {n:asyncio.Event() for n in range(1,21)}
        eighth, ninth = asyncio.Event(), asyncio.Event()
        prepared, published = [], []
        active, peak = 0, 0
        async def prepare(n):
            prepared.append(n)
            if n==8:eighth.set()
            if n==9:ninth.set()
            return [str(n)]
        async def collect(n,sources):
            nonlocal active, peak
            active+=1;peak=max(peak,active)
            try:
                await gates[n].wait()
                return {'number':n}
            finally:active-=1
        async def publish(n,record):
            self.assertEqual(n,record['number'])
            published.append(n)
        task=asyncio.create_task(viewer.run_page_pipeline(range(1,21),prepare,collect,publish,8))
        try:
            await asyncio.wait_for(eighth.wait(),2)
            self.assertEqual(prepared,list(range(1,9)))
            self.assertEqual(published,[])
            gates[2].set()
            await asyncio.wait_for(ninth.wait(),2)
            self.assertIn(2,published)
            self.assertNotIn(1,published)
            self.assertEqual(prepared,list(range(1,10)))
        finally:
            for gate in gates.values():gate.set()
            await task
        self.assertEqual(sorted(published),list(range(1,21)))
        self.assertLessEqual(peak,8)
        self.assertEqual(active,0)

    async def test_cancellation_drains_collectors(self):
        active=0
        started=asyncio.Event()
        never=asyncio.Event()
        async def prepare(n):return [str(n)]
        async def collect(n,s):
            nonlocal active
            active+=1
            if active==3:started.set()
            try:await never.wait()
            finally:active-=1
        async def publish(*args):raise AssertionError('unfinished page published')
        task=asyncio.create_task(viewer.run_page_pipeline(range(10),prepare,collect,publish,3))
        await asyncio.wait_for(started.wait(),2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(active,0)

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
            requested=asyncio.create_task(index.wait_started([Request.url],2))
            index.on_request(Request())
            await requested
            self.assertFalse(reader.done())
            index.observe(Response())
            gate.set()
            result=await reader
            self.assertEqual(result['path'].read_bytes(),b'original-response-body')
            await index.close()

    async def test_failed_request_wakes_waiter_immediately(self):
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
            await index.close()


if __name__=='__main__':unittest.main()
