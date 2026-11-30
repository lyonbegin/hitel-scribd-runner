"""One normal public UI request per artifact. No credentials, no private replay.
A pass requires an actual browser download and validation of its bytes.
"""
import asyncio
import json
import os
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from playwright.async_api import async_playwright
from PIL import Image
from chatgpt_web2api.chatgpt_dom import ChatGPTDom

ROOT=Path("guest-artifact-evidence")
ROOT.mkdir(exist_ok=True)
CASES={
    "xlsx": "Create an actual downloadable Excel .xlsx workbook named hitel-test.xlsx with one sheet and cell A1 containing HITEL_TEST and B1 containing the number 42. Return the file, not instructions or code.",
    "image": "Generate an actual image: a solid blue circle centered on a plain white background, square composition. Return the generated image, not SVG code or instructions."
}

def validate(kind, path):
    if kind=="xlsx":
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            assert {"[Content_Types].xml","xl/workbook.xml","xl/worksheets/sheet1.xml"} <= set(z.namelist())
            ns={"s":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            sheet=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            cells={c.attrib.get("r"):c for c in sheet.findall(".//s:c",ns)}
            a,b=cells["A1"],cells["B1"]
            v=a.findtext("s:v",namespaces=ns)
            if a.attrib.get("t")=="s":
                table=ET.fromstring(z.read("xl/sharedStrings.xml"))
                v="".join(table.findall("s:si",ns)[int(v)].itertext())
            elif a.attrib.get("t")=="inlineStr":
                v="".join(t.text or "" for t in a.findall(".//s:t",ns))
            assert v=="HITEL_TEST" and float(b.findtext("s:v",namespaces=ns))==42
        return {"type":"xlsx","cells_verified":True}
    with Image.open(path) as im:
        im.verify()
    with Image.open(path) as im:
        assert im.format in ("PNG","JPEG","WEBP")
        assert min(im.size)>=256 and im.width==im.height
        return {"type":im.format,"width":im.width,"height":im.height}

async def probe(browser,kind):
    page=await browser.new_page(locale="en-US",accept_downloads=True)
    cdp=await page.context.new_cdp_session(page)
    class Driver:
        _breakers=None
        async def _js(self,expr,**kw):return await page.evaluate(expr)
        async def _js_strict(self,expr,**kw):return await page.evaluate(expr)
        async def _cdp(self,method,params,**kw):return await cdp.send(method,params)
        async def _capture_selector_diagnostic(self,name):print("DIAGNOSTIC",name,flush=True)
        def __getattr__(self,name):return getattr(self.dom,name)
    d=Driver();d.dom=ChatGPTDom(d)
    downloads=[]
    page.on("download",lambda item:downloads.append(item))
    report={"case":kind,"verified":False}
    try:
        r=await page.goto("https://chatgpt.com/",wait_until="domcontentloaded",timeout=45000)
        report["http"]=r.status if r else None
        if not r or r.status>=400:
            report["reason"]="ACCESS_NOT_AVAILABLE";return report
        if not await d.dom._wait_for_composer(timeout=30):
            report["reason"]="COMPOSER_NOT_READY";return report
        await d.dom.type_message(CASES[kind])
        await d.dom.click_send()
        print("ARTIFACT_REQUEST_SENT",kind,flush=True)
        deadline=time.monotonic()+150
        attempted=False
        while time.monotonic()<deadline:
            if await page.get_by_role("dialog").filter(has_text="Log in").count():
                report["reason"]="SIGNIN_REQUIRED";return report
            if downloads:
                item=downloads[0]
                path=ROOT/(kind+(".xlsx" if kind=="xlsx" else ".image"))
                await item.save_as(str(path))
                report.update(validate(kind,path))
                report["bytes"]=path.stat().st_size
                report["verified"]=True
                return report
            if not attempted:
                # Only explicitly presented file download controls, never
                # guessed endpoints, icons, arbitrary page images or user data.
                if kind=="xlsx":
                    links=page.get_by_role("link",name="hitel-test.xlsx",exact=False).filter(visible=True)
                else:
                    links=page.get_by_role("button",name="Download image",exact=True).filter(visible=True)
                if await links.count()==1:
                    attempted=True
                    await links.first.click(timeout=5000)
            await asyncio.sleep(2)
        report["reason"]="NO_VERIFIED_DOWNLOAD"
        return report
    except Exception as exc:
        report["reason"]=type(exc).__name__
        return report
    finally:
        await page.close()

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.environ["HITEL_TEST_CHROME"],headless=False)
        try:
            results=[]
            for kind in CASES:
                r=await probe(browser,kind)
                results.append(r)
                print("ARTIFACT_RESULT",json.dumps(r),flush=True)
            (ROOT/"report.json").write_text(json.dumps(results,indent=2))
            if not all(r["verified"] for r in results):
                raise SystemExit("ARTIFACT_RETURN_NOT_VERIFIED")
        finally:await browser.close()
if __name__=="__main__":asyncio.run(main())
