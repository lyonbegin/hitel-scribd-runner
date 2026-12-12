"""Replace the active first-page roundtrip's hardcoded width with observed native pagination evidence."""
import ast,hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);p=root/'windows_run.py';s=p.read_text()
def replace(old,new):
    global s
    assert s.count(old)==1,old[:100]
    s=s.replace(old,new,1)
replace("def capture_list(g, frame, scope, page_number, inspect=None):", """def observed_numbered_page(g, scope, number, start_index=0):
    # Only freshly received native search data, grounded in the actual clicked
    # page number and its own observed request offset/display. Never synthesize
    # a response or use hardcoded page width.
    if type(number) is not int or number<2:raise ValueError('INVALID_NUMBERED_PAGE')
    verified=[]
    for event in g.events[start_index:]:
        meta=event.get('meta') or {}
        width=meta.get('display')
        start=meta.get('start')
        if type(width) is not int or width<=0 or type(start) is not int:continue
        expected=1+(number-1)*width
        if start!=expected:continue
        if list_reasons(event,dict(scope,start_offset=expected)):continue
        group=event['value']['businesses'];rows=group['items'];total=group.get('total')
        if len(rows)>width:continue
        if type(total) is int and (start>total or start+len(rows)-1>total):continue
        verified.append(event)
    return verified


def capture_list(g, frame, scope, page_number, inspect=None):""")
replace("""        if eligible_page_controls(frame, 2):
            log('PAGE1_ROUNDTRIP_START', reason='INITIAL_JSON_NOT_CONFIRMED')
            start = len(g.events)
            click_page(g, frame, 2)
            second = dict(scope, start_offset=71)
            if not wait_until(g, lambda: matching(g, second, start), timeout=15, label='PAGE2_JSON', inspect=inspect):
                log('PAGE2_JSON_NOT_CONFIRMED', action='RETURN_TO_PAGE1')""","""        # An initial response may have arrived while the numbered controls loaded.
        g.check()
        late=matching(g,scope)
        if late:
            log('PAGE1_LATE_JSON_CONFIRMED',count=len(late))
            return late
        if eligible_page_controls(frame, 2):
            log('PAGE1_ROUNDTRIP_START', reason='INITIAL_JSON_NOT_CONFIRMED')
            start = len(g.events)
            click_page(g, frame, 2)
            second=wait_until(g,lambda:observed_numbered_page(g,scope,2,start),timeout=15,label='PAGE2_JSON',inspect=inspect)
            if not second:
                log('PAGE2_JSON_NOT_CONFIRMED',action='STOP_WITHOUT_NEXT_CLICK')
                return []
            meta=second[0]['meta']
            log('PAGE2_JSON_CONFIRMED',observed_offset=meta['start'],observed_display=meta['display'],rows=len(second[0]['value']['businesses']['items']))
            g.check()""")
compile(s,str(p),'exec')
t=ast.parse(s)
f=next(x for x in t.body if isinstance(x,ast.FunctionDef) and x.name=='capture_list')
assert not any(isinstance(n,ast.Constant) and type(n.value) is int and n.value in (50,51,70,71) for n in ast.walk(f))
p.write_text(s)
manifest=root/'SOURCE_SHA256.txt';rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('DYNAMIC_PAGINATION_PATCH_OK no_fixed_width_in_active_capture',flush=True)
