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

def rail(turns):
    return '<div data-rail-chat-transcript>'+turns+'</div>'
def rail_turn(uid='new-user-123',aid='new-answer-123',text='42',actions=True):
    controls='<div class="turn-action-controls" data-markdown-copy="exclude"><div><button aria-label="Copy">Copy</button><button aria-label="Feedback">Feedback</button></div></div>' if actions else ''
    return f'''<div data-turn-key="{uid}"><div><div><div class="group">
      <div data-turn-transcript="live">
        <div><div data-transcript-key="user-message-1ycyc3s-0"><div style="display:contents"><div data-chatgpt-search-message-ids="{uid}"><div data-user-message-bubble>{PROMPT}</div>USER_CONTROLS</div></div></div></div>
        <div><div data-transcript-key="assistant-message-0" data-turn-response="answer" data-local-conversation-final-assistant="true"><div style="display:contents">
          <div data-chatgpt-assistant-response data-final-response data-chatgpt-search-message-ids="{aid} {aid}">Outer action label
            <div data-chatgpt-selection-conversation-id="local-chatgpt:other-id" data-chatgpt-selection-message-id="{aid}">
              <div data-dil-source-message-id="{aid}" data-markdown-copy="contents"><div><div data-dil-response data-dil-message-id="{aid}">{text}</div></div></div>
            </div>
          </div>
        </div></div></div>
      </div>{controls}
    </div></div></div></div>'''

