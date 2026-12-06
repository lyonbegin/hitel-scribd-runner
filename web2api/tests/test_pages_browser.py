"""Real static page and SQLite/API; deterministic room transport for UI scenarios."""
import asyncio
import functools
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.async_api import async_playwright, expect
from runtime.room_manager import RoomManager
from runtime.worker import call
from server.app import create_app, PREFIX
from test_room_manager import Tabs

TASK='pages-browser-test'
ROOT=PREFIX+'/isolated/tasks/'+TASK

class PagesBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_cross_origin_page_lifecycle_and_queues(self):
        with tempfile.TemporaryDirectory() as folder:
            static=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(SimpleHTTPRequestHandler,directory=str(Path(__file__).resolve().parents[2]/'universal/web')))
            origin='http://127.0.0.1:'+str(static.server_port)
            st=threading.Thread(target=static.serve_forever,daemon=True);st.start()
            with patch.dict(os.environ,{'HITEL_PAGES_ORIGINS':origin}):app=create_app(Path(folder)/'db')
            sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen()
            base='http://127.0.0.1:'+str(sock.getsockname()[1])
            srv=uvicorn.Server(uvicorn.Config(app,log_level='error',lifespan='off'))
            thread=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);thread.start()
            manager=None;runner=None
            def transport(_base,path,body=None,timeout=20,method=None):return call(base,path,body,timeout,method)
            async def api(path,body=None,method=None):return await asyncio.to_thread(transport,base,path,body,20,method)
            async def rooms():return {r['room_name']:r for r in (await api(ROOT+'/rooms'))['rooms']}
            try:
                until=time.monotonic()+5
                while not srv.started and time.monotonic()<until:await asyncio.sleep(.02)
                self.assertTrue(srv.started)
                await api('/admin/tasks/'+TASK,{'enabled':True},'PUT')
                tabs=Tabs()
                manager=RoomManager(Path(folder)/'journal',transport,tabs.factory,lambda:True)
                runner=asyncio.create_task(manager.run())
                async with async_playwright() as pw:
                    browser=await pw.chromium.launch(executable_path=os.environ.get('CHROME_PATH') or shutil.which('chromium') or shutil.which('google-chrome'),headless=True,args=['--no-sandbox'])
                    try:
                        page=await browser.new_page()
                        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                        await page.goto(origin+'/web2api/')
                        await page.locator('#server').fill(base)
                        await page.locator('#task').fill(TASK)
                        await page.locator('#connect').click()
                        await expect(page.locator('#connection')).to_contain_text('연결됨')
                        await expect(page.locator('#send')).to_be_disabled()
                        async def select(name):
                            await page.locator('.room button').filter(has_text=name).click()
                            await expect(page.locator('#selected')).to_contain_text(name)
                        async def send(text):
                            await page.locator('#message').fill(text)
                            await page.locator('#send').click()
                            await expect(page.locator('#status')).to_contain_text('요청을 등록')
                        for name in ('room-A','room-B'):
                            await page.locator('#name').fill(name);await page.locator('#create').click()
                            await expect(page.locator('.room button').filter(has_text=name)).to_contain_text('준비 완료',timeout=15000)
                        await expect(page.locator('#send')).to_be_disabled()
                        before=await rooms()
                        await page.locator('#name').fill('room-A');await page.locator('#create').click()
                        await expect(page.locator('#status')).to_contain_text('409')
                        tabs.gates['A-first']=asyncio.Event()
                        await select('room-A');await send('A-first');await send('A-second')
                        await select('room-B');await send('B-first')
                        await expect(page.locator('#answer')).to_have_text('B-first',timeout=15000)
                        self.assertIn(before['room-A']['room_id'],tabs.active)
                        self.assertNotIn('A-second',tabs.sent)
                        tabs.gates['A-first'].set()
                        await select('room-A')
                        await expect(page.locator('#answer')).to_have_text('A-second',timeout=15000)
                        self.assertEqual([x for x in tabs.sent if x.startswith('A-')],['A-first','A-second'])
                        page.on('dialog',lambda d:d.accept())
                        await page.locator('#close').click()
                        await expect(page.locator('.room button').filter(has_text='room-A')).to_have_count(0,timeout=15000)
                        await expect(page.locator('#send')).to_be_disabled()
                        closed=await rooms()
                        self.assertEqual(closed['room-A']['lifecycle'],'closed')
                        self.assertEqual(closed['room-B']['target_id'],before['room-B']['target_id'])
                        self.assertNotIn(before['room-A']['room_id'],tabs.live)
                        await page.locator('#showClosed').check();await select('room-A')
                        await page.locator('#reopen').click()
                        await expect(page.locator('.room button').filter(has_text='room-A')).to_contain_text('준비 완료',timeout=15000)
                        self.assertEqual((await rooms())['room-A']['conversation_id'],before['room-A']['conversation_id'])
                        await send('A-reopened')
                        await expect(page.locator('#answer')).to_have_text('A-reopened',timeout=15000)
                        self.assertEqual(errors,[])
                    finally:await browser.close()
            finally:
                if manager:
                    manager.stopping=True;await api('/worker/manager/wake',{})
                    await asyncio.wait_for(runner,5);await manager.shutdown()
                srv.should_exit=True;thread.join(5);sock.close()
                static.shutdown();static.server_close();st.join(5)
