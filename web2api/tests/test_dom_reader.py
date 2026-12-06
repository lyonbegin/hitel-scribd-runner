"""Regression cases for DOM turn ownership and completion; not live E2E."""
import copy
import asyncio
import json
from runtime.dom_reader import TurnEvents, SNAPSHOT, send_and_read
import unittest
from runtime.dom_reader import select_turn, dispatch_observed
CID="conversation-test-123"
def state():
    return {"supported":True,"conversation_id":CID,"path":"/uc/"+CID,"messages":[
        {"id":"old-user-123","role":"user","text":"same prompt"},
        {"id":"old-answer-123","role":"assistant","text":"stale","complete":True,"started":True,"actions":True,"busy":False},
        {"id":"new-user-123","role":"user","text":"same prompt"},
        {"id":"new-answer-123","role":"assistant","text":"new answer","complete":True,"started":True,"actions":True,"busy":False}]}
OLD={"old-user-123","old-answer-123"}
class DOMReaderTests(unittest.TestCase):
    def test_dispatch_requires_new_user_and_confirmed_conversation(self):
        self.assertTrue(dispatch_observed(state(),OLD,"same prompt"))
        s=state();s["messages"]=s["messages"][:2]
        self.assertFalse(dispatch_observed(s,OLD,"same prompt"))
        s=state();s["path"]="/"
        self.assertFalse(dispatch_observed(s,OLD,"same prompt"))
        s=state();s["messages"][-2]["text"]="different"
        self.assertFalse(dispatch_observed(s,OLD,"same prompt"))
        s=state();s["messages"]=s["messages"][:-1]
        self.assertTrue(dispatch_observed(s,OLD,"same prompt"))
    def test_same_prompt_selects_only_new_turn(self):
        self.assertEqual(select_turn(state(),OLD,"same prompt")["text"],"new answer")
    def test_old_answer_is_never_reused(self):
        s=state();s["messages"]=s["messages"][:2]
        self.assertIsNone(select_turn(s,OLD,"same prompt"))
    def test_incomplete_or_busy_or_empty_does_not_finish(self):
        for key,value in (("complete",False),("started",False),("actions",False),("busy",True),("text","")):
            with self.subTest(key=key):
                s=state();s["messages"][-1][key]=value
                self.assertIsNone(select_turn(s,OLD,"same prompt"))
    def test_other_prompt_not_accepted(self):
        self.assertIsNone(select_turn(state(),OLD,"different prompt"))
    def test_wrong_conversation_rejected(self):
        s=state();s["path"]="/uc/different-conversation"
        with self.assertRaisesRegex(RuntimeError,"PATH_MISMATCH"):select_turn(s,OLD,"same prompt")
    def test_concurrent_user_rejected(self):
        s=state();s["messages"].append({"id":"other-user-123","role":"user","text":"other"})
        with self.assertRaisesRegex(RuntimeError,"CONCURRENT_USER"):select_turn(s,OLD,"same prompt")
    def test_duplicate_matching_user_rejected(self):
        s=state();s["messages"].append({"id":"other-user-123","role":"user","text":"same prompt"})
        with self.assertRaisesRegex(RuntimeError,"AMBIGUOUS_USER"):select_turn(s,OLD,"same prompt")
    def test_multiple_answers_rejected(self):
        s=state();row=copy.deepcopy(s["messages"][-1]);row["id"]="other-answer-123";s["messages"].append(row)
        with self.assertRaisesRegex(RuntimeError,"AMBIGUOUS_ASSISTANT"):select_turn(s,OLD,"same prompt")
    def test_unsupported_dom_inconclusive(self):
        s=state();s["supported"]=False
        self.assertIsNone(select_turn(s,OLD,"same prompt"))
class EventDriver:
    def __init__(self):
        self._cdp_event_handlers={}
        self._ws=object()
        self._current_conv_id=None
        self._target_id='target-test'
        self.binding=None
        self.calls=[]
        self.snapshots=0
        self.state={'supported':True,'layout':'transcript','messages':[],'conversation_id':None,'path':'/'}
    async def _cdp(self,method,params,timeout=5):
        self.calls.append(method)
        if method=='Runtime.addBinding':self.binding=params['name']
        return {'result':{'identifier':'fixture-script'}} if method=='Page.addScriptToEvaluateOnNewDocument' else {'result':{}}
    async def _js_strict(self,expr,timeout=15):
        if expr==SNAPSHOT:
            self.snapshots+=1
            return json.dumps(self.state)
        return True
    def emit(self,method,params):
        self._cdp_event_handlers[method]({'params':params})
    async def type_message(self,text):pass
    async def click_send(self):
        async def deliver():
            await asyncio.sleep(.6)
            self.state=state()
            self.state['messages']=self.state['messages'][2:]
            self.emit('Runtime.bindingCalled',{'name':self.binding,'payload':'changed'})
        self.task=asyncio.create_task(deliver())

class EventTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_driven_complete_and_cleanup(self):
        driver=EventDriver()
        prior=[]
        driver._cdp_event_handlers['Network.responseReceived']=lambda m:prior.append(m)
        original=driver._cdp_event_handlers['Network.responseReceived']
        job=asyncio.create_task(send_and_read(driver,'same prompt',5))
        await asyncio.sleep(.35)
        self.assertEqual(driver.snapshots,2) # initial and immediate post-click, no periodic scan
        result=await job
        self.assertEqual(result['text'],'new answer')
        self.assertLessEqual(driver.snapshots,5)
        self.assertEqual(driver._cdp_event_handlers,{'Network.responseReceived':original})
        self.assertIn('Runtime.removeBinding',driver.calls)
        self.assertIn('Page.removeScriptToEvaluateOnNewDocument',driver.calls)
    async def test_network_filters_and_per_tab_isolation(self):
        a,b=EventDriver(),EventDriver()
        async with TurnEvents(a) as ea, TurnEvents(b) as eb:
            a.emit('Network.responseReceived',{'type':'Image','requestId':'r','response':{'url':'https://chatgpt.com/image'}})
            self.assertFalse(ea.event.is_set())
            a.emit('Network.responseReceived',{'type':'XHR','requestId':'irrelevant','response':{'url':'https://chatgpt.com/backend-api/settings'}})
            self.assertFalse(ea.event.is_set())
            a.emit('Network.responseReceived',{'type':'XHR','requestId':'r','response':{'url':'https://chatgpt.com/backend-api/f/conversation'}})
            self.assertTrue(ea.event.is_set())
            self.assertFalse(eb.event.is_set())
            ea.event.clear()
            a.emit('Network.dataReceived',{'requestId':'other'})
            self.assertFalse(ea.event.is_set())
            a.emit('Network.dataReceived',{'requestId':'r'})
            self.assertTrue(ea.event.is_set())
            self.assertFalse(eb.event.is_set())
            ea.event.clear()
            a.emit('Network.loadingFinished',{'requestId':'r'})
            self.assertTrue(ea.event.is_set())
            self.assertNotIn('r',ea.requests)
    async def test_event_during_snapshot_not_lost(self):
        d=EventDriver()
        async with TurnEvents(d) as events:
            events.before_snapshot()
            d.emit('Runtime.bindingCalled',{'name':d.binding,'payload':'changed'})
            loop=asyncio.get_running_loop();start=loop.time()
            await events.wait(start+2)
            self.assertLess(loop.time()-start,.2)
if __name__=="__main__":unittest.main()
