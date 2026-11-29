import json,tempfile,unittest,urllib.error
from pathlib import Path
from fastapi.testclient import TestClient
from server.app import create_app,PREFIX
from runtime.worker import Worker,UPSTREAM,evidence,Uncertain,ready

class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.c=TestClient(create_app(self.root/'db.sqlite'));self.task='artemis-web2-20261129';self.posts=0;self.fail_completion=False;self.fail_upstream=False;self.online=True;self.composer_ready=True
        self.c.put('/admin/tasks/'+self.task,json={'enabled':True}).raise_for_status()
        self.w=Worker(self.root/'journal',self.task,self.call)
    def tearDown(self): self.c.close();self.tmp.cleanup()
    def submit(self): return self.c.post(PREFIX+'/isolated/tasks/'+self.task+'/chat',json={'request_id':'request-001','room_name':'fixture','text':'test input'}).json()
    def state(self,j): return self.c.get(PREFIX+'/jobs/'+j['job_id']).json()
    def reply(self): return {'id':'chatcmpl-fixture0001','conversation_id':'fixture-conv-0001','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'synthetic test result'}}]}
    def call(self,base,path,body=None,timeout=20,method=None):
        if base==UPSTREAM:
            if path=='/health': return {'status':'starting','chrome_running':self.online,'driver_connected':self.online,'composer_ready':self.composer_ready,'open_breakers':[]}
            self.posts+=1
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
        j=self.submit();self.fail_upstream=True;self.assertEqual(self.w.once(),'stalled');self.assertEqual(self.state(j)['status'],'stalled');self.w.once();self.assertEqual(self.posts,1)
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
if __name__=='__main__':unittest.main()
