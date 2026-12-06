"""Native supervisor integration check through the public job API.

Observe browser readiness and returned answers. Never replay a submitted job.
"""
import json
import os
import time
import uuid
import urllib.error
import asyncio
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
    root=PREFIX+"/isolated/tasks/"+task
    def api(path,body=None):return call(LOCAL,path,body,timeout=15)
    def until(fn,seconds=90):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            v=fn()
            if v:return v
            time.sleep(.2)
        raise SystemExit("ROOM_CONDITION_TIMEOUT")
    def view(r):return api(root+"/rooms/"+r)
    def targets():return {x["id"] for x in call("http://127.0.0.1:9222","/json/list") if x.get("type")=="page"}
    rooms={name:api(root+"/rooms",{"room_name":name})["room_id"] for name in ("native-A","native-B")}
    def ready_rooms():
        views={n:view(r) for n,r in rooms.items()}
        return views if all(v["runtime_state"]=="ready" and v["target_id"] for v in views.values()) else None
    views=until(ready_rooms)
    ids={n:v["target_id"] for n,v in views.items()}
    assert len(set(ids.values()))==2 and set(ids.values())<=targets(),"ROOM_TARGET_ISOLATION"
    emit("ROOM_TABS_READY",targets=ids)
    assert all(v["bootstrap_state"]=="complete" and v["conversation_id"] and v["last_message_id"] and not v["counts"] for v in views.values()),"ROOM_BOOTSTRAP_MISSING"
    assert len({v["conversation_id"] for v in views.values()})==2,"BOOTSTRAP_ROOM_ID_COLLISION"
    emit("ROOM_BOOTSTRAP_VERIFIED",rooms={n:{"conversation_id":v["conversation_id"],"last_message_id":v["last_message_id"]} for n,v in views.items()},user_jobs=0)
    assert all(v["bootstrap_request_context"] and v["bootstrap_request_context"]["body_observed"] for v in views.values()),"BOOTSTRAP_REQUEST_NOT_OBSERVED"
    emit("ROOM_BOOTSTRAP_REQUEST_CAPTURED",rooms={n:{"path":v["bootstrap_request_context"]["path"],"body_decoded":v["bootstrap_request_context"]["body_decoded"],"observed_fields":sorted(v["bootstrap_request_context"])} for n,v in views.items()})
    nonce="DOM_"+uuid.uuid4().hex[:12]
    cases=[("native-A","A1","What is 17 + 25? Reply with only the number.","42"),
           ("native-A","A2","Reply with exactly this string and nothing else: "+nonce,nonce),
           ("native-B","B1","다음 문구만 그대로 답변하세요. 다른 설명은 하지 마세요: 화면 응답 확인","화면 응답 확인"),
           ("native-B","B2","What is 9 + 14? Reply with only the number.","23")]
    requests={}
    for name,label,prompt,expected in cases:
        req="native-"+uuid.uuid4().hex
        accepted=api(root+"/chat",{"request_id":req,"room_name":name,"text":prompt})
        assert accepted["accepted"] and accepted["room_id"]==rooms[name]
        requests[label]=(name,req,expected,time.monotonic())
        emit("JOB_ACCEPTED",case=label,room=name,request_id=req)
    complete={};started={};max_parallel=0;last={}
    deadline=time.monotonic()+180
    while time.monotonic()<deadline and len(complete)<len(cases):
        running=set()
        for label,(name,req,expected,accepted_at) in requests.items():
            if label in complete:continue
            obj=api(PREFIX+"/requests/"+req)
            status=obj["status"]
            if status!=last.get(label):
                emit("JOB_STATUS",case=label,status=status,error=obj.get("error"),elapsed=round(time.monotonic()-accepted_at,3))
                last[label]=status
            if status in ("running","completed"):
                if label.endswith("2") and label[0]+"1" not in complete:
                    # A sequential poll might have missed the preceding completion.
                    first=api(PREFIX+"/requests/"+requests[label[0]+"1"][1])
                    assert first["status"]=="completed","ROOM_FIFO_VIOLATION"
                if label not in started:
                    started[label]=time.monotonic()
                    emit("QUEUE_DISPATCH_OBSERVED",case=label,seconds=round(started[label]-accepted_at,3))
                    if label.endswith("1"):assert started[label]-accepted_at<4,"WARM_DISPATCH_TOO_SLOW"
            if status=="running":running.add(name)
            if status=="completed":
                emit("CDP_RESULT_CHECK",case=label,public_answer=obj.get("result_text"),expected=expected,verified_live=obj["verified_live"])
                assert obj["verified_live"] and obj.get("result_text","").strip()==expected,"DOM_RESULT_NOT_VERIFIED"
                assert obj["upstream_conversation_id"] and obj["upstream_response_id"],"MISSING_PROOF"
                assert view(rooms[name])["target_id"]==ids[name],"TARGET_CHANGED"
                complete[label]=obj
                emit("DOM_API_RESULT",case=label,public_answer=obj["result_text"],exact_match=True,elapsed=round(time.monotonic()-accepted_at,3))
            if status in ("failed","abandoned","stalled"):raise SystemExit("DOM_API_JOB_FAILED:"+label+":"+str(obj.get("error")))
        max_parallel=max(max_parallel,len(running))
        time.sleep(.15)
    assert len(complete)==len(cases),"ROOM_RESULTS_TIMEOUT"
    assert max_parallel==2,"NO_OBSERVED_PARALLEL_EXECUTION"
    assert complete["A1"]["upstream_conversation_id"]==complete["A2"]["upstream_conversation_id"]
    assert complete["B1"]["upstream_conversation_id"]==complete["B2"]["upstream_conversation_id"]
    assert complete["A1"]["upstream_conversation_id"]!=complete["B1"]["upstream_conversation_id"]
    for name, label in (("native-A","A2"),("native-B","B2")):
        actual=view(rooms[name])
        assert actual["conversation_id"]==views[name]["conversation_id"]==complete[label]["upstream_conversation_id"],"BOOTSTRAP_CONVERSATION_DRIFT"
        assert actual["last_message_id"]==complete[label]["upstream_response_id"].removeprefix("chatcmpl-"),"ROOM_PARENT_NOT_ADVANCED"
        assert actual["last_message_id"]!=views[name]["last_message_id"],"ROOM_PARENT_STALE"
        assert actual["bootstrap_request_context"]==views[name]["bootstrap_request_context"],"BOOTSTRAP_CONTEXT_CHANGED"
    emit("ROOM_PARENT_ADVANCED",rooms=2,initial_conversation_reused=True)
    emit("ROOM_PARALLEL_FIFO_VERIFIED",max_parallel=max_parallel,completed=len(complete),same_room_reuse=True,cross_room_isolation=True)
    api(root+"/rooms/"+rooms["native-A"]+"/close",{})
    until(lambda:view(rooms["native-A"])["lifecycle"]=="closed")
    assert ids["native-A"] not in targets() and ids["native-B"] in targets(),"ROOM_CLOSE_ISOLATION"
    emit("ROOM_CLOSE_VERIFIED",closed_target_absent=True,other_target_present=True)
    emit("DOM_ACCEPTANCE_SUMMARY",passed=len(cases),total=len(cases),fresh_profile=True)

if __name__=="__main__":
    main()
