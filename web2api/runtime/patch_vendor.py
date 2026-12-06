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

# Restore upstream DOM completion; retain legacy diagnostics module unused.
import shutil
root=Path(sys.argv[1])/'src/chatgpt_web2api'
shutil.copyfile(Path(__file__).with_name('stream_capture.py'),root/'hitel_stream_capture.py')
shutil.copyfile(Path(__file__).with_name('startup_dom.py'),root/'hitel_startup_dom.py')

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
s = replace_exact(s, "        logger.info(\"Navigate: %s\", url)\n        await self._cdp(\"Page.navigate\", {\"url\": url})\n        await asyncio.sleep(2)\n", "        # Do not destroy a ready, unused owned tab merely to create a new chat.\n        # Never reuse an existing conversation or a project-scoped page.\n        if not gizmo_id and self._current_conv_id is None:\n            try:\n                blank = await self._js_strict(\n                    \"location.origin === 'https://chatgpt.com' && \"\n                    \"location.pathname === '/' && \"\n                    \"!document.querySelector('[data-message-author-role],[data-message-role]')\"\n                )\n                if blank is True and await self._has_composer():\n                    logger.info(\"HITEL: reusing ready fresh owned chat\")\n                    return\n            except Exception:\n                pass\n        logger.info(\"Navigate: %s\", url)\n        await self._cdp(\"Page.navigate\", {\"url\": url})\n        await asyncio.sleep(2)\n", 1)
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
a = '            "--disable-background-networking",'
b = a + '\n            "--disable-background-timer-throttling",\n            "--disable-renderer-backgrounding",\n            "--disable-backgrounding-occluded-windows",'
if s.count(a) != 1:
    raise SystemExit("Pinned Chrome background flags changed")
s = s.replace(a,b)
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

# Bind the local HTTP service independently of browser connection readiness.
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
        self._initial_connect_task = asyncio.create_task(self._initialize_browser())
        await self._shutdown_event.wait()

    async def _initialize_browser(self) -> None:
        try:
            await self._driver.connect()
            from .hitel_startup_dom import prepare_composer
            await prepare_composer(self._driver)
            self._driver._hitel_initialization_state = "ready"
            logger.info("HITEL_BROWSER_READY")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._driver._hitel_initialization_state = "failed"
            logger.warning("HITEL_BROWSER_INITIALIZATION_FAILED: %s", type(e).__name__)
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
b="""        @web.middleware
        async def connection_gate(request, handler):
            if request.path not in ("/health", "/"):
                if err := self._check_auth(request):
                    return err
                state = getattr(self._driver, "_hitel_initialization_state", "ready")
                if state != "ready":
                    return web.json_response(
                        {"error": {"message": "Browser connection incomplete",
                                   "type": "browser_not_ready", "state": state}}, status=503)
            return await handler(request)
        self.app = web.Application(client_max_size=10 * 1024 * 1024, middlewares=[connection_gate])"""
if s.count(a)!=1: raise SystemExit("Pinned API middleware layout changed")
s=s.replace(a,b)
a="        driver_connected = bool(self._driver.is_connected)\n"
b="""        initialization_state = getattr(self._driver, "_hitel_initialization_state", "ready")
        driver_connected = bool(self._driver.is_connected)
"""
if s.count(a)!=1: raise SystemExit("Pinned API health layout changed")
s=s.replace(a,b)
a="        if driver_connected:\n            try:\n                composer_ready ="
b="        if driver_connected and initialization_state == 'ready':\n            try:\n                composer_ready ="
if s.count(a)!=1: raise SystemExit("Pinned API composer health layout changed")
s=s.replace(a,b)
a='        open_kinds = [k.value for k in BreakerKind if self._breakers.is_open(k)]'
b="""        if initialization_state != "ready" and status != "broken":
            status = "starting" if initialization_state == "pending" else "degraded"
        open_kinds = [k.value for k in BreakerKind if self._breakers.is_open(k)]"""
