import json,tempfile,unittest,urllib.error,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from server.app import create_app,PREFIX
from runtime.worker import Worker,UPSTREAM,evidence,Uncertain,ready,single_worker

class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.c=TestClient(create_app(self.root/'db.sqlite'));self.task='artemis-web2-20261129';self.posts=0;self.upstream_bodies=[];self.reply_cid='fixture-conv-0001';self.fail_completion=False;self.fail_upstream=False;self.online=True;self.composer_ready=True
        self.c.put('/admin/tasks/'+self.task,json={'enabled':True}).raise_for_status()
        self.w=Worker(self.root/'journal',self.task,self.call)
    def tearDown(self): self.c.close();self.tmp.cleanup()
    def submit(self,request_id='request-001',room='fixture'): return self.c.post(PREFIX+'/isolated/tasks/'+self.task+'/chat',json={'request_id':request_id,'room_name':room,'text':'test input'}).json()
    def state(self,j): return self.c.get(PREFIX+'/jobs/'+j['job_id']).json()
    def reply(self): return {'id':'chatcmpl-fixture0001','conversation_id':self.reply_cid,'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'synthetic test result'}}]}
    def call(self,base,path,body=None,timeout=20,method=None):
        if base==UPSTREAM:
            if path=='/health': return {'status':'starting','chrome_running':self.online,'driver_connected':self.online,'composer_ready':self.composer_ready,'open_breakers':[]}
            self.posts+=1
            self.upstream_bodies.append(body)
            if self.fail_upstream: raise TimeoutError('synthetic uncertain POST')
            return self.reply()
        if path.endswith('/complete') and self.fail_completion: raise TimeoutError('synthetic completion delivery error')
        r=self.c.request(method or ('POST' if body is not None else 'GET'),path,json=body)
        r.raise_for_status();return r.json()
    def test_contract_local_fixture(self):
        j=self.submit();self.assertEqual(self.w.once(),'completed');self.assertEqual(self.posts,1);s=self.state(j)
        self.assertEqual(s['status'],'completed');self.assertEqual(s['upstream_conversation_id'],'fixture-conv-0001');self.assertEqual(s['result_text'],'synthetic test result')
        self.assertEqual(self.w.once(),'idle');self.assertEqual(self.posts,1)
    def test_saved_result_delivery_only(self):
        j=self.submit();self.fail_completion=True
        with self.assertRaises(TimeoutError): self.w.once()
        self.assertEqual(self.posts,1);self.assertEqual(len(list((self.root/'journal').glob('*.json'))),1)
        self.fail_completion=False;self.w.once();self.assertEqual(self.posts,1);self.assertEqual(self.state(j)['status'],'completed')
    def test_uncertain_no_resubmit(self):
        j=self.submit();self.fail_upstream=True;self.assertEqual(self.w.once(),'failed');self.assertEqual(self.state(j)['status'],'failed');self.w.once();self.assertEqual(self.posts,1)
    def test_not_ready_does_not_claim(self):
        j=self.submit();self.online=False;self.assertEqual(self.w.once(),'upstream_not_ready');self.assertEqual(self.state(j)['status'],'queued');self.assertEqual(self.posts,0)
    def test_missing_composer_preserves_queue_until_ready(self):
        j=self.submit();self.composer_ready=False
        self.assertEqual(self.w.once(),'upstream_not_ready')
        self.assertEqual(self.state(j)['status'],'queued');self.assertEqual(self.posts,0)
        self.composer_ready=True
        self.assertEqual(self.w.once(),'completed');self.assertEqual(self.posts,1)
    def test_health_without_composer_field_is_not_ready(self):
        self.assertFalse(ready(lambda *args: {'status':'healthy','chrome_running':True,'driver_connected':True,'open_breakers':[]}))
    def test_missing_completion_rejected(self):
        obj=self.reply();obj['choices'][0]['finish_reason']='length'
        with self.assertRaises(Uncertain): evidence(obj)
    def test_missing_conversation_rejected(self):
        obj=self.reply();obj['conversation_id']=''
        with self.assertRaises(Uncertain): evidence(obj)
    def test_placeholder_rejected(self):
        obj=self.reply();obj['choices'][0]['message']['content']='[Non-text response generated (image/tool-use/etc.)]'
        with self.assertRaises(Uncertain): evidence(obj)
    def test_server_rejects_unproved_live(self):
        j=self.submit();claim=self.c.post('/worker/claim',json={'task_id':self.task}).json()['job'];b={k:claim[k] for k in ('claim_id','request_id','room_id')}|{'result_text':'synthetic','source':'authorized_web2','chatgpt_send_confirmed':True,'assistant_reply_observed':True}
        self.assertEqual(self.c.post('/worker/jobs/'+j['job_id']+'/complete',json=b).status_code,422)
    def test_failed_first_job_does_not_stop_second(self):
        first=self.submit();second=self.submit('request-002');self.fail_upstream=True
        self.assertEqual(self.w.once(),'failed');self.fail_upstream=False
        self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.state(first)['status'],'failed')
        self.assertEqual(self.state(second)['status'],'completed');self.assertEqual(self.posts,2)
        self.w.once();self.assertEqual(self.posts,2)
    def test_second_worker_cannot_recover_an_active_workers_claim(self):
        with single_worker(self.w.root):
            with self.assertRaises(BlockingIOError):
                with single_worker(self.w.root):self.fail('two workers acquired one journal')
        with single_worker(self.w.root):pass
    def test_restart_without_journal_retires_orphan_and_runs_next(self):
        first=self.submit();self.c.post('/worker/claim',json={'task_id':self.task})
        second=self.submit('request-002')
        self.w=Worker(self.root/'journal',self.task,self.call)
        self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.state(first)['status'],'failed')
        self.assertEqual(self.state(second)['status'],'completed');self.assertEqual(self.posts,1)
    def test_corrupt_journal_does_not_block_next(self):
        first=self.submit();j=self.c.post('/worker/claim',json={'task_id':self.task}).json()['job']
        self.w.path(j).write_text('{invalid')
        second=self.submit('request-002')
        self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.state(first)['status'],'failed')
        self.assertEqual(self.state(second)['status'],'completed');self.assertEqual(self.posts,1)
        self.assertEqual(len(list((self.root/'journal'/'history').glob('*.json'))),1)
    def test_permanent_old_result_delivery_failure_does_not_block_next(self):
        first=self.submit();self.fail_completion=True
        with self.assertRaises(TimeoutError):self.w.once()
        original=self.w.call
        def call(base,path,body=None,**kw):
            if path=='/worker/jobs/'+first['job_id']+'/complete':
                raise TimeoutError('old result cannot be delivered')
            return original(base,path,body,**kw)
        self.fail_completion=False;self.w.call=call
        second=self.submit('request-002')
        self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.state(first)['status'],'failed')
        self.assertEqual(self.state(second)['status'],'completed');self.assertEqual(self.posts,2)
    def test_lost_failure_ack_is_recovered_without_resend(self):
        first=self.submit();second=self.submit('request-002');original=self.w.call
        def call(base,path,body=None,**kw):
            result=original(base,path,body,**kw)
            if path.endswith('/fail'):raise TimeoutError('ack lost after commit')
            return result
        self.w.call=call;self.fail_upstream=True
        with self.assertRaises(TimeoutError):self.w.once()
        self.w.call=original;self.fail_upstream=False
        self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.state(first)['status'],'failed')
        self.assertEqual(self.state(second)['status'],'completed');self.assertEqual(self.posts,2)
    def test_idle_worker_wakes_and_processes_next_request_promptly(self):
        self.assertEqual(self.w.once(),'idle')
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.w.wait_for_work)
            time.sleep(.15);self.assertFalse(future.done())
            start=time.monotonic();j=self.submit()
            self.assertTrue(future.result(timeout=1.5))
            self.assertEqual(self.w.once(),'completed')
            self.assertLess(time.monotonic()-start,2)
            self.assertEqual(self.state(j)['status'],'completed')
    def test_same_room_reuses_proven_conversation_after_worker_restart(self):
        first=self.submit();self.assertEqual(self.w.once(),'completed')
        self.assertNotIn('conversation_id',self.upstream_bodies[0])
        self.w=Worker(self.root/'journal',self.task,self.call)
        second=self.submit('request-002');self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.upstream_bodies[1]['conversation_id'],self.state(first)['upstream_conversation_id'])
        self.assertEqual(self.state(second)['upstream_conversation_id'],self.state(first)['upstream_conversation_id'])
    def test_rooms_never_inherit_other_room_conversation(self):
        self.submit();self.assertEqual(self.w.once(),'completed')
        self.reply_cid='fixture-conv-0002'
        self.submit('request-002','other-room');self.assertEqual(self.w.once(),'completed')
        self.assertNotIn('conversation_id',self.upstream_bodies[1])
        self.reply_cid='fixture-conv-0001'
        self.submit('request-003');self.assertEqual(self.w.once(),'completed')
        self.assertEqual(self.upstream_bodies[2]['conversation_id'],'fixture-conv-0001')
    def test_wrong_returned_conversation_fails_without_replay(self):
        self.submit();self.assertEqual(self.w.once(),'completed')
        self.reply_cid='fixture-wrong-conv'
        j=self.submit('request-002');self.assertEqual(self.w.once(),'failed')
        self.assertEqual(self.state(j)['error'],'ROOM_CONVERSATION_MISMATCH')
        self.assertEqual(self.posts,2)
        self.w.once();self.assertEqual(self.posts,2)
if __name__=='__main__':unittest.main()
