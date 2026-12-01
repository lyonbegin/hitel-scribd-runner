"""DOM-only text collection for both transcript layouts; no backend reads.

The filename is retained for compatibility with existing container builds.
"""
import asyncio
import json
import logging
import re

LOG = logging.getLogger("hitel.dom")
ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
SNAPSHOT = r"""(() => {
 const visible=e=>!!e && e.isConnected && e.getClientRects().length>0 &&
   !e.closest('[hidden],[inert],[aria-hidden="true"]') && (()=>{
     for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);
       if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse')return false;}
     return true;
   })();
 const all=(root,selector)=>Array.from(root.querySelectorAll(selector)).filter(visible);
 const roots=all(document,'[data-conversation-transcript]');
 const mains=all(document,'main');
 const path=location.pathname;
 const pathId=path.match(/\/(?:uc|c)\/([A-Za-z0-9_-]+)\/?$/)?.[1]||null;
 const stopping=all(document,'[data-testid="stop-button"]').length>0;
 let root,layout,messages=[];
 if(roots.length>1 || (!roots.length && mains.length!==1))
   return JSON.stringify({supported:false,layout:'unknown',root_count:roots.length,path,messages});
 if(roots.length===1){
   root=roots[0];layout='transcript';
   messages=all(root,'[data-message-role]').map(e=>{
     const role=e.getAttribute('data-message-role');
     const content=e.querySelector(role==='user'?'[data-user-message-copy]':'[data-assistant-markdown-root]');
     return {id:e.id,role,text:visible(content)?content.innerText:'',
       complete:e.hasAttribute('data-message-complete'),
       started:e.hasAttribute('data-assistant-content-started'),
       busy:stopping||all(e,'[aria-busy="true"]').length>0,
       actions:all(e,'[data-assistant-message-actions]').length>0};
   });
 }else{
   root=mains[0];layout='author-role';
   const selector='[data-message-author-role]';
   const rows=all(root,selector);
   // Find an action row only inside an ancestor belonging to THIS message.
   // Never borrow a completed older turn's buttons from the shared transcript.
   const scopeFor=e=>{
     let scope=e;
     for(let parent=e.parentElement;parent&&parent!==root;parent=parent.parentElement){
       const owners=all(parent,selector);
       if(owners.length!==1||owners[0]!==e)break;
       scope=parent;
       if(parent.matches('article,[data-testid^="conversation-turn-"]'))break;
     }
     return scope;
   };
   messages=rows.map(e=>{
     const role=e.getAttribute('data-message-author-role');
     const scope=scopeFor(e);
     const parts=all(e,'.markdown').filter(p=>!p.parentElement.closest('.markdown'));
     const text=role==='user'?e.innerText:parts.map(p=>p.innerText).join('\n\n');
     const actions=all(scope,'[data-testid="copy-turn-action-button"],'+
       '[data-testid="good-response-turn-action-button"],'+
       '[data-testid="bad-response-turn-action-button"]').some(b=>!b.disabled);
     const busy=stopping||scope.matches('[aria-busy="true"],.result-streaming')||
       all(scope,'[aria-busy="true"],.result-streaming').length>0;
     return {id:e.getAttribute('data-message-id')||e.id,role,text,
       complete:actions&&!busy,started:!!text.trim(),busy,actions};
   });
 }
 const section=root.closest('[data-conversation-id]');
 return JSON.stringify({supported:true,layout,messages,
   conversation_id:section?.getAttribute('data-conversation-id')||pathId,path});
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
    path_match=re.search(r"/(?:uc|c)/([A-Za-z0-9_-]+)/?$",state.get("path",""))
    if not path_match or path_match[1]!=cid:
        raise RuntimeError("DOM_CONVERSATION_PATH_MISMATCH")
    if not (answer.get("complete") and answer.get("started") and
            not answer.get("busy") and answer.get("actions") and answer.get("text","").strip()):
        return None
    return {"conversation_id":cid,"user_id":user["id"],"message_id":answer["id"],"text":answer["text"]}

def diagnostic(state):
    """Structure only: do not print prompts, answer text, cookies or page HTML."""
    return {"layout":state.get("layout"),"supported":state.get("supported"),
            "conversation_present":bool(state.get("conversation_id")),
            "messages":[{k:m.get(k) for k in ("role","complete","started","busy","actions")} |
                        {"id_present":bool(m.get("id")),"chars":len(m.get("text",""))}
                        for m in state.get("messages",[])[-8:]]}

async def send_and_read(driver, text, timeout):
    loop=asyncio.get_running_loop()
    start=loop.time()
    deadline=start+timeout
    async def snapshot():
        remaining=deadline-loop.time()
        if remaining<=0:
            raise TimeoutError("DOM_DEADLINE_EXCEEDED")
        return json.loads(await asyncio.wait_for(driver._js_strict(SNAPSHOT),timeout=min(remaining,10)))
    before=await snapshot()
    if not before.get("supported"):
        LOG.error("DOM_TURN unsupported_before_send %s",json.dumps(diagnostic(before)))
        raise RuntimeError("DOM_UNSUPPORTED_BEFORE_SEND")
    previous_ids={m["id"] for m in before.get("messages",[]) if m.get("id")}
    if any(not m.get("id") for m in before.get("messages",[])):
        raise RuntimeError("DOM_BASELINE_MISSING_IDS")
    if len(previous_ids)!=len(before.get("messages",[])):
        raise RuntimeError("DOM_BASELINE_DUPLICATE_IDS")
    expected_cid=before.get("conversation_id")
    LOG.info("DOM_TURN route=dom-only layout=%s baseline_messages=%d",before.get("layout"),len(previous_ids))
    await driver.type_message(text)
    await driver.click_send()
    LOG.info("DOM_TURN dispatched baseline_messages=%d",len(previous_ids))
    next_log=start
    candidate=None
    stable_since=None
    state=before
    try:
        while loop.time()<deadline:
            state=await snapshot()
            if expected_cid and state.get("conversation_id") not in (None,expected_cid):
                raise RuntimeError("DOM_CONVERSATION_CHANGED")
            result=select_turn(state,previous_ids,text)
            now=loop.time()
            if now>=next_log:
                LOG.info("DOM_TURN observe elapsed=%.1f %s",now-start,json.dumps(diagnostic(state)))
                next_log=now+10
            if result is not None:
                if result!=candidate:
                    candidate=result
                    stable_since=now
                elif now-stable_since>=1.0:
                    driver._current_conv_id=result["conversation_id"]
                    LOG.info("DOM_TURN complete layout=%s user=%s assistant=%s chars=%d elapsed=%.1f",
                             state.get("layout"),result["user_id"],result["message_id"],len(result["text"]),now-start)
                    return result
            else:
                candidate=None
                stable_since=None
            await asyncio.sleep(.25)
        raise RuntimeError("DOM_TIMEOUT_NO_CONFIRMED_ANSWER")
    except Exception:
        LOG.error("DOM_TURN failed %s",json.dumps(diagnostic(state)))
        raise