if s.count(a)!=1: raise SystemExit("Pinned health status layout changed")
s=s.replace(a,b)
a='                "composer_ready": composer_ready is True,'
b='                "composer_ready": composer_ready is True,\n                "initialization_state": initialization_state,\n                "request_ready": initialization_state == "ready" and driver_connected and composer_ready is True and not open_kinds,\n                "request_admission_ready": initialization_state == "ready" and driver_connected and composer_ready is True and not open_kinds,'
if s.count(a)!=1: raise SystemExit("Pinned health output layout changed")
s=s.replace(a,b)
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")

# Browser connection ends at CDP attachment. Text readiness is determined by
# the composer; there is no separate browser login-state initialization.
p=root/"cdp_driver.py"
s=p.read_text(encoding="utf-8")
start=s.index("        # Wait for the freshly-grabbed tab", s.index("    async def connect("))
end=s.index("    def _start_heartbeat(",start)
s=s[:start]+"        self._start_heartbeat()\n\n"+s[end:]
compile(s,str(p),"exec")
p.write_text(s,encoding="utf-8")


# Capture actual DOM on failure, without changing send acknowledgment semantics.
p=root/"cdp_driver.py"
s=p.read_text(encoding="utf-8")
a="""        finally:
            # A2 Step 9: ALWAYS clear the capture scope (failure-mode E).
"""
b="""        except Exception:
            try:
                snapshot = await self._js_strict(
                    "(function(){const root=document.querySelector('main')||document.body;"
                    "const c=root.cloneNode(true);"
                    "c.querySelectorAll('script,style,svg,form,textarea,input').forEach(e=>e.remove());"
                    "return JSON.stringify({path:location.pathname,text:c.innerText||c.textContent,"
                    "html:c.outerHTML.slice(0,40000)});})()"
                )
                logger.error("DOM_FAILURE_SNAPSHOT %s", snapshot)
            except Exception as diagnostic_error:
                logger.warning("DOM_FAILURE_SNAPSHOT_ERROR %s", type(diagnostic_error).__name__)
            raise
        finally:
            # A2 Step 9: ALWAYS clear the capture scope (failure-mode E).
"""
s=replace_exact(s,a,b,1)
compile(s,str(p),"exec");p.write_text(s,encoding="utf-8")

# Use the CDP network collector for every ordinary text turn, independent of composer
# type or authentication state. Keep profile and transport setup unchanged.
shutil.copyfile(Path(__file__).with_name('dom_reader.py'),root/'hitel_dom_reader.py')
p=root/'cdp_driver.py';s=p.read_text(encoding='utf-8')
method=s.index('    async def send_and_stream(')
doc_start=s.index('        '+chr(34)*3,method)
body_start=s.index('        # PR4 belt-and-suspenders:',doc_start)
s=s[:doc_start]+'        '+chr(34)*3+'Send once and collect the completed, correlated network answer.'+chr(34)*3+'\n'+s[body_start:]
start=s.index('        # A1: count existing assistants BEFORE sending (fail-closed baseline).',method)
end=s.index('    async def _fetch_text_for_turn(',start)
s=s[:start]+'''        from .hitel_stream_capture import send_and_read_network
        result = await send_and_read_network(self, text, timeout)
        yield StreamChunk(delta=result["text"])
        yield StreamChunk(delta="", finish_reason="stop")

'''+s[end:]
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')

# An explicit room-bound conversation must not reload the already open chat.
# Keep the pinned driver's URL reconciliation for switching rooms or recovery.
p=root/'api_server.py';s=p.read_text(encoding='utf-8')
s=replace_exact(s,'''                    # Explicit conversation_id from client — navigate to it
                    await self._driver.navigate_conversation(conversation_id)
''','''                    # Reuse the live tab only if it really matches this room.
                    await self._driver.ensure_current_conversation(conversation_id)
                    if not await self._driver._wait_for_composer(timeout=15):
                        raise RuntimeError("Existing conversation composer not ready")
                    self._driver._current_conv_id = conversation_id
''',1)
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')

# Both observed DOM layouts accept /c/ and /uc/ conversation paths. Match
# the exact ChatGPT origin before skipping a reload of a live room.
p=root/'cdp_driver.py';s=p.read_text(encoding='utf-8')
s=replace_exact(s,'if "chatgpt.com" not in (parsed.netloc or "").lower():','if parsed.scheme != "https" or parsed.hostname != "chatgpt.com":',1)
s=replace_exact(s,'parts[i] == "c" and parts[i + 1] == conversation_id','parts[i] in ("c", "uc") and parts[i + 1] == conversation_id',1)
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')

