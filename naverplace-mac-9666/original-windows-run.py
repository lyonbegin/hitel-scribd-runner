"""Windows foreground runner for the existing Place modules. One bounded job at a time.
No historical evidence is invented. Live mode stops on provider restrictions.
"""
import argparse, contextlib, hashlib, json, os, re, shutil, sqlite3, sys, tempfile, time, uuid
from pathlib import Path
from urllib.parse import quote, urlsplit
import windows_client as wc
import datetime, threading, traceback
from trace_diagnostics import BrowserTrace, url_info

def log(event, **fields):
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"[{now}] {event} " + " ".join(f"{k}={v}" for k,v in fields.items()), flush=True)

@contextlib.contextmanager
def stage(name, **fields):
    start = time.monotonic()
    stop = threading.Event()
    log(name + "_START", **fields)
    def pulse():
        while not stop.wait(5):
            log(name + "_WAIT", elapsed_s=round(time.monotonic()-start,1))
    t=threading.Thread(target=pulse, daemon=True)
    t.start()
    try:
        yield
    except BaseException as exc:
        log(name + "_ERROR", error=type(exc).__name__, message=str(exc))
        raise
    else:
        log(name + "_OK", elapsed_s=round(time.monotonic()-start,1))
    finally:
        stop.set()
        t.join()

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'database-v1'
ROOTS = ('placeList', 'restaurants', 'openingRestaurants')


def configure(db):
    # Reuse the existing Windows fcntl compatibility layer, without editing original files.
    log("IMPORT_ORIGINAL_WORKER")
    wc.original_worker()
    log("IMPORT_ORIGINAL_COLLECTOR")
    m = wc.module('original_collector', 'collector-v1.py')
    m.ROOT = db.parent
    m.STOP = db.parent / 'site-probe-stop.json'
    m.HEART = db.parent / 'collector-heartbeat.json'
    m.EVENTS = db.parent / 'collector-events.jsonl'
    # Reuse the original metadata-only diagnostics in the terminal.
    def console_diagnostic(event, **fields):
        log(event, **fields)
    m.json_diagnostic = console_diagnostic
    # Add sanitized URL path to the original collector diagnostics; no query values.
    original_trace = m.trace_request
    m.trace_request = lambda req: dict(original_trace(req), **url_info(req.url))
    log("COLLECTOR_IMPORTED", source=SRC)
    return m


def connect(db):
    if not db.is_file():
        raise FileNotFoundError('Existing DB required; run setup.ps1 first')
    c = sqlite3.connect(db, timeout=30)
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA busy_timeout=30000')
    c.execute('PRAGMA journal_mode=WAL')
    return c


def check_stop(m):
    if m.STOP.exists() or (SRC / 'site-probe-stop.json').exists():
        log('STOP_MARKER_FOUND', paths=[str(p) for p in (m.STOP, SRC / 'site-probe-stop.json') if p.exists()])
        raise m.AccessStop('EXISTING_ACCESS_STOP')


@contextlib.contextmanager
def writer_lock(db):
    import fcntl
    with (db.parent / 'place-db-writer.lock').open('a+b') as lock:
        if lock.seek(0, 2) == 0:
            lock.write(b'\0')
            lock.flush()
        lock.seek(0)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def list_reasons(e, scope):
    reasons = []
    meta = e.get('meta', {})
    val = e.get('value')
    group = val.get('businesses') if isinstance(val, dict) else None
    rows = group.get('items') if isinstance(group, dict) else None
    total = group.get('total') if isinstance(group, dict) else None
    if e.get('phase') != 'search': reasons.append('PHASE_MISMATCH')
    if e.get('root') not in ROOTS: reasons.append('ROOT_MISMATCH')
    if meta.get('query') != scope['query']: reasons.append('QUERY_MISSING' if 'query' not in meta else 'QUERY_MISMATCH')
    if meta.get('start') != scope['start_offset']: reasons.append('OFFSET_MISSING' if 'start' not in meta else 'OFFSET_MISMATCH')
    if not isinstance(rows, list): reasons.append('ITEMS_NOT_LIST')
    elif not rows and not (type(total) is int and total == 0 and scope['start_offset'] == 1): reasons.append('EMPTY_ROWS_NOT_CONFIRMED')
    return reasons


