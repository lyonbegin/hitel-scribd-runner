import ast, asyncio, collections, contextlib, io, json, os, sys, tempfile, threading, unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'/'zocbo'))
import scribd_viewer_pdf as v
from PIL import Image
from pypdf import PdfReader

class LocalTests(unittest.TestCase):
    def test_filename_and_removed_paths(self):
        self.assertEqual(v.output_filename({'document_id':'1063051895','original_url':'https://www.scribd.com/document/1063051895/answer-2015-m1-mat-01-01-v03'}),'1063051895_1063051895-answer-2015-m1-mat-01-01-v03.pdf')
        source=Path(v.__file__).read_text(encoding='utf-8')
        for removed in ['scrollIntoView','requestAnimationFrame','expose_binding','__hitelImages','response.body()','page.images','to_thread']:
            self.assertNotIn(removed,source)
        ps=(ROOT/'ops/HITEL-Scribd-Start.ps1').read_text(encoding='utf-8-sig')
        engine=ps.split("$source = @'\n",1)[1].split("\n'@",1)[0]
        compile(engine,'engine','exec')
        self.assertNotIn('modal-download-button',engine)
        self.assertIn("$downloads = 'D:\\Scribd'",ps)
        self.assertIn('SingleInstance(work)',engine)
        self.assertIn('System.Threading.Mutex',ps)
        self.assertIn('limit=slots+2',engine)
    def test_document_pipeline_refills_without_batch_barrier(self):
        ps=(ROOT/'ops/HITEL-Scribd-Start.ps1').read_text(encoding='utf-8-sig')
        source=ps.split("$source = @'\n",1)[1].split("\n'@",1)[0]
        function=next(n for n in ast.parse(source).body if getattr(n,'name','')=='run_worker_pool')
        namespace={'asyncio':asyncio};exec(compile(ast.Module([function],[]),'runner','exec'),namespace)
        async def scenario():
            release=asyncio.Event();started=[]
            async def worker(row,index):
                started.append(index)
                if index==1:return
                await release.wait()
            task=asyncio.create_task(namespace['run_worker_pool'](list(range(6)),worker,limit=5))
            for _ in range(100):
                if 6 in started:break
                await asyncio.sleep(.001)
            self.assertIn(6,started)
            release.set();await task
        asyncio.run(scenario())
    def test_single_instance(self):
        with tempfile.TemporaryDirectory() as d:
            with v.SingleInstance(d):
                with self.assertRaisesRegex(RuntimeError,'ALREADY_RUNNING'):
                    with v.SingleInstance(d):pass
            with v.SingleInstance(d):pass
    def test_terminal_dashboard_reuses_rows_and_detail_log_is_sparse(self):
        with tempfile.TemporaryDirectory() as d:
            log=v.StageLog(d);log.dashboard.enabled=False
            log.emit('DOCUMENT_START','100')
            log.emit('IMAGE_REQUEST','100',page=1,image=1)
            log.emit('IMAGE_RECEIVED','100',page=1,image=1,bytes=10)
            log.emit('PAGE_SAVED','100',page=1,total=20)
            log.emit('DOCUMENT_END','100',status='pdf_saved_on_pc')
            stages=[json.loads(line)['stage'] for line in log.path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(stages,['DOCUMENT_START','DOCUMENT_END'])
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            dashboard=v.TerminalDashboard(3);dashboard.enabled=True
            dashboard.update('TAB_BUDGET','',{})
            dashboard.update('TAB_ASSIGNED','100',{'target_id':'tab-a'})
            dashboard.update('VIEWER_READY','100',{'total':20})
            dashboard.update('PAGE_SAVED','100',{'page':10,'total':20})
            dashboard.last_render=0;dashboard.update('PAGE_SAVED','100',{'page':11,'total':20})
            dashboard.update('TAB_ASSIGNED','200',{'target_id':'tab-a'})
        self.assertIn('\x1b[4A',output.getvalue())
        self.assertIn('200',output.getvalue())
    def test_closed_worker_tab_is_replaced_and_returned_to_pool(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as d:
                closed=Mock();closed.is_closed.return_value=True
                replacement=Mock();replacement.is_closed.return_value=False;replacement.on=Mock()
                context=SimpleNamespace(new_page=AsyncMock(return_value=replacement),pages=[])
                pool=v.TabPool(context,d,SimpleNamespace(emit=Mock()),limit=1)
                pool.pages['closed']={'page':closed,'doc':''};pool.queue.put_nowait(('closed',closed))
                pool.target_id=AsyncMock(return_value='replacement')
                async with pool.lease('123') as page:self.assertIs(page,replacement)
                self.assertEqual(pool.queue.qsize(),1)
                target,page=pool.queue.get_nowait()
                self.assertEqual(target,'replacement');self.assertIs(page,replacement)
                self.assertIsNone(pool.fatal)
        asyncio.run(scenario())
    def test_pdf_verification_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);paths=[]
            for i,color in enumerate(['red','green','blue']):
                p=d/f'{i}.png';Image.new('RGB',(100,120),color).save(p);paths.append(str(p))
            target=d/'1_1-title.pdf';job={'kind':'pdf','paths':paths,'target':str(target)}
            self.assertEqual(v.child_job(job)['pages'],3)
            reader=PdfReader(str(target));self.assertEqual(len(reader.pages),3)
            self.assertEqual([p.images[0].image.convert('RGB').getpixel((0,0)) for p in reader.pages],[(255,0,0),(0,128,0),(0,0,255)])
            digest=v.digest(target)
            with self.assertRaises(ValueError):v.child_job(job)
            self.assertEqual(v.digest(target),digest)


def html(doc,deleted=False,missing=False):
    if deleted:return '<title>Deletion notice</title><h1>Deletion notice</h1><p>The document <b>Sample</b> has been deleted.</p>'
    meta=json.dumps({'wordDocument':{'id':int(doc),'title':'Sample','page_count':3,'page_dimensions':{'width':100,'height':120}}})
    return '<script type="application/json" data-hypernova-key="doc_page"><!--'+meta+'--></script>'+''.join(f'<div class="outer_page" id="outer_page_{n}"></div>' for n in range(1,4))+'''
    <script>
    window.scrollTo=()=>{throw Error('SCROLL_FORBIDDEN')};
    Element.prototype.scrollIntoView=()=>{throw Error('SCROLL_FORBIDDEN')};
    window.clicks=0;document.addEventListener('click',()=>{window.clicks++});
    window.docManager={pages:{},subImageSrc:u=>new URL(u,location.href).href};
    for(let n=1;n<=3;n++)docManager.pages[n]={currentlyLoading:false,load(){
      this.currentlyLoading=true;
      setTimeout(()=>{ if ('''+json.dumps(missing)+''' && n===3)return;
        const root=document.createElement('div');root.className='newpage';
        const img=document.createElement('img');img.setAttribute('orig','/image/'''+str(doc)+'''/'+n+'.png');
        root.append(img);document.getElementById('outer_page_'+n).append(root);
        this.currentlyLoading=false;
      },50);
    }};
    </script>'''

class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        self.pw=await async_playwright().start()
        options={'headless':True}
        if os.environ.get('HITEL_TEST_CHROME'):options['executable_path']=os.environ['HITEL_TEST_CHROME']
        self.browser=await self.pw.chromium.launch(**options);self.ctx=await self.browser.new_context()
        self.user=await self.ctx.new_page()
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.dest=self.root/'dest';self.dest.mkdir()
        self.counts=collections.Counter();self.fail_once=False;self.deleted=False;self.missing=False;self.slow=False
        self.request_event=asyncio.Event();loop=asyncio.get_running_loop();owner=self
        images=[]
        for c in ['red','green','blue']:
            buf=io.BytesIO();Image.new('RGB',(100,120),c).save(buf,format='PNG');images.append(buf.getvalue())
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                path=self.path
                if path.startswith('/image/'):
                    owner.counts[path]+=1
                    n=int(path.rsplit('/',1)[1].split('.')[0])
                    if owner.fail_once and n==2 and owner.counts[path]==1:
                        self.send_response(503);self.end_headers();return
                    body=images[n-1];self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers()
                    loop.call_soon_threadsafe(owner.request_event.set)
                    if owner.slow:
                        import time;time.sleep(2)
                    with contextlib.suppress(BrokenPipeError,ConnectionResetError):self.wfile.write(body)
                else:
                    doc=path.split('/')[2] if path.startswith('/document/') else '123'
                    body=html(doc,owner.deleted,owner.missing).encode()
                    self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.engine=v.EventEngine(self.ctx,self.root/'work');self.slots=await self.engine.start()
    async def asyncTearDown(self):
        await self.engine.close();await self.browser.close();await self.pw.stop()
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def row(self,doc='123'):return {'document_id':doc,'original_url':f'http://127.0.0.1:{self.server.server_port}/document/{doc}/sample'}
    async def save(self,doc='123',timeout=3):return await self.engine.save(self.row(doc),self.dest,timeout)
    async def test_event_load_http_retry_pdf_and_tab_budget(self):
        self.fail_once=True
        self.assertEqual(self.slots,3);self.assertEqual(len(self.ctx.pages),4)
        results=await asyncio.gather(self.save('123'),self.save('124'),self.save('125'))
        self.assertTrue(all(r['status']=='pdf_saved_on_pc' for r in results),results)
        self.assertEqual(self.counts['/image/123/2.png'],2)
        self.assertEqual(len(self.ctx.pages),4)
        self.assertEqual(self.user.url,'about:blank')
        for doc in ['123','124','125']:
            pdf=PdfReader(str(self.dest/f'{doc}_{doc}-sample.pdf'))
            self.assertEqual(len(pdf.pages),3)
            self.assertEqual([p.images[0].image.convert('RGB').getpixel((0,0)) for p in pdf.pages],[(255,0,0),(0,128,0),(0,0,255)])
        events=[json.loads(l) for l in (self.root/'work/viewer-events.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertTrue(all({'utc','pid','run_id','stage','source_sha256'}<=set(e) for e in events))
        self.assertTrue(any(e['stage']=='IMAGE_RETRY' for e in events))
    async def test_missing_page_resume_without_rerequesting_saved_images(self):
        self.missing=True;r=await self.save(timeout=.5)
        self.assertEqual(r['status'],'viewer_failed',r);self.assertEqual(r['captured_pages'],2)
        self.assertFalse((self.dest/'123_123-sample.pdf').exists())
        self.missing=False;r=await self.save()
        self.assertEqual(r['status'],'pdf_saved_on_pc',r)
        self.assertEqual(self.counts['/image/123/1.png'],1);self.assertEqual(self.counts['/image/123/2.png'],1)
    async def test_deleted_then_next_document(self):
        self.deleted=True;r=await self.save();self.assertEqual(r['status'],'document_deleted',r)
        self.assertFalse(self.counts)
        self.deleted=False;r=await self.save();self.assertEqual(r['status'],'pdf_saved_on_pc',r)
    async def test_cancel_download_returns_slot_and_no_partial_pdf(self):
        self.slow=True;task=asyncio.create_task(self.save())
        await asyncio.wait_for(self.request_event.wait(),8)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await asyncio.wait_for(task,10)
        self.assertFalse(list(self.dest.glob('*.pdf')))
        self.assertEqual(self.engine.pool.queue.qsize(),3)
        self.assertEqual(len(self.ctx.pages),4)

class ChildTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_images_are_composed_as_one_viewer_page(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);records=[]
            for index,color in enumerate(['red','blue'],1):
                path=d/f'{index}.img';Image.new('RGB',(50,100),color).save(path,format='PNG')
                records.append({'file':path.name,'format':'PNG','pixels':[50,100]})
            layout={'width':100,'height':100,'items':[
                {'left':0,'top':0,'width':50,'height':100,'clip':None},
                {'left':50,'top':0,'width':50,'height':100,'clip':None}]}
            result=v.child_job({'kind':'page','cache':str(d),'number':1,'images':records,'layout':layout})
            with Image.open(d/result['file']) as page:
                self.assertEqual(page.size,(100,100))
                self.assertGreater(page.convert('RGB').getpixel((10,50))[0],200)
                self.assertGreater(page.convert('RGB').getpixel((90,50))[2],200)

    async def test_child_conversion_pdf_and_deadline(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);src=d/'a.source';Image.new('RGB',(80,100),'red').save(src,format='WEBP')
            r=await v.run_child({'kind':'image','source':str(src),'dest':str(d/'a.img')},d,20)
            self.assertEqual(r['pixels'],[80,100])
            r=await v.run_child({'kind':'pdf','paths':[str(d/'a.img')],'target':str(d/'a.pdf')},d,20)
            self.assertEqual(r['pages'],1)
            with self.assertRaises(TimeoutError):
                await v.run_child({'kind':'image','source':str(src),'dest':str(d/'b.img')},d,.0001)
            self.assertFalse(list(d.glob('job-*.json')))

if __name__=='__main__':unittest.main()
