"""Opt-in live public-page smoke test. No saved credentials, no challenge bypass.
A pass proves the installed DOM helper can send and observe a guest reply,
not the authenticated Web2API HTTP/streaming path.
"""
import asyncio
import json
import os
import secrets
import time
from urllib.parse import urlsplit
import re

async def main():
    from playwright.async_api import async_playwright
    from chatgpt_web2api.chatgpt_dom import ChatGPTDom
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("HITEL_TEST_CHROME", "/usr/bin/chromium"), headless=False,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        print("DISPLAY", os.environ.get("DISPLAY"), "HEADLESS", False, flush=True)
        page = await browser.new_page(locale="en-US")
        session = await page.context.new_cdp_session(page)
        class Driver:
            _breakers = None
            async def _js(self, expr, **kw):
                return await page.evaluate(expr)
            async def _js_strict(self, expr, **kw):
                return await page.evaluate(expr)
            async def _cdp(self, method, params, **kw):
                return await session.send(method, params)
            async def _capture_selector_diagnostic(self, name):
                print("DIAGNOSTIC", name, flush=True)
            def __getattr__(self, name):
                return getattr(self.dom, name)
        d = Driver()
        d.dom = ChatGPTDom(d)
        # Observe only the browser's normal requests. No replay, headers,
        # cookies, private request payloads, or raw response content in logs.
        from chatgpt_web2api.hitel_stream_capture import FinalText, SSE, NDJSONFinal
        observed = {}
        tasks = set()
        armed = False
        def record_response(params):
            if not armed:
                return
            resp = params.get("response", {})
            url = urlsplit(resp.get("url", ""))
            kind = params.get("type")
            if url.hostname != "chatgpt.com" or kind not in ("Document", "Fetch", "XHR", "EventSource"):
                return
            if len(observed) >= 80:
                return
            rid = params["requestId"]
            path = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}", ":id", url.path)
            observed[rid] = {"path": path, "kind": kind, "status": resp.get("status"),
                             "mime": resp.get("mimeType", ""), "finished": False}
            print("NETWORK_RESPONSE", json.dumps(observed[rid]), flush=True)
        async def completed(params):
            rid = params.get("requestId")
            item = observed.get(rid)
            if not item:
                return
            item["finished"] = True
            mime = item["mime"].lower()
            if item["status"] == 200 and "conversation" in item["path"] and ("ndjson" in mime or "event-stream" in mime):
                try:
                    response = await session.send("Network.getResponseBody", {"requestId": rid})
                    import base64
                    raw = response.get("body", "")
                    data = base64.b64decode(raw) if response.get("base64Encoded") else raw.encode()
                    if len(data) <= 4_000_000:
                        if "event-stream" in mime:
                            parser = FinalText()
                            SSE(parser).feed(data)
                            result = parser.result()
                            item["sse_events"] = parser.events
                            item["final_verified"] = bool(result and result["text"].strip() == nonce)
                        elif "ndjson" in mime:
                            # Frame each JSON line independently. Log schema only;
                            # never log response contents or hidden model output.
                            rows = [json.loads(line) for line in data.splitlines() if line.strip()]
                            item["ndjson_lines"] = len(rows)
                            item["ndjson_object_lines"] = sum(isinstance(row, dict) for row in rows)
                            item["ndjson_shapes"] = sorted({type(row).__name__ for row in rows})
                            allowed = {"message","messages","conversation_id","type","status","content","error","data","result","response","choices","done","event","op","path","value","role","author","channel","end_turn"}
                            item["schema_keys"] = sorted({k for row in rows if isinstance(row, dict) for k in row if k in allowed})
                            decoder = NDJSONFinal()
                            decoder.feed(data)
                            decoder.finish()
                            item["revision_modes"] = sorted(decoder.modes)
                            item["terminal_observed"] = decoder.terminal
                            item["end_observed"] = decoder.done
                            item["assistant_start_observed"] = bool(decoder.started or decoder.started_without_id)
                            item["completed_content_count"] = sum(m["status"] == "complete" for m in decoder.messages.values())
                            result = decoder.result()
                            item["final_verified"] = bool(result and result["text"].strip() == nonce)
                            print("LIVE_NETWORK_FINAL_VERIFIED", item["final_verified"], flush=True)
                except Exception as exc:
                    item["body_check"] = type(exc).__name__
            print("NETWORK_FINISHED", json.dumps(item), flush=True)
        def finished(params):
            task = asyncio.create_task(completed(params))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        session.on("Network.responseReceived", record_response)
        session.on("Network.loadingFinished", finished)
        await session.send("Network.enable")
        async def diagnostics():
            try:
                info = await page.evaluate("""() => ({
                    path: location.pathname,
                    title: document.title,
                    fields: Array.from(document.querySelectorAll('textarea,[contenteditable=true]')).slice(0,20).map(e=>({
                      tag:e.tagName,id:e.id,role:e.getAttribute('role'),name:e.getAttribute('name'),
                      visible:!!(e.offsetWidth&&e.offsetHeight)
                    })),
                    assistant_count:document.querySelectorAll('[data-message-author-role="assistant"],[data-conversation-role="assistant"]').length,
                    button_count:document.querySelectorAll('button').length
                })""")
                print("PAGE_DIAGNOSTIC", json.dumps(info), flush=True)
                await page.screenshot(path="/tmp/live-chatgpt-page.png")
            except Exception as exc:
                print("DIAGNOSTIC_ERROR", type(exc).__name__, flush=True)
        try:
            for url in ("https://chatgpt.com/",):
                response = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                print("NAVIGATION", url, response.status if response else None, flush=True)
                if response and response.status >= 400:
                    raise RuntimeError("LIVE_HTTP_BLOCKED_" + str(response.status))
                if not await d.dom._wait_for_composer(timeout=30):
                    raise RuntimeError("LIVE_COMPOSER_NOT_READY_OR_SIGNIN_REQUIRED")
                print("LIVE_COMPOSER_READY", url, flush=True)
            nonce = "WEB2API-" + secrets.token_hex(5).upper()
            prompt = "Reply with exactly this string and nothing else: " + nonce
            await d.dom.type_message(prompt)
            print("LIVE_INPUT_VERIFIED", flush=True)
            armed = True
            await d.dom.click_send()
            print("LIVE_SEND_DISPATCHED", flush=True)
            # Stop normally if the public site requests sign-in or denies access.
            reported_visible = False
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if await page.get_by_role("dialog").filter(has_text="Log in").count():
                    raise RuntimeError("LIVE_SIGNIN_REQUIRED")
                # Current logged-in markup uses an h4 role marker, not the body.
                # Guest markup can differ. Look only at actual rendered text outside
                # input forms and exclude user-message nodes. This is supporting
                # evidence, not on its own proof that generation finished.
                visible = await page.evaluate("""(nonce) => {
                    const seen = [];
                    for (const e of document.querySelectorAll('main p, main div, main span, article p, article div, article span')) {
                        if (!e.getClientRects().length || !e.offsetWidth || !e.offsetHeight ||
                            e.closest('form,textarea,[contenteditable=true],[hidden],[inert],[aria-hidden=true],[data-message-author-role=user],[data-conversation-role=user]')) continue;
                        if ((e.innerText || '').trim() !== nonce ||
                            Array.from(e.children).some(c => (c.innerText || '').trim() === nonce)) continue;
                        const unit = e.closest('[data-chatgpt-search-message-ids],[data-message-author-role=assistant]');
                        const turn = e.closest('[data-talvt-turn-state]');
                        seen.push({tag:e.tagName,role:e.getAttribute('role'),in_assistant_unit:!!(unit && (unit.matches('[data-message-author-role=assistant]') || unit.querySelector('[data-conversation-role=assistant]'))),complete:!!(turn && turn.getAttribute('data-talvt-turn-state')==='complete')});
                        if (seen.length >= 8) break;
                    }
                    return seen;
                }""", nonce)
                if visible and not reported_visible:
                    print("LIVE_VISIBLE_EXPECTED_TEXT", json.dumps(visible), flush=True)
                    reported_visible = True
                if any(v.get("final_verified") is True for v in observed.values()):
                    print(json.dumps({"live_guest_reply_verified": True, "network_final_verified": True, "authenticated_web2api_verified": False, "fly_deployed": False}), flush=True)
                    return
                await asyncio.sleep(1)
            print("NETWORK_SUMMARY", json.dumps(list(observed.values())), flush=True)
            raise RuntimeError("LIVE_ASSISTANT_REPLY_NOT_VERIFIED")
        finally:
            await diagnostics()
            await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