def matching(g, scope):
    return [e for e in g.events if not list_reasons(e, scope)]


def wait_until(g, predicate, timeout=20, label="WAIT", inspect=None):
    started = time.monotonic()
    deadline = started + timeout
    next_report = started
    log(label + "_START", timeout_s=timeout)
    while time.monotonic() < deadline:
        g.check()
        if inspect:
            inspect()
        v = predicate()
        if v:
            log(label + "_OK", elapsed_s=round(time.monotonic()-started,1))
            return v
        if time.monotonic() >= next_report:
            log(label + "_WAIT", elapsed_s=round(time.monotonic()-started,1), events=len(g.events), shapes=len(g.shapes), errors=g.errors, denied=g.denied)
            if hasattr(g, "diagnostics"):
                g.diagnostics.report(label + "_NETWORK")
            next_report = time.monotonic() + 5
        g.page.wait_for_timeout(250)
    log(label + "_TIMEOUT", events=len(g.events), shapes=len(g.shapes), errors=g.errors, denied=g.denied)
    if hasattr(g, "diagnostics"):
        g.diagnostics.report(label + "_FINAL_NETWORK")
    return None


def source(c, m, fixture=False):
    run = uuid.uuid4().hex
    with c:
        m.w.ins(
            c,
            'capture_source',
            sha256=hashlib.sha256(run.encode()).hexdigest(),
            filename=('windows-fixture:' if fixture else 'windows-visible-ui:') + run,
            mode='fixture' if fixture else 'authorized_input',
            imported_at=m.utc(),
        )
    return c.execute(
        'SELECT source_id FROM capture_source WHERE filename=?',
        (('windows-fixture:' if fixture else 'windows-visible-ui:') + run,),
    ).fetchone()[0]


def visible_frame(page, fixture=False):
    f = page.frame(name='searchIframe')
    return f if f and urlsplit(f.url).hostname == ('127.0.0.1' if fixture else 'pcmap.place.naver.com') else None


