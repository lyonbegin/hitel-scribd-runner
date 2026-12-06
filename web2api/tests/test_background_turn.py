import asyncio
import base64
import json
import unittest
from contextlib import asynccontextmanager
from runtime.stream_capture import send_and_read_network, StreamError, bootstrap_request_context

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
    def __init__(self, *, cid=None, body=None, fail=None, delay=.02, post=None, stream=False):
        self._ws=object();self._current_conv_id=cid;self._target_id='owned-target'
        self._cdp_event_handlers={};self.calls=[];self.sends=0
        self.body=body if body is not None else payload()
        self.fail=fail;self.delay=delay;self.post=post;self.stream=stream
    async def _cdp(self, method, params, timeout=10):
        self.calls.append(method)
        if method=='Network.streamResourceContent' and self.stream:
            data=self.body.encode()+b'\n'
            # data callback can race the CDP command reply.
            self.emit('dataReceived',requestId='actual',data=base64.b64encode(data[17:]).decode())
            return {'result':{'bufferedData':base64.b64encode(data[:17]).decode()}}
        if method=='Network.getRequestPostData':return {'result':{'postData':self.post}}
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
            if self.fail=='network':
                await asyncio.sleep(.01)
                self.emit('loadingFailed',requestId='actual',errorText='net::ERR_ABORTED',canceled=True)
            else:
                self.emit('loadingFinished',requestId='actual')
        asyncio.create_task(done())

class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_bootstrap_captures_only_allowlisted_request_context(self):
        post=json.dumps({'model':'gpt-6-2','action':'next','timezone':'Asia/Seoul','timezone_offset_min':-540,
                         'parent_message_id':'parent-123','messages':[{'id':'user-msg-123','author':{'role':'user'},'content':{'parts':['secret prompt']}}],
                         'authorization':'secret-token','client_contextual_info':{'precise_location':'secret-location'},
                         'supported_encodings':['v1'],'turn_attribution':{'turn_trigger':'composer'}})
        result=await send_and_read_network(Driver(post=post),'initial',2,capture_bootstrap=True)
        context=result['bootstrap_request_context']
        self.assertEqual(context['model'],'gpt-6-2')
        self.assertEqual(context['request_parent_message_id'],'parent-123')
        self.assertEqual(context['request_user_message_id'],'user-msg-123')
        self.assertEqual(context['timezone_offset_min'],-540)
        self.assertEqual(context['supported_encodings'],['v1'])
        self.assertEqual(context['turn_trigger'],'composer')
        self.assertTrue(context['body_observed'] and context['body_decoded'])
        self.assertNotIn('secret',json.dumps(context))
    async def test_bootstrap_unobserved_body_is_explicit(self):
        context=(await send_and_read_network(Driver(),'initial',2,capture_bootstrap=True))['bootstrap_request_context']
        self.assertFalse(context['body_observed'])
        self.assertFalse(context['body_decoded'])
        self.assertNotIn('model',context)
    def test_form_encoded_and_unknown_values(self):
        from urllib.parse import urlencode
        raw=urlencode({'payload':json.dumps({'model':'auto','action':'next','timezone':'Asia/Seoul','authorization':'private'}),'token':'private'})
        c=bootstrap_request_context('/unauth-mweb/conversation/updates',raw,'application/x-ndjson')
        self.assertEqual(c['model'],'auto')
        self.assertNotIn('private',json.dumps(c))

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
        self.assertEqual(d.calls,['Network.enable','Network.streamResourceContent','Network.getResponseBody'])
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
    async def test_completed_stream_survives_browser_cancel(self):
        d=Driver(stream=True,fail='network')
        with self.assertLogs('hitel.stream',level='INFO') as log:
            result=await send_and_read_network(d,'x',2)
        self.assertEqual(result['text'],'정답 42')
        self.assertEqual(d.sends,1)
        self.assertNotIn('Network.getResponseBody',d.calls)
        self.assertTrue(any('errorText=net::ERR_ABORTED' in line for line in log.output))

    async def test_sse_terminal_events_survive_browser_cancel(self):
        class SSEDriver(Driver):
            async def click_send(self):
                self.sends+=1
                self.emit('requestWillBeSent',requestId='actual',request={'method':'POST','url':'https://chatgpt.com/backend-api/f/conversation'})
                self.emit('responseReceived',requestId='actual',response={'status':200,'mimeType':'text/event-stream'})
                records=[
                    {'conversation_id':CID,'message':{'id':MID,'author':{'role':'assistant'},'channel':'final','recipient':'all','content':{'content_type':'text','parts':['42']},'status':'finished_successfully','end_turn':True}},
                    {'type':'message_stream_complete','conversation_id':CID},
                ]
                for record in records:
                    self.emit('eventSourceMessageReceived',requestId='actual',eventName='message',data=json.dumps(record))
                self.emit('eventSourceMessageReceived',requestId='actual',eventName='message',data='[DONE]')
                self.emit('loadingFailed',requestId='actual',errorText='net::ERR_ABORTED',canceled=True)
        d=SSEDriver()
        self.assertEqual((await send_and_read_network(d,'x',2))['text'],'42')
        self.assertEqual(d.sends,1)
        self.assertNotIn('Network.getResponseBody',d.calls)

    async def test_partial_stream_cancel_is_never_success(self):
        d=Driver(stream=True,fail='network',body=payload(complete=False))
        with self.assertRaisesRegex(StreamError,'CDP_RESPONSE_NETWORK_FAILED'):
            await send_and_read_network(d,'x',2)
        self.assertEqual(d.sends,1)

    async def test_incremental_stream_preserves_buffer_order(self):
        d=Driver(stream=True)
        self.assertEqual((await send_and_read_network(d,'x',2))['text'],'정답 42')
        self.assertNotIn('Network.getResponseBody',d.calls)

    async def test_no_send(self):
        with self.assertRaisesRegex(StreamError,'CDP_SEND_NOT_OBSERVED'):
            await send_and_read_network(Driver(fail='no_send'),'x',.03)
    async def test_parallel_targets(self):
        a=Driver(body=payload(text='A'));b=Driver(body=payload(cid='conversation-456',text='B'))
        ra,rb=await asyncio.gather(send_and_read_network(a,'a',2),send_and_read_network(b,'b',2))
        self.assertEqual((ra['text'],rb['text']),('A','B'))

if __name__=='__main__':unittest.main()
