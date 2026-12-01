"""Real Chromium DOM extraction against fixtures, NOT authenticated live E2E."""
import ast
import asyncio
import json
import os
from pathlib import Path
import shutil
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.async_api import async_playwright
from runtime.dom_reader import SNAPSHOT, select_turn, send_and_read

CID='conversation-test-123'
PROMPT='same prompt'
def user(mid='new-user-123',text=PROMPT):
    return f'<article data-testid="conversation-turn-0"><div data-message-author-role="user" data-message-id="{mid}"><div>{text}</div></div></article>'
def answer(mid='new-answer-123',text='new answer',actions=True,busy=False):
    button='<button data-testid="copy-turn-action-button">Copy</button>' if actions else ''
    streaming=' class="result-streaming"' if busy else ''
    return f'<article data-testid="conversation-turn-1"{streaming}><div><div data-message-author-role="assistant" data-message-id="{mid}"><div class="markdown">{text}</div></div></div><div>{button}</div></article>'

class DOMBrowserTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        class FixtureHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                body=b'<!doctype html><html><body><main></main></body></html>'
                self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self,*args):
                pass
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),FixtureHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base_url=f'http://127.0.0.1:{cls.server.server_port}'
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
    async def asyncSetUp(self):
        self.pw=await async_playwright().start()
        self.addAsyncCleanup(self.pw.stop)
        self.browser=await self.pw.chromium.launch(executable_path=os.environ.get('CHROME_PATH') or shutil.which('google-chrome') or shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        self.addAsyncCleanup(self.browser.close)
        self.page=await self.browser.new_page()
        # Use a real loopback origin: fixtures must never intercept live traffic.
        await self.page.goto(self.base_url+'/c/'+CID)
    async def snapshot(self,html):
        await self.page.set_content('<main>'+html+'</main>')
        return json.loads(await self.page.evaluate(SNAPSHOT))
    async def test_sibling_action_row_and_clean_markdown(self):
        state=await self.snapshot(user()+answer(text='화면 응답 확인'))
        self.assertEqual(state['layout'],'author-role')
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'화면 응답 확인')
    async def test_old_action_buttons_cannot_complete_new_turn(self):
        state=await self.snapshot(user('old-user-123')+answer('old-answer-123')+user()+answer(actions=False))
        self.assertIsNone(select_turn(state,{'old-user-123','old-answer-123'},PROMPT))
        self.assertFalse(state['messages'][-1]['actions'])
    async def test_shared_parent_action_buttons_not_owned(self):
        state=await self.snapshot('<div>'+user()+answer(actions=False)+'<button data-testid="copy-turn-action-button">Copy</button></div>')
        self.assertFalse(state['messages'][-1]['actions'])
    async def test_streaming_and_stop_block_completion(self):
        for html in (user()+answer(busy=True),user()+answer()+'<button data-testid="stop-button">Stop</button>'):
            state=await self.snapshot(html)
            self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_hidden_actions_do_not_complete(self):
        state=await self.snapshot((user()+answer()).replace('<button','<button style="visibility:hidden"'))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_transcript_layout_supported(self):
        await self.page.goto(self.base_url+'/uc/'+CID)
        state=await self.snapshot(f'<section data-conversation-id="{CID}"><ol data-conversation-transcript><li><div data-message-role="user" id="new-user-123"><div data-user-message-copy>{PROMPT}</div></div></li><li><div data-message-role="assistant" id="new-answer-123" data-message-complete data-assistant-content-started><div data-assistant-markdown-root>42</div><div data-assistant-message-actions><button>Copy</button></div></div></li></ol></section>')
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'42')
    async def test_empty_markdown_never_returns_thinking_label(self):
        state=await self.snapshot(user()+answer(text='').replace('<div class="markdown">','<span>Thinking...</span><div class="markdown">'))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_full_send_collect_ignores_old_answer_and_sends_once(self):
        await self.snapshot(user('old-user-123')+answer('old-answer-123',text='stale'))
        page=self.page
        class Driver:
            sends=0
            _current_conv_id=None
            async def _js_strict(self,js): return await page.evaluate(js)
            async def type_message(self,text): self.text=text
            async def click_send(self):
                self.sends+=1
                await page.evaluate('(html)=>document.querySelector("main").insertAdjacentHTML("beforeend",html)',user()+answer(actions=False))
                async def finish():
                    await asyncio.sleep(.3)
                    await page.evaluate('document.querySelectorAll("article")[3].insertAdjacentHTML("beforeend",\'<button data-testid="copy-turn-action-button">Copy</button>\')')
                self.finish=asyncio.create_task(finish())
        driver=Driver()
        result=await send_and_read(driver,PROMPT,5)
        await driver.finish
        self.assertEqual(result['text'],'new answer')
        self.assertEqual(driver.sends,1)
        self.assertEqual(driver._current_conv_id,CID)
    async def test_missing_baseline_ids_prevents_send(self):
        await self.snapshot(user().replace('data-message-id="new-user-123"',''))
        page=self.page
        class Driver:
            async def _js_strict(self,js):return await page.evaluate(js)
            async def type_message(self,text):raise AssertionError('must not send')
        with self.assertRaisesRegex(RuntimeError,'BASELINE_MISSING_IDS'):
            await send_and_read(Driver(),PROMPT,2)
    async def test_changed_conversation_rejected_after_send(self):
        await self.snapshot(user('old-user-123')+answer('old-answer-123'))
        page=self.page
        other_url=self.base_url+'/c/other-conversation-123'
        class Driver:
            async def _js_strict(self,js):return await page.evaluate(js)
            async def type_message(self,text):pass
            async def click_send(self):await page.goto(other_url)
        with self.assertRaisesRegex(RuntimeError,'CONVERSATION_CHANGED'):
            await send_and_read(Driver(),PROMPT,2)

class PatchedRouteTests(unittest.TestCase):
    def test_connection_has_no_browser_account_state_gate(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        root=Path(vendor)/'src/chatgpt_web2api'
        module=ast.parse((root/'cdp_driver.py').read_text())
        method=next(n for n in ast.walk(module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='connect')
        code=ast.unparse(method)
        for forbidden in ('transport_only','_refresh_token','_hitel_finish_initialization','_wait_for_login'):
            self.assertNotIn(forbidden,code)
        api=(root/'api_server.py').read_text()
        self.assertNotIn('_hitel_finish_initialization',api)
        self.assertNotIn('transport_ready',api)
        service=ast.parse((root/'service.py').read_text())
        method=next(n for n in ast.walk(service) if isinstance(n,ast.AsyncFunctionDef) and n.name=='_initialize_browser')
        self.assertIn('await self._driver.connect()',ast.unparse(method))
        self.assertIn('await prepare_composer(self._driver)',ast.unparse(method))

    def test_all_composers_use_dom_collector_without_backend(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        module=ast.parse((Path(vendor)/'src/chatgpt_web2api/cdp_driver.py').read_text())
        method=next(n for n in ast.walk(module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='send_and_stream')
        code=ast.unparse(method)
        self.assertIn('await send_and_read(self, text, timeout)',code)
        for forbidden in ('guest_dom =','stream_until_complete','_fetch_text_for_turn','_capture_pre_send_fallback_anchor','_read_assistant_count_baseline'):
            self.assertNotIn(forbidden,code)

if __name__=='__main__':unittest.main()
