"""Optional real local Chromium integration test. No external site or account."""
import asyncio, contextlib, json, os, shutil, socket, subprocess, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen
import websockets
from runtime.stream_capture import NetworkTurn
from test_stream_capture import wire

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(b'<html><body>Local test fixture</body></html>')
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length',0)))
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Cache-Control','no-cache');self.end_headers()
        raw=wire()
        for i in range(0,len(raw),71):
            self.wfile.write(raw[i:i+71]);self.wfile.flush();time.sleep(.02)

class Driver:
    def __init__(self,ws):self.ws=ws;self._cdp_event_handlers={};self.pending={};self.seq=0
    async def _cdp(self,name,params=None,timeout=10):
        self.seq+=1;i=self.seq;f=asyncio.get_running_loop().create_future();self.pending[i]=f
        try:
            await self.ws.send(json.dumps({'id':i,'method':name,'params':params or {}}));return await asyncio.wait_for(f,timeout)
        finally:self.pending.pop(i,None)
    async def read(self):
        async for raw in self.ws:
            m=json.loads(raw)
            if 'id' in m:
                f=self.pending.get(m['id']);
                if f and not f.done():
                    if 'error' in m:f.set_exception(RuntimeError(m['error'].get('message')))
                    else:f.set_result(m.get('result',{}))
            else:
                h=self._cdp_event_handlers.get(m.get('method'))
                if h:h(m)

async def run(url):
    async with websockets.connect(url,max_size=32*1024*1024) as ws:
        d=Driver(ws);reader=asyncio.create_task(d.read());scope=SimpleNamespace(future=asyncio.get_running_loop().create_future())
        def match(m):
            p=m.get('params',{});r=p.get('request',{})
            if r.get('method')=='POST' and r.get('url','').endswith('/events') and not scope.future.done():scope.future.set_result(SimpleNamespace(uuid='local-fixture-user',request_id=p['requestId']))
        d._cdp_event_handlers['Network.requestWillBeSent']=match
        t=NetworkTurn(d,scope);t.attach()
        try:
            await d._cdp('Network.enable')
            for _ in range(100):
                state=await d._cdp('Runtime.evaluate',{'expression':"document.readyState + ' ' + location.href"})
                if state.get('result',{}).get('value','').startswith('complete http://127.0.0.1:'):break
                await asyncio.sleep(.05)
            else:raise RuntimeError('Fixture document not loaded: '+str(state))
            ret=await d._cdp('Runtime.evaluate',{'expression':"void fetch('/events',{method:'POST',body:'fixture'}).then(r=>r.text())"})
            if ret.get('exceptionDetails'):raise RuntimeError(str(ret['exceptionDetails']))
            await asyncio.wait_for(asyncio.shield(scope.future),5)
            result=await t.wait(10)
            assert result['text']=='한글 42',result
            assert t.raw.events or t.event.events
            print('LOCAL_CHROMIUM_PASS',json.dumps({'text':result['text'],'raw_events':t.raw.events,'eventsource_events':t.event.events,'response':t.response},ensure_ascii=False))
        finally:
            t.close();reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):await reader

def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    with tempfile.TemporaryDirectory() as profile:
        exe=shutil.which('chromium') or shutil.which('google-chrome')
        if not exe:raise RuntimeError('Chromium missing')
        # Only the isolated local synthetic fixture; deployment sandbox is unchanged.
        args=[exe,'--headless=new','--remote-debugging-port=0','--user-data-dir='+profile,'--no-first-run','--disable-dev-shm-usage','--disable-background-networking','--no-proxy-server']
        if os.geteuid()==0:args+=['--no-sandbox']
        args+=[f'http://127.0.0.1:{server.server_port}/']
        p=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                fp=Path(profile)/'DevToolsActivePort'
                if fp.exists():break
                if p.poll() is not None:raise RuntimeError('Chromium exited')
                time.sleep(.05)
            else:raise RuntimeError('DevTools not ready')
            port=fp.read_text().splitlines()[0];pages=[]
            for _ in range(80):
                try:
                    with urlopen(f'http://127.0.0.1:{port}/json/list',timeout=1) as f:pages=json.load(f)
                    page=next((x for x in pages if x.get('url','').startswith(f'http://127.0.0.1:{server.server_port}/')),None)
                    if page:break
                except Exception:pass
                time.sleep(.05)
            else:raise RuntimeError('Local test page missing')
            asyncio.run(run(page['webSocketDebuggerUrl']))
        finally:
            p.terminate()
            try:p.wait(5)
            except subprocess.TimeoutExpired:p.kill();p.wait()
            server.shutdown()
if __name__=='__main__':main()
