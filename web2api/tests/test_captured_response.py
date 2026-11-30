"""Regression from the user's supplied capture, with identifiers and unrelated
metadata removed. Only user-visible response text and completion are retained.
These are offline replays of observed events, not live authenticated requests.
"""
import json
import unittest
from runtime.stream_capture import FinalText, SSE, NDJSONFinal, StreamError

CID="capture-conversation"
MID="capture-final-message"
def snapshot(mid=MID,hidden=True,parts=None,status="in_progress",end=False):
    return {"v":{"conversation_id":CID,"message":{"id":mid,"author":{"role":"assistant"},
        "channel":"final","recipient":"all","content":{"content_type":"text","parts":[""] if parts is None else parts},
        "status":status,"end_turn":end,"metadata":{"is_visually_hidden_from_conversation":hidden}}}}
def patch(path,value=None,op="append"):
    obj={"p":path,"o":op}
    if op!="remove":obj["v"]=value
    return obj
PART="/message/content/parts/0"
END="/message/end_turn"
STATUS="/message/status"
HIDDEN="/message/metadata/is_visually_hidden_from_conversation"

def frame(records):
    return "".join("event: "+kind+"\r\ndata: "+(row if isinstance(row,str) else json.dumps(row,ensure_ascii=False))+"\r\n\r\n" for kind,row in records).encode()

def captured_text():
    # From supplied markdown capture, lines 12–25. Preserve the actual
    # user-visible fragments and event ordering, not private metadata or IDs.
    return [
        ("delta",snapshot()),
        ("message",{"type":"message_marker","marker":"user_visible_token","event":"first","message_id":MID,"conversation_id":CID}),
        ("delta",{"o":"patch","v":[patch(PART,"아이들이 좋아할 만한 캐릭"),patch(END,None,"replace"),patch(HIDDEN,op="remove")]}),
        ("delta",{"v":[patch(PART,"터죠. 😊")]}),
        ("delta",{"v":[patch(PART," 이름은 **몽몽이**라고 하면 귀엽고 친근할 것")]}),
        ("delta",{"v":[patch(PART," 같습니다.")]}),
        ("delta",{"v":[patch(STATUS,"finished_successfully","replace"),patch(END,True,"replace"),patch("/message/metadata",{"is_complete":True})]}),
        ("message",{"type":"message_marker","marker":"last_token","event":"last","message_id":MID,"conversation_id":CID}),
        ("message",{"type":"message_stream_complete","conversation_id":CID}),
        ("message","[DONE]")]
def parse(records):
    result=FinalText();decoder=SSE(result);data=frame(records)
    for i in range(0,len(data),7):decoder.feed(data[i:i+7])
    return result

class CapturedResponseTests(unittest.TestCase):
    def test_user_capture_exact_visible_answer(self):
        p=parse(captured_text())
        self.assertEqual(p.result()["text"],"아이들이 좋아할 만한 캐릭터죠. 😊 이름은 **몽몽이**라고 하면 귀엽고 친근할 것 같습니다.")
    def test_user_capture_no_done(self):
        self.assertIsNone(parse(captured_text()[:-1]).result())
    def test_user_capture_no_stream_completion(self):
        self.assertIsNone(parse(captured_text()[:-2]+captured_text()[-1:]).result())
    def test_excel_capture_intermediate_message(self):
        # Observed status and end_turn from the supplied Excel capture, lines 1 and 23.
        r=[("delta",snapshot(hidden=False)),("delta",{"v":[patch(PART,"분해 엑셀에 담겠습니다."),patch(STATUS,"finished_successfully","replace"),patch(END,False,"replace")]})]
        self.assertIsNone(parse(r).result())
        # Even an ended transport must not turn intermediate text into a final reply.
        with self.assertRaises(StreamError):parse(r+captured_text()[-2:]).result()
    def test_multiple_text_parts(self):
        r=captured_text()
        r.insert(6,("delta",{"v":[patch("/message/content/parts/-"," 추가", "add")]}))
        self.assertTrue(parse(r).result()["text"].endswith(" 추가"))
    def test_replace_part(self):
        r=captured_text()
        r.insert(6,("delta",{"v":[patch(PART,"수정된 최종 답변","replace")]}))
        self.assertEqual(parse(r).result()["text"],"수정된 최종 답변")
    def test_guest_observed_empty_markdown_is_not_success(self):
        p=NDJSONFinal()
        rows=[
            {"type":"control","detail":{"kind":"conversation-id","conversationId":CID}},
            {"type":"control","detail":{"kind":"assistant-content-started","messageId":MID}},
            {"type":"content","messageId":MID,"revision":1,"mode":"replace","markdown":"","status":"streaming"},
            {"type":"content","messageId":MID,"revision":2,"baseRevision":1,"mode":"append","markdown":"","status":"complete"},
            {"type":"control","detail":{"kind":"terminal-received"}},{"type":"end"}]
        for row in rows:p.record(row)
        with self.assertRaisesRegex(StreamError,"NDJSON_EMPTY_PUBLIC_TEXT"):p.result()
if __name__=="__main__":unittest.main()
