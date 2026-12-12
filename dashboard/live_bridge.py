#!/usr/bin/env python3
"""Mac read-only status bridge. Only the fixed local status collector is executed."""
import json,os,pathlib,subprocess,sys,tempfile,time,urllib.request,urllib.error
ROOT=pathlib.Path.home()/'HITEL-Dashboard-Refresh'
URL=(ROOT/'relay-url').read_text().strip().rstrip('/')
TOKEN=(ROOT/'bridge.token').read_text().strip()
def rpc(path,data=None,timeout=25):
    b=None if data is None else json.dumps(data,ensure_ascii=False).encode()
    req=urllib.request.Request(URL+path,data=b,headers={'Authorization':'Bearer '+TOKEN,'Content-Type':'application/json','Accept':'application/json'},method='GET' if data is None else 'POST')
    with urllib.request.urlopen(req,timeout=timeout) as r:return json.load(r)
def collect():
    with tempfile.TemporaryDirectory(prefix='hitel-live-status-') as d:
        subprocess.run([sys.executable,str(ROOT/'collect_status.py'),d],check=True,capture_output=True,timeout=50)
        obj=json.loads((pathlib.Path(d)/'status.json').read_text())
        assert {x['id'] for x in obj['projects']}=={'land','place','kyobo','scribd'}
        obj.pop('run_id',None)
        return obj
def main():
    while True:
        try:
            reply=rpc('/worker/poll',timeout=25)
            rid=reply.get('request_id')
            if not rid:
                time.sleep(0.25)
                continue
            try:
                obj=collect()
                rpc('/worker/submit',{'request_id':rid,'snapshot':obj})
                print('LIVE_REFRESH_OK',rid,obj['sampled_at'],flush=True)
            except Exception as exc:
                try:rpc('/worker/submit',{'request_id':rid,'error':type(exc).__name__})
                except Exception:pass
                print('LIVE_REFRESH_ERROR',type(exc).__name__,flush=True)
        except Exception as exc:
            print('RELAY_CONNECTION_ERROR',type(exc).__name__,flush=True)
            time.sleep(5)
if __name__=='__main__':main()