def rail_direct_turn(uid='new-user-123',aid='new-answer-123',text='42',actions=True):
    # Observed production rail: final response has its own layout box;
    # neither turn-response nor transcript-key needs a visible layout box.
    html=rail_turn(uid,aid,text,actions)
    html=html.replace('data-turn-transcript="live"','style="display:contents"')
    html=html.replace('data-transcript-key="user-message-1ycyc3s-0"','style="display:contents"')
    return html.replace('data-transcript-key="assistant-message-0" data-turn-response="answer" data-local-conversation-final-assistant="true"','style="display:contents"')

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
    async def test_live_composer_probe_disambiguates_placement_and_focus(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        module=ast.parse((Path(vendor)/'src/chatgpt_web2api/chatgpt_dom.py').read_text())
        method=next(n for n in ast.walk(module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='_hitel_composer_probe')
        call=next(n for n in ast.walk(method) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='_js_strict')
        probe=ast.literal_eval(call.args[0])
        def composer(placement,hidden=False):
            return f'<form data-chatgpt-composer data-composer-placement="{placement}"'+(' hidden' if hidden else '')+'><div class="ProseMirror" contenteditable="true" role="textbox" aria-multiline="true" data-composer-markdown aria-label="ChatGPT에게 물어보세요"></div><button type="submit" aria-label="보내기">Send</button></form>'
        style='<style>[contenteditable=true]{min-height:30px;min-width:200px}</style>'
        await self.page.set_content(style+'<main>'+composer('home',True)+composer('thread')+'</main>')
        state=await self.page.evaluate(probe)
        self.assertEqual(state['expected_placement'],'thread')
        self.assertEqual(state['editor_candidate_count'],2)
        self.assertEqual(state['selected_placement'],'thread')
        self.assertTrue(state['placement_match'])
        self.assertEqual(state['editor_candidates'][0]['hidden'],'attribute')
        self.assertIsNone(state['selected_send'])
        await self.page.locator('form[data-composer-placement=thread] [contenteditable]').fill('private fixture text')
        state=await self.page.evaluate(probe)
        self.assertTrue(state['send_same_form'])
        self.assertEqual(state['selected_send']['placement'],'thread')
        self.assertTrue(state['selected_editor']['active'])
        self.assertEqual(state['selected_editor']['text_chars'],20)
        self.assertNotIn('private fixture text',json.dumps(state))
        await self.page.locator('form[data-composer-placement=home]').evaluate('(el)=>el.hidden=false')
        state=await self.page.evaluate(probe)
        self.assertIsNone(state['selected_editor'])
        self.assertIsNone(state['selected_send'])
        self.assertEqual(state['editor_candidate_count'],2)
        await self.page.set_content(style+'<main>'+composer('home')+composer('thread',True)+'</main>')
        state=await self.page.evaluate(probe)
        self.assertEqual(state['selected_placement'],'home')
        self.assertFalse(state['placement_match'])
        await self.page.goto(self.base_url+'/')
        await self.page.set_content(style+'<main>'+composer('home')+'</main>')
        state=await self.page.evaluate(probe)
        self.assertEqual(state['expected_placement'],'home')
        self.assertTrue(state['placement_match'])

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
    async def test_background_transcript_final_without_animation_flag(self):
        await self.page.goto(self.base_url+'/uc/'+CID)
        body=f'<section data-conversation-id="{CID}"><ol data-conversation-transcript><li><div data-message-role="user" id="new-user-123"><div data-user-message-copy>{PROMPT}</div></div></li><li><div data-message-role="assistant" id="new-answer-123" data-message-complete><div data-assistant-markdown-root>42</div><div data-assistant-message-actions><button>Copy</button></div></div></li></ol></section>'
        state=await self.snapshot(body)
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'42')
        for broken in (body.replace('data-message-complete',''),body.replace('>42<','><'),body.replace('data-assistant-message-actions','data-unrelated-actions'),body.replace('data-message-complete','data-message-complete aria-busy="true"').replace('>42<','><span aria-busy="true">42</span><')):
            self.assertIsNone(select_turn(await self.snapshot(broken),set(),PROMPT))
    async def test_empty_markdown_never_returns_thinking_label(self):
        state=await self.snapshot(user()+answer(text='').replace('<div class="markdown">','<span>Thinking...</span><div class="markdown">'))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_event_driven_real_cdp_binding(self):
        await self.snapshot(user('old-user-123')+answer('old-answer-123',text='stale'))
        page=self.page
        session=await page.context.new_cdp_session(page)
        self.addAsyncCleanup(session.detach)
        class Driver:
            _current_conv_id=None
            _target_id='fixture-target'
            _ws=session
            def __init__(self):
                self._cdp_event_handlers={}
                self.snapshots=0
                for method in ('Runtime.bindingCalled','Network.responseReceived','Network.dataReceived','Network.eventSourceMessageReceived','Network.loadingFinished','Network.loadingFailed','Page.navigatedWithinDocument','Runtime.executionContextsCleared'):
                    session.on(method,lambda p,m=method:self._cdp_event_handlers.get(m,lambda _:None)({'params':p}))
            async def _cdp(self,method,params,timeout=5):
                return {'result':await session.send(method,params)}
            async def _js_strict(self,expr,timeout=15):
                if expr==SNAPSHOT:self.snapshots+=1
                return await page.evaluate(expr)
            async def type_message(self,text):self.text=text
            async def click_send(self):
                async def finish():
                    await asyncio.sleep(.7)
                    await page.evaluate('(html)=>document.querySelector("main").insertAdjacentHTML("beforeend",html)',user()+answer(actions=False))
                    for i in range(12):
                        await page.evaluate('(i)=>document.querySelectorAll(".markdown")[1].textContent="partial "+i',i)
                        await asyncio.sleep(.04)
                    await page.evaluate('document.querySelectorAll(".markdown")[1].textContent="new answer"')
                    await page.evaluate("document.querySelectorAll('article')[3].insertAdjacentHTML('beforeend','<button data-testid=\"copy-turn-action-button\">Copy</button>')")
                self.task=asyncio.create_task(finish())
        driver=Driver()
        job=asyncio.create_task(send_and_read(driver,PROMPT,5))
        await asyncio.sleep(.4)
        self.assertEqual(driver.snapshots,2)
        result=await job
        self.assertEqual(result['text'],'new answer')
        self.assertLessEqual(driver.snapshots,6)
        self.assertFalse(driver._cdp_event_handlers)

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

    async def test_unrecognized_conversation_is_not_author_role(self):
        state=await self.snapshot('<div>Unrecognized conversation content</div>')
        self.assertFalse(state['supported'])
        self.assertEqual(state['layout'],'unknown')
    async def test_hidden_old_main_does_not_confuse_visible_turn(self):
        await self.page.set_content('<div style="display:none"><main>'+user('hidden-user-123')+answer('hidden-answer-123',text='stale')+'</main></div><main>'+user()+answer()+'</main>')
        state=json.loads(await self.page.evaluate(SNAPSHOT))
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'new answer')
    async def test_empty_home_does_not_claim_a_message_layout(self):
        await self.page.goto(self.base_url+'/')
        state=await self.snapshot('<textarea id="prompt-textarea"></textarea>')
        self.assertTrue(state['supported'])
        self.assertEqual(state['layout'],'empty-home')
    async def test_observed_rail_reads_only_answer_body_and_uuid(self):
        state=await self.snapshot(rail(rail_turn()))
        result=select_turn(state,set(),PROMPT)
        self.assertEqual(state['layout'],'rail')
        self.assertEqual(result['text'],'42')
        self.assertEqual(result['message_id'],'new-answer-123')
        self.assertEqual(result['conversation_id'],CID)
    async def test_rail_direct_final_response_without_visible_wrappers(self):
        state=await self.snapshot(rail(rail_direct_turn()))
        result=select_turn(state,set(),PROMPT)
        self.assertEqual(len(state['messages']),2)
        self.assertEqual(result['text'],'42')
        self.assertEqual(result['message_id'],'new-answer-123')
    async def test_rail_non_box_legacy_wrapper(self):
        html=rail_turn().replace('data-turn-response="answer"','style="display:contents" data-turn-response="answer"')
        state=await self.snapshot(rail(html))
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'42')
    async def test_rail_direct_incomplete_or_busy_never_returns(self):
        for html in (rail_direct_turn(actions=False),
                     rail_direct_turn().replace(' data-final-response',''),
                     rail_direct_turn()+'<form><button aria-label="Stop generating">Stop</button></form>',
                     rail_direct_turn().replace('data-turn-key=','aria-busy="true" data-turn-key=',1)):
            with self.subTest(html=html[:80]):
                state=await self.snapshot(rail(html))
                self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_rail_direct_previous_turn_controls_not_borrowed(self):
        state=await self.snapshot(rail(rail_direct_turn('old-user-123','old-answer-123','stale')+rail_direct_turn(actions=False)))
        self.assertIsNone(select_turn(state,{'old-user-123','old-answer-123'},PROMPT))
    async def test_rail_repeated_transcript_keys_do_not_reuse_old_answer(self):
        state=await self.snapshot(rail(rail_turn('old-user-123','old-answer-123','stale')+rail_turn()))
        result=select_turn(state,{'old-user-123','old-answer-123'},PROMPT)
        self.assertEqual(result['text'],'42')
    async def test_rail_hidden_previous_page_is_excluded(self):
        await self.page.set_content('<div style="display:none"><main>'+rail(rail_turn('old-user-123','old-answer-123','stale'))+'</main></div><main>'+rail(rail_turn())+'</main>')
        state=json.loads(await self.page.evaluate(SNAPSHOT))
        self.assertEqual(len(state['messages']),2)
        self.assertEqual(select_turn(state,set(),PROMPT)['text'],'42')
    async def test_rail_no_assistant_controls_does_not_finish(self):
        # User Copy/Feedback and code controls cannot finish the assistant turn.
        html=rail_turn(actions=False).replace('USER_CONTROLS','<div class="turn-action-controls" data-markdown-copy="exclude"><button aria-label="Copy">Copy</button><button aria-label="Feedback">Feedback</button></div>')
        state=await self.snapshot(rail(html))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_rail_older_turn_controls_cannot_complete_current(self):
        state=await self.snapshot(rail(rail_turn('old-user-123','old-answer-123','stale')+rail_turn(actions=False)))
        self.assertIsNone(select_turn(state,{'old-user-123','old-answer-123'},PROMPT))
    async def test_rail_stop_button_or_busy_or_not_final_blocks_completion(self):
        for html in (rail_turn()+'<form><button aria-label="Stop generating">Stop</button></form>',rail_turn().replace('data-turn-key=','aria-busy="true" data-turn-key=',1),rail_turn().replace('data-local-conversation-final-assistant="true"','data-local-conversation-final-assistant="false"')):
            with self.subTest(html=html[:80]):
                state=await self.snapshot(rail(html))
                self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_rail_body_message_id_conflict_is_rejected(self):
        state=await self.snapshot(rail(rail_turn().replace('data-dil-source-message-id="new-answer-123"','data-dil-source-message-id="other-answer-123"')))
        with self.assertRaisesRegex(RuntimeError,'MESSAGE_ID_MISMATCH'):
            select_turn(state,set(),PROMPT)
    async def test_rail_multiple_assistant_ids_not_guessed(self):
        state=await self.snapshot(rail(rail_turn().replace('new-answer-123 new-answer-123','new-answer-123 other-answer-123')))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_rail_duplicate_roots_are_not_supported(self):
        state=await self.snapshot(rail(rail_turn())+rail(rail_turn()))
        self.assertFalse(state['supported'])
    async def test_rail_hidden_feedback_does_not_complete(self):
        state=await self.snapshot(rail(rail_turn().replace('aria-label="Feedback"','style="display:none" aria-label="Feedback"')))
        self.assertIsNone(select_turn(state,set(),PROMPT))
    async def test_rail_read_after_send_uses_new_turn_only(self):
        await self.snapshot(rail(rail_turn('old-user-123','old-answer-123','stale')))
        page=self.page
        class Driver:
            sends=0
            _current_conv_id=CID
            async def _js_strict(self,js):return await page.evaluate(js)
            async def type_message(self,text):self.text=text
            async def click_send(self):
                self.sends+=1
                await page.evaluate('(html)=>document.querySelector("[data-rail-chat-transcript]").insertAdjacentHTML("beforeend",html)',rail_turn())
        driver=Driver()
        result=await send_and_read(driver,PROMPT,5)
        self.assertEqual(result['text'],'42')
        self.assertEqual(driver.sends,1)

    async def test_bound_room_mismatch_blocks_send(self):
        await self.snapshot(rail(rail_turn('old-user-123','old-answer-123','stale')))
        page=self.page
        class Driver:
            _current_conv_id='different-conversation-123'
            async def _js_strict(self,js):return await page.evaluate(js)
            async def type_message(self,text):raise AssertionError('must not send')
        with self.assertRaisesRegex(RuntimeError,'DOM_ROOM_CONVERSATION_MISMATCH_BEFORE_SEND'):
            await send_and_read(Driver(),PROMPT,5)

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

    def test_explicit_room_route_reuses_existing_live_conversation(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        module=ast.parse((Path(vendor)/'src/chatgpt_web2api/api_server.py').read_text())
        method=next(n for n in ast.walk(module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='_handle_chat')
        route=next(n for n in ast.walk(method) if isinstance(n,ast.If) and isinstance(n.test,ast.Name) and n.test.id=='conversation_id')
        code='\n'.join(ast.unparse(n) for n in route.body)
        self.assertIn('ensure_current_conversation(conversation_id)',code)
        self.assertNotIn('navigate_conversation(conversation_id)',code)
        self.assertIn('_wait_for_composer',code)

    def test_all_composers_use_network_collector_without_backend(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        module=ast.parse((Path(vendor)/'src/chatgpt_web2api/cdp_driver.py').read_text())
        method=next(n for n in ast.walk(module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='send_and_stream')
        code=ast.unparse(method)
        self.assertIn('await send_and_read_network(self, text, timeout)',code)
        for forbidden in ('guest_dom =','stream_until_complete','_fetch_text_for_turn','_capture_pre_send_fallback_anchor','_read_assistant_count_baseline'):
            self.assertNotIn(forbidden,code)

class RoomNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_room_fast_path_and_switch(self):
        vendor=os.environ.get('VENDOR_DIR')
        if not vendor:self.skipTest('VENDOR_DIR is required to check generated source')
        root=Path(vendor)/'src/chatgpt_web2api'
        api=ast.parse((root/'api_server.py').read_text())
        handler=next(n for n in ast.walk(api) if isinstance(n,ast.AsyncFunctionDef) and n.name=='_handle_chat')
        route=next(n for n in ast.walk(handler) if isinstance(n,ast.If) and isinstance(n.test,ast.Name) and n.test.id=='conversation_id')
        import textwrap
        ns={}
        exec('async def route(self, conversation_id):\n'+textwrap.indent('\n'.join(ast.unparse(n) for n in route.body),'    '),ns)
        driver_module=ast.parse((root/'cdp_driver.py').read_text())
        ensure=next(n for n in ast.walk(driver_module) if isinstance(n,ast.AsyncFunctionDef) and n.name=='ensure_current_conversation')
        exec(ast.unparse(ensure),ns)
        url_check=next(n for n in ast.walk(driver_module) if isinstance(n,ast.FunctionDef) and n.name=='_is_url_at_conversation')
        import urllib.parse
        ns['urllib']=urllib
        exec(ast.unparse(url_check),ns)
        check=ns['_is_url_at_conversation'].__func__
        self.assertTrue(check('https://chatgpt.com/c/'+CID,CID))
        self.assertTrue(check('https://chatgpt.com/uc/'+CID,CID))
        self.assertFalse(check('https://chatgpt.com/c/another-conversation',CID))
        self.assertFalse(check('https://chatgpt.com.example.org/c/'+CID,CID))
        class Driver:
            ensure_current_conversation=ns['ensure_current_conversation']
            _current_conv_id=CID
            live=CID
            navigations=0
            async def _is_live_conversation_url(self,cid):return self.live==cid
            async def navigate_conversation(self,cid):
                self.navigations+=1;self.live=cid;self._current_conv_id=cid
            async def _wait_for_composer(self,timeout):return True
        class Api: _driver=Driver()
        api=Api()
        await ns['route'](api,CID)
        self.assertEqual(api._driver.navigations,0)
        new='another-conversation-123'
        await ns['route'](api,new)
        self.assertEqual(api._driver.navigations,1)
        self.assertEqual(api._driver._current_conv_id,new)
        await ns['route'](api,new)
        self.assertEqual(api._driver.navigations,1)

if __name__=='__main__':unittest.main()

