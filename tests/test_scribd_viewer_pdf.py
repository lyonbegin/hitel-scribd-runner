import asyncio
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'zocbo'))
import scribd_viewer_pdf as viewer
from PIL import Image
from pypdf import PdfReader


def image_bytes(fmt='PNG', color='red'):
    out=io.BytesIO()
    Image.new('RGB',(100,140),color).save(out,format=fmt)
    return out.getvalue()


class Files(unittest.TestCase):
    def test_original_bytes_and_pdf_formats(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);paths=[]
            for n,fmt in enumerate(('JPEG','PNG','WEBP','AVIF')):
                body=image_bytes(fmt)
                path=root/f'{n}.img'
                record=viewer.store_image(body,path,'application/octet-stream')
                self.assertEqual(path.with_suffix('.source').read_bytes(),body)
                self.assertEqual(record['format'],fmt)
                if fmt in ('JPEG','PNG'):self.assertEqual(path.read_bytes(),body)
                self.assertTrue(viewer.valid_page(path,record))
                paths.append(path)
            target=root/'out.pdf'
            viewer.build_pdf(paths,target,4)
            self.assertEqual(len(PdfReader(target).pages),4)
            before=target.read_bytes()
            with self.assertRaises(FileExistsError):viewer.build_pdf(paths,target,4)
            self.assertEqual(target.read_bytes(),before)
            self.assertFalse(root.joinpath('out.pdf.part').exists())

    def test_invalid_body_does_not_create_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError,'INVALID_IMAGE_DATA'):
                viewer.store_image(b'<html>unavailable</html>',Path(td)/'1.img','image/jpeg')
            self.assertEqual(list(Path(td).iterdir()),[])

    def test_filename_unchanged(self):
        self.assertEqual(viewer.output_filename({'document_id':'1062738357','original_url':'https://www.scribd.com/document/1062738357/22개정-풍산자-필수유형-공통수학2'}),
                         '1062738357_1062738357-22개정-풍산자-필수유형-공통수학2.pdf')

    def test_launcher_compiles_and_has_only_viewer_path(self):
        s=(ROOT/'ops/HITEL-Scribd-Start.ps1').read_text(encoding='utf-8-sig')
        engine=s.split("$source = @'\n",1)[1].split("\n'@",1)[0]
        compile(engine,'embedded','exec')
        for prohibited in ('expect_download','modal-download-button','finish_browser_download'):
            self.assertNotIn(prohibited,engine)
        self.assertIn("$downloads = 'D:\\Scribd'",s)
        self.assertIn('run_worker_pool(pending,worker,limit=3)',engine)
        self.assertIn('run_interruptible(main)',engine)
        helper=(ROOT/'tools/zocbo/scribd_viewer_pdf.py').read_text()
        for removed in ('screenshot(', 'imageCoverage','elementFromPoint','hasText','set_viewport_size'):
            self.assertNotIn(removed,helper)

    def test_ctrl_c_awaits_cleanup_without_pending_tasks(self):
        source='''import asyncio, signal
from scribd_viewer_pdf import run_interruptible
async def main():
    asyncio.get_running_loop().call_later(.05, signal.raise_signal, signal.SIGINT)
    try: await asyncio.sleep(10)
    finally:
        await asyncio.sleep(.05)
        print('CLEANUP_FINISHED')
run_interruptible(main)
'''
        env={**os.environ,'PYTHONPATH':str(ROOT/'tools/zocbo'),'PYTHONIOENCODING':'utf-8'}
        r=subprocess.run([sys.executable,'-c',source],capture_output=True,encoding='utf-8',env=env,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('CLEANUP_FINISHED',r.stdout)
        self.assertIn('STOPPED:',r.stdout)
        self.assertNotIn('pending',r.stderr)
        self.assertLess(r.stdout.index('CLEANUP_FINISHED'),r.stdout.index('STOPPED:'))


def fixture(*, multiple=False, count=3, hidden_text=False):
    meta=json.dumps({'wordDocument':{'id':123,'title':'Sample','page_count':count}})
    pages=''.join(f'<div class="outer_page" id="outer_page_{n}"></div>' for n in range(1,4))
    return '''<!doctype html><html><head><style>
    .outer_page{width:600px;height:2100px;margin:40px 0;background:#eee}
    .newpage img{width:30px;height:40px;position:relative;left:10px}
    </style></head><body><button onclick="window.downloadClicked=true">Download</button>
    <img src="/ad.png"><script type="application/json" data-hypernova-key="doc_page"><!--'''+meta+'''--></script>'''+pages+'''<script>
    window.downloadClicked=false;
    const observer=new IntersectionObserver(entries=>{for (const entry of entries) {
      if (!entry.isIntersecting || entry.target.firstElementChild) continue;
      const n=Number(entry.target.id.slice(11));
      const root=document.createElement('div');root.className='newpage';
      root.innerHTML='<div class="text_layer" style="'''+('display:none' if hidden_text else '')+'''">Text layer ignored</div>';
      const img=document.createElement('img');img.src='/image'+n;root.append(img);
      if ('''+json.dumps(multiple)+''' && n===2) {
        const second=document.createElement('img');second.src='/second';root.append(second);
      }
      entry.target.append(root);
    }});
    document.querySelectorAll('.outer_page').forEach(e=>observer.observe(e));
    </script></body></html>'''


class Browser(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        self.pw=await async_playwright().start()
        self.browser=await self.pw.chromium.launch(headless=True,executable_path=os.environ.get('HITEL_TEST_CHROME'))
        self.ctx=await self.browser.new_context(viewport={'width':800,'height':600})
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.dest=self.root/'dest';self.dest.mkdir();self.work=self.root/'work'
        self.html=fixture();self.bad=False;self.hold=False;self.hits=[];self.arrivals=[]
        self.data={'/image1':image_bytes('PNG','red'),'/image2':image_bytes('WEBP','green'),
                   '/image3':image_bytes('AVIF','blue'),'/second':image_bytes('JPEG','yellow'),
                   '/ad.png':image_bytes('PNG','black')}
        async def route(r):
            from urllib.parse import urlparse
            path=urlparse(r.request.url).path
            self.hits.append(path)
            if path.startswith('/document/'):
                await r.fulfill(content_type='text/html',body=self.html)
            elif path in self.data:
                if self.bad and path=='/image3':
                    await r.fulfill(status=404,body='missing');return
                if path=='/image2':await asyncio.sleep(.15)
                if self.hold and path=='/image1':await asyncio.sleep(.3)
                await r.fulfill(content_type='application/octet-stream',body=self.data[path])
                self.arrivals.append(path)
            else:await r.fulfill(status=404,body='missing')
        await self.ctx.route('http://127.0.0.1/**',route)
        self.row={'document_id':'123','original_url':'http://127.0.0.1/document/123/sample'}
        self.name='123_123-sample.pdf'

    async def asyncTearDown(self):
        await self.ctx.close();await self.browser.close();await self.pw.stop();self.temp.cleanup()

    async def save(self,timeout=3):
        return await viewer.save_viewer_pdf(self.ctx,self.row,self.dest,self.work,self.name,timeout=timeout)

    async def test_browser_lazy_response_order_no_screen_filters_no_refetch(self):
        result=await self.save()
        self.assertEqual(result['status'],'pdf_saved_on_pc',result)
        self.assertEqual(result['pdf_pages'],3)
        images=[p.images[0].image.convert('RGB') for p in PdfReader(self.dest/self.name).pages]
        self.assertGreater(images[0].getpixel((0,0))[0],240)
        self.assertGreater(images[1].getpixel((0,0))[1],100)
        self.assertGreater(images[2].getpixel((0,0))[2],240)
        self.assertEqual(len(self.ctx.pages),0)
        for n in range(1,4):self.assertEqual(self.hits.count('/image'+str(n)),1)
        cache=self.work/'viewer-pages-img-v5'/'123'
        for n in range(1,4):self.assertEqual((cache/f'{n:06d}_001.source').read_bytes(),self.data['/image'+str(n)])
        self.assertFalse((cache/'_responses').exists())

    async def test_multiple_images_retained_in_dom_order_not_response_order(self):
        self.html=fixture(multiple=True,hidden_text=True)
        result=await self.save()
        self.assertEqual(result['status'],'pdf_saved_on_pc',result)
        self.assertEqual(result['expected_pages'],3)
        self.assertEqual(result['captured_pages'],3)
        self.assertEqual(result['expected_pdf_pages'],4)
        self.assertEqual(result['pdf_pages'],4)
        self.assertLess(self.arrivals.index('/second'),self.arrivals.index('/image2'))
        images=[p.images[0].image.convert('RGB') for p in PdfReader(self.dest/self.name).pages]
        self.assertGreater(images[1].getpixel((0,0))[1],100)
        self.assertGreater(images[2].getpixel((0,0))[0],240)
        self.assertGreater(images[2].getpixel((0,0))[1],240)

    async def test_resume_after_failure_and_corrupt_cache(self):
        self.bad=True
        result=await self.save()
        self.assertEqual(result['status'],'viewer_failed',result)
        self.assertEqual(result['captured_pages'],2)
        self.assertFalse((self.dest/self.name).exists())
        cache=self.work/'viewer-pages-img-v5'/'123'
        first=(cache/'000001_001.img').stat().st_mtime_ns
        (cache/'000002_001.img').write_bytes(b'bad')
        self.bad=False
        result=await self.save()
        self.assertEqual(result['status'],'pdf_saved_on_pc',result)
        self.assertEqual((cache/'000001_001.img').stat().st_mtime_ns,first)
        with Image.open(cache/'000002_001.img') as img:img.verify()

    async def test_deletion_notice_and_title_false_positive(self):
        self.html='<h1>Deletion notice</h1><p>The document <b>Test</b> has been deleted.</p>'
        result=await self.save()
        self.assertEqual(result['status'],'document_deleted',result)
        self.assertFalse((self.dest/self.name).exists())
        self.html=fixture().replace('<head>','<head><title>Deletion notice</title>')
        self.assertEqual((await self.save())['status'],'pdf_saved_on_pc')

    async def test_missing_page_manifest_is_not_complete(self):
        self.html=fixture(count=4)
        result=await self.save(timeout=.5)
        self.assertEqual(result['status'],'viewer_failed',result)
        self.assertFalse((self.dest/self.name).exists())

    async def test_cancellation_closes_only_worker_tab_and_drains_image_tasks(self):
        user_tab=await self.ctx.new_page()
        await user_tab.set_content('<h1>User tab</h1>')
        self.hold=True
        task=asyncio.create_task(self.save())
        for _ in range(100):
            if '/image1' in self.hits:break
            await asyncio.sleep(.02)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.ctx.pages,[user_tab])
        self.assertFalse((self.dest/self.name).exists())
        await asyncio.sleep(.4)
        self.assertFalse(any('ImageResponseIndex.retain' in str(t.get_coro()) for t in asyncio.all_tasks()))

if __name__=='__main__':unittest.main()
