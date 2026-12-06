import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from server.app import create_app, PREFIX

class PagesCorsTests(unittest.TestCase):
    def test_cors_only_for_page_room_api(self):
        with tempfile.TemporaryDirectory() as root,TestClient(create_app(Path(root)/'db')) as c:
            task='pages-test-task'
            c.put('/admin/tasks/'+task,json={'enabled':True}).raise_for_status()
            path=PREFIX+'/isolated/tasks/'+task+'/rooms'
            origin='https://lyonbegin.github.io'
            headers={'Origin':origin,'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type'}
            preflight=c.options(path,headers=headers)
            self.assertEqual(preflight.status_code,200)
            self.assertEqual(preflight.headers['access-control-allow-origin'],origin)
            self.assertEqual(c.get(path,headers={'Origin':origin}).headers['access-control-allow-origin'],origin)
            self.assertNotIn('access-control-allow-origin',c.get('/admin/tasks',headers={'Origin':origin}).headers)
            self.assertNotIn('access-control-allow-origin',c.options('/worker/manager/room',headers=headers).headers)
            self.assertEqual(c.options(path,headers=headers|{'Origin':'https://untrusted.example'}).status_code,400)
            self.assertNotIn('access-control-allow-origin',c.get(path,headers={'Origin':'https://untrusted.example'}).headers)
