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
            ("guest-mobile", '<textarea id="mobile-composer-prompt" data-mobile-composer-prompt name="prompt" aria-label="Chat with ChatGPT" placeholder="Ask ChatGPT" required></textarea>'),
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
        # Sanitized structure from the supplied Korean UI. No live user content.
        for variant in ("exact", "renamed", "structural"):
            attrs = {
                "exact": 'class="ProseMirror" data-composer-markdown="" role="textbox" aria-multiline="true"',
                "renamed": 'class="random-v2" role="textbox" aria-multiline="true"',
                "structural": 'class="random-v3"'
            }[variant]
            label = 'aria-label="보내기"' if variant == "exact" else ''
            form = '<form data-chatgpt-composer><fieldset><div contenteditable="true" '+attrs+'></div><button type="button" data-composer-voice-start="true">Voice</button></fieldset></form>'
            await page.set_content('<style>[contenteditable=true]{min-height:30px;min-width:200px}</style><main><div style="display:none">'+form+'</div><div style="opacity:0">'+form+'</div>'+form+'<form><button type="submit" aria-label="Send">Unrelated</button></form></main>')
            await page.evaluate("""(label) => {
                const f = Array.from(document.forms).find(f => f.querySelector('[contenteditable]')?.offsetHeight && !f.closest('[style*="opacity:0"]'));
                const e = f.querySelector('[contenteditable]');
                e.addEventListener('input', () => {
                    const b=f.querySelector('button');
                    b.removeAttribute('data-composer-voice-start');
                    b.type='submit';
                    if(label) b.setAttribute('aria-label','보내기');
                    b.textContent='Submit';
                });
                f.addEventListener('submit',ev=>{ev.preventDefault();document.body.dataset.sent=e.innerText});
            }""", bool(label))
            assert await d.dom._has_composer(), variant
            await d.dom.type_message("실제 구조 확인")
            await d.dom.click_send()
            assert await page.locator("body").get_attribute("data-sent") == "실제 구조 확인", variant
            print("PASS Korean UI structure", variant, flush=True)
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
