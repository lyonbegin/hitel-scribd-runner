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

# UI evidence 2026-11-30: share one resolver across readiness, focus, verification,
# diagnostics and navigation. Identifiers first, semantic form structure second.
import re, json
_editor_expr = "(()=>{const visible=e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&!e.closest('[hidden],[inert],[aria-hidden=true]')&&(()=>{for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse'||c.opacity==='0')return false;}return true;})();const editable=e=>visible(e)&&(e.isContentEditable||(e.tagName==='TEXTAREA'&&!e.disabled&&!e.readOnly));const select=s=>Array.from(document.querySelectorAll(s)).filter(editable);const exact=select('form[data-chatgpt-composer] [data-composer-markdown][contenteditable=true],#prompt-textarea[contenteditable=true],div.ProseMirror[contenteditable=true],textarea#prompt-textarea,textarea[name=prompt-textarea],textarea#mobile-composer-prompt,textarea[data-mobile-composer-prompt],textarea[name=prompt][aria-label=\"Chat with ChatGPT\"]');if(exact.length)return exact.length===1?exact[0]:null;const fallback=select('main form [contenteditable=true],main form textarea').filter(e=>{const f=e.closest('form');return !!f&&(e.getAttribute('aria-multiline')==='true'||(e.isContentEditable&&e.getAttribute('role')==='textbox')||!!e.closest('fieldset'))&&!e.closest('nav,aside,[role=dialog]');});return fallback.length===1?fallback[0]:null;})()"
_send_expr = "(()=>{const visible=e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&!e.closest('[hidden],[inert],[aria-hidden=true]')&&(()=>{for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse'||c.opacity==='0')return false;}return true;})();const editor=(()=>{const visible=e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&!e.closest('[hidden],[inert],[aria-hidden=true]')&&(()=>{for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse'||c.opacity==='0')return false;}return true;})();const editable=e=>visible(e)&&(e.isContentEditable||(e.tagName==='TEXTAREA'&&!e.disabled&&!e.readOnly));const select=s=>Array.from(document.querySelectorAll(s)).filter(editable);const exact=select('form[data-chatgpt-composer] [data-composer-markdown][contenteditable=true],#prompt-textarea[contenteditable=true],div.ProseMirror[contenteditable=true],textarea#prompt-textarea,textarea[name=prompt-textarea],textarea#mobile-composer-prompt,textarea[data-mobile-composer-prompt],textarea[name=prompt][aria-label=\"Chat with ChatGPT\"]');if(exact.length)return exact.length===1?exact[0]:null;const fallback=select('main form [contenteditable=true],main form textarea').filter(e=>{const f=e.closest('form');return !!f&&(e.getAttribute('aria-multiline')==='true'||(e.isContentEditable&&e.getAttribute('role')==='textbox')||!!e.closest('fieldset'))&&!e.closest('nav,aside,[role=dialog]');});return fallback.length===1?fallback[0]:null;})();if(!editor)return null;const f=editor.closest('form');if(!f)return null;const text=editor.tagName==='TEXTAREA'?editor.value:editor.innerText;if(!text||!text.trim())return null;const buttons=Array.from(f.querySelectorAll('button')).filter(b=>b.form===f&&visible(b)&&!b.disabled&&b.getAttribute('aria-disabled')!=='true'&&b.getAttribute('aria-busy')!=='true'&&!b.matches('[data-testid=stop-button],[data-composer-voice-start],[data-dictation-button]'));const strong=buttons.filter(b=>b.matches('[data-testid=send-button],button[type=submit][aria-label=\"보내기\"],button[type=submit][aria-label*=\"Send\" i]'));if(strong.length)return strong.length===1?strong[0]:null;const structural=buttons.filter(b=>b.getAttribute('type')==='submit');return structural.length===1?structural[0]:null;})()"
# Match only the previously installed unique-visible-selector expressions.
# A single resolver replaces both legacy selector tiers; it returns null on ambiguity.
_expr_pattern = r"\(\(a\)=>a\.length===1\?a\[0\]:null\)\(Array\.from\(document\.querySelectorAll\(.*?\)\)\.filter\(e=>e\.isConnected.*?!e\.readOnly\)\)\)\)"
for filename, expected in (("chatgpt_dom.py", 8), ("cdp_driver.py", 8)):
    p = root / filename
    s = p.read_text(encoding="utf-8")
    def _replace_editor(m):
        line_start = s.rfind("\n", 0, m.start()) + 1
        prefix = s[line_start:m.start()]
        expr = _editor_expr
        # Existing source has f-strings and ordinary concatenated strings.
        # Double braces for f-strings and escape the surrounding Python literal.
        if re.search(r'\bf"', prefix):
            expr = expr.replace("{", "{{").replace("}", "}}")
        return json.dumps(expr, ensure_ascii=False)[1:-1]
    s, n = re.subn(_expr_pattern, _replace_editor, s)
    if n != expected:
        raise SystemExit(f"Pinned editor resolver layout changed: {filename}: {n}/{expected}")
    if filename == "chatgpt_dom.py":
        pattern = r'f"  var btn = document\.querySelector\(\x27\{SEND_BUTTON_SELECTOR\}\x27\)"\s*f"       \|\| document\.querySelector\(\x27\{SEND_BUTTON_FALLBACK_SELECTOR\}\x27\)"\s*f"       \|\| document\.querySelector\(\x27\{SEND_BUTTON_BROAD_SELECTOR\}\x27\);"'
        s, n = re.subn(pattern, lambda m: json.dumps("  var btn = " + _send_expr + ";", ensure_ascii=False), s)
        if n != 2:
            raise SystemExit(f"Pinned send lookup layout changed: {n}")
    compile(s, str(p), "exec")
    p.write_text(s, encoding="utf-8")

