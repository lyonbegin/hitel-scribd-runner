"""Pinned upstream patch: no automatic retry of a possibly sent request.
No authentication or access restriction changes are made.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/'src/chatgpt_web2api/api_server.py'
s=p.read_text(encoding='utf-8')
a='''            collected = ""
            async for chunk in self._driver.send_and_stream(
                text, timeout=timeout, budgets=budgets, model=model,
            ):
                collected += chunk.delta
            return collected

        full_text = await retry_on_rate_limit(self._driver, _send_and_collect)
'''
b='''            collected = ""
            terminal = False
            async for chunk in self._driver.send_and_stream(
                text, timeout=timeout, budgets=budgets, model=model,
            ):
                if chunk.finish_reason == "stop":
                    terminal = True
                collected += chunk.delta
            if not terminal or not collected.strip() or not self._driver._current_conv_id:
                raise RuntimeError("Incomplete upstream response; operator review required")
            return collected

        full_text = await _send_and_collect()
'''
if s.count(a)!=1: raise SystemExit('Pinned upstream changed; refuse build')
p.write_text(s.replace(a,b),encoding='utf-8')

# Keep upstream process and authorized browser send; replace only the completion
# path with the passive observer. Refuse unknown source layouts.
import shutil
root=Path(sys.argv[1])/'src/chatgpt_web2api'
shutil.copyfile(Path(__file__).with_name('stream_capture.py'),root/'hitel_stream_capture.py')
p=root/'cdp_driver.py';s=p.read_text(encoding='utf-8')
a='''        try:
            # Type and send.
            await self.type_message(text)
'''
b='''        from .hitel_stream_capture import NetworkTurn, StreamError
        if capture_scope is None:
            raise StreamError("STREAM_IDENTITY_LISTENER_UNAVAILABLE")
        observer = NetworkTurn(self, capture_scope)
        observer.attach()
        try:
            # Type and send.
            await self.type_message(text)
'''
if s.count(a)!=1: raise SystemExit('Pinned send layout changed')
s=s.replace(a,b,1)
start='''            # A2 Step 7: build the final anchor (fallback + captured UUID).
'''
end='''        finally:
            # A2 Step 9: ALWAYS clear the capture scope (failure-mode E).
'''
if s.count(start)!=1 or s.count(end)!=1: raise SystemExit('Pinned completion layout changed')
i=s.index(start);j=s.index(end,i)
s=s[:i]+'''            if not captured_uuid:
                raise StreamError("STREAM_SEND_ID_UNCONFIRMED")
            result = await observer.wait(timeout)
            self._current_conv_id = result["conversation_id"]
            self._hitel_last_message_id = result["message_id"]
            yield StreamChunk(delta=result["text"])
'''+s[j:]
s=s.replace(end,'''        finally:
            observer.close()
            # A2 Step 9: ALWAYS clear the capture scope (failure-mode E).
''',1)
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')

# Return an ID derived from the real final message instead of a random ID.
p=root/'api_server.py';s=p.read_text(encoding='utf-8')
a='"id": f"chatcmpl-{uuid.uuid4().hex[:29]}",\n                "object": "chat.completion",'
b='"id": "chatcmpl-" + self._driver._hitel_last_message_id,\n                "upstream_message_id": self._driver._hitel_last_message_id,\n                "object": "chat.completion",'
if s.count(a)!=1: raise SystemExit('Pinned response ID layout changed')
s=s.replace(a,b,1);compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')


# Composer drift: prefer the real editable node, reject invisible or ambiguous candidates.
# Keep login/profile and rate-limit handling unchanged. Source anchors are pinned.
def replace_exact(source, before, after, count):
    if source.count(before) != count:
        raise SystemExit('Pinned composer readiness layout changed')
    return source.replace(before, after)

p = root / "chatgpt_dom.py"
s = p.read_text(encoding='utf-8')
s = replace_exact(s, "COMPOSER_SELECTOR = 'div[role=\"textbox\"]#prompt-textarea, div[role=\"textbox\"].ProseMirror'", "COMPOSER_SELECTOR = '#prompt-textarea[contenteditable=\"true\"], div.ProseMirror[contenteditable=\"true\"], main form:has(button[data-testid=\"send-button\"]) [role=\"textbox\"][contenteditable=\"true\"]'", 1)
s = replace_exact(s, "COMPOSER_FALLBACK_SELECTOR = \"textarea#prompt-textarea\"", "COMPOSER_FALLBACK_SELECTOR = 'textarea#prompt-textarea, main form:has(button[data-testid=\"send-button\"]) textarea[name=\"prompt-textarea\"]'", 1)
s = replace_exact(s, "document.querySelector('{COMPOSER_SELECTOR}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{COMPOSER_SELECTOR}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 2)
s = replace_exact(s, "document.querySelector('{COMPOSER_FALLBACK_SELECTOR}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{COMPOSER_FALLBACK_SELECTOR}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 2)
s = replace_exact(s, "document.querySelector('{verify_selector}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{verify_selector}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 1)
s = replace_exact(s, "document.querySelector('{selector}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{selector}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 1)
s = replace_exact(s, "document.querySelector('\" + COMPOSER_SELECTOR + \"')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('\" + COMPOSER_SELECTOR + \"')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 1)
s = replace_exact(s, "document.querySelector('\" + COMPOSER_FALLBACK_SELECTOR + \"')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('\" + COMPOSER_FALLBACK_SELECTOR + \"')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 1)
s = replace_exact(s, "    'form:has(.ProseMirror) button[type=\"submit\"]'", "    'form:has(.ProseMirror) button[type=\"submit\"],'\n    'main form:has(textarea[name=\"prompt-textarea\"]) button[data-testid=\"send-button\"]'", 1)
compile(s, str(p), 'exec')
p.write_text(s, encoding='utf-8')

p = root / "cdp_driver.py"
s = p.read_text(encoding='utf-8')
s = replace_exact(s, "document.querySelector('{COMPOSER_SELECTOR}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{COMPOSER_SELECTOR}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 4)
s = replace_exact(s, "document.querySelector('{COMPOSER_FALLBACK_SELECTOR}')", "((a)=>a.length===1?a[0]:null)(Array.from(document.querySelectorAll('{COMPOSER_FALLBACK_SELECTOR}')).filter(e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&getComputedStyle(e).visibility===\\\"visible\\\"&&getComputedStyle(e).opacity!==\\\"0\\\"&&!e.closest(\\\"[hidden],[inert],[aria-hidden=true]\\\")&&(e.isContentEditable||(e.tagName===\\\"TEXTAREA\\\"&&!e.disabled&&!e.readOnly))))", 4)
compile(s, str(p), 'exec')
p.write_text(s, encoding='utf-8')

p = root / "api_server.py"
s = p.read_text(encoding='utf-8')
s = replace_exact(s, "        driver_connected = bool(self._driver.is_connected)\n", "        driver_connected = bool(self._driver.is_connected)\n        composer_ready = False\n        if driver_connected:\n            try:\n                composer_ready = await asyncio.wait_for(self._driver._has_composer(), timeout=3)\n            except Exception:\n                pass\n", 1)
s = replace_exact(s, "                \"driver_connected\": driver_connected,\n", "                \"driver_connected\": driver_connected,\n                \"composer_ready\": composer_ready is True,\n", 1)
compile(s, str(p), 'exec')
p.write_text(s, encoding='utf-8')
