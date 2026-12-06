"""Real static Pages UI + live isolated runtime using two different origins."""
import asyncio
import functools
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.async_api import async_playwright, expect
from runtime.worker import call, LOCAL

TASK=os.environ.get('HITEL_TASK_ID','isolated-native-test')
ROOT='/integrations/v1/public/isolated/tasks/'+TASK
PAGES=Path(__file__).resolve().parents[2]/'universal/web'
def emit(event,**info):print(json.dumps({'event':event,**info},ensure_ascii=False),flush=True)
def roommap():return {r['room_name']:r for r in call(LOCAL,ROOT+'/rooms')['rooms']}
async def main():
    server=ThreadingHTTPServer(('127.0.0.1',8766),functools.partial(SimpleHTTPRequestHandler,directory=str(PAGES)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(executable_path=os.environ['HITEL_CHROME_PATH'],headless=True,args=['--no-sandbox'])
            try:
                page=await browser.new_page()
                page.set_default_timeout(35000)
                errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                await page.goto('http://127.0.0.1:8766/web2api/')
                await page.locator('#server').fill(LOCAL)
                await page.locator('#task').fill(TASK)
                await page.locator('#connect').click()
                await expect(page.locator('#connection')).to_contain_text('연결됨')
                await expect(page.locator('#send')).to_be_disabled()
                for name in ('pages-A','pages-B'):
                    await page.locator('#name').fill(name)
                    await page.locator('#create').click()
                    await expect(page.locator('.room button').filter(has_text=name)).to_contain_text('준비 완료',timeout=60000)
                await expect(page.locator('#send')).to_be_disabled()
                old=roommap();a,b=old['pages-A'],old['pages-B']
                assert a['conversation_id'] and b['conversation_id'] and a['conversation_id']!=b['conversation_id']
                emit('PAGES_CREATE_AND_INITIALIZE',rooms=2,distinct_ids=True,explicit_selection_required=True)
                await page.locator('#name').fill('pages-A')
                await page.locator('#create').click()
                await expect(page.locator('#status')).to_contain_text('409')
                assert roommap()['pages-A']['conversation_id']==a['conversation_id']
                for name,prompt,expected in [('pages-A','What is 25 + 17? Reply only with the number.','42'),('pages-B','What is 12 + 11? Reply only with the number.','23'),('pages-A','What is 7 + 6? Reply only with the number.','13')]:
                    await page.locator('.room button').filter(has_text=name).click()
                    await page.locator('#message').fill(prompt)
                    await page.locator('#send').click()
                    await expect(page.locator('#answer')).to_have_text(expected,timeout=60000)
                    emit('PAGES_ANSWER',room=name,answer=expected)
                now=roommap()
                for name,prev in [('pages-A',a),('pages-B',b)]:
                    assert now[name]['target_id']==prev['target_id']
                    assert now[name]['conversation_id']==prev['conversation_id']
                    assert now[name]['last_message_id']!=prev['last_message_id']
                emit('PAGES_REUSE_VERIFIED',rooms=2)
                page.on('dialog',lambda d:d.accept())
                await page.locator('.room button').filter(has_text='pages-A').click()
                await page.locator('#close').click()
                await expect(page.locator('.room button').filter(has_text='pages-A')).to_have_count(0,timeout=60000)
                await expect(page.locator('#send')).to_be_disabled()
                after=roommap()
                assert after['pages-A']['lifecycle']=='closed' and after['pages-A']['conversation_id']==a['conversation_id']
                assert after['pages-B']['target_id']==b['target_id']
                assert a['target_id'] not in {t['id'] for t in call('http://127.0.0.1:9222','/json/list')}
                emit('PAGES_CLOSE_ISOLATION',closed='pages-A',other_open=True)
                await page.locator('#showClosed').check()
                await page.locator('.room button').filter(has_text='pages-A').click()
                await page.locator('#reopen').click()
                await expect(page.locator('.room button').filter(has_text='pages-A')).to_contain_text('준비 완료',timeout=60000)
                assert roommap()['pages-A']['conversation_id']==a['conversation_id']
                await page.locator('#message').fill('What is 8 + 8? Reply only with the number.')
                await page.locator('#send').click()
                await expect(page.locator('#answer')).to_have_text('16',timeout=60000)
                assert not errors,errors
                emit('PAGES_ACCEPTANCE_SUMMARY',passed=True,live_responses=4,explicit_create=True,duplicate_blocked=True,close_isolated=True,reopen_same_conversation=True)
                evidence=Path('native-evidence');evidence.mkdir(exist_ok=True)
                await page.screenshot(path=str(evidence/'web2api-pages.png'),full_page=True)
            finally:await browser.close()
    finally:server.shutdown();server.server_close();thread.join(5)
if __name__=='__main__':asyncio.run(main())
