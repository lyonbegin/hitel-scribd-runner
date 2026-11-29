import unittest,json,hashlib,tempfile,pathlib
from unittest.mock import patch
import engine as e
def sample(provider="mock"):
    return {"project_id":"demo-test","task_id":"new-test-task","command":"start","provider":provider,"batch_size":2,"prompt":"Classify items","fields":{"category":"string"},"records":[{"record_id":str(i),"text":"sample"} for i in range(3)]}
def state(p):return {"definition_sha":e.sha(e.definition(p)),"results":[],"batches":{}}
class Tests(unittest.TestCase):
    def test_two_batches_and_resume(self):
        p=e.validate(sample());s=state(p)
        self.assertEqual(e.batch(p,s,lambda:None),"running")
        s=json.loads(e.canon(s))
        self.assertEqual(e.batch(p,s,lambda:None),"complete")
        self.assertEqual([x["record_id"] for x in s["results"]],["0","1","2"])
        self.assertEqual(e.batch(p,s,lambda:None),"complete")
    def test_duplicate_id(self):
        p=sample();p["records"].append(p["records"][0])
        with self.assertRaises(ValueError):e.validate(p)
    def test_bad_reply(self):
        p=sample()
        with self.assertRaises(ValueError):e.check('{"rows":[{"key":"A02","category":"wrong"}]}',p["records"][:1],p["fields"])
    def test_lost_post_never_resend(self):
        p=sample("hitel");s=state(p);commits=[]
        with patch.object(e,"get",return_value=None),patch.object(e,"preflight"),patch.object(e,"submit",side_effect=TimeoutError) as send:
            with self.assertRaises(TimeoutError):e.batch(p,s,lambda:commits.append(e.canon(s)))
            self.assertTrue(json.loads(commits[0])["batches"])
            with self.assertRaises(e.Blocked):e.batch(p,s,lambda:None)
            self.assertEqual(send.call_count,1)
    def test_hash(self):
        r={"result_text":"abc","result_length_bytes":3,"result_sha256":hashlib.sha256(b"abc").hexdigest()}
        self.assertEqual(e.result("job_test",r),"abc")
        r["result_sha256"]="0"*64
        with self.assertRaises(e.Blocked):e.result("job_test",r)
    def test_live_requires_repository_setting(self):
        project = sample("hitel")
        project.update(project_id="stocktv-cases-20261127-0001-p01-v2", task_id="stocktv-universal-20261127")
        for setting, expected in [("", False), ("false", False), ("true", True)]:
            with patch.dict(e.os.environ, {"HITEL_ALLOW_LIVE": setting}):
                self.assertEqual(e.live_allowed(project), expected)
    def test_closed_task(self):
        p=sample("hitel");p["task_id"]="scribd-18109"
        with self.assertRaises(ValueError):e.validate(p)
    def test_pause_does_not_change_definition(self):
        p=sample();h=e.sha(e.definition(p));p["command"]="pause"
        self.assertEqual(h,e.sha(e.definition(p)))
    def test_task_preflight_denies_missing_disabled_offline_and_stalled(self):
        p=sample("hitel")
        ready={"task_id":p["task_id"],"enabled":True,"worker_heartbeat_recent":True,"counts":{}}
        with patch.object(e,"validate_transport"):
            for response in (None,{},dict(ready,enabled=False),dict(ready,worker_heartbeat_recent=False),dict(ready,counts={"stalled":1})):
                with patch.object(e,"get",return_value=response),self.assertRaises(e.PreflightBlocked):
                    e.preflight(p)
            with patch.object(e,"get",return_value=ready):
                e.preflight(p)
    def test_preflight_failure_does_not_attempt_send(self):
        p=sample("hitel");s=state(p)
        with patch.object(e,"get",return_value=None),patch.object(e,"preflight",side_effect=e.PreflightBlocked("not ready")),patch.object(e,"submit") as submit:
            with self.assertRaises(e.PreflightBlocked):e.batch(p,s,lambda:None)
            submit.assert_not_called()
            self.assertFalse(next(iter(s["batches"].values()))["attempted"])
    def test_remote_transport_must_be_https(self):
        with patch.object(e,"LOCAL_SERVER",False),patch.object(e,"API","http://example.invalid/integrations/v1/public"):
            with self.assertRaisesRegex(e.PreflightBlocked,"HTTPS"):e.validate_transport()
    def test_custom_server_requires_explicit_audience(self):
        with patch.object(e,"LOCAL_SERVER",False),patch.object(e,"API","https://example.invalid/integrations/v1/public"),patch.dict(e.os.environ,{"HITEL_OIDC_AUDIENCE":""}):
            with self.assertRaisesRegex(e.PreflightBlocked,"explicit HITEL_OIDC_AUDIENCE"):e.validate_transport()
    def test_rejected_project_returns_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            path=root/"projects"/"test"/"project.json"
            path.parent.mkdir(parents=True);path.write_text("{}")
            with patch.object(e,"ROOT",root),patch.object(e,"process",side_effect=e.PreflightBlocked("approval missing")):
                self.assertEqual(e.main(),1)
if __name__=="__main__":unittest.main()
