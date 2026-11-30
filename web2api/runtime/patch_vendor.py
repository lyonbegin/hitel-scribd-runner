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
s = replace_exact(s, "COMPOSER_SELECTOR = 'div[role=\"textbox\"]#prompt-textarea, div[role=\"textbox\"].ProseMirror'", "COMPOSER_SELECTOR = 'form[data-chatgpt-composer] [data-composer-markdown][contenteditable=\"true\"], #prompt-textarea[contenteditable=\"true\"], div.ProseMirror[contenteditable=\"true\"], main form [contenteditable=\"true\"][role=\"textbox\"][aria-multiline=\"true\"]'", 1)
s = replace_exact(s, "COMPOSER_FALLBACK_SELECTOR = \"textarea#prompt-textarea\"", "COMPOSER_FALLBACK_SELECTOR = 'textarea#prompt-textarea, textarea[name=\"prompt-textarea\"]'", 1)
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


# Fresh navigation can lose a composer that was ready during /health.
p = root / 'cdp_driver.py'
s = p.read_text(encoding='utf-8')
s = replace_exact(s, "        logger.info(\"Navigate: %s\", url)\n        await self._cdp(\"Page.navigate\", {\"url\": url})\n        await asyncio.sleep(2)\n", "        # Do not destroy a ready, unused owned tab merely to create a new chat.\n        # Never reuse an existing conversation or a project-scoped page.\n        if not gizmo_id and self._current_conv_id is None:\n            try:\n                blank = await self._js_strict(\n                    \"location.origin === 'https://chatgpt.com' && \"\n                    \"location.pathname === '/' && \"\n                    \"!document.querySelector('[data-message-author-role]')\"\n                )\n                if blank is True and await self._has_composer():\n                    logger.info(\"HITEL: reusing ready fresh owned chat\")\n                    return\n            except Exception:\n                pass\n        logger.info(\"Navigate: %s\", url)\n        await self._cdp(\"Page.navigate\", {\"url\": url})\n        await asyncio.sleep(2)\n", 1)
s = replace_exact(s, "        # Settle time for sentinel init\n        await asyncio.sleep(2)\n        self._current_conv_id = None\n", "        # Navigation is not a successful readiness check by itself.\n        # Wait for SPA hydration on the actual destination before sending.\n        if not await self._wait_for_composer(timeout=45):\n            await self._capture_selector_diagnostic(\"composer (after fresh navigation)\")\n            raise SendReadinessError(\"Composer not ready after fresh navigation; message not sent\")\n        logger.info(\"HITEL: composer ready after fresh navigation\")\n        self._current_conv_id = None\n", 1)
s = replace_exact(s, "        # A1: count existing assistants BEFORE sending (fail-closed baseline).\n        initial_count = await self._read_assistant_count_baseline()\n", "        # Recheck readiness immediately before arming this turn.\n        if not await self._wait_for_composer(timeout=15):\n            await self._capture_selector_diagnostic(\"composer (pre-send)\")\n            raise SendReadinessError(\"Composer not ready before send; message not sent\")\n        # A1: count existing assistants BEFORE sending (fail-closed baseline).\n        initial_count = await self._read_assistant_count_baseline()\n", 1)
compile(s, str(p), 'exec')
p.write_text(s, encoding='utf-8')

# UI evidence 2026-11-30: send is a localized submit control created only after input.
# Scope to the unique visible editor's own form; never select by global button index.
p = root / "chatgpt_dom.py"
s = p.read_text(encoding="utf-8")
_send_expr = """(()=>{const visible=e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&!e.closest('[hidden],[inert],[aria-hidden=true]')&&(()=>{for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse'||c.opacity==='0')return false;}return true;})();const editable=e=>visible(e)&&(e.isContentEditable||(e.tagName==='TEXTAREA'&&!e.disabled&&!e.readOnly));const all=Array.from(document.querySelectorAll('form[data-chatgpt-composer] [data-composer-markdown][contenteditable=true], #prompt-textarea[contenteditable=true], div.ProseMirror[contenteditable=true], main form [contenteditable=true][role=textbox][aria-multiline=true], textarea#prompt-textarea, textarea[name=prompt-textarea]')).filter(editable);if(all.length!==1)return null;const f=all[0].closest('form');if(!f)return null;const buttons=Array.from(f.querySelectorAll('button')).filter(b=>visible(b)&&!b.disabled&&b.getAttribute('aria-disabled')!=='true'&&b.getAttribute('aria-busy')!=='true'&&!b.matches('[data-testid=stop-button],[data-composer-voice-start],[data-dictation-button]'));const strong=buttons.filter(b=>b.matches('[data-testid=send-button],button[type=submit][aria-label="보내기"],button[type=submit][aria-label*="Send" i]'));if(strong.length)return strong.length===1?strong[0]:null;const structural=buttons.filter(b=>b.type==='submit');return structural.length===1?structural[0]:null;})()"""
# Escape quotes for a Python double-quoted source literal, not the JS runtime.
_send_literal = json.dumps(_send_expr, ensure_ascii=False)
_old = """f"  var btn = document.querySelector('{SEND_BUTTON_SELECTOR}')"
                f"       || document.querySelector('{SEND_BUTTON_FALLBACK_SELECTOR}')"
                f"       || document.querySelector('{SEND_BUTTON_BROAD_SELECTOR}');" """
# Both send probes contain the same selector chain with different indentation.
import re, json
_pattern = r'f"  var btn = document\.querySelector\(\x27\{SEND_BUTTON_SELECTOR\}\x27\)"\s*f"       \|\| document\.querySelector\(\x27\{SEND_BUTTON_FALLBACK_SELECTOR\}\x27\)"\s*f"       \|\| document\.querySelector\(\x27\{SEND_BUTTON_BROAD_SELECTOR\}\x27\);"'
s, _n = re.subn(_pattern, lambda m: json.dumps("  var btn = " + _send_expr + ";", ensure_ascii=False), s)
if _n != 2:
    raise SystemExit("Pinned send lookup layout changed")
compile(s, str(p), "exec")
p.write_text(s, encoding="utf-8")
