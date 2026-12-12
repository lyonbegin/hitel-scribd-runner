#!/usr/bin/env python3
"""Read-only dashboard listener; never starts/stops collectors or exposes raw logs."""
import json, os, pathlib, re, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
ROOT=pathlib.Path(__file__).resolve().parent
ORIGIN='https://lyonbegin.github.io'
LOCK=threading.Lock()
LAST=0.0
UUID=re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def reply(self,code,obj):
        data=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Access-Control-Allow-Origin',ORIGIN)
        self.send_header('Vary','Origin')
        self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        global LAST
        u=urlsplit(self.path)
        if u.path=='/health':
            return self.reply(200,{'ok':True})
        if u.path!='/api/status':
            return self.reply(404,{'error':'NOT_FOUND'})
        if self.headers.get('Origin')!=ORIGIN:
            return self.reply(403,{'error':'ORIGIN_NOT_ALLOWED'})
        qs=parse_qs(u.query)
        rid=qs.get('request_id',[''])[0]
        if not UUID.fullmatch(rid):
            return self.reply(400,{'error':'INVALID_REQUEST_ID'})
        if not LOCK.acquire(blocking=False):
            return self.reply(429,{'error':'QUERY_BUSY'})
        try:
            if time.monotonic()-LAST<2:return self.reply(429,{'error':'QUERY_COOLDOWN'})
            LAST=time.monotonic()
            with tempfile.TemporaryDirectory(prefix='hitel-status-') as d:
                subprocess.run([sys.executable,str(ROOT/'collect_status.py'),d],check=True,capture_output=True,timeout=50)
                data=json.loads((pathlib.Path(d)/'status.json').read_text())
            if data.get('schema')!=1 or {p['id'] for p in data.get('projects',[])}!={'land','place','kyobo','scribd'}:
                raise ValueError('invalid snapshot')
            data['request_id']=rid
            print('LIVE_QUERY_OK',rid,data['sampled_at'],flush=True)
            self.reply(200,data)
        except Exception as exc:
            print('LIVE_QUERY_ERROR',type(exc).__name__,flush=True)
            self.reply(503,{'error':'MAC_STATUS_QUERY_FAILED'})
        finally:LOCK.release()
if __name__=='__main__':
    print('DASHBOARD_READONLY_READY',flush=True)
    ThreadingHTTPServer(('127.0.0.1',18784),Handler).serve_forever()
