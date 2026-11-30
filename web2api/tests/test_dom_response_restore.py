"""Production driver -> API regression with a simulated DOM, not a live E2E.

Run against the installed, patched chatgpt_web2api package.
NetworkTurn is deliberately unavailable during these tests.
"""
import json
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from chatgpt_web2api.api_server import APIServer
from chatgpt_web2api.cdp_driver import CDPDriver, StreamChunk
from chatgpt_web2api.config import Config
from chatgpt_web2api.turn_anchor import TurnEndResult, TurnTextResult


class DOMResponseRestoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_dom_answer_reaches_api_without_network_observer(self):
        driver = CDPDriver(cdp_port=9222)
        driver._ws = MagicMock()
        driver._wait_for_composer = AsyncMock(return_value=True)
        driver.type_message = AsyncMock()
        driver.click_send = AsyncMock()
        driver._fetch_text_for_turn = AsyncMock(
            return_value=TurnTextResult(status='matched', text='화면 답변 42'))
        driver._fetch_end_turn_for_turn = AsyncMock(
            return_value=TurnEndResult(status='matched'))
        polls = [0]
        clock = [0.0]

        async def sleep(seconds):
            clock[0] += seconds

        async def dom(expr, **kwargs):
            if 'body.innerText' in expr:
                return json.dumps({'text': 'normal'})
            if 'has_action' in expr:
                polls[0] += 1
                text = '화면 답변' if polls[0] == 1 else '화면 답변 42'
                return json.dumps(dict(text=text, md_text=text, html_len=50,
                                       child_count=1, has_action=True, is_thinking=False))
            if '.length' in expr and 'querySelectorAll' in expr and 'JSON.stringify' not in expr:
                return '1'
            if 'location.href' in expr:
                return 'https://chatgpt.com/c/dom-test-conversation'
            return ''

        driver._js_strict = dom
        # Keep the baseline independent of the new assistant DOM node.
        driver._read_assistant_count_baseline = AsyncMock(return_value=0)
        server = APIServer(Config(), driver)
        with patch.dict(sys.modules, {'chatgpt_web2api.hitel_stream_capture': None}), \
             patch('chatgpt_web2api.cdp_driver.time.monotonic', side_effect=lambda: clock[0]), \
             patch('chatgpt_web2api.cdp_driver.asyncio.sleep', side_effect=sleep):
            response = await server._full_response(None, 'auto', '질문', 120)
        result = json.loads(response.text)
        self.assertEqual(result['choices'][0]['message']['content'], '화면 답변 42')
        self.assertEqual(result['choices'][0]['finish_reason'], 'stop')
        self.assertEqual(result['conversation_id'], 'dom-test-conversation')
        self.assertRegex(result['id'], r'^chatcmpl-[a-f0-9]+$')
        driver.click_send.assert_awaited_once()
        self.assertGreater(polls[0], 0)

    async def test_missing_terminal_is_rejected_without_resending(self):
        driver = MagicMock()
        driver._current_conv_id = 'dom-test-conversation'
        sends = []
        async def incomplete(*args, **kwargs):
            sends.append(args)
            yield StreamChunk(delta='unfinished')
        driver.send_and_stream = incomplete
        server = APIServer(Config(), driver)
        with self.assertRaisesRegex(RuntimeError, 'Incomplete upstream response'):
            await server._full_response(None, 'auto', 'question', 120)
        self.assertEqual(len(sends), 1)

    async def test_empty_terminal_is_rejected(self):
        driver = MagicMock()
        driver._current_conv_id = 'dom-test-conversation'
        async def empty(*args, **kwargs):
            yield StreamChunk(delta='', finish_reason='stop')
        driver.send_and_stream = empty
        with self.assertRaisesRegex(RuntimeError, 'Incomplete upstream response'):
            await APIServer(Config(), driver)._full_response(None, 'auto', 'question', 120)


if __name__ == '__main__':
    unittest.main()
