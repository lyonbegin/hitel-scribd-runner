"""Start one API, one X display, one browser bootstrap adapter, one central room manager."""
import json, os, signal, subprocess, sys, time
from pathlib import Path
from runtime.worker import call, LOCAL
children=[]; stopping=False

def report_process(name,p,stage):
    print(json.dumps({'event':'PROCESS_'+stage,'component':name,'pid':p.pid,'returncode':p.poll()},ensure_ascii=True),flush=True)

def stop(signum=None,frame=None):
    global stopping
    stopping=True
    for p in reversed(children):
        if p.poll() is None:
            try: p.terminate()
            except ProcessLookupError: pass

def launch(cmd,env=None,name=None):
    p=subprocess.Popen(cmd,env=env); children.append(p)
    p.component=name or Path(cmd[0]).name
    report_process(p.component,p,'STARTED')
    return p

def main():
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    task=os.environ.get('HITEL_TASK_ID','artemis-web2-20261129'); os.environ['HITEL_TASK_ID']=task
    data=Path(os.environ.get('HITEL_DATA_DIR','/data')).resolve()
    data.mkdir(mode=0o700,parents=True,exist_ok=True)
    (data/'chrome-profile').mkdir(mode=0o700,exist_ok=True)
    os.environ['HITEL_ROOM_MANAGER']='1'
    os.environ.setdefault('HITEL_DB',str(data/'hitel.sqlite3'))
    os.environ.setdefault('HITEL_WORKER_STATE',str(data/'worker-journal'))
    # The local adapter is loopback-only and has no configured API key.
    os.environ.pop('W2A_API_KEYS',None)
    os.environ['DISPLAY']=':99'
    xv=launch(['Xvfb',':99','-screen','0','1280x900x24','-nolisten','tcp','-noreset'])
    for _ in range(50):
        if Path('/tmp/.X11-unix/X99').exists(): break
        if xv.poll() is not None:
            report_process(xv.component,xv,'EXITED');raise RuntimeError('Xvfb exited')
        time.sleep(.2)
    else: raise RuntimeError('X display did not start')
    api=launch([sys.executable,'-m','uvicorn','server.main:app','--host',os.environ.get('HITEL_API_HOST','0.0.0.0'),'--port','8080','--workers','1','--no-access-log'],name='api')
    for _ in range(40):
        if api.poll() is not None:
            report_process(api.component,api,'EXITED');raise RuntimeError('API exited')
        try:
            if call(LOCAL,'/health').get('status')=='ok': break
        except Exception: pass
        time.sleep(1)
    else: raise RuntimeError('API not healthy')
    current=call(LOCAL,'/admin/tasks')
    if not any(t.get('id')==task for t in current['tasks']):
        call(LOCAL,'/admin/tasks/'+task,body={'enabled':True},method='PUT')
    # Do not automatically re-enable a task disabled by the operator.
    config={'chrome_path':os.environ.get('HITEL_CHROME_PATH','/usr/bin/chromium'),'user_data_dir':str(data/'chrome-profile'),'headless':False,
        'host':'127.0.0.1','port':18080,'cdp_port':9222,'tab_mode':'owned','parallel_tabs':False,
        'request_timeout':1000,'detector_hard_timeout_seconds':900}
    path=data/'upstream.json';path.write_text(json.dumps(config),encoding='utf-8');path.chmod(0o600)
    adapter=launch(['chatgpt-web2api','start','--config',str(path)],name='adapter')
    worker=launch([sys.executable,'-m','runtime.room_manager'],name='worker')
    notified=False
    while not stopping:
        for process in (api,xv,worker):
            if process.poll() is not None:
                report_process(process.component,process,'EXITED')
                raise RuntimeError('Core service exited: '+process.component)
        if adapter.poll() is not None and not notified:
            report_process(adapter.component,adapter,'EXITED')
            print('Upstream stopped. API remains available for diagnosis only.',flush=True);notified=True
        time.sleep(2)
if __name__=='__main__':
    try: main()
    finally:
        stop()
        for p in children:
            try: p.wait(timeout=8)
            except subprocess.TimeoutExpired: p.kill();p.wait()
            report_process(p.component,p,'REAPED')
