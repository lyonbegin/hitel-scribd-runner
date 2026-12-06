import tempfile, unittest, hashlib, base64, sqlite3, time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from server.app import create_app, PREFIX
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite'
        self.task='artemis-web2-20261129'
        self.c=TestClient(create_app(self.path,allow_fixture=True))
        self.body={'request_id':'request-001','room_name':'test-room','text':'synthetic input'}
    def tearDown(self): self.c.close();self.tmp.cleanup()
    def reg(self): return self.c.put('/admin/tasks/'+self.task,json={'enabled':True})
    def submit(self,b=None): return self.c.post(PREFIX+'/isolated/tasks/'+self.task+'/chat',json=b or self.body)
    def claim(self): return self.c.post('/worker/claim',json={'task_id':self.task}).json()['job']
    def finish(self,j,result='ok',**kwargs):
        b={k:j[k] for k in ('claim_id','request_id','room_id')}|{'result_text':result,'source':'fixture','chatgpt_send_confirmed':True,'assistant_reply_observed':True}|kwargs
        return self.c.post('/worker/jobs/'+j['job_id']+'/complete',json=b)
    def live_finish(self,j,cid):
        return self.finish(j,source='authorized_web2',upstream_conversation_id=cid,
            upstream_response_id='chatcmpl-fixture0001',finish_reason='stop')
    def test_claim_binds_only_proven_same_room_and_rejects_cross_room(self):
        self.reg();self.submit();j=self.claim()
        self.assertIsNone(j['upstream_conversation_id'])
        self.assertEqual(self.live_finish(j,'fixture-conv-0001').status_code,200)
        self.submit(self.body|{'request_id':'request-002'});second=self.claim()
        self.assertEqual(second['upstream_conversation_id'],'fixture-conv-0001')
        self.assertEqual(self.live_finish(second,'fixture-conv-0002').status_code,409)
        self.assertEqual(self.live_finish(second,'fixture-conv-0001').status_code,200)
        self.submit(self.body|{'request_id':'request-003','room_name':'other-room'});other=self.claim()
        self.assertIsNone(other['upstream_conversation_id'])
        self.assertEqual(self.live_finish(other,'fixture-conv-0001').status_code,409)
        self.assertEqual(self.live_finish(other,'fixture-conv-0002').status_code,200)
    def wait(self,task=None,seconds=5):
        return self.c.post('/worker/wait',params={'wait_seconds':seconds},json={'task_id':task or self.task}).json()
    def test_idle_wait_is_woken_after_committed_submit(self):
        self.reg()
        entered=Event()
        def waiter():
            entered.set()
            return self.wait()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(waiter)
            self.assertTrue(entered.wait(1))
            time.sleep(.15);self.assertFalse(future.done())
            start=time.monotonic();submitted=self.submit().json()
            self.assertTrue(future.result(timeout=1.5)['ready'])
            self.assertLess(time.monotonic()-start,1.5)
            self.assertEqual(self.claim()['job_id'],submitted['job_id'])
    def test_no_missed_wake_when_submit_precedes_wait(self):
        self.reg();self.submit()
        begin=time.monotonic()
        self.assertTrue(self.wait()['ready'])
        self.assertLess(time.monotonic()-begin,.5)
    def test_wait_timeout_leaves_no_claim(self):
        self.reg()
        begin=time.monotonic()
        self.assertFalse(self.wait(seconds=.15)['ready'])
        self.assertGreaterEqual(time.monotonic()-begin,.1)
        self.assertIsNone(self.claim())
    def test_other_task_does_not_wake_wrong_worker(self):
        self.reg();other='other-task'
        self.c.put('/admin/tasks/'+other,json={'enabled':True})
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.wait)
            time.sleep(.1)
            self.c.post(PREFIX+'/isolated/tasks/'+other+'/chat',json=self.body|{'request_id':'request-other'})
            time.sleep(.1);self.assertFalse(future.done())
            self.submit()
            self.assertTrue(future.result(timeout=1.5)['ready'])
    def test_disabled_task_wakes_when_enabled(self):
        self.reg();self.submit();self.c.put('/admin/tasks/'+self.task,json={'enabled':False})
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.wait)
            time.sleep(.1);self.assertFalse(future.done())
            self.reg();self.assertTrue(future.result(timeout=1.5)['ready'])
    def test_wait_does_not_reserve_active_browser(self):
        self.reg();self.submit();j=self.claim();self.submit(self.body|{'request_id':'request-002'})
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.wait)
            time.sleep(.1);self.assertFalse(future.done())
            self.finish(j);self.assertTrue(future.result(timeout=1.5)['ready'])
    def test_health(self): self.assertEqual(self.c.get('/health').status_code,200)
    def test_public_client_and_worker(self):
        self.reg();j=self.submit();self.assertEqual(j.status_code,202)
        self.assertEqual(self.c.get(PREFIX+'/requests/request-001').status_code,200)
        self.assertIsNotNone(self.claim())
    def test_public_admin_list_and_toggle(self):
        self.assertEqual(self.c.get('/admin/tasks').json(),{'tasks':[]})
        self.assertEqual(self.reg().status_code,200)
        self.assertEqual(self.c.get('/admin/tasks').json()['tasks'][0]['id'],self.task)
        self.assertEqual(self.c.put('/admin/tasks/'+self.task,json={'enabled':False}).status_code,200)
        self.assertEqual(self.submit().status_code,403)
    def test_start_with_empty_environment(self):
        import os
        with patch.dict(os.environ,{},clear=True):
            with TestClient(create_app(self.path)) as c:
                self.assertEqual(c.get('/health').json()['version'],'3.0.0')
                self.assertEqual(c.put('/admin/tasks/'+self.task,json={'enabled':True}).status_code,200)
    def test_optional_abandon_failed_only(self):
        self.reg();self.submit();j=self.claim();url='/admin/jobs/'+j['job_id']+'/abandon'
        self.assertEqual(self.c.post(url).status_code,409)
        self.c.post('/worker/jobs/'+j['job_id']+'/uncertain',json={k:j[k] for k in ('claim_id','request_id','room_id')}|{'error_code':'CONNECTION_LOST'}).raise_for_status()
        self.assertEqual(self.c.post(url).json()['status'],'abandoned')
        self.assertEqual(self.c.post(url).status_code,409)
    def test_task_disabled(self): self.assertEqual(self.submit().status_code,403)
    def test_missing_request(self): self.assertEqual(self.c.get(PREFIX+'/requests/request-001').status_code,404)
    def test_register(self): self.assertEqual(self.reg().json()['enabled'],True)
    def test_idempotent(self):
        self.reg();a=self.submit();b=self.submit();self.assertEqual(a.status_code,202);self.assertEqual(a.json()['job_id'],b.json()['job_id']);self.assertEqual(self.submit(self.body|{'text':'different'}).status_code,409)
    def test_claim_only_one(self): self.reg();self.submit();self.submit(self.body|{'request_id':'request-002'});self.assertIsNotNone(self.claim());self.assertIsNone(self.claim())
    def test_result_fixture_not_live(self): self.reg();self.submit();j=self.claim();r=self.finish(j).json();self.assertTrue(r['result_ready']);self.assertFalse(r['verified_live'])
    def test_proof_required(self): self.reg();self.submit();j=self.claim();self.assertEqual(self.finish(j,chatgpt_send_confirmed=False).status_code,422)
    def test_wrong_identity(self): self.reg();self.submit();j=self.claim();self.assertEqual(self.finish(j,room_id='wrong').status_code,409)
    def test_chunks(self):
        self.reg();self.submit();j=self.claim();s='한글'*30000;r=self.finish(j,s).json();self.assertNotIn('result_text',r);raw=b''
        while len(raw)<r['result_length_bytes']:
            x=self.c.get(PREFIX+'/jobs/'+j['job_id']+'/result',params={'offset':len(raw),'limit':65536}).json();raw+=base64.b64decode(x['content_base64'])
        self.assertEqual(raw.decode(),s);self.assertEqual(hashlib.sha256(raw).hexdigest(),r['result_sha256'])
    def test_durable_restart(self):
        self.reg();j=self.submit().json();self.c.close();self.c=TestClient(create_app(self.path,allow_fixture=True));self.assertEqual(self.submit().json()['job_id'],j['job_id'])
    def test_uncertain_no_replay(self):
        self.reg();self.submit();j=self.claim();r=self.c.post('/worker/jobs/'+j['job_id']+'/uncertain',json={k:j[k] for k in ('claim_id','request_id','room_id')}|{'error_code':'CONNECTION_LOST'});self.assertEqual(r.json()['status'],'failed');self.assertIsNone(self.claim());self.assertEqual(self.finish(j).status_code,409)
    def test_no_fixture_in_prod(self): self.reg();self.submit();j=self.claim();self.c.close();self.c=TestClient(create_app(self.path));self.assertEqual(self.finish(j).status_code,422)
    def test_immutable_result(self): self.reg();self.submit();j=self.claim();self.assertEqual(self.finish(j).status_code,200);self.assertEqual(self.finish(j).status_code,200);self.assertEqual(self.finish(j,'other').status_code,409)
    def test_failure_releases_next_job_and_remains_terminal(self):
        self.reg();first=self.submit().json();j=self.claim()
        second=self.submit(self.body|{'request_id':'request-002'}).json()
        body={k:j[k] for k in ('claim_id','request_id','room_id')}|{'error_code':'CONNECTION_LOST'}
        url='/worker/jobs/'+j['job_id']+'/fail'
        self.assertEqual(self.c.post(url,json=body).json()['status'],'failed')
        self.assertEqual(self.c.post(url,json=body).json()['error'],'CONNECTION_LOST')
        self.assertEqual(self.claim()['job_id'],second['job_id'])
        self.assertEqual(self.submit().json()['job_id'],first['job_id'])
        self.assertEqual(self.submit().json()['status'],'failed')
        self.assertEqual(self.finish(j).status_code,409)
    def test_expired_claim_does_not_block_next_job(self):
        self.reg();first=self.submit().json();self.claim()
        second=self.submit(self.body|{'request_id':'request-002'}).json()
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE jobs SET updated=? WHERE job_id=?',(time.time()-1201,first['job_id']))
        self.assertEqual(self.claim()['job_id'],second['job_id'])
        old=self.c.get(PREFIX+'/jobs/'+first['job_id']).json()
        self.assertEqual((old['status'],old['error']),('failed','CLAIM_TIMEOUT'))
    def test_legacy_stalled_migrates_without_manual_cleanup(self):
        self.reg();first=self.submit().json();self.claim()
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE jobs SET status='stalled',error='OLD_FAILURE' WHERE job_id=?",(first['job_id'],))
        self.c.close();self.c=TestClient(create_app(self.path,allow_fixture=True))
        self.assertEqual(self.submit().json()['status'],'failed')
        self.assertEqual(self.submit().json()['error'],'OLD_FAILURE')
        second=self.submit(self.body|{'request_id':'request-002'}).json()
        self.assertEqual(self.claim()['job_id'],second['job_id'])
    def test_failed_history_does_not_consume_queue_capacity(self):
        self.reg()
        with sqlite3.connect(self.path) as db:
            db.executemany('INSERT INTO jobs(job_id,request_id,task_id,room_id,room_name,text,fingerprint,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',
                [('history-'+str(i),'history-req-'+str(i),self.task,'room-history','old','old','old','failed',0,0) for i in range(1000)])
        self.assertEqual(self.submit().status_code,202)
        self.assertIsNotNone(self.claim())
    def test_recovery_preserves_queued_completed_and_other_task(self):
        self.reg();self.submit();j=self.claim();self.finish(j)
        pending=self.submit(self.body|{'request_id':'request-002'}).json()
        other='other-task';self.c.put('/admin/tasks/'+other,json={'enabled':True})
        other_job=self.c.post(PREFIX+'/isolated/tasks/'+other+'/chat',json=self.body|{'request_id':'request-003'}).json()
        self.c.post('/worker/claim',json={'task_id':other})
        self.assertEqual(self.c.post('/worker/recover',json={'task_id':self.task}).json()['failed_jobs'],[])
        self.assertEqual(self.c.get(PREFIX+'/jobs/'+pending['job_id']).json()['status'],'queued')
        self.assertEqual(self.c.get(PREFIX+'/jobs/'+other_job['job_id']).json()['status'],'running')
        self.assertEqual(self.c.get(PREFIX+'/jobs/'+j['job_id']).json()['status'],'completed')

    def test_explicit_room_control_does_not_implicitly_reopen_or_create(self):
        self.reg();root=PREFIX+'/isolated/tasks/'+self.task
        a=self.c.post(root+'/rooms',json={'room_name':'A','create_only':True}).json()
        b=self.c.post(root+'/rooms',json={'room_name':'B','create_only':True}).json()
        aid,bid=a['room_id'],b['room_id']
        self.assertNotEqual(aid,bid)
        self.assertEqual(self.c.post(root+'/rooms',json={'room_name':'A','create_only':True}).status_code,409)
        # Explicitly selected request must not create a new room or cross a room boundary.
        body={'room_name':'A','room_id':bid,'request_id':'selected-001','text':'only A'}
        self.assertEqual(self.submit(body).status_code,409)
        self.assertEqual(self.submit(body|{'room_id':'nonexistent'}).status_code,404)
        self.c.post(root+'/rooms/'+aid+'/close',json={}).raise_for_status()
        self.assertEqual(self.submit(body|{'room_id':aid}).status_code,409)
        self.c.post('/worker/manager/room',json={'task_id':self.task,'room_id':aid,'runtime_state':'closed'}).raise_for_status()
        self.assertEqual(self.submit(body|{'room_id':aid}).status_code,409)
        self.assertEqual(self.c.post(root+'/rooms',json={'room_name':'A','create_only':True}).status_code,409)
        reopened=self.c.post(root+'/rooms/'+aid+'/reopen',json={}).json()
        self.assertEqual(reopened['room_id'],aid)
        self.assertEqual(reopened['lifecycle'],'open')
        self.assertEqual(self.submit(body|{'room_id':aid}).json()['room_id'],aid)
        self.assertEqual(len(self.c.get(root+'/rooms').json()['rooms']),2)
    def test_management_page_served(self):
        response=self.c.get('/admin/rooms')
        self.assertEqual(response.status_code,200)
        self.assertIn('대화방 관리',response.text)
        self.assertIn('no-store',response.headers['cache-control'])