def detail_sample(c, m, g, frame, sid, seq, event):
    rows = event['value']['businesses']['items']
    log("DETAIL_SAMPLE_START", rows=len(rows))
    if not rows:
        log("DETAIL_SKIP", reason="NO_LIST_ROWS")
        return 0
    selector, child = m.CONTRACT[m.CURRENT_CATEGORY]
    links = frame.locator(selector).all()[:12]
    log("DETAIL_LINKS", candidate_count=len(links))
    for link in links:
        if not link.is_visible():
            log("DETAIL_LINK_REJECTED", reason="NOT_VISIBLE")
            continue
        title = (
            link.locator(child).first.inner_text(timeout=1500)
            if child and link.locator(child).count()
            else link.inner_text(timeout=1500)
        ).splitlines()[0].strip()
        ids = {m.w.pid(x.get('id') or x.get('placeId')) for x in rows if str(x.get('name') or '').strip() == title}
        ids.discard(None)
        if len(ids) != 1:
            log("DETAIL_LINK_REJECTED", reason="NAME_ID_NOT_UNIQUE", matches=len(ids))
            continue
        expected = next(iter(ids))
        if not c.execute('SELECT 1 FROM place_identity WHERE place_id=?', (expected,)).fetchone():
            log("DETAIL_LINK_REJECTED", reason="ID_NOT_IN_DB", place_id=expected)
            continue
        if c.execute("SELECT 1 FROM v7_detail_access WHERE place_id=? AND access_state='VERIFIED'", (expected,)).fetchone():
            continue
        # Ordinary visible click only; no DOM-click fallback or restricted-route retry.
        g.phase = 'detail'
        g.events.clear()
        g.shapes.clear()
        g.documents.clear()
        log("DETAIL_CLICK", place_id=expected)
        link.click(timeout=7000)

        def entry_ready():
            f = g.page.frame(name='entryIframe')
            if not f or m.path_id(urlsplit(f.url).path) != expected:
                return None
            if not any(d["id"] == expected and d["status"] == 200 for d in g.documents):
                return None
            roots = {k for shape in g.shapes if shape.get("frame") == "entryIframe" and shape.get("frame_id") == expected for k in shape.get("roots", {})}
            return f if {"placeDetail", "visitorReviewStats"}.issubset(roots) else None

        entry = wait_until(g, entry_ready, timeout=15, label="DETAIL_FRAME")
        if not entry:
            # Preserve already observed, verified partial data rather than discard it.
            g.check()
            candidate = g.page.frame(name='entryIframe')
            if not candidate or m.path_id(urlsplit(candidate.url).path) != expected or not any(x.get('frame_id') == expected and x.get('frame') == 'entryIframe' for x in g.shapes):
                log('DETAIL_SKIP', reason='NO_MATCHING_DETAIL_EVIDENCE')
                return 0
            entry = candidate
            log('DETAIL_PARTIAL_EVIDENCE', shapes=len(g.shapes))
        actual = m.path_id(urlsplit(entry.url).path)
        if actual != expected:
            log("DETAIL_SKIP", reason="ID_MISMATCH", expected=expected, actual=actual)
            return 0
        visible = title in entry.locator('body').inner_text(timeout=2000)
        http = next((x['status'] for x in reversed(g.documents) if x['id'] == actual), None)
        g.check()
        result = m.v7.classify(expected, actual, visible, http, g.shapes)
        log("DETAIL_CLASSIFICATION", expected=expected, actual=actual, visible=visible, http=http, result=result)
        if result['access'] != 'VERIFIED':
            log('DETAIL_SKIP', reason='NOT_VERIFIED', result=result)
            return 0
        n = 0
        for ev in g.events:
            if ev['phase'] != 'detail' or ev['frame'] != 'entryIframe' or ev['frame_id'] != expected:
                continue
            if ev['root'] not in ('placeDetail', 'visitorReviewStats'):
                continue
            val = m.obj(ev['value'])
            pid = m.w.pid(val.get('id') or val.get('placeId'))
            if pid != expected:
                continue
            seq += 1
            if m.commit(c, sid, ev, seq, expected):
                n += 1
        m.v7.apply(c, expected, visible, http, result)
        print('DETAIL_SAMPLE', expected, 'saved_roots', n, 'coverage', result['coverage'], flush=True)
        return n
    log("DETAIL_SKIP", reason="NO_MATCHING_VISIBLE_LINK")
    return 0


