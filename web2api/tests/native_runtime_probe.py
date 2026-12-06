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
    nonce="DOM_"+uuid.uuid4().hex[:12]
    cases=[("arithmetic","What is 17 + 25? Reply with only the number.","42"),
           ("nonce","Reply with exactly this string and nothing else: "+nonce,nonce),
           ("korean","다음 문구만 그대로 답변하세요. 다른 설명은 하지 마세요: 화면 응답 확인","화면 응답 확인")]
    room_conversations={}
    for case_id,prompt,expected in cases:
        if room_conversations: time.sleep(.35)  # Ensure the idle worker has entered its wait.
        request_id="native-"+uuid.uuid4().hex
        room_name="native-dom-shared" if case_id in ("arithmetic","nonce") else "native-dom-korean"
        body={"request_id":request_id,"room_name":room_name,"text":prompt}
        try:
            accepted=call(LOCAL,PREFIX+"/isolated/tasks/"+task+"/chat",body,timeout=15)
        except Exception as e:
            emit("SUBMIT_UNCERTAIN",error=type(e).__name__,request_id=request_id)
            raise SystemExit("NO_REPLAY")
        accepted_at=time.monotonic()
        started_at=None
        emit("JOB_ACCEPTED",request_id=request_id,status=accepted.get("status"),accepted=accepted.get("accepted"))
        if not accepted.get("accepted"):
            raise SystemExit("JOB_NOT_ACCEPTED")
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            try:
                obj=call(LOCAL,PREFIX+"/requests/"+request_id,timeout=8)
            except Exception as e:
                emit("POLL_ERROR",error=type(e).__name__)
                time.sleep(2)
                continue
            status=obj.get("status")
            if status in ("running","completed") and started_at is None:
                started_at=time.monotonic()
                observed_wait=started_at-accepted_at
                emit("QUEUE_DISPATCH_OBSERVED",case=case_id,seconds=round(observed_wait,3))
                if observed_wait>4: raise SystemExit("QUEUE_DISPATCH_TOO_SLOW")
            emit("JOB_STATUS",request_id=request_id,status=status,error=obj.get("error"),
                sent=obj.get("chatgpt_send_confirmed"),reply=obj.get("assistant_reply_observed"),
                live=obj.get("verified_live"),elapsed=round(time.monotonic()-begin,1))
            if status=="completed":
                text=obj.get("result_text")
                ok=(isinstance(text,str) and text.strip()==expected and obj.get("verified_live") is True)
                emit("DOM_API_RESULT",case=case_id,expected=expected,exact_match=ok,
                    public_answer=text,conversation_id_present=bool(obj.get("upstream_conversation_id")),
                    response_id_present=bool(obj.get("upstream_response_id")),fresh_profile=True)
                if not ok: raise SystemExit("DOM_API_RESULT_NOT_VERIFIED")
                cid=obj.get("upstream_conversation_id")
                previous=room_conversations.get(room_name)
                if previous and cid!=previous:
                    raise SystemExit("ROOM_CONVERSATION_NOT_REUSED")
                if any(other!=room_name and old==cid for other,old in room_conversations.items()):
                    raise SystemExit("ROOM_CONVERSATION_SHARED_ACROSS_ROOMS")
                room_conversations[room_name]=cid
                emit("ROOM_CONVERSATION_VERIFIED",case=case_id,reused=bool(previous),elapsed_seconds=round(time.monotonic()-accepted_at,3))
                break
            if status in ("stalled","abandoned","failed"):
                raise SystemExit("DOM_API_JOB_FAILED")
            time.sleep(.25)
        else:
            raise SystemExit("DOM_API_RESULT_TIMEOUT_NO_REPLAY")

    emit("DOM_ACCEPTANCE_SUMMARY",passed=len(cases),total=len(cases),fresh_profile=True)

if __name__=="__main__":
    main()
