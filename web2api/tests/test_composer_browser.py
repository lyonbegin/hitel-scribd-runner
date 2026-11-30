"""Real Chromium, local synthetic fixture only. No credentials or live requests."""
import asyncio
import json

async def main():
    from playwright.async_api import async_playwright
    from chatgpt_web2api.chatgpt_dom import ChatGPTDom

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = await browser.new_page()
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
                print("DIAGNOSTIC", name)
            def __getattr__(self, name):
                return getattr(self.dom, name)

        d = Driver()
        d.dom = ChatGPTDom(d)

        cases = [
            ("legacy", '<textarea id="prompt-textarea"></textarea>'),
            ("prosemirror", '<div id="prompt-textarea" class="ProseMirror" contenteditable="true" role="textbox"></div>'),
            ("no-role", '<div id="prompt-textarea" contenteditable="true"></div>'),
            ("named-textarea", '<textarea name="prompt-textarea"></textarea>'),
            ("hidden-fallback", '<textarea id="prompt-textarea" style="display:none"></textarea><div class="ProseMirror" contenteditable="true"></div>'),
        ]
        for i in range(100):
            name, markup = cases[i % len(cases)]
            await page.set_content('<style>[contenteditable=true]{min-height:24px;min-width:200px}</style><main><form>' + markup +
                '<button type="submit" data-testid="send-button" aria-label="Send">Send</button></form><output></output></main>')
            await page.evaluate("""() => {
              const f = document.querySelector('form');
              f.addEventListener('submit', e => {
                e.preventDefault();
                const fields = Array.from(f.querySelectorAll('textarea,[contenteditable=true]'));
                const field = fields.find(e => e.offsetWidth && e.offsetHeight);
                document.querySelector('output').textContent = field.value ?? field.innerText;
              });
            }""")
            assert await d.dom._has_composer(), (i, name, "not ready")
            prompt = f"fixture-{i}"
            await d.dom.type_message(prompt)
            await d.dom.click_send()
            assert await page.locator("output").text_content() == prompt, (i, name, "send mismatch")
            print(f"PASS {i+1:03d}/100 {name}", flush=True)
        # Original source documents a send button without legacy testid.
        # A named textarea can be ready even before any send button exists.
        await page.set_content('<main><form><textarea name="prompt-textarea"></textarea></form></main>')
        assert await d.dom._has_composer(), "named composer incorrectly depends on send button"
        await d.dom.type_message("without-button")
        assert await page.locator("textarea").input_value() == "without-button"
        await page.evaluate("""() => {
            const f=document.querySelector('form');
            const b=document.createElement('button');
            b.type='submit';b.setAttribute('aria-label','Send message');
            b.textContent='Send';f.append(b);
            f.addEventListener('submit', e=>{e.preventDefault();document.body.dataset.sent=f.querySelector('textarea').value;});
        }""")
        await d.dom.click_send()
        assert await page.locator("body").get_attribute("data-sent") == "without-button"
        print("PASS source-described send button without legacy testid", flush=True)
        for markup in [
            '<textarea id="prompt-textarea" style="display:none"></textarea>',
            '<div class="ProseMirror" contenteditable="true"></div><div class="ProseMirror" contenteditable="true"></div>',
            '<input name="search">',
        ]:
            await page.set_content('<style>[contenteditable=true]{min-height:24px;min-width:200px}</style>' + markup)
            assert not await d.dom._has_composer(), "unsafe candidate accepted"
        await browser.close()
        print(json.dumps({"local_browser_cases":100,"live_chatgpt_verified":False,"fly_deployed":False}))

if __name__ == "__main__":
    asyncio.run(main())
