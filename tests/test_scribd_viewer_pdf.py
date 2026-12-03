import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'/'zocbo'))
import scribd_viewer_pdf as viewer
from PIL import Image
from pypdf import PdfReader

class Files(unittest.TestCase):
    def test_filename_matches_user_samples(self):
        cases = [
            ('1063051895','answer-2015-m1-mat-01-01-v03','1063051895_1063051895-answer-2015-m1-mat-01-01-v03.pdf'),
            ('1062738357','22개정-풍산자-필수유형-공통수학2','1062738357_1062738357-22개정-풍산자-필수유형-공통수학2.pdf'),
            ('1062733448','TalkFile-대치학원-중학교-2학년-수학-레벨테스트-pdf','1062733448_1062733448-TalkFile-대치학원-중학교-2학년-수학-레벨테스트-pdf.pdf'),
        ]
        from urllib.parse import quote
        for doc,slug,expected in cases:
            row={'document_id':doc,'original_url':f'https://www.scribd.com/document/{doc}/{quote(slug)}','original_title':'DO NOT USE THIS TITLE'}
            self.assertEqual(viewer.output_filename(row),expected)

    def test_pdf_count_atomic_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);paths=[]
            for n,c in enumerate(['red','green','blue']):
                path=root/f'{n}.png';Image.new('RGB',(100,140),c).save(path);paths.append(path)
            target=root/'1_1-title.pdf'
            with self.assertRaises(ValueError):viewer.build_pdf(paths,target,4)
            self.assertFalse(target.exists())
            viewer.build_pdf(paths,target,3)
            with target.open('rb') as f:
                reader=PdfReader(f);self.assertEqual(len(reader.pages),3)
                colors=[p.images[0].image.convert('RGB').getpixel((0,0)) for p in reader.pages]
                self.assertEqual(colors,[(255,0,0),(0,128,0),(0,0,255)])
            before=target.read_bytes()
            with self.assertRaises(FileExistsError):viewer.build_pdf(paths,target,3)
            self.assertEqual(before,target.read_bytes());self.assertFalse(target.with_name(target.name+'.part').exists())

    def test_launcher_has_no_download_path(self):
        source=(ROOT/'ops'/'HITEL-Scribd-Start.ps1').read_text(encoding='utf-8-sig')
        engine=source.split("$source = @'\n",1)[1].split("\n'@",1)[0]
        compile(engine,'embedded-engine','exec')
        for removed in ['modal-download-button','expect_download','on("download"','finish_browser_download','one_permitted_download_test','get_by_role','run_download_pipeline']:
            self.assertNotIn(removed,engine)
        self.assertIn("$downloads = 'D:\\Scribd'",source)
        self.assertIn('run_worker_pool(pending,worker,limit=3)',engine)
        helper=(ROOT/'tools'/'zocbo'/'scribd_viewer_pdf.py').read_text()
        self.assertNotIn('.click(',helper)
        self.assertNotIn('window.print',helper)
        self.assertNotIn('.pdf(',helper)


def fixture(*,bad=False,blur=False,obscured=False,count=3):
    metadata=json.dumps({'wordDocument':{'id':123,'title':'Sample','page_count':count,'page_dimensions':{'width':500,'height':700}}})
    return '''<!doctype html><html><head><title>Sample</title><style>
    body{margin:0;padding-top:100px}.outer_page{width:500px;height:700px;position:relative;margin:50px 100px;background:white}
    .newpage{width:500px;height:700px;position:relative}.image_layer img{position:absolute;left:0;top:0;width:500px;height:700px}
    .text_layer{position:absolute;left:30px;top:40px;font:30px sans-serif;color:black}.ad{height:180px;background:purple}
    </style></head><body><button id="download" onclick="window.clicked++">Download</button>
    <script type="application/json" data-hypernova-key="doc_page"><!--'''+metadata+'''--></script>'''+''.join(f'<div class="outer_page {"blurred_page" if blur and n==2 else ""}" id="outer_page_{n}"></div><div class="ad">AD</div>' for n in range(1,4))+('''<div style="position:fixed;inset:0;z-index:999;background:#fff9">Subscribe</div>''' if obscured else '')+'''<script>
    window.clicked=0;
    const bad='''+json.dumps(bad)+''';
    const observer=new IntersectionObserver(entries=>{for(const entry of entries){
      if(!entry.isIntersecting || entry.target.firstElementChild)continue;
      const n=Number(entry.target.id.slice(11)), color=['red','green','blue'][n-1];
      setTimeout(()=>{
        const root=document.createElement('div');root.className='newpage';
        const layer=document.createElement('div');layer.className='image_layer';
        const img=document.createElement('img');
        img.src=bad && n===3 ? '/broken.png' : 'data:image/svg+xml,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="500" height="700"><rect width="500" height="700" fill="${color}"/></svg>`);
        layer.append(img);root.append(layer);
        const text=document.createElement('div');text.className='text_layer';text.textContent='PAGE '+n;root.append(text);
        entry.target.append(root);
      },120);
    }});
    document.querySelectorAll('.outer_page').forEach(e=>observer.observe(e));
    </script></body></html>'''