# Isolated startup diagnostics only; leave the normal browser security flags
# unchanged. Forward stderr when explicitly requested by the fresh-profile test.
p = root / "chrome.py"
s = p.read_text(encoding="utf-8")
a = "            stdout=subprocess.DEVNULL,\n            stderr=subprocess.DEVNULL,"
b = "            stdout=subprocess.DEVNULL,\n            stderr=None if __import__('os').environ.get('HITEL_STARTUP_DIAGNOSTICS') == '1' else subprocess.DEVNULL,"
if s.count(a) != 1:
    raise SystemExit("Pinned Chrome launch layout changed")
s = s.replace(a,b)
a = """        while time.monotonic() < deadline:
            if await self._cdp_alive():"""
b = """        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                raise RuntimeError(f"CHROME_PROCESS_EXITED_BEFORE_CDP returncode={self._process.returncode}")
            if await self._cdp_alive():"""
if s.count(a) != 1:
    raise SystemExit("Pinned CDP wait layout changed")
s = s.replace(a,b)
compile(s, str(p), "exec")
p.write_text(s, encoding="utf-8")

# Bind the local HTTP service independently of browser session initialization.
# Preserve upstream session checks and normal manual login. Do not claim the
# adapter can send until the existing driver initialization really completes.
p = root / "service.py"
s = p.read_text(encoding="utf-8")
a = """        try:
            await self._driver.connect()
        except OwnedTabRequiredError:
            # Parallel-mode fail-closed must propagate, not become a login wait.
            raise
        except Exception as e:
            logger.info("Auth failed: %s — waiting for login", e)
            # Not logged in — wait for user to complete login
            await self._wait_for_login()
            await self._driver.connect()

        # 3. API server
        self._server = APIServer(cfg, self._driver, breakers=self._breakers)
        self._runner = await self._start_server()

        self._print_banner()

        # 4. Wait for shutdown signal
        await self._shutdown_event.wait()
"""
b = """        # Start the loopback HTTP listener independently of session readiness.
        self._driver._hitel_initialization_state = "pending"
        self._server = APIServer(cfg, self._driver, breakers=self._breakers)
        self._runner = await self._start_server()
        logger.info("HITEL_HTTP_LISTENER_READY")
        self._print_banner()
        self._initial_connect_task = asyncio.create_task(self._initialize_session())
        await self._shutdown_event.wait()

    async def _initialize_session(self) -> None:
        try:
            await self._driver.connect(transport_only=True)
            self._driver._hitel_initialization_state = "transport_ready"
            logger.info("HITEL_TRANSPORT_READY")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._driver._hitel_initialization_state = "failed"
            logger.warning("HITEL_SESSION_INITIALIZATION_FAILED: %s", type(e).__name__)
"""
if s.count(a)!=1: raise SystemExit("Pinned service startup layout changed")
s=s.replace(a,b)
a="""        if self._runner:
            await self._runner.cleanup()
"""
b="""        task = getattr(self, "_initial_connect_task", None)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self._runner:
            await self._runner.cleanup()
"""
if s.count(a)!=1: raise SystemExit("Pinned service shutdown layout changed")
s=s.replace(a,b)
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")

