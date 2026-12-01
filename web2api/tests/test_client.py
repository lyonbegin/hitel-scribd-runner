import os,sys,tempfile,unittest,hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
import hitel_transport as c
import web2_client as w
class Fake:
    def __init__(self): self.job=None;self.posts=0;self.status='enabled';self.fail=False
    def get(self,path):
        if path.endswith('/status'): return {'task_id':'artemis-web2-20261129','enabled':self.status=='enabled'}
        return self.job
    def submit(self,p,b,text):
        self.posts+=1
        if self.fail: raise TimeoutError()
        self.job={'job_id':'job_test','room_id':'room_test','request_id':b['request_id'],'status':'completed','result_ready':True,'chatgpt_send_confirmed':True,'assistant_reply_observed':True,'verified_live':True}
        return self.job
    def result(self,j,r):return 'fixture reply'
class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'HITEL_TASK_ID':'artemis-web2-20261129','ARTEMIS_REQUEST_ID':'mission-001','HITEL_CLIENT_STATE':self.tmp.name},clear=True);self.env.start()
    def tearDown(self):self.env.stop();self.tmp.cleanup()
    def test_resume(self):
        f=Fake();self.assertEqual(c.complete('goal',transport=f),'fixture reply');self.assertEqual(c.complete('goal',transport=f),'fixture reply');self.assertEqual(f.posts,1)
    def test_uncertain(self):
        f=Fake();f.fail=True
        for _ in range(2):
            with self.assertRaises(c.ProjectPending):c.complete('goal',transport=f)
        self.assertEqual(f.posts,1)
    def test_disabled(self):
        f=Fake();f.status='disabled'
        with self.assertRaises(c.ContractError):c.complete('goal',transport=f)
        self.assertEqual(f.posts,0);self.assertEqual(list(Path(self.tmp.name).glob('*')),[])
    def test_failed_job_is_terminal_without_resubmit_or_poll(self):
        f=Fake();c.complete('goal',transport=f)
        f.job.update(status='failed',error='CONNECTION_LOST')
        for _ in range(2):
            with self.assertRaises(c.JobFailed) as result:
                c.complete('goal',transport=f,sleep=lambda _:self.fail('must not keep polling'))
            self.assertEqual(result.exception.error_code,'CONNECTION_LOST')
        self.assertEqual(f.posts,1)
    def test_fixture_rejected(self):
        with self.assertRaises(w.Blocked):w.result('job_test',{'source':'fixture','verified_live':False})
    def test_hash(self):
        raw=b'hello';r={'source':'authorized_web2','verified_live':True,'result_text':'hello','result_length_bytes':5,'result_sha256':hashlib.sha256(raw).hexdigest()}
        self.assertEqual(w.result('job_test',r),'hello')
        with self.assertRaises(w.Blocked):w.result('job_test',r|{'result_text':'wrong'})

    def test_http_without_credentials(self):
        import io
        from unittest.mock import MagicMock
        response=MagicMock();response.status=200;response.read.return_value=b'{"ok":true}'
        opener=MagicMock();opener.open.return_value.__enter__.return_value=response
        with patch.dict(os.environ,{'HITEL_FLY_API':'https://example.invalid/integrations/v1/public'},clear=True), patch.object(w.urllib.request,'build_opener',return_value=opener):
            self.assertEqual(w.http('/requests/example'),(200,{'ok':True}))
        request=opener.open.call_args.args[0]
        self.assertIsNone(request.get_header('Authorization'))