class Browser(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        self.pw=await async_playwright().start()
        options={'headless':True}
        if os.environ.get('HITEL_TEST_CHROME'):options['executable_path']=os.environ['HITEL_TEST_CHROME']
        try:self.browser=await self.pw.chromium.launch(**options)
        except Exception:
            await self.pw.stop()
            raise
        self.ctx=await self.browser.new_context()
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.work=self.root/'work';self.dest=self.root/'dest';self.dest.mkdir()
        self.html=fixture();self.clicked=[]
        async def route(r):
            if r.request.url.endswith('/broken.png'):await r.fulfill(status=404,body='missing')
            else:await r.fulfill(content_type='text/html',body=self.html)
        await self.ctx.route('http://127.0.0.1/**',route)
        self.row={'document_id':'123','original_url':'http://127.0.0.1/document/123/sample'}
        self.name='123_123-sample.pdf'
        await self.ctx.expose_binding('recordForbiddenClick',lambda *_:self.clicked.append(True))
        await self.ctx.add_init_script("document.addEventListener('click',()=>window.recordForbiddenClick(),true)")

    async def asyncTearDown(self):
        await self.ctx.close();await self.browser.close();await self.pw.stop();self.temp.cleanup()

    async def save(self,timeout=3):
        return await viewer.save_viewer_pdf(self.ctx,self.row,self.dest,self.work,self.name,timeout=timeout)

    async def test_real_lazy_pages_text_pdf_order_and_no_buttons(self):
        result=await self.save()
        self.assertEqual(result['status'],'pdf_saved_on_pc',result)
        self.assertEqual(result['pdf_pages'],3)
        self.assertFalse(self.clicked)
        with (self.dest/self.name).open('rb') as f:
            reader=PdfReader(f)
            self.assertEqual(len(reader.pages),3)
            self.assertEqual([p.images[0].image.convert('RGB').getpixel((10,10)) for p in reader.pages],[(255,0,0),(0,128,0),(0,0,255)])
            # Overlay text must be rasterized along with the image layer.
            im=reader.pages[0].images[0].image.convert('RGB')
            self.assertTrue(any(im.getpixel((x,y))==(0,0,0) for x in range(30,160) for y in range(40,80)))
        self.assertEqual(len(self.ctx.pages),0)

    async def test_failure_resume_and_corrupt_cached_page(self):
        self.html=fixture(bad=True)
        failed=await self.save(timeout=1.5)
        self.assertEqual(failed['status'],'viewer_failed',failed)
        self.assertEqual(failed['captured_pages'],2)
        self.assertFalse((self.dest/self.name).exists())
        cache=self.work/'viewer-pages'/'123'
        first=(cache/'000001.png').stat().st_mtime_ns
        (cache/'000002.png').write_bytes(b'corrupt')
        self.html=fixture()
        done=await self.save()
        self.assertEqual(done['status'],'pdf_saved_on_pc',done)
        self.assertEqual((cache/'000001.png').stat().st_mtime_ns,first)
        with Image.open(cache/'000002.png') as img:img.verify()

    async def test_deletion_notice_skips_before_metadata_and_next_document_runs(self):
        from unittest.mock import patch, AsyncMock
        self.html='<title>Deletion notice | Scribd</title><h1>Deletion notice</h1><p>The document <b>22개정 개념루트 확률과통계 교사용부록</b> has been deleted.</p>'
        with patch.object(viewer, 'read_metadata', new_callable=AsyncMock) as metadata:
            result=await self.save(timeout=3)
            metadata.assert_not_awaited()
        self.assertEqual(result['status'],'document_deleted',result)
        self.assertEqual(result['steps'],['deletion_notice_confirmed'])
        self.assertEqual(result['captured_pages'],0)
        self.assertFalse((self.dest/self.name).exists())
        self.assertEqual(len(self.ctx.pages),0)
        self.html=fixture()
        next_result=await self.save()
        self.assertEqual(next_result['status'],'pdf_saved_on_pc',next_result)

    async def test_late_deletion_notice_is_detected_during_metadata_wait(self):
        self.html="""<title>Loading</title><body>Loading<script>
        setTimeout(()=>{document.title='Deletion notice | Scribd';document.body.innerHTML='<h1>Deletion notice</h1><p>The document <b>Test title</b> has been deleted.</p>'},250);
        </script></body>"""
        result=await self.save(timeout=3)
        self.assertEqual(result['status'],'document_deleted',result)
        self.assertFalse((self.dest/self.name).exists())

    async def test_deletion_title_alone_is_not_a_deletion_notice(self):
        self.html=fixture().replace('<title>Sample</title>','<title>Deletion notice | Scribd</title>')
        result=await self.save()
        self.assertEqual(result['status'],'pdf_saved_on_pc',result)


    async def test_manifest_and_obscured_and_blurred_not_saved(self):
        for options in [{'count':4},{'obscured':True},{'blur':True}]:
            self.html=fixture(**options)
            result=await self.save(timeout=1)
            self.assertEqual(result['status'],'viewer_failed',result)
            self.assertFalse((self.dest/self.name).exists())
            self.assertFalse(self.clicked)

if __name__=='__main__':
    unittest.main()
