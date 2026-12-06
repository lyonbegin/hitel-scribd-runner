"""Integration of the durable API, real scheduler and controlled tab transport."""
import asyncio
import tempfile
import unittest
import uuid
import time
import urllib.error
from pathlib import Path
from fastapi.testclient import TestClient
from runtime.room_manager import RoomManager, BOOTSTRAP_PROMPT
from runtime.room_delete import issue
from runtime.worker import save
from server.app import create_app, PREFIX

TASK='room-test-task'
ROOT=PREFIX+'/isolated/tasks/'+TASK

class Tabs:
    def __init__(self):
        self.live={}; self.events=[]; self.gates={}; self.active=set(); self.peak=0
        self.fail=set(); self.open_fail=set(); self.sent=[]; self.bootstraps=[]; self.delete_fail=set()
    def factory(self,rid):
        pool=self
        class Tab:
            target_id=None
            cid=None
            async def open(self,cid):
                if rid in pool.open_fail:
                    pool.open_fail.remove(rid)
                    raise RuntimeError('TEST_OPEN_FAILURE')
                self.target_id='target-'+uuid.uuid4().hex
                self.cid=cid
                pool.live[rid]=self.target_id
                pool.events.append(('open',rid,cid))
            def assert_target(self):
                if not self.target_id or pool.live.get(rid)!=self.target_id:raise RuntimeError('ROOM_TARGET_DISCONNECTED')
            async def send(self,text,cid):
                self.assert_target()
                assert cid==self.cid
                assert rid not in pool.active,'concurrent sends in same tab'
                pool.active.add(rid);pool.peak=max(pool.peak,len(pool.active))
                if text==BOOTSTRAP_PROMPT:pool.bootstraps.append(rid)
                else:pool.sent.append(text)
                pool.events.append(('start',rid,text))
                try:
                    if text in pool.gates:await pool.gates[text].wait()
                    await asyncio.sleep(.035)
                    if text in pool.fail:raise RuntimeError('TEST_SEND_FAILURE')
                    self.cid=self.cid or str(uuid.uuid4())
                    return {'result_text':text,'source':'authorized_web2','chatgpt_send_confirmed':True,
                            'assistant_reply_observed':True,'upstream_conversation_id':self.cid,
                            'upstream_response_id':'chatcmpl-'+uuid.uuid4().hex,'finish_reason':'stop',
                            **({'bootstrap_request_context':{'path':'/backend-api/f/conversation','mime':'text/event-stream','body_observed':True,'body_decoded':True,'model':'gpt-6-2','request_user_message_id':uuid.uuid4().hex}} if text==BOOTSTRAP_PROMPT else {})}
                finally:
                    pool.active.remove(rid);pool.events.append(('end',rid,text))
            async def delete_verified(self,cid):
                self.assert_target()
                assert self.cid==cid
                pool.events.append(('delete',rid,cid))
                if rid in pool.delete_fail:raise RuntimeError('TEST_DELETE_UNVERIFIED')
            async def close(self):
                pool.events.append(('close',rid,self.cid))
                if pool.live.get(rid)==self.target_id:pool.live.pop(rid,None)
                self.target_id=None
            async def close_existing(self):
                pool.live.pop(rid,None)
        return Tab()

class ManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.client=TestClient(create_app(self.path/'db'))
        self.tabs=Tabs()
        self.client.put('/admin/tasks/'+TASK,json={'enabled':True}).raise_for_status()
        self.manager=None;self.runner=None
    def call(self,base,path,body=None,timeout=20,method=None):
        r=self.client.request(method or ('POST' if body is not None else 'GET'),path,json=body)
        if r.status_code>=400:raise urllib.error.HTTPError(path,r.status_code,r.text,None,None)
        return r.json()
    async def start(self):
        self.manager=RoomManager(self.path/'journal',self.call,self.tabs.factory,lambda:True,db_path=self.path/'db')
        self.runner=asyncio.create_task(self.manager.run())
        await self.until(lambda: self.manager.revision)
    async def stop(self):
        if self.manager:
            self.manager.stopping=True
            await self.api('/worker/manager/wake',{})
            await asyncio.wait_for(self.runner,3)
            await self.manager.shutdown()
            self.manager=None
    async def asyncTearDown(self):
        await self.stop()
        self.client.close();self.tmp.cleanup()
    async def api(self,path,body=None):
        return await asyncio.to_thread(self.call,'local',path,body)
    async def until(self,predicate,timeout=6):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            val=predicate()
            if asyncio.iscoroutine(val):val=await val
            if val:return val
            await asyncio.sleep(.02)
        self.fail('condition timeout')
    async def submit(self,room,text,key=None):
        return await self.api(ROOT+'/chat',{'room_name':room,'text':text,'request_id':key or 'req-'+uuid.uuid4().hex})
    async def result(self,j,status='completed'):
        async def check():
            r=await self.api(PREFIX+'/jobs/'+j['job_id'])
            return r if r['status']==status else None
        return await self.until(check)
    async def room(self,j):
        return await self.api(ROOT+'/rooms/'+j['room_id'])
    async def test_delete_requires_room_grant_and_verification(self):
        await self.start()
        a=await self.submit('delete-a','a');b=await self.submit('delete-b','b')
        await self.result(a);await self.result(b)
        room=await self.room(a);other=await self.room(b)
        rid=room['room_id'];cid=room['conversation_id'];route=ROOT+'/rooms/'+rid+'/delete'
        token=issue(self.path/'db',TASK,rid,cid)
        self.assertEqual(self.client.post(route,json={'conversation_id':cid,'authorization':'x'*43}).status_code,403)
        self.assertEqual(self.client.post(ROOT+'/rooms/'+other['room_id']+'/delete',json={'conversation_id':other['conversation_id'],'authorization':token}).status_code,403)
        accepted=await self.api(route,{'conversation_id':cid,'authorization':token})
        self.assertEqual(accepted['lifecycle'],'deleting')
        async def done():
            v=await self.room(a)
            return v if v['lifecycle']=='deleted' else None
        final=await self.until(done)
        self.assertEqual(final['deletion_state'],'deleted')
        self.assertIsNone(final['target_id'])
        self.assertLess(self.tabs.events.index(('delete',rid,cid)),self.tabs.events.index(('close',rid,cid)))
        self.assertIn(other['room_id'],self.tabs.live)
        self.assertEqual(self.client.post(route,json={'conversation_id':cid,'authorization':token}).status_code,409)
        self.assertEqual(self.client.post(ROOT+'/rooms/'+rid+'/reopen',json={}).status_code,409)
    async def test_delete_uncertain_retains_tab_and_does_not_repeat(self):
        await self.start()
        a=await self.submit('uncertain-delete','a');await self.result(a)
        room=await self.room(a);rid=room['room_id'];cid=room['conversation_id']
        self.tabs.delete_fail.add(rid)
        token=issue(self.path/'db',TASK,rid,cid)
        await self.api(ROOT+'/rooms/'+rid+'/delete',{'conversation_id':cid,'authorization':token})
        async def failed():
            v=await self.room(a)
            return v if v['deletion_state']=='uncertain' else None
        await self.until(failed)
        await self.api('/worker/manager/wake',{})
        await asyncio.sleep(.15)
        self.assertIn(rid,self.tabs.live)
        self.assertEqual(self.tabs.events.count(('delete',rid,cid)),1)
        self.assertNotIn(('close',rid,cid),self.tabs.events)

    async def test_room_bootstraps_without_user_job_and_persists_parent(self):
        await self.start()
        created=await self.api(ROOT+'/rooms',{'room_name':'A'})
        async def ready():
            r=await self.room(created)
            return r if r['runtime_state']=='ready' else None
        initial=await self.until(ready)
        self.assertEqual(initial['bootstrap_state'],'complete')
        self.assertTrue(initial['conversation_id']);self.assertTrue(initial['last_message_id'])
        self.assertEqual(initial['counts'],{})
        self.assertEqual(initial['bootstrap_request_context']['model'],'gpt-6-2')
        self.assertTrue(initial['bootstrap_request_context']['body_decoded'])
        self.assertEqual(self.tabs.bootstraps,[created['room_id']])
        j=await self.submit('A','real question')
        result=await self.result(j)
        last=await self.room(created)
        self.assertEqual(last['conversation_id'],initial['conversation_id'])
        self.assertEqual(last['last_message_id'],result['upstream_response_id'].removeprefix('chatcmpl-'))
        self.assertNotEqual(initial['last_message_id'],last['last_message_id'])
        await self.stop()
        await self.start()
        restored=await self.until(ready)
        self.assertEqual(restored['bootstrap_request_context'],initial['bootstrap_request_context'])
        self.assertEqual(restored['last_message_id'],last['last_message_id'])
        self.assertEqual(self.tabs.bootstraps,[created['room_id']])
    async def test_uncertain_bootstrap_does_not_replay_or_send_queued_job(self):
        self.tabs.fail.add(BOOTSTRAP_PROMPT)
        j=await self.submit('A','real question')
        await self.start()
        result=await self.result(j,'failed')
        self.assertEqual(result['error'],'ROOM_BOOTSTRAP_UNCERTAIN')
        self.assertEqual(self.tabs.bootstraps,[j['room_id']])
        self.assertNotIn('real question',self.tabs.sent)
        await self.stop();await self.start()
        await asyncio.sleep(.1)
        self.assertEqual(self.tabs.bootstraps,[j['room_id']])
    async def test_three_rooms_parallel_fifo_and_warm_dispatch(self):
        await self.start()
        for t in ('A1','B1','C1'):self.tabs.gates[t]=asyncio.Event()
        a=await self.submit('A','A1');a2=await self.submit('A','A2')
        b=await self.submit('B','B1');b2=await self.submit('B','B2')
        c=await self.submit('C','C1')
        await self.until(lambda:len(self.tabs.active)==3)
        self.assertEqual(len(set(self.tabs.live.values())),3)
        self.assertNotIn('A2',self.tabs.sent);self.assertNotIn('B2',self.tabs.sent)
        self.tabs.gates['B1'].set()
        br=await self.result(b);br2=await self.result(b2)
        self.assertEqual(br['upstream_conversation_id'],br2['upstream_conversation_id'])
        self.assertIn(a['room_id'],self.tabs.active)
        contexts=[(await self.room(x))['bootstrap_request_context'] for x in (a,b,c)]
        self.assertEqual(len({x['request_user_message_id'] for x in contexts}),3)
        self.tabs.gates['A1'].set();self.tabs.gates['C1'].set()
        ar,ar2,cr=await asyncio.gather(self.result(a),self.result(a2),self.result(c))
        self.assertEqual(ar['upstream_conversation_id'],ar2['upstream_conversation_id'])
        self.assertEqual(len({r['upstream_conversation_id'] for r in (ar,br,cr)}),3)
        self.assertTrue(all(r['verified_live'] for r in (ar,ar2,br,br2,cr)))
        self.assertEqual(self.tabs.peak,3)
        before=time.monotonic();a3=await self.submit('A','A3')
        await self.until(lambda:'A3' in self.tabs.sent)
        self.assertLess(time.monotonic()-before,.8)
        await self.result(a3)
        self.assertEqual([x for x in self.tabs.sent if x.startswith('A')],['A1','A2','A3'])
    async def test_close_drains_reopen_and_capacity(self):
        await self.start()
        self.tabs.gates['A1']=asyncio.Event()
        a=await self.submit('A','A1');a2=await self.submit('A','A2')
        b=await self.submit('B','B1')
        await self.result(b)
        await self.until(lambda:'A1' in self.tabs.sent)
        targets=dict(self.tabs.live)
        await self.api(ROOT+'/rooms/'+a['room_id']+'/close',{})
        with self.assertRaises(urllib.error.HTTPError) as e:await self.submit('A','A3')
        self.assertEqual(e.exception.code,409)
        queue=await self.api(ROOT+'/rooms/'+a['room_id']+'/queue')
        self.assertEqual([x['job_id'] for x in queue['jobs']],[a['job_id'],a2['job_id']])
        self.tabs.gates['A1'].set();ar=await self.result(a2)
        async def closed():return (await self.room(a))['lifecycle']=='closed'
        await self.until(closed)
        self.assertNotIn(a['room_id'],self.tabs.live)
        self.assertEqual(self.tabs.live[b['room_id']],targets[b['room_id']])
        a3=await self.submit('A','A3')
        self.assertEqual(a3['room_id'],a['room_id'])
        ar3=await self.result(a3)
        self.assertEqual(ar['upstream_conversation_id'],ar3['upstream_conversation_id'])
        self.assertNotEqual(self.tabs.live[a['room_id']],targets[a['room_id']])
        await self.api(ROOT+'/rooms',{'room_name':'C'})
        await self.api(ROOT+'/rooms',{'room_name':'D'})
        with self.assertRaises(urllib.error.HTTPError) as e:await self.submit('E','E1')
        self.assertEqual(e.exception.code,429)
    async def test_failed_send_not_replayed_and_other_room_unaffected(self):
        self.tabs.fail.add('A1')
        a=await self.submit('A','A1');a2=await self.submit('A','A2');b=await self.submit('B','B1')
        await self.start()
        fail=await self.result(a,'failed')
        self.assertEqual(fail['error'],'TEST_SEND_FAILURE')
        await asyncio.gather(self.result(a2),self.result(b))
        self.assertEqual(self.tabs.sent.count('A1'),1)
        self.assertEqual(len([e for e in self.tabs.events if e[0]=='open' and e[1]==a['room_id']]),2)
        self.assertEqual(len([e for e in self.tabs.events if e[0]=='open' and e[1]==b['room_id']]),1)
    async def test_restart_reconciles_journal_and_recovers_queued(self):
        await self.start()
        a=await self.submit('A','A1');r=await self.result(a)
        await self.stop()
        a2=await self.submit('A','A2');a3=await self.submit('A','A3')
        job=(await self.api('/worker/claim',{'task_id':TASK,'room_id':a['room_id']}))['job']
        save(self.path/'journal'/(job['job_id']+'.json'),{'phase':'attempted','job':{k:job[k] for k in ('job_id','claim_id','request_id','room_id')}})
        await self.start()
        await self.result(a2,'failed')
        r3=await self.result(a3)
        self.assertEqual(r['upstream_conversation_id'],r3['upstream_conversation_id'])
        self.assertNotIn('A2',self.tabs.sent)
    async def test_room_open_failure_isolated_then_retry(self):
        a=await self.submit('A','A1');b=await self.submit('B','B1')
        self.tabs.open_fail.add(a['room_id'])
        await self.start()
        await self.result(b)
        await self.result(a)
        self.assertEqual(self.tabs.sent.count('A1'),1)
    async def test_idempotent_request_and_scope(self):
        a=await self.submit('A','same','request-unique')
        dup=await self.submit('A','same','request-unique')
        self.assertEqual(a['job_id'],dup['job_id'])
        b=await self.submit('B','different')
        claim=await self.api('/worker/claim',{'task_id':TASK,'room_id':a['room_id']})
        self.assertEqual(claim['job']['job_id'],a['job_id'])
        self.assertIsNone((await self.api('/worker/claim',{'task_id':TASK,'room_id':a['room_id']}))['job'])
        bclaim=await self.api('/worker/claim',{'task_id':TASK,'room_id':b['room_id']})
        self.assertEqual(bclaim['job']['job_id'],b['job_id'])
        await self.api('/worker/recover',{'task_id':TASK,'room_id':a['room_id']})
        self.assertEqual((await self.api(PREFIX+'/jobs/'+b['job_id']))['status'],'running')
    async def test_four_rooms_hundred_jobs_fifo(self):
        await self.start()
        jobs=[]
        for i in range(25):
            jobs.extend(await asyncio.gather(*(self.submit('room-'+str(r),f'{r}:{i}') for r in range(4))))
        async def done():
            return (await self.api(ROOT+'/status'))['counts'].get('completed',0)==100
        await self.until(done,timeout=25)
        results=[await self.api(PREFIX+'/jobs/'+j['job_id']) for j in jobs]
        for r in range(4):
            self.assertEqual([p for p in self.tabs.sent if p.startswith(f'{r}:')],[f'{r}:{i}' for i in range(25)])
            self.assertEqual(len({v['upstream_conversation_id'] for j,v in zip(jobs,results) if j['room_id']==jobs[r]['room_id']}),1)
        self.assertEqual(len(set(self.tabs.sent)),100)
        self.assertEqual(self.tabs.peak,4)