p=root/"api_server.py"
s=p.read_text(encoding="utf-8")
a='        self.app = web.Application(client_max_size=10 * 1024 * 1024)'
b="""        self._hitel_session_lock = asyncio.Lock()
        @web.middleware
        async def session_gate(request, handler):
            if request.path not in ("/health", "/"):
                if err := self._check_auth(request):
                    return err
                state = getattr(self._driver, "_hitel_initialization_state", "ready")
                if state == "transport_ready" and request.path in ("/v1/chat/completions", "/chat/completions"):
                    # Ordinary text chat uses the current browser page, including
                    # a public guest composer if offered. Preserve all upstream
                    # request handling and error responses; never fake credentials.
                    return await handler(request)
                if state == "transport_ready":
                    # Perform the upstream session check only on a real request.
                    # Do not acquire or manufacture credentials for guest users.
                    async with self._hitel_session_lock:
                        state = getattr(self._driver, "_hitel_initialization_state", "ready")
                        if state == "transport_ready":
                            try:
                                await asyncio.wait_for(self._driver._hitel_finish_initialization(), timeout=30)
                            except Exception as exc:
                                logger.warning("HITEL_REQUEST_INITIALIZATION_FAILED: %s", type(exc).__name__)
                                return web.json_response(
                                    {"error": {"message": "Upstream session unavailable",
                                               "type": "upstream_session_unavailable"}}, status=503)
                            self._driver._hitel_initialization_state = "ready"
                    state = getattr(self._driver, "_hitel_initialization_state", "ready")
                if state != "ready":
                    return web.json_response(
                        {"error": {"message": "Browser connection incomplete",
                                   "type": "session_not_ready", "state": state}}, status=503)
            return await handler(request)
        self.app = web.Application(client_max_size=10 * 1024 * 1024, middlewares=[session_gate])"""
if s.count(a)!=1: raise SystemExit("Pinned API middleware layout changed")
s=s.replace(a,b)
a="        driver_connected = bool(self._driver.is_connected)\n"
b="""        initialization_state = getattr(self._driver, "_hitel_initialization_state", "ready")
        driver_connected = bool(self._driver.is_connected)
"""
if s.count(a)!=1: raise SystemExit("Pinned API health layout changed")
s=s.replace(a,b)
a="        if driver_connected:\n            try:\n                composer_ready ="
b="        if driver_connected and initialization_state in ('transport_ready', 'ready'):\n            try:\n                composer_ready ="
if s.count(a)!=1: raise SystemExit("Pinned API composer health layout changed")
s=s.replace(a,b)
a='        open_kinds = [k.value for k in BreakerKind if self._breakers.is_open(k)]'
b="""        if initialization_state not in ("transport_ready", "ready") and status != "broken":
            status = "starting" if initialization_state == "pending" else "degraded"
        open_kinds = [k.value for k in BreakerKind if self._breakers.is_open(k)]"""
if s.count(a)!=1: raise SystemExit("Pinned health status layout changed")
s=s.replace(a,b)
a='                "composer_ready": composer_ready is True,'
b='                "composer_ready": composer_ready is True,\n                "initialization_state": initialization_state,\n                "request_ready": initialization_state == "ready" and driver_connected and composer_ready is True and not open_kinds,\n                "request_admission_ready": initialization_state in ("transport_ready", "ready") and driver_connected and composer_ready is True and not open_kinds,'
if s.count(a)!=1: raise SystemExit("Pinned health output layout changed")
s=s.replace(a,b)
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")

# Separate CDP transport from authenticated upstream initialization.
p=root/"cdp_driver.py"
s=p.read_text(encoding="utf-8")
a="    async def connect(self) -> None:"
b="    async def connect(self, *, transport_only: bool = False) -> None:"
if s.count(a)!=1: raise SystemExit("Pinned connect signature changed")
s=s.replace(a,b)
a="""        await self._attach_identity_listener()
        # Wait for the freshly-grabbed tab"""
