"""V8: viewer page-load events -> bounded streamed image downloads -> local PDF."""
from __future__ import annotations
import asyncio, contextlib, hashlib, json, os, re, signal, sys, time, uuid
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, unquote
import httpx
from PIL import Image

VERSION = '8.3'
SCHEMA = 5
PAGE_SELECTOR = '.outer_page[id^="outer_page_"]'

DELETION_JS = r'''() => {
  const visible = e => {
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && c.display !== 'none' && c.visibility === 'visible';
  };
  const heading = [...document.querySelectorAll('h1,h2,h3,[role="heading"]')]
    .find(e => visible(e) && /^deletion notice$/i.test(e.textContent.trim()));
  if (!heading) return false;
  return /\bthe document\s+[^\n]{1,500}\s+has been deleted\b/i.test(document.body.innerText.replace(/\s+/g,' '));
}'''

class DocumentDeletedError(RuntimeError):
    pass

METADATA_JS = r'''() => {
  const node = document.querySelector('script[data-hypernova-key="doc_page"]');
  let doc = {};
  if (node) {
    try { doc = JSON.parse(node.textContent.replace(/^\s*<!--/, '').replace(/-->\s*$/, '')).wordDocument || {}; }
    catch (_) {}
  }
  const ids = Array.from(document.querySelectorAll('.outer_page[id^="outer_page_"]'), e => Number(e.id.slice(11))).sort((a,b)=>a-b);
  return {id: String(doc.id || ''), title: doc.title || document.querySelector('meta[property="og:title"]')?.content || document.title,
          canonical: document.querySelector('link[rel="canonical"]')?.href || document.querySelector('meta[property="og:url"]')?.content || location.href,
          expected: Number(doc.page_count || 0), dimensions: doc.page_dimensions || null, ids};
}'''

def legacy_filename(document_id: str, suggested_filename: str) -> str:
    """Identical normalization/prefix/110-character limit to the original saver."""
    safe = re.sub(r"[^\w.\-가-힣]+", "_", suggested_filename)[:110]
    return document_id + "_" + (safe or "document.pdf")

def output_filename(item: dict) -> str:
    # Actual baseline CSV URLs match the user's saved filenames, including
    # case and hyphens. Do not use original_title (which changes both).
    document_id = str(item['document_id'])
    path = urlparse(item['original_url']).path
    match = re.fullmatch(r'/document/' + re.escape(document_id) + r'/([^/]+)/?', path)
    if not match:
        raise ValueError('DOCUMENT_FILENAME_SLUG_MISSING')
    suggested = document_id + '-' + unquote(match.group(1)) + '.pdf'
    return legacy_filename(document_id, suggested)

def atomic_json(path: Path, value, durable=True):
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
        if durable:
            os.fsync(f.fileno())
    os.replace(temp, path)

def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()

def valid_page(path: Path, record: dict) -> bool:
    try:
        if path.stat().st_size != record['bytes'] or digest(path) != record['sha256']:
            return False
        with Image.open(path) as image:
            if list(image.size) != record['pixels']:
                return False
            image.verify()
        return True
    except (OSError, ValueError, KeyError):
        return False

METADATA_WAIT_JS = """timeoutMs => new Promise((resolve, reject) => {
  let observer = null, timer = null, done = false;
  const finish = (value, error) => {
    if (done) return;
    done = true;
    observer?.disconnect();
    if (timer !== null) clearTimeout(timer);
    if (window.__hitelCancelMetadata === cancel) delete window.__hitelCancelMetadata;
    if (error) reject(error); else resolve(value);
  };
  const cancel = () => finish({cancelled:true});
  window.__hitelCancelMetadata = cancel;
  const check = () => {
    try {
      if ((""" + DELETION_JS + """)()) return finish({deleted:true});
      const meta = (""" + METADATA_JS + """)();
      if (meta.expected > 0 && meta.ids.length === meta.expected &&
          meta.ids.every((n,i)=>n===i+1)) finish(meta);
    } catch (error) { finish(null, error); }
  };
  observer = new MutationObserver(check);
  observer.observe(document, {subtree:true, childList:true, characterData:true, attributes:true});
  timer = setTimeout(() => finish(null, new Error('PAGE_MANIFEST_NOT_READY')), timeoutMs);
  check();
})"""

