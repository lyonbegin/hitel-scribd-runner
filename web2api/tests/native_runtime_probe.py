"""Native supervisor integration check: fresh profile, no login or fixtures.

Only submit through the job API, never launch a second browser or call a
browser send method directly. This is a guest diagnostic, not authenticated
acceptance. No retries of a potentially submitted question.
"""
import json
import os
import time
import uuid
import urllib.error
from runtime.worker import call, LOCAL, UPSTREAM

PREFIX="/integrations/v1/public"

def emit(event,**fields):
    print(json.dumps({"event":event,**fields},ensure_ascii=False),flush=True)

def probe(base,path):
    try:
        obj=call(base,path,timeout=3)
        if not isinstance(obj,dict):
            return {"unavailable":"invalid_response"}
        keys=("status","chrome_running","cdp_connected","driver_connected","composer_ready","open_breakers","worker_heartbeat_recent")
        return {"http":200,**{k:obj[k] for k in keys if k in obj}}
    except urllib.error.HTTPError as e:
        return {"http":e.code}
    except Exception as e:
        return {"unavailable":type(e).__name__}

def main():
    task=os.environ["HITEL_TASK_ID"]
    begin=time.monotonic()
    deadline=begin+120
    while time.monotonic()<deadline:
        a=probe(LOCAL,"/health")
        b=probe(UPSTREAM,"/health")
        c=probe("http://127.0.0.1:9222","/json/version")
        w=probe(LOCAL,PREFIX+"/isolated/tasks/"+task+"/status")
        emit("NATIVE_HEALTH",elapsed=round(time.monotonic()-begin,1),api=a,adapter=b,cdp=c,worker=w)
        if (a.get("http")==200 and c.get("http")==200 and b.get("http")==200
            and b.get("chrome_running") is True and b.get("driver_connected") is True
            and b.get("composer_ready") is True and b.get("open_breakers")==[]
            and w.get("worker_heartbeat_recent") is True):
            break
        time.sleep(2)
    else:
        raise SystemExit("NATIVE_RUNTIME_NOT_READY")
    emit("NATIVE_RUNTIME_READY",authenticated=False)
    request_id="native-"+uuid.uuid4().hex
    body={"request_id":request_id,"room_name":"native-single-guest-diagnostic","text":"What is 17 + 25? Reply with only the number."}
    try:
        accepted=call(LOCAL,PREFIX+"/isolated/tasks/"+task+"/chat",body,timeout=15)
    except Exception as e:
        emit("SUBMIT_UNCERTAIN",error=type(e).__name__,request_id=request_id)
        raise SystemExit("NO_REPLAY")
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
        emit("JOB_STATUS",request_id=request_id,status=status,error=obj.get("error"),
            sent=obj.get("chatgpt_send_confirmed"),reply=obj.get("assistant_reply_observed"),
            live=obj.get("verified_live"),elapsed=round(time.monotonic()-begin,1))
        if status=="completed":
            text=obj.get("result_text")
            ok=(isinstance(text,str) and text.strip()=="42" and obj.get("verified_live") is True)
            emit("GUEST_API_RESULT",expected="42",exact_match=ok,
                public_answer=text if ok else None,conversation_id_present=bool(obj.get("upstream_conversation_id")),
                response_id_present=bool(obj.get("upstream_response_id")),authenticated=False)
            if not ok: raise SystemExit("GUEST_API_RESULT_NOT_VERIFIED")
            return
        if status in ("stalled","abandoned","failed"):
            raise SystemExit("GUEST_API_JOB_FAILED")
        time.sleep(2)
    raise SystemExit("GUEST_API_RESULT_TIMEOUT_NO_REPLAY")

if __name__=="__main__":
    main()
