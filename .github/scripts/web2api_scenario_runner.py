"""Run a finite set of ordinary browser acceptance scenarios. No private replay.
Separate cases use independent browser contexts; turns within a case reuse it.
Stop on access denial or rate-limit signals, never retry automatically.
"""
import asyncio
import base64
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
from chatgpt_web2api.chatgpt_dom import ChatGPTDom
from chatgpt_web2api.hitel_stream_capture import FinalText,SSE,NDJSONFinal,StreamError
import web2api_guest_artifact_probe as artifacts

ROOT=Path("scenario-evidence")
ROOT.mkdir(exist_ok=True)
CONFIG=Path("web2api/tests/scenarios.json")
BLOCKED={"ACCESS_NOT_AVAILABLE","SIGNIN_REQUIRED","RATE_LIMITED","ACCESS_DENIED"}

def check_answer(text,turn):
    if turn["match"]=="exact": return text.strip()==turn["expected"]
    if turn["match"]=="json":
        try: return json.loads(text)==turn["expected"]
        except ValueError: return False
    raise ValueError("UNKNOWN_MATCH")

async def text_case(browser,case):
    page=await browser.new_page(locale="en-US")
    cdp=await page.context.new_cdp_session(page)
    class Driver:
        _breakers=None
        async def _js(self,expr,**kw):return await page.evaluate(expr)
        async def _js_strict(self,expr,**kw):return await page.evaluate(expr)
        async def _cdp(self,method,params,**kw):return await cdp.send(method,params)
        async def _capture_selector_diagnostic(self,name):pass
        def __getattr__(self,name):return getattr(self.dom,name)
    d=Driver();d.dom=ChatGPTDom(d)
    armed=False
    requests={}
    tasks=set()
    current=[]
    async def decode(p):
        item=requests.get(p.get("requestId"))
        if item is None:return
        start=time.monotonic()
        try:
            if item["http"]!=200:return
            r=await cdp.send("Network.getResponseBody",{"requestId":p["requestId"]})
            body=base64.b64decode(r["body"]) if r.get("base64Encoded") else r["body"].encode()
            if len(body)>4_000_000:raise ValueError("RESPONSE_TOO_LARGE")
            if "ndjson" in item["mime"]:
                parser=NDJSONFinal()
                parser.feed(body);parser.finish()
                item["events"]=parser.events
                item["terminal"]=parser.terminal
                item["end"]=parser.done
                item["assistant_start"]=bool(parser.started or parser.started_without_id)
                # Only public content record shape, never raw payloads or hidden text.
                rows=[json.loads(x) for x in body.splitlines() if x.strip()]
                item["content_revisions"]=[{"revision":x.get("revision"),"base_revision":x.get("baseRevision"),
                    "mode":x.get("mode") if x.get("mode") in ("append","replace","snapshot","full") else "other",
                    "status":x.get("status") if x.get("status") in ("streaming","complete") else "other",
                    "markdown_length":len(x.get("markdown","")) if isinstance(x.get("markdown"),str) else None}
                    for x in rows if x.get("type")=="content"]
            else:
                parser=FinalText();SSE(parser).feed(body)
                item["events"]=parser.events
            item["result"]=parser.result()
        except Exception as e:
            item["error"]=str(e) if isinstance(e,StreamError) else type(e).__name__
        finally:
            item["decoded"]=True
            item["decode_ms"]=round((time.monotonic()-start)*1000)
    def response(p):
        if not armed:return
        r=p.get("response",{});u=urlsplit(r.get("url",""));mime=r.get("mimeType","").lower()
        if u.hostname!="chatgpt.com" or "conversation" not in u.path:return
        if r.get("status") in (401,403,429):
            current.append({"http":r["status"],"blocked":True});return
        if not any(x in mime for x in ("ndjson","event-stream")):return
        item={"http":r.get("status"),"mime":mime,"decoded":False}
        requests[p["requestId"]]=item;current.append(item)
    def finished(p):
        if p.get("requestId") not in requests:return
        task=asyncio.create_task(decode(p));tasks.add(task);task.add_done_callback(tasks.discard)
    cdp.on("Network.responseReceived",response);cdp.on("Network.loadingFinished",finished)
    await cdp.send("Network.enable")
    report={"id":case["id"],"type":"text","verified":False,"turns":[]}
    previous_cid=None;previous_mid=None
    try:
        nav=await page.goto("https://chatgpt.com/",wait_until="domcontentloaded",timeout=45000)
        if not nav or nav.status>=400:
            report["reason"]="ACCESS_NOT_AVAILABLE";return report
        for turn in case["turns"]:
            record={"expected":turn["expected"],"verified":False}
            report["turns"].append(record)
            if not await d.dom._wait_for_composer(timeout=30):
                report["reason"]="COMPOSER_NOT_READY";return report
            await d.dom.type_message(turn["prompt"])
            current.clear();armed=True
            start=time.monotonic()
            await d.dom.click_send()
            record["sent"]=True
            deadline=start+120
            while time.monotonic()<deadline:
                if any(x.get("blocked") for x in current):
                    report["reason"]="RATE_LIMITED" if any(x.get("http")==429 for x in current) else "ACCESS_DENIED";return report
                if await page.get_by_role("dialog").filter(has_text="Log in").count():
                    report["reason"]="SIGNIN_REQUIRED";return report
                completed=[x for x in current if x.get("decoded")]
                if completed:
                    record["network"]=[{k:v for k,v in x.items() if k!="result"} for x in completed]
                    answers=[x["result"] for x in completed if x.get("result")]
                    if len(answers)!=1:
                        report["reason"]="NETWORK_FINAL_NOT_VERIFIED";return report
                    a=answers[0]
                    record["latency_ms"]=round((time.monotonic()-start)*1000)
                    record["answer_matches"]=check_answer(a["text"],turn)
                    record["same_conversation"]=previous_cid is None or a["conversation_id"]==previous_cid
                    record["new_message"]=a["message_id"]!=previous_mid
                    record["verified"]=record["answer_matches"] and record["same_conversation"] and record["new_message"]
                    if not record["verified"]:
                        report["reason"]="ANSWER_OR_IDENTITY_MISMATCH";return report
                    previous_cid=a["conversation_id"];previous_mid=a["message_id"]
                    break
                await asyncio.sleep(.25)
            else:
                report["reason"]="NETWORK_TIMEOUT";return report
            armed=False
        report["verified"]=True
        return report
    except Exception as e:
        report["reason"]=type(e).__name__;return report
    finally:
        armed=False
        if tasks:await asyncio.wait(tuple(tasks),timeout=5)
        await page.context.close()