def valid_record(cache, record):
    records = record.get('images', [])
    return bool(records) and all(
        Path(r.get('file', '')).name == r.get('file') and valid_page(cache / r['file'], r)
        for r in records)

# Each promise observes the target page and returns its actual image addresses.
# No global Python binding, scrolling, viewport scoring or guessed image URLs.
PAGE_EVENT_JS = """({number, timeoutMs}) => new Promise((resolve,reject) => {
  const manager=window.docManager, outer=document.getElementById('outer_page_'+number);
  const model=manager?.pages?.[number];
  if(!outer) return reject(Error('PAGE_CONTAINER_MISSING'));
  let observer=null, timer=null, settled=false;
  const failed = event => {if(Number(event?.pageNum)===number)finish(null,Error('PAGE_LOAD_FAILED'))};
  let listening=false;
  const finish=(value,error)=>{
    if(settled)return; settled=true;observer?.disconnect();clearTimeout(timer);
    if(listening)try{manager.removeEvent('pageLoadFailed',failed)}catch(_){}
    error ? reject(error) : resolve(value);
  };
  function check(){
    try {
      if ((""" + DELETION_JS + """)())return finish({deleted:true});
      const root=outer.querySelector('.newpage');if(!root)return;
      const images=[...root.querySelectorAll('img')];if(!images.length)return;
      const urls=images.map(img=>{
        const orig=img.getAttribute('orig');
        // Use the viewer's own domain substitution and current request token.
        if(orig && typeof manager?.subImageSrc==='function')return manager.subImageSrc(orig);
        return img.currentSrc || img.getAttribute('src');
      });
      if(urls.some(u=>!u))return;
      const sources=urls.map(u=>new URL(u,document.baseURI).href);
      if(sources.some(u=>!/^https?:\\/\\//.test(u)))return finish(null,Error('UNSUPPORTED_IMAGE_URL'));
      const width=Math.round(root.offsetWidth || outer.clientWidth || root.getBoundingClientRect().width);
      const height=Math.round(root.offsetHeight || outer.clientHeight || root.getBoundingClientRect().height);
      const items=images.map(img=>{
        const style=getComputedStyle(img);
        const clip=(style.clip||'').match(/rect\\(([^,]+),\\s*([^,]+),\\s*([^,]+),\\s*([^\\)]+)\\)/);
        const value=v=>v==='auto' ? null : Number.parseFloat(v);
        return {left:img.offsetLeft,top:img.offsetTop,width:img.offsetWidth,height:img.offsetHeight,
                clip:clip ? clip.slice(1).map(value) : null};
      });
      finish({sources,layout:{width,height,items}});
    }catch(error){finish(null,error)}
  }
  observer=new MutationObserver(check);
  observer.observe(document,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['src','srcset','orig']});
  timer=setTimeout(()=>finish(null,Error('PAGE_IMAGES_TIMEOUT')),timeoutMs);
  if(manager?.addEvent && manager?.removeEvent){try{manager.addEvent('pageLoadFailed',failed);listening=true}catch(_){}}
  check();
  if(settled)return;
  if(!outer.querySelector('.newpage')){
    if(!model || typeof model.load!=='function')return finish(null,Error('VIEWER_PAGE_LOADER_UNAVAILABLE'));
    if(!model.currentlyLoading){
      try{const pending=model.load();if(pending?.catch)pending.catch(e=>finish(null,e));}
      catch(error){finish(null,error)}
    }
  }
})"""

PAGE_RELEASE_JS = """number => {
  const outer=document.getElementById('outer_page_'+number);
  const root=outer?.querySelector('.newpage');
  if(root)root.remove();
  return true;
}"""

class TabSafetyError(RuntimeError):
    pass