# Some background-to-foreground transitions retain a focused document but CDP
# keyboard insertion still fails to populate its editor. Retry only before any
# send click, with a target-local browser editing command and exact verification.
p=root/'chatgpt_dom.py';s=p.read_text(encoding='utf-8')
a='''            if not await d._verify_composer_text(verify_selector, text):
                if d._breakers:'''
b='''            if not await d._verify_composer_text(verify_selector, text):
                editor_js = '''+json.dumps(_editor_expr)+'''
                command = (
                    "(()=>{const el="+editor_js+";if(!el)return false;"
                    "el.focus();if(document.activeElement!==el)return false;"
                    "if(el.tagName==='TEXTAREA'){el.select();}else{"
                    "const sel=window.getSelection();sel.removeAllRanges();"
                    "const r=document.createRange();r.selectNodeContents(el);sel.addRange(r);}"
                    "return document.execCommand('insertText',false,"+__import__('json').dumps(text)+");})()"
                )
                await d._js_strict(command)
                await asyncio.sleep(.25)
            if not await d._verify_composer_text(verify_selector, text):
                if d._breakers:'''
s=replace_exact(s,a,b,1)
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')

# Read-only diagnostics of the exact production resolver. The previously
# supplied DOM contains both home and thread composers in the same document.
# Record which one the existing code picks, without changing its selection,
# input, submission, or recovery behavior.
_probe_js = r"""(() => {
 const editor = __EDITOR__;
 const send = __SEND__;
 const placement = e => e?.closest('form')?.getAttribute('data-composer-placement') || null;
 const expected = location.pathname==='/' ? 'home' :
   /(?:^|\/)(?:c|uc)\/[^/]+/.test(location.pathname) ? 'thread' : 'unknown';
 const describe = e => {
   if (!e) return null;
   const rect=e.getBoundingClientRect(), f=e.closest('form');
   let hidden=null;
   for(let n=e;n;n=n.parentElement){
     const s=getComputedStyle(n);
     if(n.matches('[hidden],[inert],[aria-hidden=true]')){hidden='attribute';break;}
     if(s.display==='none'||s.visibility==='hidden'||s.visibility==='collapse'||s.opacity==='0'){hidden='style';break;}
   }
   const inViewport=rect.width>0&&rect.height>0&&rect.right>0&&rect.bottom>0&&rect.left<innerWidth&&rect.top<innerHeight;
   const x=Math.max(0,Math.min(innerWidth-1,rect.left+rect.width/2));
   const y=Math.max(0,Math.min(innerHeight-1,rect.top+rect.height/2));
   const hit=inViewport?document.elementFromPoint(x,y):null;
   return {tag:e.tagName,id:e.id||null,placement:placement(e),form:!!f,
     role:e.getAttribute('role'),type:e.getAttribute('type'),testid:e.getAttribute('data-testid'),
     markdown:e.hasAttribute('data-composer-markdown'),prosemirror:e.classList.contains('ProseMirror'),
     editable:e.isContentEditable,disabled:!!e.disabled,aria_disabled:e.getAttribute('aria-disabled'),
     aria_label:e.getAttribute('aria-label')?.slice(0,80)||null,
     hidden,rects:e.getClientRects().length,width:Math.round(rect.width),height:Math.round(rect.height),
     in_viewport:inViewport,hit:!!hit&&(hit===e||e.contains(hit)),
     active:document.activeElement===e,contains_focus:e.contains(document.activeElement),
     text_chars:(e.tagName==='TEXTAREA'?e.value:e.innerText||'').length,
     text_content_chars:(e.textContent||'').length,child_nodes:e.childNodes.length};
 };
 const candidates=Array.from(document.querySelectorAll('[data-composer-markdown],#prompt-textarea,div.ProseMirror,textarea,[contenteditable=true][role=textbox]'));
 const forms=Array.from(document.querySelectorAll('form[data-chatgpt-composer],form[data-composer-placement]'));
 const form=editor?.closest('form');
 const buttons=Array.from(document.querySelectorAll('form button[type=submit],button[data-testid=send-button],button[aria-label="보내기"],button[data-composer-voice-start],button[data-testid=stop-button]'));
 return {expected_placement:expected,selected_placement:placement(editor),
   placement_match:expected==='unknown'||!placement(editor)?null:placement(editor)===expected,
   document_focus:document.hasFocus(),visibility:document.visibilityState,
   editor_candidate_count:candidates.length,form_count:forms.length,
   forms:forms.slice(0,12).map(f=>({placement:placement(f),editor_count:candidates.filter(e=>e.closest('form')===f).length,hidden:describe(f).hidden,in_viewport:describe(f).in_viewport})),
   selected_editor:describe(editor),selected_send:describe(send),
   active_editor:candidates.includes(document.activeElement)?describe(document.activeElement):null,
   send_same_form:!!send&&!!form&&send.closest('form')===form,
   editor_candidates:candidates.slice(0,12).map(describe),
   send_candidates:buttons.slice(0,16).map(describe)};
})()""".replace("__EDITOR__", _editor_expr).replace("__SEND__", _send_expr)
p=root/'chatgpt_dom.py';s=p.read_text(encoding='utf-8')
anchor='    async def type_message(self, text: str) -> None:'
helper='''    async def _hitel_composer_probe(self, stage, expected_chars=None):
        try:
            snapshot = await self._driver._js_strict('''+repr(_probe_js)+''', timeout=3)
            logger.info("HITEL_COMPOSER_PROBE stage=%s target=%s expected_chars=%s %s",
                        stage, getattr(self._driver, "_target_id", None), expected_chars,
                        __import__("json").dumps(snapshot, ensure_ascii=False, separators=(",", ":")))
        except Exception as exc:
            logger.warning("HITEL_COMPOSER_PROBE stage=%s capture_failed=%s", stage, type(exc).__name__)

'''
s=replace_exact(s,anchor,helper+anchor,1)
s=replace_exact(s,'            await asyncio.sleep(0.5)\n        return False\n',
    '            await asyncio.sleep(0.5)\n        await self._hitel_composer_probe("composer_wait_timeout")\n        return False\n',1)
