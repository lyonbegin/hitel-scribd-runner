"""Event-driven central scheduler. One actor and one CDP target per open room."""
import asyncio
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from runtime.worker import Worker, call, LOCAL, save, single_worker, ready
from runtime.tab_manager import RoomTab
from runtime.room_delete import transition

LOG=logging.getLogger('hitel.rooms')
BOOTSTRAP_PROMPT='This is a room initialization check. Reply with exactly READY.'

@dataclass
class Slot:
    room_id:str
    tab:object=None
    actor:object=None
    retry_at:float=0
    failures:int=0

class RoomManager:
    def __init__(self,root,call_fn=call,tab_factory=RoomTab,browser_ready=None,db_path=None):
        self.root=Path(root);self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.db_path=Path(db_path or os.environ.get("HITEL_DB","/data/hitel.sqlite3"))
        self.call=call_fn
        self.focus_lock=asyncio.Lock()
        self.tab_factory=(lambda rid:RoomTab(rid,focus_lock=self.focus_lock)) if tab_factory is RoomTab else tab_factory
        self.browser_ready=browser_ready or (lambda:ready(call_fn))
        self.slots={}
        self.revision=''
        self.stopping=False

    async def local(self,path,body=None,method=None):
        return await asyncio.to_thread(self.call,LOCAL,path,body,method=method)

    async def report(self,room,state,target=None,error=None):
        return await self.local('/worker/manager/room',{'task_id':room['task_id'],'room_id':room['room_id'],
                'runtime_state':state,'target_id':target,'error':error})

    async def view(self,room):
        return await self.local('/integrations/v1/public/isolated/tasks/'+room['task_id']+'/rooms/'+room['room_id'])

    async def startup(self):
        # The global lease is held before this call; no actor can be sending yet.
        tasks=(await self.local('/admin/tasks'))['tasks']
        for task in tasks:
            journal=Worker(self.root,task['id'],self.call)
            await asyncio.to_thread(journal.recover)
        await self.local('/worker/manager/reset',{})

    async def retire_tab(self,slot):
        if slot.tab is None:return
        await slot.tab.close()
        slot.tab=None

    async def run_room(self,slot,room):
        journal=Worker(self.root,room['task_id'],self.call)
        try:
            # Recovery is scoped to this actor's room; never retire another room's active claim.
            await asyncio.to_thread(journal.recover,slot.room_id)
            while not self.stopping:
                current=await self.view(room)
                if current['lifecycle']=='deleting':
                    await self.delete_room(slot,current)
                    return
                if current['lifecycle'] in ('closed','deleted'):return
                pending=current['counts'].get('queued',0)
                if current['lifecycle']=='closing' and not pending and not current['counts'].get('running',0):
                    await self.report(room,'closing',slot.tab.target_id if slot.tab else None)
                    if slot.tab is None:
                        slot.tab=self.tab_factory(slot.room_id)
                        await slot.tab.close_existing()
                        slot.tab=None
                    else:await self.retire_tab(slot)
                    await self.report(room,'closed')
                    return
                if slot.tab is not None:
                    try:slot.tab.assert_target()
                    except Exception:await self.retire_tab(slot)
                if slot.tab is None:
                    if not await asyncio.to_thread(self.browser_ready): raise RuntimeError('BROWSER_NOT_READY')
                    await self.report(room,'opening')
                    slot.tab=self.tab_factory(slot.room_id)
                    await slot.tab.open(current.get('conversation_id'))
                    # Reserve target ownership before the initial network turn.
                    await self.report(room,'opening',slot.tab.target_id)
                    if current.get('bootstrap_state')=='pending':
                        attempt={'task_id':room['task_id'],'room_id':slot.room_id,
                                 'target_id':slot.tab.target_id,'attempt_id':uuid.uuid4().hex}
                        await self.local('/worker/manager/bootstrap/start',attempt)
                        try:
                            proof=await slot.tab.send(BOOTSTRAP_PROMPT,None)
                        except BaseException:
                            try:await self.local('/worker/manager/bootstrap/fail',attempt)
                            except Exception:LOG.warning('ROOM_BOOTSTRAP_FAILURE_REPORT_FAILED')
                            raise
                        try:
                            if (not proof.get('chatgpt_send_confirmed') or not proof.get('assistant_reply_observed')
                                    or proof.get('source')!='authorized_web2' or proof.get('finish_reason')!='stop'):
                                raise RuntimeError('ROOM_BOOTSTRAP_UNVERIFIED')
                            msg=proof.get('upstream_response_id','')
                            cid=proof.get('upstream_conversation_id','')
                            if not msg.startswith('chatcmpl-'):
                                raise RuntimeError('ROOM_BOOTSTRAP_MESSAGE_INVALID')
                            await self.local('/worker/manager/bootstrap/complete',
                                attempt|{'conversation_id':cid,'message_id':msg.removeprefix('chatcmpl-'),
                                         'request_context':proof['bootstrap_request_context']})
                        except BaseException:
                            try:await self.local('/worker/manager/bootstrap/fail',attempt)
                            except Exception:LOG.warning('ROOM_BOOTSTRAP_FAILURE_REPORT_FAILED')
                            raise
                        LOG.info('ROOM_BOOTSTRAP_COMPLETE room=%s target=%s',slot.room_id,slot.tab.target_id)
                    elif current.get('bootstrap_state')!='complete':
                        raise RuntimeError('ROOM_BOOTSTRAP_UNCERTAIN')
                    await self.report(room,'ready',slot.tab.target_id)
                    slot.failures=0
                if not pending:return
                claimed=await self.local('/worker/claim',{'task_id':room['task_id'],'room_id':slot.room_id})
                job=claimed.get('job')
                if not job:return
                LOG.info('ROOM_CLAIM room=%s job=%s target=%s wait_ms=%s',slot.room_id,job['job_id'],slot.tab.target_id,job.get('queue_wait_ms'))
                await self.execute(journal,slot,room,job)
                # The next queued request is claimed in this same loop immediately.
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            kind=str(exc) if re.fullmatch(r'[A-Z0-9_]{3,80}',str(exc)) else type(exc).__name__.upper()
            LOG.warning('ROOM_ERROR room=%s error=%s',slot.room_id,kind)
            slot.failures+=1
            slot.retry_at=time.monotonic()+min(8,2**min(slot.failures-1,3))
            try:await self.retire_tab(slot)
            except Exception:LOG.warning('ROOM_CLOSE_RETRY room=%s',slot.room_id)
            try:await self.report(room,'error',slot.tab.target_id if slot.tab else None,kind)
            except Exception:LOG.warning('ROOM_REPORT_FAILED room=%s',slot.room_id)

    async def delete_room(self,slot,room):
        cid=room['conversation_id']
        state=room['deletion_state']
        async def change(old,new):
            await asyncio.to_thread(transition,self.db_path,slot.room_id,cid,old,new)
        if state=='queued':
            try:
                if slot.tab is None:
                    if not await asyncio.to_thread(self.browser_ready):
                        raise RuntimeError('BROWSER_NOT_READY')
                    slot.tab=self.tab_factory(slot.room_id)
                    await slot.tab.open(cid)
                    await self.report(room,'opening',slot.tab.target_id)
                slot.tab.assert_target()
                await change('queued','attempted')
                state='attempted'
                await slot.tab.delete_verified(cid)
                await change('attempted','upstream_deleted')
                state='upstream_deleted'
            except asyncio.CancelledError:raise
            except Exception:
                LOG.warning('ROOM_DELETE_UNCERTAIN room=%s',slot.room_id)
                try:await change(state,'uncertain')
                except Exception:LOG.warning('ROOM_DELETE_STATE_UPDATE_FAILED room=%s',slot.room_id)
                return
        if state=='upstream_deleted':
            try:
                if slot.tab is None:
                    tab=self.tab_factory(slot.room_id)
                    await tab.close_existing()
                else:await self.retire_tab(slot)
                await change('upstream_deleted','deleted')
                LOG.info('ROOM_DELETE_VERIFIED room=%s',slot.room_id)
            except Exception:
                LOG.warning('ROOM_DELETE_CLOSE_RETRY room=%s',slot.room_id)
                slot.retry_at=time.monotonic()+2

    async def execute(self,journal,slot,room,job):
        path=journal.path(job)
        if path.exists():raise RuntimeError('JOURNAL_CONFLICT')
        rec={'phase':'attempted','job':{k:job[k] for k in ('job_id','claim_id','request_id','room_id')}}
        await asyncio.to_thread(save,path,rec)
        try:
            await self.report(room,'running',slot.tab.target_id)
            cid=job.get('upstream_conversation_id')
            proof=await slot.tab.send(job['text'],cid)
            if cid and proof.get('upstream_conversation_id')!=cid:raise RuntimeError('ROOM_CONVERSATION_MISMATCH')
        except Exception as exc:
            LOG.warning('ROOM_SEND_FAILED room=%s job=%s type=%s',slot.room_id,job['job_id'],type(exc).__name__)
            code=str(exc) if re.fullmatch(r'[A-Z0-9_]{3,80}',str(exc)) else 'UPSTREAM_SEND_UNCERTAIN'
            rec['error']=code
            await asyncio.to_thread(save,path,rec)
            await asyncio.to_thread(journal.reconcile,path,rec)
            # A possibly-sent request is never replayed. Replace only this room's tab.
            await self.retire_tab(slot)
            await self.report(room,'pending',error=code)
            return
        rec={'phase':'result','job':rec['job'],'evidence':proof}
        await asyncio.to_thread(save,path,rec)
        await asyncio.to_thread(journal.reconcile,path,rec)
        await self.report(room,'ready',slot.tab.target_id)

    async def tick(self,rooms):
        now=time.monotonic()
        for room in rooms:
            rid=room['room_id']
            slot=self.slots.setdefault(rid,Slot(rid))
            if slot.actor and not slot.actor.done():continue
            if slot.actor:
                slot.actor.result()
                slot.actor=None
            if slot.retry_at>now:continue
            if room.get('bootstrap_state') in ('attempted','uncertain') and room['lifecycle']=='open':continue
            active=(room['lifecycle']=='closing' and (room.get('enabled',True) or not room['counts'].get('queued',0))) or (room.get('enabled',True) and
                    (slot.tab is None or room['counts'].get('queued',0)))
            if room['lifecycle']=='deleting':
                active=room.get('deletion_state') in ('queued','upstream_deleted')
            if active:
                slot.actor=asyncio.create_task(self.run_room(slot,room))
                slot.actor.add_done_callback(self.actor_done)
        live={r['room_id'] for r in rooms}
        for rid,slot in list(self.slots.items()):
            if rid not in live and (slot.actor is None or slot.actor.done()) and slot.tab is None:
                if slot.actor:slot.actor.result()
                del self.slots[rid]

    def actor_done(self,task):
        # Wake AFTER the actor is done, even when submit raced the actor's last
        # empty-queue read. Never depend on the safety timeout for normal dispatch.
        if not self.stopping:
            asyncio.create_task(self.notify_done())

    async def notify_done(self):
        try:await self.local('/worker/manager/wake',{})
        except Exception:LOG.warning('MANAGER_WAKE_FAILED')

    async def run(self):
        await self.startup()
        while not self.stopping:
            try:
                # Single long-poll is interrupted by enqueue/close/completion notifications.
                # Retry timers are used only for failed rooms, never for healthy queues.
                retry_times=[s.retry_at-time.monotonic() for s in self.slots.values() if s.retry_at>time.monotonic()]
                delay=max(.05,min([2 if any(s.actor and s.actor.done() for s in self.slots.values()) else 15]+retry_times))
                path='/worker/manager/snapshot?'+urlencode({'after':self.revision,'wait_seconds':delay if self.revision else 0})
                snapshot=await self.local(path,{})
                self.revision=snapshot['revision']
                await self.tick(snapshot['rooms'])
            except asyncio.CancelledError:raise
            except Exception as exc:
                LOG.warning('MANAGER_RETRY type=%s',type(exc).__name__)
                await asyncio.sleep(1)

    async def shutdown(self):
        self.stopping=True
        actors=[s.actor for s in self.slots.values() if s.actor and not s.actor.done()]
        for actor in actors:actor.cancel()
        await asyncio.gather(*actors,return_exceptions=True)
        await asyncio.gather(*(self.retire_tab(s) for s in self.slots.values()),return_exceptions=True)

async def amain():
    root=os.environ.get('HITEL_WORKER_STATE','/data/worker-journal')
    manager=RoomManager(root)
    try:await manager.run()
    finally:await manager.shutdown()

def main():
    import signal
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(name)s %(levelname)s %(message)s')
    root=Path(os.environ.get('HITEL_WORKER_STATE','/data/worker-journal'));root.mkdir(parents=True,exist_ok=True)
    async def run():
        task=asyncio.create_task(amain())
        loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):
            loop.add_signal_handler(sig,task.cancel)
        try:await task
        except asyncio.CancelledError:pass
    with single_worker(root):asyncio.run(run())

if __name__=='__main__':main()
