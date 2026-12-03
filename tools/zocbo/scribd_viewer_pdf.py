"""Save browser IMG response bytes in document-page/DOM order; no screen scoring."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import signal
import shutil
from pathlib import Path
from urllib.parse import urlparse, unquote

import img2pdf
from PIL import Image
from pypdf import PdfReader

PAGE_SELECTOR = '.outer_page[id^="outer_page_"]'
SCHEMA = 5

# Distinguish a visible, explicit deletion notice from an unavailable viewer.
# No access-control DOM, CSS, requests or account state are modified.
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

async def check_deleted(page):
    if await page.evaluate(DELETION_JS):
        raise DocumentDeletedError('DOCUMENT_DELETED: visible deletion notice')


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

PAGE_SOURCES_JS = r'''outer => {
  const root = outer.querySelector('.newpage');
  if (!root) return {sources:[], pending:true};
  const images = [...root.querySelectorAll('img')];
  return {sources:[...new Set(images.map(i=>i.currentSrc || i.src).filter(Boolean))],
          pending:!images.length || images.some(i=>!(i.currentSrc || i.getAttribute('src')))};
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


def atomic_json(path: Path, value):
    temp = path.with_name(path.name + '.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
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


def build_pdf(paths: list[Path], target: Path, expected: int):
    """Write only a complete PDF; never expose a partial final file to dedup."""
    if len(paths) != expected or not paths:
        raise ValueError('PAGE_COUNT_MISMATCH')
    if target.exists():
        raise FileExistsError('OUTPUT_EXISTS: ' + target.name)
    temp = target.with_name(target.name + '.part')
    try:
        with temp.open('wb') as f:
            img2pdf.convert([str(p) for p in paths], outputstream=f)
            f.flush()
            os.fsync(f.fileno())
        with temp.open('rb') as f:
            if f.read(5) != b'%PDF-':
                raise ValueError('INVALID_PDF_SIGNATURE')
            f.seek(0)
            reader = PdfReader(f, strict=True)
            if len(reader.pages) != expected:
                raise ValueError('PDF_PAGE_COUNT_MISMATCH')
            # Force all page dictionaries and their image streams to be read.
            for page in reader.pages:
                if float(page.mediabox.width) <= 0 or float(page.mediabox.height) <= 0:
                    raise ValueError('INVALID_PDF_PAGE')
                for image in page.images:
                    if not image.data:
                        raise ValueError('INVALID_PDF_IMAGE')
        if target.exists():
            raise FileExistsError('OUTPUT_EXISTS: ' + target.name)
        os.replace(temp, target)
        return target.stat().st_size
    finally:
        temp.unlink(missing_ok=True)


async def read_metadata(page, document_id, timeout):
    # Chromium's MutationObserver wakes on DOM changes; no Python sleep loop.
    expression = """() => {
      const meta = (""" + METADATA_JS + """)();
      if ((""" + DELETION_JS + """)()) return {deleted:true};
      if (meta.expected > 0 && meta.ids.length === meta.expected &&
          meta.ids.every((n,i)=>n===i+1)) return meta;
      return false;
    }"""
    handle = await page.wait_for_function(expression, polling='mutation', timeout=timeout*1000)
    try:
        meta = await handle.json_value()
    finally:
        await handle.dispose()
    if meta.get('deleted'):
        raise DocumentDeletedError('DOCUMENT_DELETED: visible deletion notice')
    if meta['id'] and meta['id'] != document_id:
        raise ValueError('DOCUMENT_ID_MISMATCH')
    return meta


async def navigate_viewer(page, number, outer, timeout):
    # Ordinary scrolling triggers the viewer's own lazy-loading requests.
    # Do not wait for English aria-live text, animations, image decoding or disk IO.
    await outer.evaluate("e => e.scrollIntoView({block:'center', inline:'center', behavior:'instant'})",
                         timeout=timeout*1000)


async def wait_sources(page, number, timeout):
    expression = """number => {
      const outer = document.getElementById('outer_page_'+number);
      if (!outer) return false;
      const state = (""" + PAGE_SOURCES_JS + """)(outer);
      return state.sources.length && !state.pending ? state.sources : false;
    }"""
    handle = await page.wait_for_function(expression, arg=number, polling='mutation', timeout=timeout*1000)
    try:
        return await handle.json_value()
    finally:
        await handle.dispose()


async def run_io(function, *args):
    # Finish any in-flight disk operation before cancellation cleanup removes files.
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


class ImageResponseIndex:
    """Read response bodies promptly while Chrome still retains them; never refetch."""
    def __init__(self, page, spool):
        self.page, self.spool = page, spool
        self.spool.mkdir(parents=True, exist_ok=True)
        self.tasks, self.statuses, self.errors = {}, {}, {}
        self.started, self.available = {}, {}
        self.io_slots = asyncio.Semaphore(2)
        page.on('request', self.on_request)
        page.on('requestfailed', self.on_failed)
        page.on('response', self.observe)

    def event(self, table, url):
        return table.setdefault(url, asyncio.Event())

    def on_request(self, request):
        if request.resource_type == 'image':
            self.event(self.started, request.url).set()

    def on_failed(self, request):
        if request.resource_type == 'image':
            self.errors[request.url] = 'IMG_REQUEST_FAILED'
            self.event(self.available, request.url).set()

    async def wait_started(self, sources, timeout):
        async with asyncio.timeout(timeout):
            await asyncio.gather(*(self.event(self.started, url).wait() for url in sources))

    def observe(self, response):
        if response.request.resource_type != 'image':
            return
        self.statuses[response.url] = response.status
        self.event(self.started, response.url).set()
        if response.status == 200 and response.url not in self.tasks:
            self.tasks[response.url] = asyncio.create_task(self.retain(response))
        self.event(self.available, response.url).set()

    async def retain(self, response):
        try:
            body = await response.body()
            path = self.spool / hashlib.sha256(response.url.encode()).hexdigest()
            async with self.io_slots:
                await run_io(path.write_bytes, body)
            # Header is diagnostic only; decoding the actual bytes decides validity.
            mime = (response.headers.get('content-type') or 'missing').split(';', 1)[0][:80]
            return {'path':path, 'mime':mime, 'status':response.status}
        except Exception as exc:
            return {'error':'IMG_BODY_UNAVAILABLE: ' + type(exc).__name__}

    async def read(self, source, timeout):
        async with asyncio.timeout(timeout):
            await self.event(self.available, source).wait()
            if source in self.errors:
                raise RuntimeError(self.errors[source])
            task = self.tasks.get(source)
            if task is None:
                raise RuntimeError(f'IMG_HTTP_ERROR: status={self.statuses.get(source)}')
            result = await asyncio.shield(task)
        if 'error' in result:
            raise RuntimeError(result['error'])
        return result

    async def close(self):
        self.page.remove_listener('request', self.on_request)
        self.page.remove_listener('requestfailed', self.on_failed)
        self.page.remove_listener('response', self.observe)
        for task in self.tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.tasks.clear()
        shutil.rmtree(self.spool, ignore_errors=True)


def store_image(body, destination, mime):
    """Keep original bytes; only PDF-incompatible encodings get a PNG working copy."""
    try:
        with Image.open(io.BytesIO(body)) as image:
            image_format, pixels = image.format, list(image.size)
            image.verify()
        with Image.open(io.BytesIO(body)) as image:
            image.load()
            if getattr(image, 'n_frames', 1) != 1:
                raise ValueError('ANIMATED_IMAGE_NOT_DOCUMENT_PAGE')
            if image_format in ('JPEG', 'PNG'):
                pdf_body = body
            else:
                out = io.BytesIO()
                image.convert('RGBA' if 'A' in image.getbands() else 'RGB').save(out, format='PNG')
                pdf_body = out.getvalue()
    except Exception as exc:
        raise ValueError(f'INVALID_IMAGE_DATA: mime={mime!r} bytes={len(body)} decoder={type(exc).__name__}') from None
    source_path = destination.with_suffix('.source')
    for path, data in ((source_path, body), (destination, pdf_body)):
        if path == destination and pdf_body is body:
            temp = path.with_name(path.name+'.tmp')
            try:
                temp.unlink(missing_ok=True)
                os.link(source_path, temp)
                os.replace(temp, path)
                continue
            except OSError:
                temp.unlink(missing_ok=True)
        temp = path.with_name(path.name+'.tmp')
        try:
            with temp.open('wb') as f:
                f.write(data); f.flush(); os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    return {'file':destination.name, 'bytes':len(pdf_body), 'sha256':hashlib.sha256(pdf_body).hexdigest(),
            'pixels':pixels, 'format':image_format, 'mime':mime,
            'original_file':source_path.name, 'original_bytes':len(body),
            'original_sha256':hashlib.sha256(body).hexdigest(), 'source':'browser_img_response'}


async def capture_page(page, number, cache, timeout, response_index, sources=None):
    if sources is None:
        await navigate_viewer(page, number, page.locator(f'#outer_page_{number}'), timeout)
        sources = await wait_sources(page, number, timeout)
    # All response bodies wait concurrently, regardless of their arrival order.
    async def receive(index, source):
        received = await response_index.read(source, timeout)
        def save():
            return store_image(received['path'].read_bytes(), cache / f'{number:06d}_{index:03d}.img', received['mime'])
        async with response_index.io_slots:
            record = await run_io(save)
        record['viewer_page'], record['image_index'] = number, index
        return record
    tasks = [asyncio.create_task(receive(i, source)) for i, source in enumerate(sources, 1)]
    try:
        records = await asyncio.gather(*tasks)
        return {'images':records}
    finally:
        for task in tasks:
            if not task.done():task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def run_page_pipeline(numbers, prepare, collect, publish, limit=8):
    """One navigator, bounded concurrent transfers, checkpoint on every completion."""
    pending = {}
    async def harvest(block=False):
        if not pending:return
        if block:
            done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        else:
            done = {t for t in pending if t.done()}
        for task in done:
            number = pending.pop(task)
            await publish(number, task.result())
    try:
        for number in numbers:
            await harvest()
            while len(pending) >= limit:
                await harvest(block=True)
            sources = await prepare(number)
            pending[asyncio.create_task(collect(number, sources))] = number
        while pending:
            await harvest(block=True)
    finally:
        tasks = list(pending)
        for task in tasks:
            if not task.done():task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        # Preserve completed later pages even if another page failed or Ctrl+C arrived.
        for task, result in zip(tasks, results):
            if not isinstance(result, BaseException):
                await publish(pending[task], result)


def valid_record(cache, record):
    records = record.get('images', [])
    return bool(records) and all(
        Path(r.get('file', '')).name == r.get('file') and valid_page(cache / r['file'], r)
        for r in records)


async def save_viewer_pdf(context, item, destination: Path, work: Path,
                          output_name: str | None = None, *, timeout: float = 30):
    document_id = str(item['document_id'])
    if not document_id.isdecimal():
        raise ValueError('INVALID_DOCUMENT_ID')
    cache = work / 'viewer-pages-img-v5' / document_id
    cache.mkdir(parents=True, exist_ok=True)
    checkpoint = cache / 'pages.json'
    page = await context.new_page()
    response_index = ImageResponseIndex(page, cache / '_responses')
    result = {'document_id':document_id, 'status':'viewer_started', 'source':'browser_img_response',
              'local_file_name':output_name, 'captured_pages':0, 'expected_pages':0,
              'pdf_signature_valid':False, 'download_saved_on_pc':False, 'steps':[]}
    try:
        try:
            await page.goto(item['original_url'], wait_until='domcontentloaded', timeout=30000)
        except Exception:
            if not await page.locator(PAGE_SELECTOR).count():
                raise
        await check_deleted(page)
        if not re.match(r'^/(?:document|read)/' + re.escape(document_id) + r'(?:/|$)', urlparse(page.url).path):
            raise ValueError('UNEXPECTED_DOCUMENT_REDIRECT')
        meta = await read_metadata(page, document_id, timeout)
        if output_name is None:
            try:
                output_name = output_filename(item)
            except ValueError:
                output_name = output_filename({**item, 'original_url':meta['canonical']})
        if (Path(output_name).name != output_name or not output_name.startswith(document_id+'_')
                or '/' in output_name or '\\' in output_name):
            raise ValueError('INVALID_OUTPUT_NAME')
        target = destination / output_name
        result['local_file_name'] = output_name
        total = meta['expected']
        result['expected_pages'] = total
        print(f'VIEWER_OPEN doc={document_id} total={total} mode=img_event_pipeline_v6', flush=True)
        identity = {'schema':SCHEMA, 'document_id':document_id, 'expected':total, 'title':meta['title']}
        state = {'identity':identity, 'pages':{}}
        if checkpoint.exists():
            try:
                old = json.loads(checkpoint.read_text(encoding='utf-8'))
                if old.get('identity') == identity:
                    state = old
            except (OSError, ValueError):
                pass
        atomic_json(checkpoint, state)
        missing = []
        for number in range(1, total+1):
            record = state['pages'].get(str(number), {})
            if await run_io(valid_record, cache, record):
                result['captured_pages'] += 1
                print(f'PAGE_REUSED doc={document_id} page={number}/{total}', flush=True)
            else:
                missing.append(number)
        limit = max(1, min(32, int(os.environ.get('HITEL_IMG_INFLIGHT', '8'))))
        print(f'IMG_PIPELINE doc={document_id} in_flight={limit} wait=network_events', flush=True)
        async def prepare(number):
            result['current_page'] = number
            await navigate_viewer(page, number, page.locator(f'#outer_page_{number}'), timeout)
            sources = await wait_sources(page, number, timeout)
            await response_index.wait_started(sources, timeout)
            print(f'IMG_REQUESTED doc={document_id} page={number}/{total} images={len(sources)}', flush=True)
            return sources
        async def collect(number, sources):
            return await capture_page(page, number, cache, timeout, response_index, sources)
        async def publish(number, record):
            state['pages'][str(number)] = record
            await run_io(atomic_json, checkpoint, state)
            result['captured_pages'] += 1
            print(f'PAGE_SAVED doc={document_id} page={number}/{total} '
                  f'completed={result["captured_pages"]}/{total} images={len(record["images"])}', flush=True)
        await run_page_pipeline(missing, prepare, collect, publish, limit)
        paths = [cache / record['file'] for number in range(1, total+1)
                 for record in state['pages'][str(number)]['images']]
        if (await page.evaluate(METADATA_JS))['expected'] != total:
            raise ValueError('PAGE_COUNT_CHANGED')
        # Each received image becomes one PDF page. Multiple source images are
        # retained in DOM order, never discarded or scored by display size.
        result['expected_pdf_pages'] = len(paths)
        if len(paths) != total:
            print(f'PDF_IMAGE_COUNT doc={document_id} viewer_pages={total} images={len(paths)} '
                  'layout=one_pdf_page_per_image', flush=True)
        await page.close()
        print(f'PDF_BUILD doc={document_id} pages={len(paths)}', flush=True)
        if not hasattr(context, '_hitel_pdf_lock'):
            context._hitel_pdf_lock = asyncio.Lock()
        async with context._hitel_pdf_lock:
            size = await run_io(build_pdf, paths, target, len(paths))
        result.update(status='pdf_saved_on_pc', file_size_bytes=size, pdf_pages=len(paths),
                      pdf_signature_valid=True, download_saved_on_pc=True,
                      steps=['img_responses_saved', 'pdf_page_count_verified', 'local_pdf_published'])
        state['pdf'] = {'name':output_name, 'pages':len(paths), 'bytes':size}
        atomic_json(checkpoint, state)
        print(f'PDF_SAVED doc={document_id} pages={len(paths)} bytes={size} file={output_name}', flush=True)
    except DocumentDeletedError as exc:
        result.update(status='document_deleted', error=str(exc), steps=['deletion_notice_confirmed'])
        print(f'DOCUMENT_DELETED doc={document_id}', flush=True)
    except Exception as exc:
        result.update(status='viewer_failed', error=f'{type(exc).__name__}: {exc}'[:500])
        print(f'VIEWER_FAILED doc={document_id} page={result.get("current_page",0)} error={result["error"]}', flush=True)
    finally:
        await response_index.close()
        if not page.is_closed():
            try:
                await page.close()
            except Exception as exc:
                print(f'VIEWER_TAB_CLOSE doc={document_id} error={type(exc).__name__}', flush=True)
    return result


def run_interruptible(main):
    """On Ctrl+C cancel once and await worker/tab cleanup before loop shutdown."""
    async def runner():
        loop = asyncio.get_running_loop()
        task = asyncio.create_task(main())
        stopping = False
        def stop(*_):
            nonlocal stopping
            if not stopping:
                stopping = True
                loop.call_soon_threadsafe(task.cancel)
        old = signal.signal(signal.SIGINT, stop)
        try:
            await task
        except asyncio.CancelledError:
            if not stopping:
                raise
            print('STOPPED: 사용자 중지. 완료 PDF와 페이지 캐시는 유지됩니다.', flush=True)
        finally:
            signal.signal(signal.SIGINT, old)
    asyncio.run(runner())