def task(c, m, context, fixture=False, fixture_base=None):
    check_stop(m)
    log("QUEUE_CLAIM_START")
    job = m.region.claim(c)
    if not job:
        print('QUEUE_EMPTY', flush=True)
        return False
    scope = m.validate_region_job(job)
    m.CURRENT_TASK = job['task_id']
    m.CURRENT_CATEGORY = scope['category']
    print('TASK', job['task_id'], scope['query'], 'offset', scope['start_offset'], flush=True)
    page = None
    g = None
    list_saved = False
    try:
        plan = m.verified_page_plan(c, scope['query'], scope['start_offset'])
        log('PAGE_PLAN', plan=plan)
        if plan['page'] is None:
            raise RuntimeError('PAGE_MAPPING_UNVERIFIED')
        url = (fixture_base if fixture else 'https://map.naver.com') + '/p/search/' + quote(scope['query'], safe='')
        sid = source(c, m, fixture)
        with stage("NEW_PAGE"):
            page = context.new_page()
        diagnostics = BrowserTrace(page, log, m.ALLOWED)
        g = m.Browser(page)
        g.diagnostics = diagnostics
        if fixture:
            def local_document(r):
                if g.phase == 'detail' and r.request.resource_type == 'document' and urlsplit(r.url).hostname == '127.0.0.1':
                    g.documents.append({'id': m.path_id(urlsplit(r.url).path), 'status': r.status, 'path': urlsplit(r.url).path})
            page.context.on('response', local_document)
        with stage('NAVIGATION', url=url):
            response = page.goto(url, wait_until='commit', timeout=30000)
            log('NAVIGATION_HTTP', status=response.status if response else None, wait_until="commit")
            g.check()
        with stage("LIST_FRAME_PHASE"):
            frame = wait_until(g, lambda: visible_frame(page, fixture), label='LIST_FRAME')
        if not frame:
            raise RuntimeError('LIST_FRAME_NOT_FOUND')
        if plan['page'] > 1:
            # Only the actual visible numbered control, no guessed requests.
            def eligible_controls():
                controls = frame.get_by_role('button', name=str(plan['page']), exact=True).all()
                eligible = [loc for loc in controls if loc.is_visible() and loc.is_enabled() and loc.get_attribute('aria-disabled', timeout=1500) != 'true']
                log('PAGE_CONTROLS', page=plan['page'], total=len(controls), eligible=len(eligible))
                return eligible
            controls = wait_until(g, eligible_controls, timeout=10, label='PAGE_CONTROL')
            if not controls:
                raise RuntimeError('PAGE_CONTROL_NOT_VISIBLE')
            g.check()
            with stage('PAGE_CONTROL_CLICK', page=plan['page']):
                controls[0].click(timeout=7000)
        seen = 0
        def inspect_list():
            nonlocal seen
            for candidate in g.events[seen:]:
                info = m.trace_candidate(candidate, scope['query'], scope['start_offset'], ROOTS)
                info['reasons'] = list_reasons(candidate, scope)
                log('LIST_CANDIDATE', **info, accepted=not info['reasons'])
            seen = len(g.events)
        with stage("LIST_JSON_PHASE"):
            events = wait_until(g, lambda: matching(g, scope), label="LIST_JSON", inspect=inspect_list)
        if not events:
            for candidate in g.events:
                info = m.trace_candidate(candidate, scope['query'], scope['start_offset'], ROOTS)
                info['reasons'] = list_reasons(candidate, scope)
                log('LIST_CANDIDATE_REJECTED', **info)
            raise RuntimeError('LIST_JSON_NOT_CONFIRMED')
        ev = events[0]
        rows = ev['value']['businesses']['items']
        if len(rows) > m.region.MAX_RESULTS - scope['start_offset'] + 1:
            raise RuntimeError('RESPONSE_EXCEEDS_EXISTING_SCOPE')
        g.check()
        with stage("LIST_SQL_WRITE", rows=len(rows)):
            rid = m.commit(c, sid, ev, 1)
        if not rid:
            raise RuntimeError('LIST_NOT_COMMITTED')
        # An absent page button is not proof of exhaustion when the response reports more results.
        saved = c.execute('SELECT page_id,actual_rows,reported_total FROM search_page WHERE response_id=?', (rid,)).fetchone()
        if saved is None:
            raise RuntimeError("LIST_SQL_PAGE_MISSING")
        pg, n, total = saved
        log("LIST_SQL_RESULT", response_id=rid, page_id=pg, rows=n, reported_total=total)
        last = scope['start_offset'] + n - 1
        if last >= m.region.MAX_RESULTS or (type(total) is int and last >= total):
            term, nxt = m.region.complete_page(c, job, pg)
        else:
            controls = frame.get_by_role('button', name=str(plan['page'] + 1), exact=True).all()
            next_visible = any(x.is_visible() and x.is_enabled() and x.get_attribute('aria-disabled') != 'true' for x in controls)
            log('NEXT_PAGE_CONTROLS', page=plan['page'] + 1, candidates=len(controls), visible=next_visible, reported_total=total)
            term, nxt = m.region.complete_page(c, job, pg, has_next=True if next_visible else None, next_offset=last + 1 if next_visible else None)
        list_saved = True
        print('LIST_SAVED', len(rows), 'termination', term, 'next_offset', nxt, flush=True)
        try:
            with stage("DETAIL_SAMPLE"):
                detail_sample(c, m, g, frame, sid, 1, ev)
        except m.AccessStop:
            raise
        except Exception as exc:
            log('DETAIL_PARTIAL', error=type(exc).__name__, message=str(exc), stack=traceback.format_exc())
        m.w.verify(c)
        print('COUNTS', json.dumps(m.counts(c), ensure_ascii=False), flush=True)
        if term == 'unknown':
            raise RuntimeError('PAGINATION_UNCONFIRMED')
        return True
    except BaseException as exc:
        log("TASK_ERROR", task=job["task_id"], error=type(exc).__name__, message=str(exc))
        if g is not None and g.denied:
            m.w.atomic(m.STOP, {'time': m.utc(), 'reason': 'HTTP_' + str(g.denied[0])})
        if not list_saved:
            current = c.execute('SELECT state FROM collection_task WHERE task_id=?', (job['task_id'],)).fetchone()
            if current and current[0] == 'RUNNING':
                state = m.region.fail(c, job, str(exc)[:500], blocked=isinstance(exc, m.AccessStop) or bool(g and g.denied))
                log("QUEUE_STATE", task=job["task_id"], state=state)
        raise
    finally:
        if g is not None and hasattr(g, "diagnostics"):
            g.diagnostics.report("TASK_FINAL_NETWORK")
        if page is not None:
            with stage("PAGE_CLOSE"):
                page.close()


