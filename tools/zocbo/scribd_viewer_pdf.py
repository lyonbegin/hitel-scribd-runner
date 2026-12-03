"""Save the rendered Scribd pages locally. Never enter the download UI."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse, unquote

import img2pdf
from PIL import Image
from pypdf import PdfReader

PAGE_SELECTOR = '.outer_page[id^="outer_page_"]'
SCHEMA = 1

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

PAGE_STATE_JS = r'''outer => {
  const root = outer.querySelector('.newpage');
  if (outer.classList.contains('blurred_page')) return {ready:false, reason:'blurred'};
  if (!root) return {ready:false, reason:'content_missing'};
  const box = outer.getBoundingClientRect(), images = [...root.querySelectorAll('img')];
  for (let el=root; el; el=el.parentElement) {
    const css=getComputedStyle(el);
    if(css.display==='none' || css.visibility!=='visible' || Number(css.opacity)<0.99 || css.filter!=='none')
      return {ready:false, reason:'content_not_visible'};
  }
  if (box.width<100 || box.height<100) return {ready:false,reason:'invalid_dimensions'};
  if (images.some(i=>!i.currentSrc || !i.complete || i.naturalWidth===0)) return {ready:false,reason:'images_loading'};
  const text = root.querySelector('.text_layer')?.textContent.trim() || '';
  if (!images.length && !text) return {ready:false,reason:'content_empty'};
  for (const i of images) {
    const css=getComputedStyle(i);
    if(css.display==='none' || css.visibility!=='visible' || Number(css.opacity)<0.99 || css.filter!=='none')
      return {ready:false,reason:'image_not_visible'};
  }
  if(document.fonts && document.fonts.status!=='loaded') return {ready:false,reason:'fonts_loading'};
  // Do not remove overlays: if another element obscures the page, wait/fail.
  const sample = [[.2,.2],[.5,.2],[.8,.2],[.2,.5],[.5,.5],[.8,.5],[.2,.8],[.5,.8],[.8,.8]];
  for(const [x,y] of sample) {
    const px=box.left+box.width*x, py=box.top+box.height*y;
    if(px<0 || py<0 || px>=innerWidth || py>=innerHeight) return {ready:false,reason:'outside_viewport'};
    const top=document.elementFromPoint(px,py);
    if(!top || !outer.contains(top)) return {ready:false,reason:'obscured'};
  }
  return {ready:true,width:box.width,height:box.height,images:images.length,
          signature:JSON.stringify({width:box.width,height:box.height,
            images:images.map(i=>[i.currentSrc,i.naturalWidth,i.naturalHeight]),text})};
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


class DocumentDeleted(Exception):
    """Terminal page; excluded from rendering failures and success counts."""


async def deletion_notice_visible(page):
    # Restored from the user-specified baseline launcher, unchanged.
    # Match the actual terminal page, not a document whose title merely
    # contains the word "deleted". Check again as late content arrives.
    try:
        title = (await page.title()).strip()
        heading = page.get_by_text("Deletion notice", exact=True)
        message = page.get_by_text(re.compile(r"^The document\s+.+\s+has been deleted\.?$", re.I))
        heading_visible = bool(await heading.count() and await heading.first.is_visible(timeout=600))
        message_visible = bool(await message.count() and await message.first.is_visible(timeout=600))
        title_matches = bool(re.fullmatch(r"Deletion notice(?:\s*\|\s*Scribd)?", title, re.I))
        return (heading_visible and message_visible) or (title_matches and (heading_visible or message_visible))
    except Exception:
        return False


async def check_deleted(page):
    if await deletion_notice_visible(page):
        raise DocumentDeleted('삭제된 문서입니다.')


async def read_metadata(page, document_id, timeout):
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        await check_deleted(page)
        last = await page.evaluate(METADATA_JS)
        if last['id'] and last['id'] != document_id:
            raise ValueError('DOCUMENT_ID_MISMATCH')
        expected = last['expected']
        if expected > 0 and last['ids'] == list(range(1, expected + 1)):
            return last
        await asyncio.sleep(.25)
    # Do not silently treat a preview's DOM page count as the full document.
    raise TimeoutError('PAGE_MANIFEST_NOT_READY: ' + json.dumps(last, ensure_ascii=False))


async def capture_page(page, number: int, destination: Path, timeout: float):
    await check_deleted(page)
    outer = page.locator(f'#outer_page_{number}')
    await outer.scroll_into_view_if_needed(timeout=timeout*1000)
    await outer.evaluate("e => e.scrollIntoView({block:'center', inline:'center', behavior:'instant'})")
    deadline = time.monotonic() + timeout
    last, previous, stable = {}, None, 0
    while time.monotonic() < deadline:
        await check_deleted(page)
        last = await outer.evaluate(PAGE_STATE_JS)
        if last.get('reason') == 'blurred':
            raise ValueError(f'PAGE_BLURRED: {number}')
        if last.get('ready'):
            stable = stable + 1 if last['signature'] == previous else 1
            previous = last['signature']
            if stable >= 3:
                await outer.screenshot(path=str(destination), type='png', timeout=timeout*1000, scale='css')
                after = await outer.evaluate(PAGE_STATE_JS)
                if after.get('ready') and after.get('signature') == previous:
                    with Image.open(destination) as image:
                        pixels = list(image.size)
                        image.verify()
                    if abs(pixels[0]-last['width']) > 2 or abs(pixels[1]-last['height']) > 2:
                        raise ValueError('CAPTURE_DIMENSION_MISMATCH')
                    return {'bytes':destination.stat().st_size, 'sha256':digest(destination),
                            'pixels':pixels, 'images':last['images']}
                destination.unlink(missing_ok=True)
                stable = 0
        else:
            stable = 0
        await asyncio.sleep(.2)
    raise TimeoutError(f'PAGE_NOT_READY: {number}: {last.get("reason", "unstable")}')


async def save_viewer_pdf(context, item, destination: Path, work: Path,
                          output_name: str | None = None, *, timeout: float = 30):
    """Capture one document; keep its tab until all page pixels are on disk."""
    document_id = str(item['document_id'])
    if not document_id.isdecimal():
        raise ValueError('INVALID_DOCUMENT_ID')
    cache = work / 'viewer-pages' / document_id
    cache.mkdir(parents=True, exist_ok=True)
    checkpoint = cache / 'pages.json'
    page = await context.new_page()
    result = {'document_id':document_id, 'status':'viewer_started', 'source':'viewer',
              'local_file_name':output_name, 'captured_pages':0, 'expected_pages':0,
              'pdf_signature_valid':False, 'download_saved_on_pc':False, 'steps':[]}
    try:
        # Only changes this worker's new tab, not the user's existing tabs.
        await page.set_viewport_size({'width':1440, 'height':1800})
        try:
            await page.goto(item['original_url'], wait_until='domcontentloaded', timeout=30000)
        except Exception:
            # A slow ad/navigation may time out while the document is already present.
            await check_deleted(page)
            if not await page.locator(PAGE_SELECTOR).count():
                raise
        await check_deleted(page)
        parsed = urlparse(page.url)
        if not re.match(r'^/(?:document|read)/' + re.escape(document_id) + r'(?:/|$)', parsed.path):
            raise ValueError('UNEXPECTED_DOCUMENT_REDIRECT')
        meta = await read_metadata(page, document_id, timeout)
        if output_name is None:
            try:
                output_name = output_filename(item)
            except ValueError:
                # One original queue row has no slug. Use only a same-document
                # canonical URL observed on its loaded page, never guess a title.
                output_name = output_filename({**item, 'original_url':meta['canonical']})
        if (Path(output_name).name != output_name or not output_name.startswith(document_id+'_')
                or '/' in output_name or '\\' in output_name):
            raise ValueError('INVALID_OUTPUT_NAME')
        target = destination / output_name
        result['local_file_name'] = output_name
        total = meta['expected']
        result['expected_pages'] = total
        print(f'VIEWER_OPEN doc={document_id} total={total}', flush=True)
        identity = {'schema':SCHEMA, 'document_id':document_id, 'expected':total,
                    'title':meta['title'], 'dimensions':meta['dimensions'], 'viewport':[1440,1800]}
        state = {'identity':identity, 'pages':{}}
        if checkpoint.exists():
            try:
                old = json.loads(checkpoint.read_text(encoding='utf-8'))
                if old.get('identity') == identity:
                    state = old
            except (OSError, ValueError):
                pass
        atomic_json(checkpoint, state)
        paths = []
        for number in range(1, total+1):
            await check_deleted(page)
            result['current_page'] = number
            path = cache / f'{number:06d}.png'
            record = state['pages'].get(str(number), {})
            if valid_page(path, record):
                print(f'PAGE_REUSED doc={document_id} page={number}/{total}', flush=True)
            else:
                temp = path.with_name(path.name+'.tmp')
                try:
                    record = await capture_page(page, number, temp, timeout)
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
                state['pages'][str(number)] = record
                atomic_json(checkpoint, state)
                print(f'PAGE_SAVED doc={document_id} page={number}/{total} bytes={record["bytes"]}', flush=True)
            paths.append(path)
            result['captured_pages'] = number
        await check_deleted(page)
        if (await page.evaluate(METADATA_JS))['expected'] != total:
            raise ValueError('PAGE_COUNT_CHANGED')
        # All pixels are durable now; PDF assembly does not require the tab.
        await page.close()
        print(f'PDF_BUILD doc={document_id} pages={total}', flush=True)
        # Synchronous assembly intentionally keeps the worker occupied and ensures
        # Ctrl+C cannot leave an untracked background thread publishing a PDF.
        size = build_pdf(paths, target, total)
        result.update(status='pdf_saved_on_pc', file_size_bytes=size, pdf_pages=total,
                      pdf_signature_valid=True, download_saved_on_pc=True,
                      steps=['viewer_pages_saved', 'pdf_page_count_verified', 'local_pdf_published'])
        state['pdf'] = {'name':output_name, 'pages':total, 'bytes':size}
        atomic_json(checkpoint, state)
        print(f'PDF_SAVED doc={document_id} pages={total} bytes={size} file={output_name}', flush=True)
    except DocumentDeleted:
        result.update(status='document_deleted', final_url=page.url, steps=['deletion_notice_confirmed'])
        print(f'SKIP_DELETED doc={document_id} | 삭제된 문서 - 다음 문서로 이동', flush=True)
    except Exception as exc:
        result.update(status='viewer_failed', error=f'{type(exc).__name__}: {exc}'[:500])
        print(f'VIEWER_FAILED doc={document_id} page={result.get("current_page",0)} error={result["error"]}', flush=True)
    finally:
        if not page.is_closed():
            await page.close()
    return result
