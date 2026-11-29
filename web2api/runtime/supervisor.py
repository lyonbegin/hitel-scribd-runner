"""Start one API, one X display, one upstream adapter, one queue worker."""
import json, os, signal, subprocess, sys, time
from pathlib import Path
from runtime.worker import call, LOCAL
children=[]; stopping=False

def stop(signum=None,frame=None):
    global stopping
    stopping=True
    for p in reversed(children):
        if p.poll() is None:
            try: p.terminate()
            except ProcessLookupError: pass

def launch(cmd,env=None):
    p=subprocess.Popen(cmd,env=env); children.append(p);return p

def main():
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    task=os.environ.get('HITEL_TASK_ID','artemis-web2-20261129'); os.environ['HITEL_TASK_ID']=task
    # The local adapter is loopback-only and has no configured API key.
    os.environ.pop('W2A_API_KEYS',None)
    os.environ['DISPLAY']=':99'
    xv=launch(['Xvfb',':99','-screen','0','1280x900x24','-nolisten','tcp','-noreset'])
    for _ in range(50):
        if Path('/tmp/.X11-unix/X99').exists(): break
        if xv.poll() is not None: raise RuntimeError('Xvfb exited')
        time.sleep(.2)
    else: raise RuntimeError('X display did not start')
    api=launch([sys.executable,'-m','uvicorn','server.main:app','--host','0.0.0.0','--port','8080','--workers','1','--no-access-log'])
    for _ in range(40):
        if api.poll() is not None: raise RuntimeError('API exited')
        try:
            if call(LOCAL,'/health').get('status')=='ok': break
        except Exception: pass
        time.sleep(1)
    else: raise RuntimeError('API not healthy')
    current=call(LOCAL,'/admin/tasks')
    if not any(t.get('id')==task for t in current['tasks']):
        call(LOCAL,'/admin/tasks/'+task,body={'enabled':True},method='PUT')
    # Do not automatically re-enable a task disabled by the operator.
    config={'chrome_path':'/usr/bin/chromium','user_data_dir':'/data/chrome-profile','headless':False,
        'host':'127.0.0.1','port':18080,'cdp_port':9222,'tab_mode':'owned','parallel_tabs':False,
        'request_timeout':1000,'detector_hard_timeout_seconds':900}
    path=Path('/tmp/hitel-upstream.json');path.write_text(json.dumps(config),encoding='utf-8');path.chmod(0o600)
    adapter=launch(['chatgpt-web2api','start','--config',str(path)])
    worker=launch([sys.executable,'-m','runtime.worker'])
    notified=False
    while not stopping:
        if api.poll() is not None or xv.poll() is not None or worker.poll() is not None:
            raise RuntimeError('Core service exited')
        if adapter.poll() is not None and not notified:
            print('Upstream stopped. API remains available. Inspect logs and authenticate normally before restarting machine.',flush=True);notified=True
        time.sleep(2)
if __name__=='__main__':
    try: main()
    finally:
        stop()
        for p in children:
            try: p.wait(timeout=8)
            except subprocess.TimeoutExpired: p.kill();p.wait()