async def main():
    cases=json.loads(CONFIG.read_text())["cases"]
    artifacts.ROOT=ROOT
    results=[]
    blocked=None
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=os.environ["HITEL_TEST_CHROME"],headless=False)
        try:
            for case in cases:
                if blocked:
                    r={"id":case["id"],"verified":False,"reason":"SKIPPED_AFTER_"+blocked}
                elif case["type"]=="text":
                    r=await text_case(browser,case)
                else:
                    artifacts.CASES[case["type"]]=case["prompt"]
                    r=await artifacts.probe(browser,case["type"])
                    r["id"]=case["id"]
                    if any(x.get("status")==429 for x in r.get("network",[])):
                        r["reason"]="RATE_LIMITED"
                if r.get("reason") in BLOCKED:blocked=r["reason"]
                results.append(r)
                print("SCENARIO_RESULT",json.dumps(r,ensure_ascii=False),flush=True)
                (ROOT/"report.json").write_text(json.dumps(results,indent=2,ensure_ascii=False))
                await asyncio.sleep(2)
        finally:await browser.close()
    passed=sum(r["verified"] for r in results)
    print("SCENARIO_SUMMARY",json.dumps({"passed":passed,"total":len(cases),"authenticated":False,"fly_deployed":False}),flush=True)
    if passed!=len(cases):raise SystemExit("SCENARIO_VALIDATION_FAILED")
if __name__=="__main__":asyncio.run(main())