class TerminalDashboard:
    def __init__(self,slots=3):
        self.slots=slots;self.targets=[];self.rows={};self.rendered=False
        self.last_render=0
        self.enabled=sys.stdout.isatty()
        if self.enabled and os.name=='nt':
            try:
                import ctypes
                handle=ctypes.windll.kernel32.GetStdHandle(-11);mode=ctypes.c_uint()
                if ctypes.windll.kernel32.GetConsoleMode(handle,ctypes.byref(mode)):
                    ctypes.windll.kernel32.SetConsoleMode(handle,mode.value|4)
            except Exception:pass
    def update(self,stage,document_id,data):
        if not self.enabled:return
        if stage=='TAB_ASSIGNED':
            target=data.get('target_id','')
            if target not in self.targets and len(self.targets)<self.slots:self.targets.append(target)
            self.rows[target]={'document_id':document_id,'name':document_id,'page':0,'total':0,'status':'열기'}
        row=next((r for r in self.rows.values() if r['document_id']==document_id),None)
        if row:
            if stage=='DOCUMENT_NAME':row.update(name=data.get('file') or document_id,status='준비')
            elif stage=='VIEWER_READY':row.update(total=int(data.get('total',0)),status='수신')
            elif stage=='PAGE_SAVED':row.update(page=int(data.get('page',0)),total=int(data.get('total',0)),status='수신')
            elif stage=='IMAGE_RETRY':row['status']='재시도'
            elif stage=='IMAGE_FAILED':row['status']='이미지 실패'
            elif stage=='PDF_BUILD':row['status']='PDF 생성'
            elif stage=='PDF_SAVED':row.update(page=row['total'],status='완료')
            elif stage=='DOCUMENT_END':
                statuses={'pdf_saved_on_pc':'완료','document_deleted':'삭제 문서','viewer_failed':'실패'}
                row['status']=statuses.get(data.get('status'),data.get('status') or '종료')
        urgent=stage in ('TAB_BUDGET','TAB_ASSIGNED','DOCUMENT_NAME','VIEWER_READY','IMAGE_RETRY',
                         'IMAGE_FAILED','PDF_SAVED','DOCUMENT_END','TAB_RESET_FAILED')
        if urgent or (stage=='PAGE_SAVED' and time.monotonic()-self.last_render>=.5):
            self.render()
    def render(self):
        lines=['현재 작업 중인 문서']
        for index in range(self.slots):
            row=self.rows.get(self.targets[index]) if index<len(self.targets) else None
            if not row:
                lines.append(f'{index+1} [--------------------] 대기 중')
                continue
            page=row['page'];total=row['total'];fraction=min(1,page/total) if total else 0
            filled=int(fraction*20);bar='#'*filled+'-'*(20-filled)
            lines.append(f"{index+1} [{bar}] {fraction:6.1%} {page:>4}/{total:<4} | {row['name']} | {row['status']}")
        width=120
        try:width=os.get_terminal_size().columns
        except OSError:pass
        if self.rendered:sys.stdout.write(f'\x1b[{len(lines)}A')
        for line in lines:sys.stdout.write('\r\x1b[2K'+line[:max(20,width-1)]+'\n')
        sys.stdout.flush();self.rendered=True;self.last_render=time.monotonic()

class StageLog:
    def __init__(self, work):
        self.path=Path(work)/'viewer-events.jsonl'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.run_id=uuid.uuid4().hex[:12]
        self.source_sha=digest(Path(__file__))
        self.dashboard=TerminalDashboard(3)
    def emit(self, stage, document_id='', **data):
        self.dashboard.update(stage,document_id,data)
        logged={'DOCUMENT_START','DOCUMENT_END','DOCUMENT_CANCELLED','IMAGE_RETRY','IMAGE_FAILED',
                'TAB_RESET_FAILED','POPUP_CLOSE_FAILED','TAB_STATE_CHANGED','TAB_REPLACED','TAB_REPLACE_FAILED'}
        if stage not in logged:return
        record={'utc':datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                'pid':os.getpid(),'run_id':self.run_id,'version':VERSION,
                'source_sha256':self.source_sha,'stage':stage,'document_id':document_id,**data}
        with self.path.open('a',encoding='utf-8') as f:
            f.write(json.dumps(record,ensure_ascii=False)+'\n');f.flush()

class SingleInstance:
    """OS-owned advisory lock; survives stale files but releases on process exit."""
    def __init__(self, work):self.path=Path(work)/'viewer-run.lock';self.file=None
    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.file=self.path.open('a+b');self.file.seek(0);self.file.write(b' ');self.file.flush();self.file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.file.close();self.file=None
            raise RuntimeError('ALREADY_RUNNING: 기존 저장 프로그램이 실행 중입니다.') from None
        return self
    def __exit__(self,*args):
        if self.file:self.file.close();self.file=None

async def bounded(awaitable, seconds, stage):
    try:return await asyncio.wait_for(awaitable,seconds)
    except TimeoutError:raise TimeoutError(stage+'_TIMEOUT') from None

