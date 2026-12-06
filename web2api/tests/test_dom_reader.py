"""Regression cases for DOM turn ownership and completion; not live E2E."""
import copy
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
if __name__=="__main__":unittest.main()
