"""Read text turns from observed DOM elements without account-state checks."""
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
     const text=visible(content)?content.innerText:'';
     const complete=e.hasAttribute('data-message-complete');
     const actions=all(e,'[data-assistant-message-actions]').length>0;
     // Background rendering can skip the transient animation-start attribute.
     // A scoped, nonempty final markdown body plus completed actions is stronger
     // evidence than that animation flag; the collector still checks UUIDs,
     // prompt, no busy state, and a stable final snapshot.
     return {id:e.id,role,text,complete,
       started:e.hasAttribute('data-assistant-content-started')||
         (role==='assistant'&&complete&&actions&&!!text.trim()),
       busy:stopping||all(e,'[aria-busy="true"]').length>0,actions};
   });
 }else if(all(mains[0],'[data-rail-chat-transcript]').length){
   const rails=all(mains[0],'[data-rail-chat-transcript]');
   if(rails.length!==1)return JSON.stringify({supported:false,layout:'rail',reason:'AMBIGUOUS_RAIL',messages,path,conversation_id:pathId});
   root=rails[0];layout='rail';
   const oneId=value=>{const ids=[...new Set((value||'').trim().split(/\s+/).filter(Boolean))];return ids.length===1?ids[0]:null;};
   // Keys like assistant-message-0 repeat between turns. Use actual message UUIDs.
   // The live rail uses a visible final-response node inside wrappers that
   // may have display:contents (no layout box). Do not require a visible wrapper.
   messages=all(root,'[data-user-message-bubble],[data-chatgpt-assistant-response][data-final-response]').map(e=>{
     const turn=e.closest('[data-turn-key]');
     const turnId=turn?.getAttribute('data-turn-key');
     const belongs=n=>!!turn&&n.closest('[data-turn-key]')===turn;
     if(e.matches('[data-user-message-bubble]')){
       const owner=e.closest('[data-chatgpt-search-message-ids]');
       return {id:owner&&belongs(owner)?oneId(owner.getAttribute('data-chatgpt-search-message-ids')):null,
         role:'user',text:e.innerText,turn_id:turnId};
     }
     const response=belongs(e)?e:null;
     const wrapper=e.closest('[data-turn-response="answer"]');
     // Preserve an explicit non-final legacy flag, but do not require a wrapper
     // absent from the observed visible rail. Final marker + scoped controls +
     // no busy state + the stable snapshot check remain mandatory.
     const wrapperFinal=!wrapper||!wrapper.hasAttribute('data-local-conversation-final-assistant')||
       wrapper.getAttribute('data-local-conversation-final-assistant')==='true';
     const id=response?oneId(response.getAttribute('data-chatgpt-search-message-ids')):null;
     const candidates=response?all(response,'[data-dil-source-message-id][data-markdown-copy="contents"]'):[];
     const conflict=!!id&&candidates.some(p=>p.getAttribute('data-dil-source-message-id')!==id);
     const blocks=candidates.filter(p=>p.getAttribute('data-dil-source-message-id')===id &&
       !candidates.some(other=>other!==p&&other.contains(p)));
     const text=blocks.map(p=>p.innerText).join('\n\n');
     // This UI's assistant controls are siblings of data-turn-transcript.
     // Scope them to the same turn UUID and exclude user/code-block controls.
     const controls=turn?all(turn,'.turn-action-controls[data-markdown-copy="exclude"]').filter(c=>
       belongs(c)&&!c.closest('[data-transcript-key]')&&
       !c.closest('[data-chatgpt-search-message-ids]')):[];
     const enabled=b=>!b.disabled&&b.getAttribute('aria-disabled')!=='true';
     const actions=controls.some(c=>all(c,'button[aria-label="Copy"]').some(enabled)&&
       all(c,'button[aria-label="Feedback"]').some(enabled));
     const busy=stopping||(turn&&(turn.matches('[aria-busy="true"],.result-streaming')||
       all(turn,'[aria-busy="true"],.result-streaming').length>0))||
       all(mains[0],'form button[aria-label="Stop"],form button[aria-label="Stop generating"]').length>0;
     return {id,role:'assistant',turn_id:turnId,text,identity_conflict:conflict,
       complete:!!response&&wrapperFinal&&actions&&!busy,
       started:!!text.trim(),busy:!!busy,actions};
   });
 }else if(all(mains[0],'[data-message-author-role]').length){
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
 }else{
   root=mains[0];
   const blank=path==='/'&&!all(root,'[data-user-message-bubble],[data-turn-response],[data-transcript-key]').length;
   return JSON.stringify({supported:blank,layout:blank?'empty-home':'unknown',
     reason:blank?null:'NO_SUPPORTED_MESSAGE_STRUCTURE',messages,conversation_id:pathId,path});
 }
 const section=root.closest('[data-conversation-id]');
 return JSON.stringify({supported:true,layout,messages,
   conversation_id:section?.getAttribute('data-conversation-id')||pathId,path});
})()"""

def normalize(text):
    return " ".join(text.split())

def dispatch_observed(state,previous_ids,prompt):
    """Proof of a new user turn on the real conversation page, not a click."""
    if not state.get("supported"):return False
    cid=state.get("conversation_id")
    path=re.search(r"/(?:uc|c)/([A-Za-z0-9_-]+)/?$",state.get("path",""))
    if not isinstance(cid,str) or not ID.fullmatch(cid) or not path or path[1]!=cid:return False
    rows=state.get("messages",[])
    users=[m for m in rows if m.get("role")=="user" and m.get("id") not in previous_ids
           and isinstance(m.get("id"),str) and ID.fullmatch(m["id"])
           and normalize(m.get("text",""))==normalize(prompt)]
    if len(users)>1:raise RuntimeError("DOM_AMBIGUOUS_USER_TURN")
    return len(users)==1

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
    if state.get("layout")=="rail":
        if not user.get("turn_id") or user.get("turn_id")!=answer.get("turn_id"):
            raise RuntimeError("DOM_TURN_ID_MISMATCH")
        if answer.get("identity_conflict"):
            raise RuntimeError("DOM_MESSAGE_ID_MISMATCH")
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
    return {"layout":state.get("layout"),"supported":state.get("supported"),"reason":state.get("reason"),
            "conversation_present":bool(state.get("conversation_id")),
            "messages":[{k:m.get(k) for k in ("role","complete","started","busy","actions")} |
                        {"id_present":bool(m.get("id")),"chars":len(m.get("text",""))}
                        for m in state.get("messages",[])[-8:]]}

class TurnEvents:
    """Passive per-target notifications. No HTTP replay or payload collection."""
    def __init__(self,driver):
        self.driver=driver
        self.event=asyncio.Event()
        self.handlers=getattr(driver,'_cdp_event_handlers',None)
        self.native=isinstance(self.handlers,dict) and callable(getattr(driver,'_cdp',None))
        self.old={}
        self.requests=set()
        self.first_chunks=set()
        self.binding=None
        self.script=None
        self.ws=None
        self.checks=0
        self.wakes=0
        self.watchdogs=0

    def _listen(self,method,callback):
        previous=self.handlers.get(method)
        self.old[method]=previous
        def handler(message):
            try:
                if previous:previous(message)
            finally:
                callback(message.get('params',{}))
        self.handlers[method]=handler

    def _signal(self,*_):
        self.wakes+=1
        self.event.set()

    def _response(self,p):
        from urllib.parse import urlsplit
        if p.get('type') not in ('XHR','Fetch','EventSource'):return
        response=p.get('response',{})
        url=urlsplit(response.get('url',''))
        if url.hostname not in ('chatgpt.com','www.chatgpt.com'):return
        mime=response.get('mimeType','').lower()
        # Ignore unrelated telemetry, asset and account AJAX traffic.
        if not (url.path.startswith('/backend-api/') and url.path.rstrip('/').endswith('/conversation')
                or 'event-stream' in mime or 'ndjson' in mime):return
        rid=p.get('requestId')
        if rid and len(self.requests)<1024:self.requests.add(rid)
        self._signal()

    def _chunk(self,p):
        rid=p.get('requestId')
        if rid in self.requests and rid not in self.first_chunks:
            self.first_chunks.add(rid)
            self._signal()

    def _finished(self,p):
        rid=p.get('requestId')
        if rid in self.requests:
            self.requests.discard(rid)
            self.first_chunks.discard(rid)
            self._signal()

    def _binding(self,p):
        if p.get('name')==self.binding and p.get('payload')=='changed':self._signal()

    async def _command(self,method,params=None):
        res=await self.driver._cdp(method,params or {},timeout=5)
        if 'error' in res:raise RuntimeError('CDP_EVENT_SETUP_'+method.replace('.','_').upper())
        return res.get('result',{})

    def _script_source(self):
        n=json.dumps(self.binding)
        return f"""(() => {{
          const key={n};
          if (window[key+'_observer']) return true;
          if (typeof window[key] !== 'function') return false;
          const notify=()=>{{try{{window[key]('changed')}}catch{{}}}};
          const relevant=(node)=>{{
            const e=node.nodeType===1?node:node.parentElement;
            return !!(e && (e.closest('main,[data-conversation-transcript]') ||
                e.matches('main,[data-conversation-transcript]') ||
                e.querySelector('main,[data-conversation-transcript]')));
          }};
          // Lightweight semantic state, not the full answer snapshot. Ignore
          // ordinary token-by-token DOM changes until the final turn has actions.
          const signature=()=>{{
            const root=document.querySelector('main,[data-conversation-transcript]');
            if(!root)return location.pathname;
            const all=s=>root.querySelectorAll(s);
            const count=s=>all(s).length;
            const last=s=>{{const rows=all(s);return rows[rows.length-1]}};
            const u=last('[data-message-role="user"],[data-message-author-role="user"],[data-user-message-bubble]');
            const a=last('[data-message-role="assistant"],[data-message-author-role="assistant"],[data-chatgpt-assistant-response][data-final-response]');
            const controls='[data-assistant-message-actions],[data-testid="copy-turn-action-button"],[data-testid="good-response-turn-action-button"],[data-testid="bad-response-turn-action-button"],.turn-action-controls[data-markdown-copy="exclude"]';
            const owner=a?.closest('article,[data-testid^="conversation-turn-"],[data-turn-key]')||a;
            const final=!!(a&&(a.matches('[data-message-complete],[data-final-response]')||owner?.querySelector(controls)));
            const id=e=>e?.id||e?.getAttribute('data-message-id')||e?.getAttribute('data-chatgpt-search-message-ids')||'';
            return JSON.stringify([location.pathname,count('[data-message-role="user"],[data-message-author-role="user"],[data-user-message-bubble]'),
                id(u),u?.textContent?.length||0,count('[data-message-role="assistant"],[data-message-author-role="assistant"],[data-chatgpt-assistant-response][data-final-response]'),
                id(a),count('[data-message-complete],[data-final-response]'),count(controls),
                count('[aria-busy="true"],.result-streaming,[data-testid="stop-button"],button[aria-label="Stop"],button[aria-label="Stop generating"]'),
                final,final?(a.textContent||'').length:0]);
          }};
          let previous=signature(),queued=false;
          const observer=new MutationObserver(records=>{{
            if(queued)return;
            if(records.some(r=>relevant(r.target)||
              Array.from(r.addedNodes||[]).some(relevant)||
              Array.from(r.removedNodes||[]).some(relevant))) {{
                queued=true;
                setTimeout(()=>{{queued=false;const next=signature();if(next!==previous){{previous=next;notify()}}}},100);
            }}
          }});
          observer.observe(document,{{subtree:true,childList:true,characterData:true,attributes:true}});
          window[key+'_observer']=observer;
          return true;
        }})()"""

    async def __aenter__(self):
        if not self.native:return self  # Legacy fixture drivers; real driver always has CDP events.
        import uuid
        self.binding='hitel_turn_'+uuid.uuid4().hex
        self._listen('Runtime.bindingCalled',self._binding)
        self._listen('Network.responseReceived',self._response)
        self._listen('Network.dataReceived',self._chunk)
        self._listen('Network.eventSourceMessageReceived',self._chunk)
        self._listen('Network.loadingFinished',self._finished)
        self._listen('Network.loadingFailed',self._finished)
        self._listen('Page.navigatedWithinDocument',self._signal)
        self._listen('Runtime.executionContextsCleared',self._signal)
        try:
            await self._command('Runtime.enable')
            await self._command('Page.enable')
            await self._command('Network.enable')
            await self._command('Runtime.addBinding',{'name':self.binding})
            self.script=(await self._command('Page.addScriptToEvaluateOnNewDocument',{'source':self._script_source()})).get('identifier')
            if not self.script or not await self.driver._js_strict(self._script_source()):
                raise RuntimeError('CDP_EVENT_OBSERVER_NOT_READY')
            self.ws=getattr(self.driver,'_ws',None)
            LOG.info('DOM_EVENTS subscribed target=%s',getattr(self.driver,'_target_id',None))
            return self
        except BaseException:
            await self.__aexit__(None,None,None)
            raise

    async def __aexit__(self,*_):
        if not self.native:return
        # Remove only our binding and script, not another driver's event handlers.
        try:
            if self.binding:
                key=json.dumps(self.binding)
                try:await self.driver._js_strict(f"(() => {{const k={key}+'_observer';window[k]?.disconnect();delete window[k];return true}})()",timeout=3)
                except Exception:pass
            if self.script:
                try:await self._command('Page.removeScriptToEvaluateOnNewDocument',{'identifier':self.script})
                except Exception:pass
            if self.binding:
                try:await self._command('Runtime.removeBinding',{'name':self.binding})
                except Exception:pass
        finally:
            for method,old in self.old.items():
                if old is None:self.handlers.pop(method,None)
                else:self.handlers[method]=old
            LOG.info('DOM_EVENTS summary snapshots=%d signals=%d watchdogs=%d',self.checks,self.wakes,self.watchdogs)

    def before_snapshot(self):
        self.event.clear()
        self.checks+=1
        if self.native and self.ws is not getattr(self.driver,'_ws',None):
            raise RuntimeError('CDP_EVENT_CONNECTION_CHANGED')

    async def wait(self,deadline,*,stable=False):
        loop=asyncio.get_running_loop()
        remaining=deadline-loop.time()
        if remaining<=0:return
        # Watchdog is only for missing browser events, not a normal polling loop.
        period=min(remaining,15 if self.native else .25)
        try:await asyncio.wait_for(self.event.wait(),period)
        except asyncio.TimeoutError:
            if self.native and not stable and remaining>=15:self.watchdogs+=1
        else:
            # Coalesce bursty mutation/network notifications; no periodic scan.
            if self.native:await asyncio.sleep(min(.05,max(0,deadline-loop.time())))


async def send_and_read(driver, text, timeout, dispatch_context=None):
    loop=asyncio.get_running_loop()
    start=loop.time()
    deadline=start+timeout
    async def snapshot():
        events.before_snapshot()
        remaining=deadline-loop.time()
        if remaining<=0:
            raise TimeoutError("DOM_DEADLINE_EXCEEDED")
        return json.loads(await asyncio.wait_for(driver._js_strict(SNAPSHOT),timeout=min(remaining,10)))
    from contextlib import nullcontext
    async with TurnEvents(driver) as events:
        async with (dispatch_context or nullcontext()):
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
            bound_cid=getattr(driver,"_current_conv_id",None)
            if bound_cid and expected_cid!=bound_cid:
                raise RuntimeError("DOM_ROOM_CONVERSATION_MISMATCH_BEFORE_SEND")
            LOG.info("DOM_TURN route=dom-only layout=%s baseline_messages=%d",before.get("layout"),len(previous_ids))
            await driver.type_message(text)
            await driver.click_send()
            LOG.info("DOM_TURN dispatched baseline_messages=%d",len(previous_ids))
            if dispatch_context is not None:
                # Switching focus before React commits the user turn can silently
                # strand the click. Release focus immediately on observed admission,
                # never wait for the assistant answer or replay an uncertain click.
                admitted=before
                admit_deadline=min(deadline,loop.time()+12)
                while loop.time()<admit_deadline:
                    admitted=await snapshot()
                    if expected_cid and admitted.get("conversation_id") not in (None,expected_cid):
                        raise RuntimeError("DOM_CONVERSATION_CHANGED")
                    if dispatch_observed(admitted,previous_ids,text):
                        LOG.info("DOM_TURN admission confirmed elapsed=%.2f",loop.time()-start)
                        break
                    await events.wait(admit_deadline)
                else:
                    LOG.error("DOM_TURN unconfirmed dispatch %s",json.dumps(diagnostic(admitted)))
                    raise RuntimeError("DOM_SEND_NOT_OBSERVED")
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
                await events.wait(min(deadline, stable_since+1.0) if stable_since is not None else deadline,stable=stable_since is not None)
            raise RuntimeError("DOM_TIMEOUT_NO_CONFIRMED_ANSWER")
        except Exception:
            LOG.error("DOM_TURN failed %s",json.dumps(diagnostic(state)))
            raise

