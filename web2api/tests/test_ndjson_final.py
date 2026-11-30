import json
import unittest
from runtime.stream_capture import NDJSONFinal, StreamError

CID='conv-test-123'
MID='message-test-123'
def control(kind,**detail):
    return {'type':'control','detail':{'kind':kind,**detail}}
def content(revision,markdown,status='streaming',mode='replace',**extra):
    return {'type':'content','messageId':MID,'revision':revision,'mode':mode,'markdown':markdown,'status':status,**extra}
def records():
    return [control('conversation-id',conversationId=CID),control('assistant-content-started',messageId=MID),content(1,'한글 '),content(2,'한글 42','complete'),control('terminal-received'),{'type':'end'}]
def decode(rows):
    p=NDJSONFinal()
    raw='\n'.join(json.dumps(r,ensure_ascii=False) for r in rows).encode()
    for b in raw:p.feed(bytes([b]))
    p.finish()
    return p
class NDJSONTests(unittest.TestCase):
    def test_final(self):
        self.assertEqual(decode(records()).result(),{'conversation_id':CID,'message_id':MID,'text':'한글 42'})
    def test_missing_end(self):
        self.assertIsNone(decode(records()[:-1]).result())
    def test_missing_terminal(self):
        self.assertIsNone(decode(records()[:-2]+records()[-1:]).result())
    def test_missing_assistant_marker(self):
        with self.assertRaises(StreamError):decode(records()[:1]+records()[2:]).result()
    def test_unknown_mode(self):
        r=records();r[3]['mode']='unknown'
        with self.assertRaises(StreamError):decode(r).result()
    def test_append(self):
        r=records();r[3]=content(2,'42','complete','append',baseRevision=1)
        self.assertEqual(decode(r).result()['text'],'한글 42')
    def test_wrong_base(self):
        r=records();r[3]=content(2,'42','complete','append',baseRevision=0)
        with self.assertRaises(StreamError):decode(r).result()
    def test_mismatched_conversation(self):
        r=records();r.insert(2,control('conversation-id',conversationId='other-conv-123'))
        with self.assertRaises(StreamError):decode(r)
    def test_streaming_not_final(self):
        r=records();r[3]['status']='streaming'
        with self.assertRaises(StreamError):decode(r).result()
    def test_remote_error(self):
        with self.assertRaises(StreamError):decode(records()+[{'type':'error'}]).result()
if __name__=='__main__':unittest.main()
