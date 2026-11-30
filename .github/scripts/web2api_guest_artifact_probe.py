"""One normal public UI request per artifact. No credentials, no private replay.
A pass requires an actual browser download and validation of its bytes.
"""
import asyncio
import base64
import re
from urllib.parse import urlsplit
from collections import Counter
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


# Schema-only diagnostics. Do not retain raw payloads, hidden reasoning,
# authentication material, request bodies, URL query strings or signed URLs.
SAFE_KEY=re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
SENSITIVE=re.compile(r"auth|token|secret|cookie|credential|signature|reasoning|chain.of.thought|thinking|session|sentinel",re.I)
SEMANTIC={"type","status","role","channel","content_type","mime_type","format","kind","event","op","state"}
ENUM=re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$")
ARTIFACT=re.compile(r"file|artifact|attachment|image|download|asset|mime|url|pointer|sandbox",re.I)

def describe_records(data,mime):
    if "ndjson" in mime:
        rows=[json.loads(line) for line in data.splitlines() if line.strip()]
    elif "event-stream" in mime:
        rows=[]
        for line in data.splitlines():
            if line.startswith(b"data:"):
                body=line[5:].strip()
                if body and body!=b"[DONE]":
                    try: rows.append(json.loads(body))
                    except ValueError: pass
    else:
        rows=[json.loads(data)]
    paths=Counter()
    events=Counter()
    artifact_paths=set()
    markers=Counter()
    def walk(value,path="$",depth=0):
        if depth>12 or len(paths)>300:
            return
        if isinstance(value,dict):
            # Do not inspect explicitly non-user-visible messages.
            if value.get("channel") in ("analysis","commentary") or value.get("is_visually_hidden_from_conversation") is True:
                return
            for k,v in list(value.items())[:100]:
                if not SAFE_KEY.fullmatch(k) or SENSITIVE.search(k):
                    continue
                p=path+"."+k
                paths[p+":"+type(v).__name__]+=1
                if ARTIFACT.search(k):
                    artifact_paths.add(p)
                if k in SEMANTIC and isinstance(v,str) and ENUM.fullmatch(v) and not SENSITIVE.search(v):
                    events[p+"="+v]+=1
                if k in ("done","complete","is_complete","end_turn","finished") and isinstance(v,bool):
                    markers[p+"="+str(v)]+=1
                walk(v,p,depth+1)
        elif isinstance(value,list):
            for v in value[:60]:
                walk(v,path+"[]",depth+1)
    for row in rows[:1000]:
        walk(row)
    return {"records":len(rows),"schema":dict(paths),"event_values":dict(events),"artifact_field_paths":sorted(artifact_paths),"completion_flags":dict(markers)}

class ConversationEvidence:
    def __init__(self,cdp,kind):
        self.cdp=cdp
        self.kind=kind
        self.armed=False
        self.items={}
        self.tasks=set()
    async def start(self):
        self.cdp.on("Network.responseReceived",self.response)
        self.cdp.on("Network.loadingFinished",self.finish)
        await self.cdp.send("Network.enable")
    def response(self,p):
        if not self.armed or len(self.items)>=100:
            return
        r=p.get("response",{})
        u=urlsplit(r.get("url",""))
        mime=r.get("mimeType","").lower()
        if u.scheme!="https":return
        # Only response metadata for natural artifact fetches; exclude static UI,
        # auth, telemetry and security-service traffic. No endpoint probing.
        conversation=u.hostname=="chatgpt.com" and "conversation" in u.path and ("json" in mime or "event-stream" in mime)
        binary=(mime.startswith("image/") and p.get("type") in ("Image","Fetch","XHR") and not mime.endswith("svg+xml")) or "spreadsheet" in mime or mime=="application/octet-stream"
        if not conversation and not binary:return
        # Keep static route segment names only; redact arbitrary identifiers.
        path="/".join(part if part in ("","unauth-mweb","backend-api","backend-anon","f","conversation","updates","files","download","assets","images","image","prepare") else ":segment" for part in u.path.split("/"))
        item={"category":"conversation" if conversation else "binary","route_shape":path,"same_origin":u.hostname=="chatgpt.com","mime":mime,"status":r.get("status"),"finished":False}
        self.items[p["requestId"]]=item
    def finish(self,p):
        rid=p.get("requestId")
        if rid not in self.items:return
        task=asyncio.create_task(self.complete(rid,p))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
    async def complete(self,rid,p):
        item=self.items[rid]
        item["finished"]=True
        item["transfer_bytes"]=p.get("encodedDataLength")
        if item["category"]=="conversation" and item["status"]==200:
            try:
                response=await self.cdp.send("Network.getResponseBody",{"requestId":rid})
                raw=response.get("body","")
                data=base64.b64decode(raw) if response.get("base64Encoded") else raw.encode()
                if len(data)<=4_000_000:
                    item["structure"]=describe_records(data,item["mime"])
                else:item["body_check"]="SIZE_LIMIT"
            except Exception as e:item["body_check"]=type(e).__name__
        print("ARTIFACT_NETWORK",self.kind,json.dumps(item,ensure_ascii=False),flush=True)
    async def snapshot(self):
        if self.tasks:
            await asyncio.wait(tuple(self.tasks),timeout=5)
        return list(self.items.values())

async def visible_capabilities(page):
    # Only user-visible, non-input UI signals. Never dump arbitrary page content.
    return await page.evaluate("""() => {
      const text=(document.body.innerText||'').toLowerCase();
      const signals=['sign in','log in','create an account','not available','cannot generate','can’t generate','unable to generate','cannot create','can’t create','unable to create','download','image generation'];
      const links=Array.from(document.querySelectorAll('a[download],a[href]')).filter(e=>e.getClientRects().length&&(/\\.xlsx(?:$|[?#])/i.test(e.getAttribute('href')||'')||/\\.xlsx$/i.test((e.innerText||'').trim())||e.hasAttribute('download')));
      const images=Array.from(document.images).filter(e=>e.getClientRects().length&&e.naturalWidth>=256&&e.naturalHeight>=256);
      return {signals:signals.filter(s=>text.includes(s)),file_link_candidates:links.length,large_rendered_images:images.map(e=>({width:e.naturalWidth,height:e.naturalHeight})).slice(0,12)};
    }""")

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
    evidence=ConversationEvidence(cdp,kind)
    await evidence.start()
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
        evidence.armed=True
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
        report["ui_indicators"]=await visible_capabilities(page)
        report["reason"]="NO_VERIFIED_DOWNLOAD"
        return report
    except Exception as exc:
        report["reason"]=type(exc).__name__
        return report
    finally:
        report["network"]=await evidence.snapshot()
        (ROOT/(kind+"-network.json")).write_text(json.dumps(report["network"],indent=2,ensure_ascii=False))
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
