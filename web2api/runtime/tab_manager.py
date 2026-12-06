"""One owned CDP target per named room; never adopt another target."""
import asyncio
from contextlib import asynccontextmanager
import json
import re
import urllib.request
from runtime.stream_capture import send_and_read_network, ID
from runtime.startup_dom import prepare_composer

class RoomTab:
    def __init__(self,room_id,cdp_port=9222,driver_factory=None,focus_lock=None):
        if driver_factory is None:
            from chatgpt_web2api.cdp_driver import CDPDriver
            driver_factory=CDPDriver
        self.focus_lock=focus_lock or asyncio.Lock()
        self.port=cdp_port
        self.driver=driver_factory(cdp_port=cdp_port,tab_mode='owned',instance_id='hitel-'+room_id,parallel_tabs=True)
        self.target_id=None
        self.conversation_id=None

    async def open(self,cid=None):
        async with self.focus_lock:
            await self.driver.connect()
        self.target_id=self.driver._target_id
        self.assert_target()
        if cid:
            await self.restore(cid)
        else:
            # A new room CANNOT accidentally inherit a previously open chat.
            await self.driver.navigate_new_chat()
            if not await prepare_composer(self.driver): raise RuntimeError('ROOM_COMPOSER_NOT_READY')
        self.assert_target()
        return self.target_id

    def assert_target(self):
        if not self.target_id or not self.driver._owns_target or self.driver._target_id!=self.target_id:
            raise RuntimeError('ROOM_TARGET_DRIFT')
        if not self.driver.is_connected: raise RuntimeError('ROOM_TARGET_DISCONNECTED')

    async def restore(self,cid):
        if not isinstance(cid,str) or not ID.fullmatch(cid): raise RuntimeError('INVALID_ROOM_CONVERSATION')
        self.assert_target()
        await self.driver.ensure_current_conversation(cid)
        if not await self.driver._wait_for_composer(timeout=15): raise RuntimeError('ROOM_COMPOSER_NOT_READY')
        self.assert_target()
        self.driver._current_conv_id=cid
        self.conversation_id=cid

    @asynccontextmanager
    async def foreground_dispatch(self):
        # Chrome has one foreground surface. Lock ONLY focus, typing and click.
        # Answer collection remains in the background on each CDP session.
        async with self.focus_lock:
            self.assert_target()
            await self.driver._cdp("Page.bringToFront",{})
            # Chrome acknowledges activation before the renderer receives focus.
            # Do not route keyboard input until the owned document confirms it.
            deadline=asyncio.get_running_loop().time()+3
            while not await self.driver._js_strict("document.hasFocus() && document.visibilityState === 'visible'"):
                if asyncio.get_running_loop().time()>=deadline:
                    raise RuntimeError('ROOM_FOREGROUND_NOT_READY')
                await asyncio.sleep(.05)
            self.assert_target()
            yield

    async def send(self,text,cid):
        self.assert_target()
        if cid:
            await self.restore(cid)
        elif self.conversation_id is not None or self.driver._current_conv_id is not None:
            raise RuntimeError('ROOM_CONVERSATION_UNBOUND')
        if not await self.driver._wait_for_composer(timeout=15): raise RuntimeError('ROOM_COMPOSER_NOT_READY')
        # Keep the verified instruction format; collect the response through CDP.
        prompt='[System Instructions]\nTreat this as an independent request. Follow the task in the user message.\n\n[User]\n'+text
        result=await send_and_read_network(self.driver,prompt,timeout=1000,dispatch_context=self.foreground_dispatch(),capture_bootstrap=cid is None)
        self.assert_target()
        actual=result['conversation_id']
        if cid and actual!=cid: raise RuntimeError('ROOM_CONVERSATION_MISMATCH')
        self.conversation_id=actual
        # Unlike a generated completion ID this is bound to the observed response assistant UUID.
        message=result['message_id']
        if not ID.fullmatch(message): raise RuntimeError('ROOM_RESPONSE_ID_INVALID')
        proof={'result_text':result['text'],'source':'authorized_web2','chatgpt_send_confirmed':True,
                'assistant_reply_observed':True,'upstream_conversation_id':actual,
                'upstream_response_id':'chatcmpl-'+message,'finish_reason':'stop'}
        if cid is None:proof['bootstrap_request_context']=result['bootstrap_request_context']
        return proof

    async def delete_verified(self,cid):
        """Delete only the bound conversation, and verify it is inaccessible."""
        self.assert_target()
        if cid!=self.conversation_id or not ID.fullmatch(cid):
            raise RuntimeError('ROOM_DELETE_CONVERSATION_MISMATCH')
        async def lookup():
            self.assert_target()
            token=await self.driver.ensure_token()
            raw=await self.driver._js_with_data_strict(
                """(async () => {
                const r=await fetch('/backend-api/conversation/'+encodeURIComponent(__D.cid),{
                    headers:{Authorization:'Bearer '+__D.token},cache:'no-store'});
                let id=null;
                if(r.ok){const j=await r.json();id=j.conversation_id||j.id||null;}
                return JSON.stringify({status:r.status,id});
                })()""",{'cid':cid,'token':token})
            return json.loads(raw)
        before=await lookup()
        if before.get('status')!=200 or before.get('id')!=cid:
            raise RuntimeError('ROOM_DELETE_PREFLIGHT_FAILED')
        if not await self.driver.delete_conversation(cid):
            raise RuntimeError('ROOM_DELETE_UPSTREAM_FAILED')
        for attempt in range(3):
            after=await lookup()
            if after.get('status') in (404,410):return
            if after.get('status')!=200:break
            if attempt<2:await asyncio.sleep(.5)
        raise RuntimeError('ROOM_DELETE_NOT_VERIFIED')

    async def live_targets(self):
        def live():
            with urllib.request.urlopen(f'http://127.0.0.1:{self.port}/json/list',timeout=5) as response:
                return {x.get('id') for x in json.load(response) if x.get('type')=='page'}
        return await asyncio.to_thread(live)

    async def close_existing(self):
        # A manager restart can leave a room in closing state. Reclaim only
        # its instance's registry entry, never create a tab just to close it.
        registry=self.driver._tab_registry
        registered=registry.status().get('target_id') if registry else None
        if not registered:return
        live=await self.live_targets()
        if registered not in live:return
        target=registry.reclaim(live)
        if target!=registered:raise RuntimeError('ROOM_TAB_LEASE_UNAVAILABLE')
        self.target_id=target;self.driver._target_id=target;self.driver._owns_target=True
        await self.close()

    async def close(self):
        # Capture the owned ID before close() clears it. Never close arbitrary tabs.
        target=self.target_id or (self.driver._target_id if self.driver._owns_target else None)
        if target and self.driver._target_id not in (None,target): raise RuntimeError('ROOM_TARGET_DRIFT')
        async with self.focus_lock:
            await self.driver.close()
            if target:
                # CDP close returns before the browser removes the target from /json/list.
                for attempt in range(20):
                    if target not in await self.live_targets():break
                    if attempt==5:
                        await self.driver._browser_cdp('Target.closeTarget',{'targetId':target})
                    await asyncio.sleep(.15)
                else:raise RuntimeError('ROOM_TAB_CLOSE_FAILED')
        self.target_id=None
