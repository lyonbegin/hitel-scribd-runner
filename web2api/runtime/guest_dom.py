"""Guest DOM adapter for the observed mobile transcript (run 46567763786).
No response-body interception or authenticated backend reads.
"""
import asyncio
import json
import logging
import re

LOG = logging.getLogger("hitel.dom")
ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
SNAPSHOT = r"""(() => {
 const visible=e=>!!e && e.isConnected && e.getClientRects().length>0 &&
   !e.closest('[hidden],[aria-hidden="true"]');
 const roots=Array.from(document.querySelectorAll('[data-conversation-transcript]')).filter(visible);
 if(roots.length!==1) return JSON.stringify({supported:false,root_count:roots.length,messages:[]});
 const root=roots[0];
 const messages=Array.from(root.querySelectorAll('[data-message-role]')).filter(visible).map(e=>{
   const role=e.getAttribute('data-message-role');
   const content=e.querySelector(role==='user'?'[data-user-message-copy]':'[data-assistant-markdown-root]');
   return {id:e.id,role,text:visible(content)?content.innerText:'',
     complete:e.hasAttribute('data-message-complete'),
     started:e.hasAttribute('data-assistant-content-started'),
     busy:!!e.querySelector('[aria-busy="true"]'),
     actions:!!e.querySelector('[data-assistant-message-actions]')};
 });
 const section=root.closest('[data-conversation-id]');
 return JSON.stringify({supported:true,messages,conversation_id:section?.getAttribute('data-conversation-id'),
   path:location.pathname});
})()"""

def normalize(text):
    return " ".join(text.split())

def select_turn(state, previous_ids, prompt):
    if not state.get("supported"):
        return None
    rows=state.get("messages",[])
    users=[i for i,m in enumerate(rows) if m.get("role")=="user" and
           m.get("id") not in previous_ids and normalize(m.get("text",""))==normalize(prompt)]
    if len(users)>1:
        raise RuntimeError("DOM_AMBIGUOUS_USER_TURN")
    if not users:
        return None
    index=users[0]
    user=rows[index]
    following=[]
    for row in rows[index+1:]:
        if row.get("role")=="user":
            raise RuntimeError("DOM_CONCURRENT_USER_TURN")
        if row.get("role")=="assistant" and row.get("id") not in previous_ids:
            following.append(row)
    if len(following)>1:
        raise RuntimeError("DOM_AMBIGUOUS_ASSISTANT_TURN")
    if not following:
        return None
    answer=following[0]
    cid=state.get("conversation_id")
    if not all(isinstance(x,str) and ID.fullmatch(x) for x in (cid,user.get("id"),answer.get("id"))):
        return None
    if state.get("path") not in ("/uc/"+cid,"/c/"+cid):
        raise RuntimeError("DOM_CONVERSATION_PATH_MISMATCH")
    if not (answer.get("complete") and answer.get("started") and
            not answer.get("busy") and answer.get("actions") and answer.get("text","").strip()):
        return None
    return {"conversation_id":cid,"user_id":user["id"],"message_id":answer["id"],"text":answer["text"]}

async def send_and_read(driver, text, timeout):
    before=json.loads(await driver._js_strict(SNAPSHOT))
    previous_ids={m["id"] for m in before.get("messages",[]) if m.get("id")}
    if before.get("messages") and any(not m.get("id") for m in before["messages"]):
        raise RuntimeError("DOM_BASELINE_MISSING_IDS")
    await driver.type_message(text)
    await driver.click_send()
    LOG.info("DOM_TURN dispatched baseline_messages=%d",len(previous_ids))
    loop=asyncio.get_running_loop()
    start=loop.time()
    deadline=start+min(timeout,180)
    next_log=start
    candidate=None
    stable_since=None
    while loop.time()<deadline:
        state=json.loads(await driver._js_strict(SNAPSHOT))
        result=select_turn(state,previous_ids,text)
        now=loop.time()
        if now>=next_log:
            LOG.info("DOM_TURN observe elapsed=%.1f supported=%s messages=%d completed_candidate=%s",
                     now-start,state.get("supported"),len(state.get("messages",[])),bool(result))
            next_log=now+10
        if result is not None:
            if result!=candidate:
                candidate=result
                stable_since=now
            elif now-stable_since>=1.0:
                driver._current_conv_id=result["conversation_id"]
                LOG.info("DOM_TURN complete user=%s assistant=%s chars=%d elapsed=%.1f",
                         result["user_id"],result["message_id"],len(result["text"]),now-start)
                return result
        else:
            candidate=None
            stable_since=None
        await asyncio.sleep(.25)
    raise RuntimeError("DOM_TIMEOUT_NO_CONFIRMED_ANSWER")