def run(db, jobs, bundled=False):
    from browser_start import launch_browser
    with stage('CONFIGURE', db=db):
        m = configure(db)
        check_stop(m)
    with stage('DB_STATUS'):
        wc.status(db)
    log('DB_LOCK_START', path=db.parent / 'place-db-writer.lock')
    with writer_lock(db), contextlib.closing(connect(db)) as c:
        log('DB_LOCK_OK')
        with stage('QUEUE_PREPARE'):
            m.q.schema(c)
            m.v7.schema(c)
            recovered = m.recover_region_jobs(c)
            log('QUEUE_RECOVER', recovered=recovered)
        log('PLAYWRIGHT_START')
        with m.sync_playwright() as pw:
            with stage('BROWSER_LAUNCH', browser='Chromium' if bundled else 'Chrome'):
                browser = launch_browser(pw, bundled)
            try:
                for i in range(jobs):
                    log('JOB_START', index=i+1, requested=jobs, queue=m.region.metrics(c))
                    with stage('CONTEXT_CREATE'):
                        context = browser.new_context(service_workers='block')
                    try:
                        if not task(c, m, context):
                            break
                    finally:
                        with stage('CONTEXT_CLOSE'):
                            context.close()
                    check_stop(m)
                    if i + 1 < jobs:
                        with stage('BETWEEN_JOBS', seconds=15):
                            time.sleep(15)
            finally:
                with stage('BROWSER_CLOSE'):
                    browser.close()
        wc.status(db)