class TabPool:
    """Keeps exactly three owned work tabs and reassigns each one immediately."""
    def __init__(self,context,work,log,limit=3):
        self.context=context;self.work=Path(work);self.log=log;self.limit=limit
        self.registry=self.work/'viewer-tabs.json';self.pages={};self.queue=asyncio.Queue();self.fatal=None;self.popup_tasks=set()
    async def target_id(self,page):
        session=await bounded(self.context.new_cdp_session(page),5,'TAB_SESSION')
        try:return (await bounded(session.send('Target.getTargetInfo'),5,'TAB_ID'))['targetInfo']['targetId']
        finally:
            with contextlib.suppress(Exception):await bounded(session.detach(),2,'TAB_DETACH')
    def persist(self):
        atomic_json(self.registry,{'tabs':[{'target_id':i,'document_id':r['doc']} for i,r in self.pages.items()]})
    async def force_close(self,page,target):
        try:await bounded(page.close(),5,'TAB_CLOSE')
        except Exception:
            session=await bounded(self.context.browser.new_browser_cdp_session(),3,'BROWSER_SESSION')
            try:await bounded(session.send('Target.closeTarget',{'targetId':target}),3,'TARGET_CLOSE')
            finally:
                with contextlib.suppress(Exception):await bounded(session.detach(),2,'TAB_DETACH')
        if not page.is_closed():raise TabSafetyError('TAB_CLOSE_UNCONFIRMED: 새 작업을 시작하지 않습니다.')
    def popup(self,page):
        async def close_popup():
            try:
                target=await self.target_id(page)
                await self.force_close(page,target)
                self.log.emit('POPUP_CLOSED',target_id=target)
            except Exception as exc:
                self.fatal='POPUP_CLOSE_FAILED'
                self.log.emit('POPUP_CLOSE_FAILED',error=type(exc).__name__)
        task=asyncio.create_task(close_popup());self.popup_tasks.add(task)
        task.add_done_callback(self.popup_tasks.discard)
    async def open_worker(self):
        page=await bounded(self.context.new_page(),10,'TAB_OPEN')
        try:tid=await self.target_id(page)
        except BaseException:
            await bounded(page.close(),5,'UNREGISTERED_TAB_CLOSE');raise
        page.on('popup',self.popup)
        self.pages[tid]={'page':page,'doc':''};self.persist()
        return tid,page
    async def replace_worker(self,tid,doc):
        self.pages.pop(tid,None);self.persist()
        new_tid,new_page=await self.open_worker()
        self.log.emit('TAB_REPLACED',doc,old_target=tid,new_target=new_tid)
        return new_tid,new_page
    async def start(self):
        # Recover only target IDs registered by this saver, and only if the user
        # has not navigated them to another document/site.
        old=[]
        if self.registry.exists():
            try:old=json.loads(self.registry.read_text(encoding='utf-8')).get('tabs',[])
            except (ValueError,OSError):pass
        old_by_id={r['target_id']:r.get('document_id','') for r in old}
        for page in (list(self.context.pages) if old_by_id else []):
            # Existing CDP pages can disappear while Chrome finishes attaching.
            # Inspect only when there are owned tabs to recover; never fail the
            # whole run merely because an unrelated existing page disappeared.
            if page.is_closed():continue
            try:tid=await self.target_id(page)
            except Exception as exc:
                if page.is_closed() or 'no object with guid page@' in str(exc):
                    self.log.emit('EXISTING_TAB_UNAVAILABLE')
                    continue
                raise
            if tid in old_by_id:
                doc=old_by_id[tid];path=urlparse(page.url).path
                if page.url=='about:blank' or (doc and re.match(r'^/(?:document|read)/'+re.escape(doc)+r'(?:/|$)',path) and urlparse(page.url).hostname in ('scribd.com','www.scribd.com')):
                    await self.force_close(page,tid);self.log.emit('STALE_TAB_CLOSED',doc,target_id=tid)
        existing=len(self.context.pages);capacity=self.limit
        self.log.emit('TAB_BUDGET',existing_tabs=existing,worker_tabs=capacity,total_tabs_after=existing+capacity)
        try:
            for _ in range(capacity):
                tid,page=await self.open_worker();self.queue.put_nowait((tid,page))
        except BaseException:
            await self.close();raise
        return len(self.pages)
    @contextlib.asynccontextmanager
    async def lease(self,doc):
        if self.fatal:raise TabSafetyError(self.fatal)
        tid,page=await self.queue.get()
        if page.is_closed():
            tid,page=await self.replace_worker(tid,doc)
        try:
            self.pages[tid]['doc']=doc;self.persist();self.log.emit('TAB_ASSIGNED',doc,target_id=tid)
            yield page
        finally:
            if page.is_closed():
                try:tid,page=await self.replace_worker(tid,doc)
                except Exception as exc:
                    self.log.emit('TAB_REPLACE_FAILED',doc,error=type(exc).__name__)
                    if not any(not row['page'].is_closed() for row in self.pages.values()):
                        self.fatal='TAB_REPLACE_FAILED';raise TabSafetyError(self.fatal) from None
                    page=None
            if page is not None:self.queue.put_nowait((tid,page))
    async def close(self):
        failures=[]
        if self.popup_tasks:
            try:await bounded(asyncio.gather(*self.popup_tasks,return_exceptions=True),10,'POPUP_CLEANUP')
            except Exception:failures.append('POPUP_CLEANUP_TIMEOUT')
        for tid,row in list(self.pages.items()):
            try:
                if not row['page'].is_closed():await self.force_close(row['page'],tid)
                del self.pages[tid]
            except Exception as exc:failures.append(type(exc).__name__)
        self.persist()
        if failures:raise TabSafetyError('TAB_CLEANUP_FAILED: '+','.join(failures))

