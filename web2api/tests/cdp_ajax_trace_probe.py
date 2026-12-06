"""Passive CDP AJAX trace of actual public test turns; metadata only."""
import json
import os
import time
import uuid
import urllib.error
import asyncio
import re
from urllib.parse import urlsplit, parse_qsl
from runtime.worker import call, LOCAL, UPSTREAM

PREFIX="/integrations/v1/public"

def emit(event,**fields):
    print(json.dumps({"event":event,**fields},ensure_ascii=False),flush=True)

def probe(base,path):
    try:
        obj=call(base,path,timeout=3)
        if not isinstance(obj,dict):
            return {"unavailable":"invalid_response"}
        keys=("status","chrome_running","cdp_connected","driver_connected","composer_ready","open_breakers","worker_heartbeat_recent","initialization_state","request_ready","request_admission_ready")
        return {"http":200,**{k:obj[k] for k in keys if k in obj}}
    except urllib.error.HTTPError as e:
        return {"http":e.code}
    except Exception as e:
        return {"unavailable":type(e).__name__}

async def startup_pages():
    """Read structural diagnostics only; never navigate or submit a question."""
    import websockets
    targets=call("http://127.0.0.1:9222","/json/list",timeout=3)
    for target in targets:
        if target.get("type")!="page" or not target.get("url","").startswith("https://chatgpt.com/"):
            continue
        async with websockets.connect(target["webSocketDebuggerUrl"],max_size=1000000) as ws:
            expr="""JSON.stringify({ready:document.readyState,visibility:document.visibilityState,
              focused:document.hasFocus(),title:document.title.slice(0,120),
              main:document.querySelectorAll('main').length,
              editors:document.querySelectorAll('textarea,[contenteditable=true]').length,
              body_chars:document.body?.innerText?.length||0,
              body_elements:Array.from(document.body?.children||[]).map(e=>({tag:e.tagName,id:e.id})),
              scripts:Array.from(document.scripts).map(e=>({external:!!e.src,type:e.type,chars:e.textContent.length})),
              resources:performance.getEntriesByType('resource').map(e=>({type:e.initiatorType,
                host:new URL(e.name,location.href).hostname,status:e.responseStatus,size:e.decodedBodySize}))})"""
            await ws.send(json.dumps({"id":1,"method":"Runtime.evaluate","params":{"expression":expr,"returnByValue":True}}))
            while True:
                msg=json.loads(await asyncio.wait_for(ws.recv(),5))
                if msg.get("id")==1:
                    emit("STARTUP_PAGE",structure=json.loads(msg.get("result",{}).get("result",{}).get("value","{}")))
                    break

def main():
    task=os.environ["HITEL_TASK_ID"]
    begin=time.monotonic()
    deadline=begin+120
    listener_observed=False
    transport_observed=False
    while time.monotonic()<deadline:
        a=probe(LOCAL,"/health")
        b=probe(UPSTREAM,"/health")
        c=probe("http://127.0.0.1:9222","/json/version")
        w=probe(LOCAL,PREFIX+"/isolated/tasks/"+task+"/status")
        emit("NATIVE_HEALTH",elapsed=round(time.monotonic()-begin,1),api=a,adapter=b,cdp=c,worker=w)
        if not listener_observed and a.get("http")==200 and b.get("http")==200 and c.get("http")==200:
            listener_observed=True
            emit("NATIVE_LISTENERS_READY",browser_initialization=b.get("initialization_state"),request_ready=b.get("request_ready"))
        if listener_observed and not transport_observed and b.get("driver_connected") is True:
            transport_observed=True
            emit("NATIVE_CDP_DRIVER_CONNECTED",browser_initialization=b.get("initialization_state"))
        if b.get("initialization_state")=="failed":
            break
        if (a.get("http")==200 and c.get("http")==200 and b.get("http")==200
            and b.get("request_admission_ready") is True
            and b.get("chrome_running") is True and b.get("driver_connected") is True
            and b.get("composer_ready") is True and b.get("open_breakers")==[]
            and w.get("worker_heartbeat_recent") is True):
            break
        time.sleep(2)
    else:
        b=probe(UPSTREAM,"/health")
    if not listener_observed:
        raise SystemExit("NATIVE_LISTENERS_NOT_READY")
    if b.get("request_admission_ready") is not True or w.get("worker_heartbeat_recent") is not True:
        try:
            asyncio.run(asyncio.wait_for(startup_pages(),15))
        except Exception as exc:
            emit("STARTUP_PAGE_ERROR",error=type(exc).__name__)
        emit("NATIVE_STARTUP_ONLY",listener_verified=True,driver_connected=transport_observed,
             browser_initialization=b.get("initialization_state"),request_ready=False,
             actual_question_submitted=False)
        raise SystemExit("NATIVE_REQUEST_NOT_READY")
    emit("NATIVE_RUNTIME_READY",fresh_profile=True,request_admission_ready=True,browser_ready=b.get("request_ready") is True)
    asyncio.run(trace_turns(task))

