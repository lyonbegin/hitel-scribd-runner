"""Opt-in live public-page smoke test. No saved credentials, no challenge bypass.
A pass proves the installed DOM helper can send and observe a guest reply,
not the authenticated Web2API HTTP/streaming path.
"""
import asyncio
import json
import os
import secrets
import time
from pathlib import Path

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
            before = await page.locator('[data-message-author-role="assistant"],[data-conversation-role="assistant"]').count()
            await d.dom.type_message(prompt)
            print("LIVE_INPUT_VERIFIED", flush=True)
            await d.dom.click_send()
            print("LIVE_SEND_DISPATCHED", flush=True)
            # Stop normally if the public site requests sign-in or denies access.
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if await page.get_by_role("dialog").filter(has_text="Log in").count():
                    raise RuntimeError("LIVE_SIGNIN_REQUIRED")
                nodes = page.locator('[data-message-author-role="assistant"],[data-conversation-role="assistant"]')
                if await nodes.count() > before:
                    reply = (await nodes.last.inner_text()).strip()
                    stop = page.locator('button[data-testid="stop-button"],button[aria-label*="Stop generating" i]')
                    if reply == nonce and not await stop.count():
                        await asyncio.sleep(2)
                        if (await nodes.last.inner_text()).strip() == nonce and not await stop.count():
                            print(json.dumps({"live_guest_dom_verified":True,"authenticated_web2api_verified":False,"fly_deployed":False}), flush=True)
                            return
                await asyncio.sleep(1)
            raise RuntimeError("LIVE_ASSISTANT_REPLY_NOT_VERIFIED")
        finally:
            await diagnostics()
            await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
