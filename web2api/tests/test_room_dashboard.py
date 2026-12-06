"""Exercise the real administrative UI with Chromium and the real SQLite API.

Worker lifecycle transitions are controlled fixtures, not live upstream turns.
"""
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from playwright.async_api import async_playwright
import uvicorn
from server.app import create_app, PREFIX

TASK='dashboard-test-task'
ROOT=PREFIX+'/isolated/tasks/'+TASK

class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_select_close_reopen_and_submit(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder)/'rooms.db')
            sock=socket.socket()
            sock.bind(('127.0.0.1',0))
            sock.listen()
            port=sock.getsockname()[1]
            server=uvicorn.Server(uvicorn.Config(app,log_level='error',lifespan='off'))
            thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
            thread.start()
            try:
                end=time.monotonic()+5
                while not server.started and time.monotonic()<end:time.sleep(.02)
                self.assertTrue(server.started)
                with TestClient(app) as api:
                    api.put('/admin/tasks/'+TASK,json={'enabled':True}).raise_for_status()
                    async with async_playwright() as pw:
                        browser=await pw.chromium.launch(executable_path=os.environ.get('CHROME_PATH') or shutil.which('google-chrome') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
                        try:
                            page=await browser.new_page()
                            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                            await page.goto(f'http://127.0.0.1:{port}/admin/rooms')
                            await page.locator('#task').locator('option').first.wait_for(state='attached')
                            for name in ('A','B'):
                                await page.locator('#name').fill(name)
                                await page.locator('#createButton').click()
                                await page.locator('#selectedTitle').filter(has_text=name).wait_for()
                            rooms=api.get(ROOT+'/rooms').json()['rooms']
                            a,b=rooms
                            self.assertEqual([r['room_name'] for r in rooms],['A','B'])
                            # Simulate verified bootstrap for both rooms; this is a UI test.
                            for room in rooms:
                                rid=room['room_id'];suffix=room['room_name']*8
                                ids={'task_id':TASK,'room_id':rid,'target_id':'target-'+suffix,'attempt_id':'attempt-'+suffix}
                                api.post('/worker/manager/room',json={'task_id':TASK,'room_id':rid,'target_id':ids['target_id'],'runtime_state':'opening'}).raise_for_status()
                                api.post('/worker/manager/bootstrap/start',json=ids).raise_for_status()
                                api.post('/worker/manager/bootstrap/complete',json=ids|{'conversation_id':'conv-'+suffix,'message_id':'message-'+suffix,'request_context':{'path':'/backend-api/f/conversation','mime':'text/event-stream','body_observed':True,'body_decoded':True}}).raise_for_status()
                                api.post('/worker/manager/room',json={'task_id':TASK,'room_id':rid,'target_id':ids['target_id'],'runtime_state':'ready'}).raise_for_status()
                            await page.locator('#refresh').click()
                            await page.locator('button.room').filter(has_text='A').click()
                            await page.locator('#state').filter(has_text='conv-AAAAAAAA').wait_for()
                            await page.locator('#name').fill('A')
                            await page.locator('#createButton').click()
                            await page.locator('#notice').filter(has_text='Room already exists').wait_for()
                            page.on('dialog',lambda dialog:dialog.accept())
                            await page.locator('#close').click()
                            await page.locator('#state').filter(has_text='종료 중').wait_for()
                            self.assertTrue(await page.locator('#send').is_disabled())
                            api.post('/worker/manager/room',json={'task_id':TASK,'room_id':a['room_id'],'runtime_state':'closed'}).raise_for_status()
                            await page.locator('#refresh').click()
                            await page.locator('#state').filter(has_text='종료됨').wait_for()
                            self.assertEqual(api.get(ROOT+'/rooms/'+b['room_id']).json()['target_id'],'target-BBBBBBBB')
                            await page.locator('#reopen').click()
                            await page.locator('#state').filter(has_text='conv-AAAAAAAA').wait_for()
                            await page.locator('#prompt').fill('A only')
                            await page.locator('#send').click()
                            await page.locator('#queue').filter(has_text='ui-').wait_for()
                            self.assertEqual(len(api.get(ROOT+'/rooms/'+a['room_id']+'/queue').json()['jobs']),1)
                            self.assertEqual(api.get(ROOT+'/rooms/'+b['room_id']+'/queue').json()['jobs'],[])
                            self.assertEqual(len(api.get(ROOT+'/rooms').json()['rooms']),2)
                            self.assertEqual(errors,[])
                        finally:await browser.close()
            finally:
                server.should_exit=True;thread.join(5);sock.close()