def browser_test(bundled=False):
    # No real website requests. Every browser request is intercepted by a fixture handler.
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / 'fixture.sqlite3'
        wc.init(db)
        m = configure(db)
        query = m.region.scope('11110', '紐⑦뀛', 1)['query']
        pid = '1234567890'
        name = 'Fixture place'
        post = json.dumps({'operationName': 'FixtureList', 'variables': {'input': {'query': query, 'start': 1, 'display': 70}}}, ensure_ascii=False)
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading

        class FixtureHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, body, ctype='text/html'):
                b = body.encode()
                self.send_response(200)
                self.send_header('Content-Type', ctype + '; charset=utf-8')
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                path = urlsplit(self.path).path
                if path.startswith('/p/search/'):
                    self.reply('<iframe name="searchIframe" src="/place/list"></iframe><iframe name="entryIframe" id="entry"></iframe>')
                elif path == '/place/list':
                    self.reply(
                        f'''<ul><li><a class="place_bluelink" href="#" onclick="parent.document.getElementById('entry').src='/place/{pid}/home';return false;">{name}</a></li></ul><script>fetch('/graphql',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:{json.dumps(post)}}})</script>'''
                    )
                elif path == f'/place/{pid}/home':
                    self.reply(
                        f'''<p>{name}</p><script>fetch('/graphql',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{operationName:'FixtureDetail'}})}})</script>'''
                    )
                else:
                    self.send_error(404)

            def do_POST(self):
                op = json.loads(self.rfile.read(int(self.headers['Content-Length']))).get('operationName')
                data = (
                    {'placeList': {'businesses': {'items': [{'id': pid, 'name': name}], 'total': 1}}}
                    if op == 'FixtureList'
                    else {'placeDetail': {'id': pid, 'name': name}, 'visitorReviewStats': {'id': pid, 'totalCount': 1}}
                )
                self.reply(json.dumps({'data': data}), 'application/json')

        server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        m.ALLOWED = {'127.0.0.1'}

        def route(r):
            if r.request.url.startswith(base + '/'):
                r.continue_()
            else:
                r.abort()

        with contextlib.closing(connect(db)) as c:
            with c:
                # Isolate one seeded task in the temporary DB, never touch the user DB.
                c.execute('DELETE FROM collection_task WHERE task_id!=?', (m.region.key('11110', '紐⑦뀛', 1),))
            m.q.schema(c)
            m.v7.schema(c)
            with m.sync_playwright() as pw:
                exe = shutil.which('chromium') or shutil.which('chromium-browser')
                browser = pw.chromium.launch(headless=True) if bundled else pw.chromium.launch(headless=True, executable_path=exe) if exe else pw.chromium.launch(channel='chrome', headless=True)
                context = browser.new_context(service_workers='block')
                context.route('**/*', route)
                try:
                    assert task(c, m, context, fixture=True, fixture_base=base)
                finally:
                    context.close()
                    browser.close()
                    server.shutdown()
                    server.server_close()
            assert c.execute('SELECT count(*) FROM place_identity').fetchone()[0] == 1
            assert c.execute('SELECT state FROM collection_task').fetchone()[0] == 'COMPLETED'
            assert c.execute("SELECT count(*) FROM place_observation WHERE kind='detail'").fetchone()[0] == 1
            assert c.execute('SELECT state FROM place_detail_task').fetchone()[0] == 'PARTIAL'
            m.w.verify(c)
        print('SELF_TEST_OK: browser events, list, exact detail ID, SQLite, queue completion; fixture only.', flush=True)


