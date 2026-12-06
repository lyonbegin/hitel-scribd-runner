import json
import unittest
from runtime.tab_manager import RoomTab

CID='6b1507d1-38d0-83e8-85e5-6980241c1408'
class Driver:
    _target_id='test-target'
    _owns_target=True
    is_connected=True
    def __init__(self,responses,success=True):
        self.responses=iter(responses)
        self.success=success
        self.deletes=[]
    async def ensure_token(self):return 'test-token'
    async def _js_with_data_strict(self,expr,data):
        assert data['cid']==CID
        return json.dumps(next(self.responses))
    async def delete_conversation(self,cid):
        self.deletes.append(cid);return self.success

class DeleteTests(unittest.IsolatedAsyncioTestCase):
    def tab(self,responses,success=True):
        driver=Driver(responses,success)
        tab=RoomTab('room-test',driver_factory=lambda **kwargs:driver)
        tab.target_id=driver._target_id;tab.conversation_id=CID
        return tab,driver
    async def test_success_only_on_matching_preflight_and_missing_postflight(self):
        tab,d=self.tab([{'status':200,'id':CID},{'status':404}])
        await tab.delete_verified(CID)
        self.assertEqual(d.deletes,[CID])
    async def test_different_preflight_never_deletes(self):
        tab,d=self.tab([{'status':200,'id':'other'}])
        with self.assertRaisesRegex(RuntimeError,'PREFLIGHT'):
            await tab.delete_verified(CID)
        self.assertEqual(d.deletes,[])
    async def test_403_is_not_proof_and_no_retry(self):
        tab,d=self.tab([{'status':200,'id':CID},{'status':403}])
        with self.assertRaisesRegex(RuntimeError,'NOT_VERIFIED'):
            await tab.delete_verified(CID)
        self.assertEqual(d.deletes,[CID])
    async def test_200_is_not_proof_and_no_retry(self):
        tab,d=self.tab([{'status':200,'id':CID}]*4)
        with self.assertRaisesRegex(RuntimeError,'NOT_VERIFIED'):
            await tab.delete_verified(CID)
        self.assertEqual(d.deletes,[CID])
    async def test_upstream_failure_not_success(self):
        tab,d=self.tab([{'status':200,'id':CID}],False)
        with self.assertRaisesRegex(RuntimeError,'UPSTREAM_FAILED'):
            await tab.delete_verified(CID)
        self.assertEqual(d.deletes,[CID])