b="""        await self._attach_identity_listener()
        self._start_heartbeat()
        if transport_only:
            return
        await self._hitel_finish_initialization()

    async def _hitel_finish_initialization(self) -> None:
        # Wait for the freshly-grabbed tab"""
if s.count(a)!=1: raise SystemExit("Pinned CDP initialization layout changed")
s=s.replace(a,b)
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")

# Diagnostic-only instrumentation. No selector, event, retry, or success
# predicate changes. Record booleans/counts, never input or response contents.
p=root/"cdp_driver.py"
s=p.read_text(encoding="utf-8")
a="""        observer.attach()
        try:
            # Type and send.
            await self.type_message(text)
"""
b="""        observer.attach()
        trace_start = asyncio.get_running_loop().time()
        trace_stage = "input"
        logger.info("TURN_TRACE stage=input begin chars=%d", len(text))
        try:
            # Type and send.
            await self.type_message(text)
            logger.info("TURN_TRACE stage=input returned elapsed_ms=%d", int((asyncio.get_running_loop().time()-trace_start)*1000))
            trace_stage = "dispatch"
"""
s=replace_exact(s,a,b,1)
a="""            await self.click_send()
"""
b="""            await self.click_send()
            logger.info("TURN_TRACE stage=dispatch returned elapsed_ms=%d", int((asyncio.get_running_loop().time()-trace_start)*1000))
            trace_stage = "acknowledgment"
"""
# Limit instrumentation to the already patched send method, not other callers.
i=s.index("        trace_start = asyncio.get_running_loop().time()")
j=s.index("            observer.close()",i)
prefix, part, suffix=s[:i],s[i:j],s[j:]
part=replace_exact(part,a,b,1)
part=replace_exact(part,"            if not captured_uuid:\n                try:","            logger.info(\"TURN_TRACE stage=identity matched=%s\", bool(captured_uuid))\n            if not captured_uuid:\n                try:",1)
part=replace_exact(part,"                    acknowledged = await self._verify_send_acknowledged()","                    acknowledged = await self._verify_send_acknowledged()\n                    logger.info(\"TURN_TRACE stage=acknowledgment result=%s\", acknowledged)",1)
part=replace_exact(part,"            result = await observer.wait(timeout)","            trace_stage = \"response\"\n            logger.info(\"TURN_TRACE stage=response begin\")\n            result = await observer.wait(timeout)\n            logger.info(\"TURN_TRACE stage=response complete chars=%d\", len(result[\"text\"]))",1)
part=replace_exact(part,"        finally:\n","        except Exception as exc:\n            frames=__import__('traceback').extract_tb(exc.__traceback__)\n            last=frames[-1] if frames else None\n            logger.warning(\"TURN_TRACE stage=%s outcome=error exception=%s file=%s line=%s function=%s elapsed_ms=%d\", trace_stage, type(exc).__name__, __import__('os').path.basename(last.filename) if last else None, last.lineno if last else None, last.name if last else None, int((asyncio.get_running_loop().time()-trace_start)*1000))\n            raise\n        finally:\n",1)
s=prefix+part+suffix
i=s.index("    async def _verify_send_acknowledged(")
j=s.index("    async def _capture_pre_send_fallback_anchor(",i)
prefix, part, suffix=s[:i],s[i:j],s[j:]
part=replace_exact(part,"                state = json.loads(result)","                state = json.loads(result)\n                if isinstance(state, dict):\n                    logger.info(\"TURN_TRACE stage=ack_probe baseline=%s current=%s composer_present=%s composer_empty=%s\", pre_send_count, state.get(\"userCount\"), state.get(\"composerPresent\"), state.get(\"composerEmpty\"))",1)
part=replace_exact(part,"            except Exception:\n                pass","            except Exception as exc:\n                logger.warning(\"TURN_TRACE stage=ack_probe exception=%s\", type(exc).__name__)",1)
part=replace_exact(part,"        return False if valid_probe_seen else None","        logger.info(\"TURN_TRACE stage=ack_probe exhausted valid_probe=%s\", valid_probe_seen)\n        return False if valid_probe_seen else None",1)
s=prefix+part+suffix
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")