async def run_child(job, directory, timeout):
    """Bound expensive decoding/PDF work in a killable process, not a thread."""
    token=uuid.uuid4().hex
    spec=Path(directory)/('job-'+token+'.json');out=Path(directory)/('result-'+token+'.json')
    atomic_json(spec,{**job,'result':str(out)})
    proc=None
    try:
        proc=await asyncio.create_subprocess_exec(sys.executable,str(Path(__file__).resolve()),'--job',str(spec),
                     stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        await bounded(proc.wait(),timeout,'CHILD_'+job['kind'].upper())
        if proc.returncode or not out.exists():raise RuntimeError('CHILD_FAILED: '+job['kind'])
        result=json.loads(out.read_text(encoding='utf-8'))
        if 'error' in result:raise RuntimeError(result['error'])
        return result
    finally:
        if proc and proc.returncode is None:
            proc.kill()
            with contextlib.suppress(Exception):await bounded(proc.wait(),5,'CHILD_KILL')
        spec.unlink(missing_ok=True);out.unlink(missing_ok=True)

class EventEngine:
    def __init__(self,context,work,limit=3):
        self.context=context;self.work=Path(work);self.log=StageLog(work);self.pool=TabPool(context,work,self.log,limit)
        self.images=asyncio.Semaphore(8);self.pdf=asyncio.Semaphore(1)
        self.processes=ProcessPoolExecutor(max_workers=2,mp_context=multiprocessing.get_context('spawn'),
                                           max_tasks_per_child=100)
        self.client=httpx.AsyncClient(timeout=httpx.Timeout(15,connect=10),follow_redirects=True,
                                     limits=httpx.Limits(max_connections=8,max_keepalive_connections=8))
    async def start(self):return await self.pool.start()
    async def close(self):
        try:
            await self.pool.close()
        finally:
            try:await bounded(self.client.aclose(),5,'HTTP_CLOSE')
            finally:self.processes.shutdown(wait=True,cancel_futures=True)
    async def cpu_job(self,job,timeout):
        future=asyncio.get_running_loop().run_in_executor(self.processes,child_job,job)
        return await bounded(future,timeout,'CPU_'+job['kind'].upper())
    async def image(self,page,url,cache,number,index,doc):
        if urlparse(url).scheme not in ('http','https'):raise ValueError('INVALID_IMAGE_URL')
        path=cache/f'{number:06d}_{index:03d}.source';temp=path.with_suffix('.source.part')
        # Cookies remain in memory, scoped to their browser-provided domains.
        for c in await bounded(self.context.cookies([url]),5,'IMAGE_COOKIES'):
            self.client.cookies.set(c['name'],c['value'],domain=c['domain'],path=c['path'])
        for attempt in range(1,4):
            try:
                async with asyncio.timeout(60):
                    async with self.images:
                        self.log.emit('IMAGE_REQUEST',doc,page=number,image=index,attempt=attempt)
                        async with self.client.stream('GET',url,headers={'Referer':page.url}) as response:
                            if response.status_code in (401,403):raise PermissionError('IMAGE_ACCESS_DENIED')
                            if response.status_code!=200:raise RuntimeError('IMAGE_HTTP_'+str(response.status_code))
                            size=0
                            with temp.open('wb') as f:
                                async for chunk in response.aiter_bytes(65536):
                                    f.write(chunk);size+=len(chunk)
                            if not size:raise ValueError('EMPTY_IMAGE')
                        os.replace(temp,path)
                        self.log.emit('IMAGE_RECEIVED',doc,page=number,image=index,bytes=size,attempt=attempt)
                        record=await self.cpu_job({'kind':'image','source':str(path),'dest':str(cache/f'{number:06d}_{index:03d}.img')},45)
                        record.update(viewer_page=number,image_index=index)
                        return record
            except (asyncio.CancelledError,PermissionError):raise
            except Exception as exc:
                self.log.emit('IMAGE_RETRY' if attempt<3 else 'IMAGE_FAILED',doc,page=number,image=index,attempt=attempt,error=type(exc).__name__)
                if attempt==3:raise RuntimeError(f'IMAGE_FAILED page={number} image={index} reason={type(exc).__name__}') from None
                await asyncio.sleep(attempt)  # only bounded failed-request backoff
            finally:temp.unlink(missing_ok=True)
    async def save(self,item,destination,timeout=30):
        doc=str(item['document_id']);cache=self.work/'viewer-pages-img-v5'/doc;cache.mkdir(parents=True,exist_ok=True)
        checkpoint=cache/'pages.json'
        state=None
        result={'document_id':doc,'source':'event_images_v8','status':'viewer_started','captured_pages':0,
                'expected_pages':0,'pdf_signature_valid':False,'download_saved_on_pc':False,
                'run_id':self.log.run_id,'pid':os.getpid(),'engine_version':VERSION}
        self.log.emit('DOCUMENT_START',doc)
        try:
            async with asyncio.timeout(1800):
                async with self.pool.lease(doc) as page:
                    self.log.emit('NAVIGATE',doc)
                    await bounded(page.goto(item['original_url'],wait_until='domcontentloaded',timeout=30000),35,'NAVIGATE')
                    meta=await bounded(page.evaluate(METADATA_WAIT_JS,int(timeout*1000)),timeout+2,'METADATA')
                    if meta.get('deleted'):raise DocumentDeletedError('DOCUMENT_DELETED: visible deletion notice')
                    if meta.get('id') and meta['id']!=doc:raise ValueError('DOCUMENT_ID_MISMATCH')
                    if not re.match(r'^/(?:document|read)/'+re.escape(doc)+r'(?:/|$)',urlparse(page.url).path):raise ValueError('DOCUMENT_REDIRECT')
                    self.client.headers['User-Agent']=await bounded(page.evaluate('navigator.userAgent'),5,'USER_AGENT')
                    total=int(meta['expected']);result['expected_pages']=total
                    try:name=output_filename(item)
                    except ValueError:name=output_filename({**item,'original_url':meta['canonical']})
                    target=Path(destination)/name;result['local_file_name']=name
                    self.log.emit('DOCUMENT_NAME',doc,file=name)
                    if target.exists():raise FileExistsError('OUTPUT_EXISTS')
                    identity={'schema':SCHEMA,'document_id':doc,'expected':total,'title':meta['title']}
                    state={'identity':identity,'pages':{}}
                    if checkpoint.exists():
                        old=json.loads(checkpoint.read_text(encoding='utf-8'))
                        if old.get('identity')==identity:state=old
                    atomic_json(checkpoint,state)
                    self.log.emit('CACHE_CHECK',doc,total=total)
                    checked=await self.cpu_job({'kind':'cache','cache':str(cache),'state':str(checkpoint)},60)
                    valid=set(checked['valid']);paths=[]
                    self.log.emit('VIEWER_READY',doc,total=total,reused=len(valid))
                    for number in range(1,total+1):
                        result['current_page']=number
                        release_page=False
                        if number in valid:
                            record=state['pages'][str(number)];self.log.emit('PAGE_REUSED',doc,page=number,total=total)
                        else:
                            release_page=True
                            self.log.emit('PAGE_LOAD_REQUEST',doc,page=number,total=total)
                            data=await bounded(page.evaluate(PAGE_EVENT_JS,{'number':number,'timeoutMs':int(timeout*1000)}),timeout+2,'PAGE_LOAD')
                            if data.get('deleted'):raise DocumentDeletedError('DOCUMENT_DELETED: visible deletion notice')
                            self.log.emit('PAGE_SOURCES_READY',doc,page=number,images=len(data['sources']))
                            records=[]
                            sources=list(enumerate(data['sources'],1))
                            for offset in range(0,len(sources),6):
                                records.extend(await asyncio.gather(*(self.image(page,url,cache,number,i,doc)
                                                                      for i,url in sources[offset:offset+6])))
                            record={'images':records,'layout':data.get('layout')};state['pages'][str(number)]=record
                            self.log.emit('PAGE_SAVED',doc,page=number,total=total,images=len(records))
                        page_record=record.get('page')
                        if not page_record or not valid_page(cache/page_record.get('file',''),page_record):
                            layout=record.get('layout')
                            if len(record['images'])>1 and not layout:
                                data=await bounded(page.evaluate(PAGE_EVENT_JS,{'number':number,'timeoutMs':int(timeout*1000)}),timeout+2,'PAGE_LAYOUT')
                                release_page=True
                                layout=record['layout']=data.get('layout')
                            page_record=await self.cpu_job({'kind':'page','cache':str(cache),'number':number,
                                                            'images':record['images'],'layout':layout},60)
                            record['page']=page_record
                        paths.append(str(cache/page_record['file']))
                        result['captured_pages']=number
                        if number%5==0 or number==total:
                            atomic_json(checkpoint,state,durable=False)
                        if release_page:
                            with contextlib.suppress(Exception):
                                await bounded(page.evaluate(PAGE_RELEASE_JS,number),2,'PAGE_RELEASE')
                    if await bounded(page.evaluate(DELETION_JS),5,'DELETION_CHECK'):raise DocumentDeletedError('DOCUMENT_DELETED: visible deletion notice')
                # Release the tab before PDF assembly.
                result['expected_pdf_pages']=len(paths)
                self.log.emit('PDF_SLOT_WAIT',doc,images=len(paths))
                async with asyncio.timeout(240):
                    async with self.pdf:
                        self.log.emit('PDF_BUILD',doc,images=len(paths))
                        built=await self.cpu_job({'kind':'pdf','paths':paths,'target':str(target)},180)
                result.update(status='pdf_saved_on_pc',pdf_pages=built['pages'],file_size_bytes=built['bytes'],
                              pdf_signature_valid=True,download_saved_on_pc=True,steps=['image_streams_saved','pdf_verified'])
                state['pdf']={'name':name,**built};atomic_json(checkpoint,state)
                self.log.emit('PDF_SAVED',doc,pages=built['pages'],bytes=built['bytes'],file=name)
        except TabSafetyError:raise
        except DocumentDeletedError as exc:result.update(status='document_deleted',error=str(exc))
        except asyncio.CancelledError:
            if state is not None:atomic_json(checkpoint,state,durable=False)
            self.log.emit('DOCUMENT_CANCELLED',doc,page=result.get('current_page'));raise
        except Exception as exc:
            if state is not None:atomic_json(checkpoint,state,durable=False)
            # Do not log signed resource URLs/cookies from HTTP exceptions.
            message=str(exc)[:350] if not isinstance(exc,httpx.HTTPError) else type(exc).__name__
            result.update(status='viewer_failed',error=type(exc).__name__+': '+message)
        self.log.emit('DOCUMENT_END',doc,status=result['status'],page=result.get('current_page'),error=result.get('error'))
        return result

def child_job(job):
    kind=job['kind']
    if kind=='cache':
        state=json.loads(Path(job['state']).read_text(encoding='utf-8'));cache=Path(job['cache'])
        return {'valid':[int(n) for n,r in state['pages'].items() if valid_record(cache,r)]}
    if kind=='image':
        source=Path(job['source']);dest=Path(job['dest']);temp=dest.with_name(dest.name+'.part')
        try:
            with Image.open(source) as image:
                fmt=image.format;pixels=list(image.size);frames=getattr(image,'n_frames',1);image.verify()
            if frames!=1:raise ValueError('MULTIFRAME_IMAGE')
            if fmt in ('JPEG','PNG'):
                import shutil
                try:os.link(source,temp)
                except OSError:shutil.copyfile(source,temp)
            else:
                with Image.open(source) as image:image.convert('RGBA' if 'A' in image.getbands() else 'RGB').save(temp,format='PNG')
            os.replace(temp,dest)
            return {'file':dest.name,'bytes':dest.stat().st_size,'sha256':digest(dest),'pixels':pixels,'format':fmt,
                    'original_file':source.name,'original_bytes':source.stat().st_size,'original_sha256':digest(source),'source':'event_http_stream'}
        finally:temp.unlink(missing_ok=True)
    if kind=='page':
        import shutil
        cache=Path(job['cache']);number=int(job['number']);records=job['images']
        dest=cache/f'{number:06d}.page';temp=dest.with_name(dest.name+'.part')
        if not records:raise ValueError('PAGE_IMAGES_EMPTY')
        try:
            if len(records)==1:
                source=cache/records[0]['file']
                try:os.link(source,temp)
                except OSError:shutil.copyfile(source,temp)
                fmt=records[0]['format'];pixels=records[0]['pixels']
            else:
                layout=job.get('layout') or {};items=layout.get('items') or []
                if len(items)!=len(records):raise ValueError('PAGE_LAYOUT_MISMATCH')
                width=int(layout.get('width') or max(i['left']+i['width'] for i in items))
                height=int(layout.get('height') or max(i['top']+i['height'] for i in items))
                if width<=0 or height<=0 or width*height>100_000_000:raise ValueError('PAGE_LAYOUT_INVALID')
                canvas=Image.new('RGB',(width,height),'white')
                for record,item in zip(records,items):
                    with Image.open(cache/record['file']) as opened:
                        image=opened.convert('RGBA')
                    target=(max(1,int(item['width'])),max(1,int(item['height'])))
                    if image.size!=target:image=image.resize(target,Image.Resampling.LANCZOS)
                    clip=item.get('clip')
                    if clip:
                        top,right,bottom,left=clip
                        top=0 if top is None else max(0,int(top));left=0 if left is None else max(0,int(left))
                        right=image.width if right is None else min(image.width,int(right))
                        bottom=image.height if bottom is None else min(image.height,int(bottom))
                    else:top,left,right,bottom=0,0,image.width,image.height
                    if right<=left or bottom<=top:continue
                    image=image.crop((left,top,right,bottom))
                    x=int(item['left'])+left;y=int(item['top'])+top
                    canvas.paste(image,(x,y),image)
                canvas.save(temp,format='JPEG',quality=95,subsampling=0)
                fmt='JPEG';pixels=[width,height]
            os.replace(temp,dest)
            return {'file':dest.name,'bytes':dest.stat().st_size,'sha256':digest(dest),'pixels':pixels,'format':fmt}
        finally:temp.unlink(missing_ok=True)
    if kind=='pdf':
        import img2pdf
        from pypdf import PdfReader
        target=Path(job['target']);temp=target.with_name(target.name+'.part');paths=job['paths']
        if target.exists() or not paths:raise ValueError('OUTPUT_EXISTS_OR_EMPTY')
        try:
            with temp.open('wb') as f:
                img2pdf.convert(paths,outputstream=f);f.flush();os.fsync(f.fileno())
            with temp.open('rb') as f:
                if f.read(5)!=b'%PDF-':raise ValueError('INVALID_PDF')
                f.seek(0);reader=PdfReader(f)
                if len(reader.pages)!=len(paths):raise ValueError('PDF_PAGE_COUNT_MISMATCH')
                # Validate dictionaries; do not decode every embedded image again.
                for page in reader.pages:
                    if float(page.mediabox.width)<=0 or float(page.mediabox.height)<=0:raise ValueError('INVALID_PDF_PAGE')
            # Atomic no-clobber publication on NTFS/POSIX: unlike replace(),
            # link fails if a second actor created the final name meanwhile.
            if os.name=='nt':os.rename(temp,target)
            else:os.link(temp,target)
            return {'pages':len(paths),'bytes':target.stat().st_size}
        finally:temp.unlink(missing_ok=True)
    raise ValueError('UNKNOWN_CHILD_JOB')

def run_interruptible(main):
    try:asyncio.run(main())
    except KeyboardInterrupt:print('STOPPED: 작업을 중지하였습니다. 저장된 페이지 캐시는 유지됩니다.',flush=True)

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--job':
    job=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
    try:value=child_job(job)
    except Exception as exc:value={'error':type(exc).__name__+': '+str(exc)[:200]}
    atomic_json(Path(job['result']),value)