def self_test():
    # Exercise actual response callback, SQL writer, queue, classifier and rejection cases
    # with fake browser response objects. No browser or external network required.
    from types import SimpleNamespace as N
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / 'fixture.sqlite3'
        wc.init(db)
        m = configure(db)
        with contextlib.closing(connect(db)) as c:
            with c:
                c.execute('DELETE FROM collection_task WHERE task_id!=?', (m.region.key('11110', '紐⑦뀛', 1),))
            m.q.schema(c)
            m.v7.schema(c)
            job = m.region.claim(c)
            scope = m.validate_region_job(job)
            sid = source(c, m, True)
            page = N(context=N(on=lambda *a: None))
            g = m.Browser(page)
            pid = '1234567890'
            title = 'Fixture place'

            def inject(root, value, detail=False, status=200, offset=1):
                g.phase = 'detail' if detail else 'search'
                path = '/place/' + pid + '/home' if detail else '/place/list'
                req = N(
                    url='https://pcmap.place.naver.com/graphql',
                    resource_type='xhr',
                    method='POST',
                    frame=N(page=page, name='entryIframe' if detail else 'searchIframe', url='https://pcmap.place.naver.com' + path),
                    post_data_json={'operationName': 'Fixture', 'variables': {'input': {'query': scope['query'], 'start': offset, 'display': 70}}},
                )
                req.response = lambda: N(status=status, headers={'content-type': 'application/json'}, json=lambda: {'data': {root: value}})
                g.done(req)

            inject('placeList', {'businesses': {'items': [{'id': pid, 'name': title}], 'total': 1}}, offset=71)
            assert not matching(g, scope)
            inject('placeList', {'businesses': {'items': [{'id': pid, 'name': title}], 'total': 1}})
            ev = matching(g, scope)[0]
            rid = m.commit(c, sid, ev, 1)
            assert m.complete_region_response(c, job, rid, None, 1) == ('terminal', None)
            g.events.clear()
            g.shapes.clear()
            inject('placeDetail', {'id': '9999999999', 'name': 'Wrong'}, True)
            bad = m.v7.classify(pid, pid, True, 200, g.shapes)
            assert bad['components']['placeDetail'] == 'IDENTITY_MISMATCH'
            g.events.clear()
            g.shapes.clear()
            inject('placeDetail', {'id': pid, 'name': title}, True)
            inject('visitorReviewStats', {'id': pid, 'totalCount': 1}, True)
            for i, e in enumerate(g.events, 2):
                assert e['frame_id'] == pid and m.w.pid(e['value']['id']) == pid
                assert m.commit(c, sid, e, i, pid)
            result = m.v7.classify(pid, pid, True, 200, g.shapes)
            m.v7.apply(c, pid, True, 200, result)
            assert c.execute('SELECT count(*) FROM place_identity').fetchone()[0] == 1
            assert c.execute('SELECT state FROM collection_task').fetchone()[0] == 'COMPLETED'
            assert c.execute("SELECT count(*) FROM place_observation WHERE kind='detail'").fetchone()[0] == 1
            assert c.execute('SELECT state FROM place_detail_task').fetchone()[0] == 'PARTIAL'
            assert c.execute('SELECT count(*) FROM capture_response').fetchone()[0] == 3
            m.w.verify(c)
            g.denied.append(429)
            before = len(g.events)
            inject('placeDetail', {'id': pid, 'name': title}, True)
            assert len(g.events) == before
            print('SELF_TEST_OK: original response callback, list + exact detail ID, queue, SQLite, restriction rejection. Synthetic inputs only.', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument('--authorized', action='store_true')
    modes.add_argument('--self-test', action='store_true')
    modes.add_argument('--browser-test', action='store_true')
    modes.add_argument('--status', action='store_true')
    p.add_argument('--bundled', action='store_true')
    p.add_argument('--jobs', type=int, choices=range(1,11), default=1)
    p.add_argument('--db', type=Path, default=wc.DEFAULT_DB)
    a = p.parse_args()
    log('PATCH_VERSION', version='2026-12-11-v2')
    log('RUN_START', pid=os.getpid(), python=sys.executable, version=sys.version.split()[0], cwd=Path.cwd(), db=a.db, mode='self-test' if a.self_test else 'browser-test' if a.browser_test else 'status' if a.status else 'authorized', jobs=a.jobs, bundled=a.bundled)
    with stage('SOURCE_VERIFY'):
        wc.verify_source()
    if a.self_test:
        with stage('SELF_TEST'):
            self_test()
    elif a.browser_test:
        with stage('BROWSER_FIXTURE_TEST'):
            browser_test(a.bundled)
    elif a.status:
        wc.status(a.db)
    else:
        run(a.db.resolve(), a.jobs, a.bundled)
    log('RUN_END', exit_code=0)
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log('RUN_INTERRUPTED', exit_code=130)
        sys.exit(130)
    except Exception as exc:
        log('RUN_FAILED', error=type(exc).__name__, message=str(exc), exit_code=1)
        traceback.print_exc()
        sys.exit(1)
