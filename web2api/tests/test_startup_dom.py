import json
import unittest
from runtime.startup_dom import empty_home, prepare_composer


def blank():
    return dict(home=True, ready='complete', body=True, text_chars=0, main_count=0,
                editor_count=0, message_count=0, dialog_count=0)


class Driver:
    _owns_target = True
    _current_conv_id = None
    def __init__(self, state=None, recovers=True):
        self.state = blank() if state is None else state
        self.recovers = recovers
        self.reloads = 0
        self.ready = False
    async def _has_composer(self):
        return self.ready
    async def _js_strict(self, _):
        return json.dumps(self.state)
    async def _cdp(self, method, params):
        assert method == 'Page.reload' and params == {}
        self.reloads += 1
        self.ready = self.recovers


class StartupDOMTests(unittest.IsolatedAsyncioTestCase):
    async def prepare(self, driver):
        return await prepare_composer(driver, timeout=.05, empty_wait=.005, poll_interval=.001)
    async def test_ready_page_never_reloaded(self):
        d=Driver(); d.ready=True
        self.assertTrue(await self.prepare(d)); self.assertEqual(d.reloads,0)
    async def test_empty_home_recovers_once(self):
        d=Driver()
        self.assertTrue(await self.prepare(d)); self.assertEqual(d.reloads,1)
    async def test_still_empty_stops_without_reload_loop(self):
        d=Driver(recovers=False)
        self.assertFalse(await self.prepare(d)); self.assertEqual(d.reloads,1)
    async def test_loading_login_challenge_and_conversation_not_reloaded(self):
        for change in ({'ready':'loading'},{'text_chars':40},{'dialog_count':1},
                       {'message_count':2},{'home':False},{'body':False},
                       {'main_count':1},{'editor_count':1}):
            with self.subTest(change=change):
                d=Driver(blank()|change)
                self.assertFalse(await self.prepare(d)); self.assertEqual(d.reloads,0)
    async def test_unowned_or_existing_conversation_not_reloaded(self):
        for attribute,value in (('_owns_target',False),('_current_conv_id','existing-conversation')):
            d=Driver(); setattr(d,attribute,value)
            self.assertFalse(await self.prepare(d)); self.assertEqual(d.reloads,0)
    def test_missing_diagnostic_fields_are_not_empty_evidence(self):
        self.assertFalse(empty_home({}))
        s=blank(); del s['message_count']; self.assertFalse(empty_home(s))
