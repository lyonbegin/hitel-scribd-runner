import asyncio, base64, json, unittest
from types import SimpleNamespace
from runtime.stream_capture import FinalText,SSE,NetworkTurn,StreamError
CID='conv-test-123'; MID='final-test-123'
def snapshot(role='assistant',channel='final',typ='text',hidden=True,mid=MID):
    return {'v':{'conversation_id':CID,'message':{'id':mid,'author':{'role':role},'channel':channel,'recipient':'all','content':{'content_type':typ,'parts':['']},'metadata':{'is_visually_hidden_from_conversation':hidden},'status':'in_progress','end_turn':False}}}
def data():
    return [('delta',snapshot()),('delta',{'v':[{'p':'/message/content/parts/0','o':'append','v':'한글 '},{'p':'/message/metadata/is_visually_hidden_from_conversation','o':'remove'}]}),('delta',{'v':[{'p':'/message/content/parts/0','o':'append','v':'42'},{'p':'/message/status','o':'replace','v':'finished_successfully'},{'p':'/message/end_turn','o':'replace','v':True}]}),('message',{'type':'message_stream_complete','conversation_id':CID}),('message','[DONE]')]
def encoded(x):return x if isinstance(x,str) else json.dumps(x,ensure_ascii=False)
def feed(r,items):
    for n,x in items:r.feed(n,encoded(x))
def wire():return ''.join('event: '+n+'\r\ndata: '+encoded(x)+'\r\n\r\n' for n,x in data()).encode()
class ParserTests(unittest.TestCase):
    def test_final_text(self):
        r=FinalText();feed(r,data());self.assertEqual(r.result(),{'conversation_id':CID,'message_id':MID,'text':'한글 42'})
    def test_split_utf8_and_crlf(self):
        r=FinalText();s=SSE(r)
        for b in wire():s.feed(bytes([b]))
        self.assertEqual(r.result()['text'],'한글 42')
    def test_done_required(self):
        r=FinalText();feed(r,data()[:-1]);self.assertIsNone(r.result())
    def test_completion_required(self):
        r=FinalText();feed(r,data()[:3]+data()[-1:]);self.assertIsNone(r.result())
    def test_hidden_reasoning_not_returned(self):
        r=FinalText();feed(r,[('delta',snapshot(channel=None,typ='reasoning_recap',mid='reasoning-test'))]+data());self.assertEqual(r.result()['text'],'한글 42');self.assertNotIn('reasoning-test',r.messages)
    def test_hidden_final_rejected(self):
        r=FinalText();x=data();x[1][1]['v'].pop();feed(r,x)
        with self.assertRaises(StreamError):r.result()
    def test_mismatch(self):
        r=FinalText();feed(r,data()[:3]);
        with self.assertRaises(StreamError):feed(r,[('message',{'type':'message_stream_complete','conversation_id':'other-test-123'})])
    def test_error_not_success(self):
        r=FinalText();feed(r,data());feed(r,[('message',{'type':'error'})]);
        with self.assertRaises(StreamError):r.result()
class FakeDriver:
    def __init__(self,mode='raw'): self._cdp_event_handlers={};self.calls=[];self.mode=mode
    async def _cdp(self,name,params,timeout):
        self.calls.append(name)
        if name=='Network.streamResourceContent':
            if self.mode=='fallback':raise RuntimeError('unsupported')
            return {'bufferedData':base64.b64encode(wire()).decode() if self.mode=='raw' else ''}
        if name=='Network.getResponseBody':return {'body':wire().decode(),'base64Encoded':False}
        raise AssertionError(name)
class NetworkTests(unittest.IsolatedAsyncioTestCase):
    def setup_turn(self,mode='raw',resolve=True):
        d=FakeDriver(mode);f=asyncio.get_running_loop().create_future();t=NetworkTurn(d,SimpleNamespace(future=f));t.attach()
        if resolve:f.set_result(SimpleNamespace(uuid='user-id',request_id='request-1'))
        return d,f,t
    def response(self,t):t.on('Network.responseReceived',{'requestId':'request-1','response':{'status':200,'mimeType':'text/event-stream'}})
    async def test_raw_stream(self):
        d,f,t=self.setup_turn();self.response(t);result=await t.wait(2);t.close();self.assertEqual(result['text'],'한글 42');self.assertEqual(d.calls,['Network.streamResourceContent']);self.assertEqual(d._cdp_event_handlers,{})
    async def test_eventsource_no_duplicate(self):
        d,f,t=self.setup_turn('event');self.response(t)
        for n,x in data():t.on('Network.eventSourceMessageReceived',{'requestId':'request-1','eventName':n,'data':encoded(x)})
        self.assertEqual((await t.wait(2))['text'],'한글 42');t.close()
    async def test_early_response_race(self):
        d,f,t=self.setup_turn(resolve=False);t.on('Network.requestWillBeSent',{'requestId':'request-1','request':{'method':'POST','url':'https://chatgpt.com/backend-api/f/conversation'}});self.response(t);f.set_result(SimpleNamespace(uuid='user-id',request_id='request-1'));self.assertEqual((await t.wait(2))['text'],'한글 42');t.close()
    async def test_completed_body_fallback(self):
        d,f,t=self.setup_turn('fallback');self.response(t);t.on('Network.loadingFinished',{'requestId':'request-1'});self.assertEqual((await t.wait(2))['text'],'한글 42');t.close();self.assertIn('Network.getResponseBody',d.calls)
    async def test_wrong_request_ignored(self):
        d,f,t=self.setup_turn();t.on('Network.loadingFailed',{'requestId':'unrelated'});self.response(t);self.assertEqual((await t.wait(2))['text'],'한글 42');t.close()
    async def test_remote_error(self):
        d,f,t=self.setup_turn();t.on('Network.responseReceived',{'requestId':'request-1','response':{'status':429,'mimeType':'text/event-stream'}})
        with self.assertRaises(StreamError):await t.wait(.2)
        t.close();self.assertEqual(d.calls,[])
