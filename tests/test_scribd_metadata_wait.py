import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/zocbo'))
import scribd_viewer_pdf as viewer

class MetadataWait(unittest.IsolatedAsyncioTestCase):
    async def test_supported_playwright_evaluate_api(self):
        class Page:
            async def evaluate(self, expression, arg):
                assert expression == viewer.METADATA_WAIT_JS
                assert arg == 30000
                return {'id':'123','expected':2,'ids':[1,2]}
            async def wait_for_function(self,*args,**kwargs):
                raise AssertionError('metadata must use the actual MutationObserver, not a polling option')
        result=await viewer.read_metadata(Page(),'123',30)
        self.assertEqual(result['expected'],2)

    @unittest.skipUnless(shutil.which('node'),'Node is required for the JavaScript regression')
    async def test_production_observer_events_and_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'wait.json'
            path.write_text(json.dumps(viewer.METADATA_WAIT_JS),encoding='utf-8')
            result=await asyncio.to_thread(subprocess.run,
                ['node',str(ROOT/'tests/test_metadata_observer.cjs'),str(path)],
                capture_output=True,text=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('METADATA_OBSERVER_OK',result.stdout)
