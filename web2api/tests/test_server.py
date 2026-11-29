import tempfile, unittest, hashlib, base64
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
    def test_public_abandon_stalled_only(self):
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
        self.reg();self.submit();j=self.claim();r=self.c.post('/worker/jobs/'+j['job_id']+'/uncertain',json={k:j[k] for k in ('claim_id','request_id','room_id')}|{'error_code':'CONNECTION_LOST'});self.assertEqual(r.json()['status'],'stalled');self.assertIsNone(self.claim());self.assertEqual(self.finish(j).status_code,200)
    def test_no_fixture_in_prod(self): self.reg();self.submit();j=self.claim();self.c.close();self.c=TestClient(create_app(self.path));self.assertEqual(self.finish(j).status_code,422)
    def test_immutable_result(self): self.reg();self.submit();j=self.claim();self.assertEqual(self.finish(j).status_code,200);self.assertEqual(self.finish(j).status_code,200);self.assertEqual(self.finish(j,'other').status_code,409)
