import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from runtime.stream_capture import send_and_read_network, StreamError

CID='conversation-123'
MID='assistant-123'
def payload(cid=CID, text='정답 42', complete=True):
    rows=[
        {'type':'control','detail':{'kind':'assistant-content-started','messageId':MID,'conversationId':cid}},
        {'type':'content','messageId':MID,'revision':1,'mode':'snapshot','markdown':text,'status':'complete' if complete else 'streaming'},
        {'type':'control','detail':{'kind':'terminal-received'}},
        {'type':'end'},
    ]
    return '\n'.join(json.dumps(r,ensure_ascii=False) for r in rows)

class Driver:
    def __init__(self, *, cid=None, body=None, fail=None, delay=.02):
        self._ws=object();self._current_conv_id=cid;self._target_id='owned-target'
        self._cdp_event_handlers={};self.calls=[];self.sends=0
        self.body=body if body is not None else payload()
        self.fail=fail;self.delay=delay
    async def _cdp(self, method, params, timeout=10):
        self.calls.append(method)
        if method=='Network.getResponseBody':return {'result':{'body':self.body,'base64Encoded':False}}
        return {'result':{}}
    def emit(self,key,**p):
        h=self._cdp_event_handlers.get('Network.'+key)
        if h:h({'params':p})
    async def type_message(self,text):pass
    async def click_send(self):
        self.sends+=1
        self.emit('requestWillBeSent',requestId='other',request={'method':'POST','url':'https://chatgpt.com/unauth-mweb/events/business'})
        if self.fail=='no_send':return
        self.emit('requestWillBeSent',requestId='actual',request={'method':'POST','url':'https://chatgpt.com/unauth-mweb/conversation/updates'})
        if self.fail=='duplicate':
            self.emit('requestWillBeSent',requestId='extra',request={'method':'POST','url':'https://chatgpt.com/unauth-mweb/conversation/updates'})
        async def done():
            await asyncio.sleep(self.delay)
            self.emit('responseReceived',requestId='actual',response={'status':200,'mimeType':'application/vnd.openai.conversation-source+ndjson'})
            self.emit('loadingFinished',requestId='other')
            self.emit('loadingFailed' if self.fail=='network' else 'loadingFinished',requestId='actual')
        asyncio.create_task(done())

class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_no_dom_after_send_and_focus_released(self):
        d=Driver();held=False;released=asyncio.Event()
        @asynccontextmanager
        async def focus():
            nonlocal held
            held=True
            try:yield
            finally:held=False;released.set()
        task=asyncio.create_task(send_and_read_network(d,'prompt',2,focus()))
        await asyncio.wait_for(released.wait(),1)
        self.assertFalse(task.done());self.assertFalse(held)
        result=await task
        self.assertEqual(result['text'],'정답 42')
        self.assertEqual(d.calls,['Network.enable','Network.getResponseBody'])
        self.assertEqual(d.sends,1);self.assertEqual(d._current_conv_id,CID)
        self.assertEqual(d._cdp_event_handlers,{})
    async def test_public_text_fallback_survives_empty_completion_append(self):
        rows=[json.loads(line) for line in payload().splitlines()]
        rows[1].update(markdown='',status='streaming',mode='replace',dil={'fallbackMarkdown':'정답 42','code':'not executable'})
        rows.insert(2,{'type':'content','messageId':MID,'revision':2,'baseRevision':1,'mode':'append','markdown':'','status':'complete'})
        d=Driver(body='\n'.join(map(json.dumps,rows)))
        self.assertEqual((await send_and_read_network(d,'x',2))['text'],'정답 42')
    async def test_markdown_escaped_identifier(self):
        rows=[json.loads(line) for line in payload(text='').splitlines()]
        rows[1]['dil']={'fallbackMarkdown':r'DOM\_abc123'}
        result=await send_and_read_network(Driver(body='\n'.join(map(json.dumps,rows))),'x',2)
        self.assertEqual(result['text'],'DOM_abc123')
    async def test_unknown_presentation_without_plain_text_fails(self):
        rows=[json.loads(line) for line in payload(text='').splitlines()]
        rows[1]['dil']={'code':'do not return this'}
        with self.assertRaisesRegex(StreamError,'NDJSON_EMPTY_PUBLIC_TEXT'):
            await send_and_read_network(Driver(body='\n'.join(map(json.dumps,rows))),'x',2)
    async def test_room_mismatch(self):
        with self.assertRaisesRegex(StreamError,'CDP_ROOM_CONVERSATION_MISMATCH'):
            await send_and_read_network(Driver(cid='wrong-conversation'), 'x',2)
    async def test_incomplete(self):
        with self.assertRaises(StreamError):
            await send_and_read_network(Driver(body=payload(complete=False)), 'x',2)
    async def test_duplicate(self):
        d=Driver(fail='duplicate')
        with self.assertRaisesRegex(StreamError,'CDP_MULTIPLE_TURN_REQUESTS'):
            await send_and_read_network(d,'x',2)
        self.assertEqual(d.sends,1)
    async def test_failed(self):
        with self.assertRaisesRegex(StreamError,'CDP_RESPONSE_NETWORK_FAILED'):
            await send_and_read_network(Driver(fail='network'),'x',2)
    async def test_no_send(self):
        with self.assertRaisesRegex(StreamError,'CDP_SEND_NOT_OBSERVED'):
            await send_and_read_network(Driver(fail='no_send'),'x',.03)
    async def test_parallel_targets(self):
        a=Driver(body=payload(text='A'));b=Driver(body=payload(cid='conversation-456',text='B'))
        ra,rb=await asyncio.gather(send_and_read_network(a,'a',2),send_and_read_network(b,'b',2))
        self.assertEqual((ra['text'],rb['text']),('A','B'))

if __name__=='__main__':unittest.main()