def endpoint(url):
    u=urlsplit(url)
    # Exclude query, fragment, credentials and opaque resource identifiers.
    path=re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}|[A-Za-z0-9_-]{48,}",":id",u.path)
    return {"host":u.hostname,"path":path}

async def trace_turns(task):
    import websockets
    root=PREFIX+"/isolated/tasks/"+task
    async def api(path,body=None):
        return await asyncio.to_thread(call,LOCAL,path,body,15)
    room=await api(root+"/rooms",{"room_name":"native-ajax-trace"})
    rid=room["room_id"]
    end=time.monotonic()+90
    while time.monotonic()<end:
        room=await api(root+"/rooms/"+rid)
        if room["runtime_state"]=="ready" and room["target_id"]:break
        await asyncio.sleep(.2)
    else:raise RuntimeError("TRACE_ROOM_NOT_READY")
    target=next(t for t in call("http://127.0.0.1:9222","/json/list") if t["id"]==room["target_id"])
    emit("TRACE_TARGET",target_id=target["id"],room_id=rid)
    def summarize_send_request(req,prompt):
        headers=req.get("headers") or {}
        safe={k.lower():v for k,v in headers.items() if k.lower() in ("content-type","accept")}
        raw=req.get("postData")
        schema=[]; prompt_paths=[]; form_fields=[]
        def walk(value,path="$",depth=0):
            if depth>8 or len(schema)>150:return
            if isinstance(value,dict):
                schema.append({"path":path,"type":"object"})
                for k,v in value.items():
                    if re.search(r"(?i)token|cookie|authorization|secret|signature|credential|password|proof",k):
                        continue
                    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,79}",k):continue
                    walk(v,path+"."+k,depth+1)
            elif isinstance(value,list):
                schema.append({"path":path,"type":"array","count":len(value)})
                for i,v in enumerate(value[:4]):walk(v,path+"["+str(i)+"]",depth+1)
            else:
                schema.append({"path":path,"type":type(value).__name__})
                if isinstance(value,str) and prompt in value:prompt_paths.append(path)
        try:
            body=json.loads(raw) if isinstance(raw,str) else None
            if isinstance(body,dict):walk(body)
        except (ValueError,TypeError):pass
        if isinstance(raw,str) and "x-www-form-urlencoded" in str(safe.get("content-type","")).lower():
            for k,v in parse_qsl(raw,keep_blank_values=True,max_num_fields=256):
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,79}",k):continue
                if re.search(r"(?i)token|cookie|authorization|secret|signature|credential|password|proof",k):continue
                form_fields.append({"name":k,"length":len(v)})
                if prompt in v:prompt_paths.append("form."+k)
                try:
                    nested=json.loads(v)
                    if isinstance(nested,(dict,list)):walk(nested,"form."+k)
                except (ValueError,TypeError):pass
        return {"form_fields":form_fields,"header_names":sorted(k.lower() for k in headers),
                "public_header_values":safe,"post_data_present":isinstance(raw,str),
                "post_data_bytes":len(raw.encode()) if isinstance(raw,str) else None,
                "json_schema":schema,"test_prompt_paths":prompt_paths}
    allowed={"XHR","Fetch","EventSource"}
    for label,prompt,expected in (("fresh","What is 17 + 25? Reply with only the number.","42"),("followup","What is 9 + 14? Reply with only the number.","23")):
        async with websockets.connect(target["webSocketDebuggerUrl"],max_size=8_000_000) as ws:
            await ws.send(json.dumps({"id":1,"method":"Network.enable","params":{"maxPostDataSize":262144}}))
            requests={};seq=0;counts={};start=time.monotonic();ready=asyncio.Event()
            def record(m,p,extra):
                nonlocal seq
                seq+=1
                counts[m]=counts.get(m,0)+1
                emit("CDP_AJAX_TRACE",turn=label,target_id=target["id"],seq=seq,elapsed_ms=round((time.monotonic()-start)*1000,2),
                     cdp_event=m,request_id=p.get("requestId"),cdp_timestamp=p.get("timestamp"),fields=sorted(p.keys()),**extra)
            async def reader():
                async for raw in ws:
                    msg=json.loads(raw)
                    if msg.get("id")==1:
                        if msg.get("error"):raise RuntimeError("NETWORK_ENABLE_FAILED")
                        ready.set();continue
                    m=msg.get("method","");p=msg.get("params",{});key=p.get("requestId")
                    if not key:continue
                    if m=="Network.requestWillBeSent" and p.get("type") in allowed:
                        req=p.get("request",{});info=endpoint(req.get("url",""))
                        requests[key]=info
                        if info.get("host")=="chatgpt.com" and info.get("path") in ("/unauth-mweb/conversation/updates","/backend-api/f/conversation","/backend-api/conversation") and req.get("method")=="POST":
                            emit("CDP_SEND_REQUEST_SHAPE",turn=label,request_id=key,**info,**summarize_send_request(req,prompt))
                        record(m,p,{"resource_type":p.get("type"),"method":req.get("method"),**info,
                                     "request_field_names":sorted(req.keys()),"initiator_type":p.get("initiator",{}).get("type")})
                    elif m=="Network.responseReceived" and p.get("type") in allowed:
                        res=p.get("response",{});info=endpoint(res.get("url",""))
                        requests[key]=info
                        record(m,p,{"resource_type":p.get("type"),**info,"status":res.get("status"),"mime_type":res.get("mimeType"),
                                     "protocol":res.get("protocol"),"response_field_names":sorted(res.keys())})
                    elif key in requests and m in ("Network.dataReceived","Network.loadingFinished","Network.loadingFailed","Network.eventSourceMessageReceived"):
                        extra=dict(requests[key])
                        for f in ("dataLength","encodedDataLength","canceled","type"):
                            if f in p:extra[f]=p[f]
                        if m=="Network.eventSourceMessageReceived":
                            name=p.get("eventName","")
                            extra["event_name"]=name if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",name) else ":redacted"
                            extra["data_bytes"]=len(p.get("data","").encode("utf-8"))
                            try:
                                body=json.loads(p.get("data",""))
                                extra["json_field_names"]=sorted(body.keys()) if isinstance(body,dict) else []
                            except (ValueError,TypeError):extra["json_field_names"]=[]
                        record(m,p,extra)
            task_reader=asyncio.create_task(reader())
            try:
                await asyncio.wait_for(ready.wait(),10)
                start=time.monotonic()
                req="trace-"+uuid.uuid4().hex
                emit("TRACE_SUBMIT",turn=label,public_prompt=prompt)
                accepted=await api(root+"/chat",{"request_id":req,"room_name":"native-ajax-trace","text":prompt})
                assert accepted["accepted"] and accepted["room_id"]==rid
                end=time.monotonic()+90
                while time.monotonic()<end:
                    if task_reader.done():await task_reader;raise RuntimeError("TRACE_SOCKET_CLOSED")
                    obj=await api(PREFIX+"/requests/"+req)
                    if obj["status"]=="completed":
                        assert obj["verified_live"] and obj["result_text"].strip()==expected
                        emit("TRACE_RESULT",turn=label,answer=obj["result_text"],elapsed_ms=round((time.monotonic()-start)*1000,2),conversation_id=obj["upstream_conversation_id"])
                        break
                    if obj["status"] in ("failed","stalled","abandoned"):raise RuntimeError("TRACE_JOB_FAILED:"+str(obj.get("error")))
                    await asyncio.sleep(.2)
                else:raise RuntimeError("TRACE_RESULT_TIMEOUT")
                await asyncio.sleep(.3)
                emit("TRACE_SUMMARY",turn=label,counts=counts,requests=len(requests),events=seq)
                assert counts.get("Network.requestWillBeSent",0) and counts.get("Network.responseReceived",0),"TRACE_EMPTY"
            finally:
                task_reader.cancel()
                await asyncio.gather(task_reader,return_exceptions=True)

if __name__=="__main__":main()