s=replace_exact(s,'        focused_target = focus_result  # \'composer\' or \'fallback\'',
    '        await self._hitel_composer_probe("after_focus", len(text))\n        focused_target = focus_result  # \'composer\' or \'fallback\'',1)
s=replace_exact(s,'        # Focus the composer. Try the ProseMirror textbox first, then the',
    '        await self._hitel_composer_probe("before_input", len(text))\n        # Focus the composer. Try the ProseMirror textbox first, then the',1)
s=replace_exact(s,'        if not await d._verify_composer_text(verify_selector, text):\n            logger.warning(',
    '        if not await d._verify_composer_text(verify_selector, text):\n            await self._hitel_composer_probe("first_input_mismatch", len(text))\n            logger.warning(',1)
s=replace_exact(s,'                    f"Composer text verification failed after retry; expected {text[:60]!r}"',
    '                    "Composer text verification failed after retry"',1)
s=replace_exact(s,'                raise SendReadinessError(\n                    "Composer text verification failed after retry"',
    '                await self._hitel_composer_probe("final_input_mismatch", len(text))\n                raise SendReadinessError(\n                    "Composer text verification failed after retry"',1)
s=replace_exact(s,'        logger.info("Typed: %s", text[:80])',
    '        await self._hitel_composer_probe("input_verified", len(text))\n        logger.info("Typed: %s chars", len(text))',1)
s=replace_exact(s,'        deadline = time.monotonic() + SEND_BUTTON_POLL_MAX_WAIT_S',
    '        await self._hitel_composer_probe("before_button_lookup")\n        deadline = time.monotonic() + SEND_BUTTON_POLL_MAX_WAIT_S',1)
s=replace_exact(s,'        if result != "sent":\n            await d._capture_selector_diagnostic',
    '        if result != "sent":\n            await self._hitel_composer_probe("button_lookup_failed")\n            await d._capture_selector_diagnostic',1)
s=replace_exact(s,'        logger.info("Message sent")',
    '        await self._hitel_composer_probe("after_button_click")\n        logger.info("Message sent")',1)
compile(s,str(p),'exec');p.write_text(s,encoding='utf-8')
