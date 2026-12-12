"""Require a real numbered pagination click before accepting first-page data."""
import ast,hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);p=root/'windows_run.py';s=p.read_text()
def replace_func(name,new):
    global s
    t=ast.parse(s);f=next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name==name)
    lines=s.splitlines(keepends=True)
    s=''.join(lines[:f.lineno-1])+new.strip()+'\n'+''.join(lines[f.end_lineno:])
replace_func('eligible_page_controls', '''
def eligible_page_controls(frame, number):
    # zRM9F is the actual bottom pagination container observed on the Mac.
    # Semantic navigation containers are accepted only if explicitly labeled pagination.
    containers=frame.locator('div.zRM9F, nav[aria-label*="Pagination" i], [role="navigation"][aria-label*="Pagination" i], nav[aria-label*="\\ud398\\uc774\\uc9c0"], [role="navigation"][aria-label*="\\ud398\\uc774\\uc9c0"]')
    controls=containers.get_by_role('button',name=str(number),exact=True).all()
    matches=[x for x in controls if x.is_visible() and x.is_enabled() and x.get_attribute('aria-disabled',timeout=1500)!='true']
    log('PAGE_CONTROLS',page=number,total=len(controls),eligible=len(matches),scope='PAGINATION_CONTAINER')
    if len(matches)>1:raise RuntimeError('AMBIGUOUS_PAGINATION_CONTROL:'+str(number))
    return matches
''')
replace_func('click_page', '''
def click_page(g,frame,number):
    controls=wait_until(g,lambda:eligible_page_controls(frame,number),timeout=10,label='PAGE_CONTROL')
    if not controls:raise RuntimeError('PAGE_CONTROL_NOT_VISIBLE:'+str(number))
    g.check()
    with stage('PAGE_CONTROL_CLICK',page=number):
        el=controls[0]
        el.scroll_into_view_if_needed(timeout=7000)
        info=el.evaluate("""e=>({tag:e.tagName,cls:e.className,parent:e.parentElement.className,role:e.getAttribute('role'),current:e.getAttribute('aria-current'),text:(e.innerText||'').trim()})""")
        log('PAGINATION_CLICK_TARGET',page=number,**info)
        g.check()
        el.click(timeout=7000)
    log('PAGINATION_CLICK_DISPATCHED',page=number)
''')
replace_func('capture_list', '''
def capture_list(g,frame,scope,page_number,inspect=None):
    if page_number!=1:
        return reach_page(g,frame,scope,page_number,inspect)
    # Navigation or an unsolicited response is never sufficient.
    # A fresh response after the real first-page pagination click is required.
    buttons=wait_until(g,lambda:eligible_page_controls(frame,1),timeout=20,label='PAGINATION_FIRST_READY',inspect=inspect)
    if not buttons:
        log('PAGINATION_ABSENT',reason='NO_VERIFIED_FIRST_PAGE_CONTROL')
        return []
    g.check()
    prior=matching(g,scope)
    log('PAGE1_CLICK_REQUIRED',preclick_verified=len(prior))
    start=len(g.events)
    click_page(g,frame,1)
    events=wait_until(g,lambda:matching(g,scope,start),label='PAGE1_CLICK_JSON',timeout=40,inspect=inspect)
    if events:
        log('PAGE1_CLICK_JSON_CONFIRMED',count=len(events))
        return events
    # A selected page may not refresh. Only use ordinary visible page controls;
    # stop if the next native response cannot be verified.
    g.check()
    if not eligible_page_controls(frame,2):
        log('PAGE1_CLICK_NO_FRESH_JSON',reason='NO_VERIFIED_RESPONSE_AFTER_VISIBLE_CLICK')
        return []
    log('PAGE1_ROUNDTRIP_START',reason='FIRST_CLICK_NO_FRESH_JSON')
    start=len(g.events)
    click_page(g,frame,2)
    second=wait_until(g,lambda:observed_numbered_page(g,scope,2,start),timeout=15,label='PAGE2_JSON',inspect=inspect)
    if not second:
        log('PAGE2_JSON_NOT_CONFIRMED',action='STOP_WITHOUT_NEXT_CLICK')
        return []
    meta=second[0]['meta']
    log('PAGE2_JSON_CONFIRMED',observed_offset=meta['start'],observed_display=meta['display'])
    g.check()
    start=len(g.events)
    click_page(g,frame,1)
    events=wait_until(g,lambda:matching(g,scope,start),label='PAGE1_RETURN_CLICK_JSON',timeout=40,inspect=inspect)
    if events:log('PAGE1_CLICK_JSON_CONFIRMED',count=len(events))
    else:log('PAGE1_CLICK_NO_FRESH_JSON',reason='NO_VERIFIED_RESPONSE_AFTER_RETURN_CLICK')
    return events
''')
compile(s,str(p),'exec')
p.write_text(s)
manifest=root/'SOURCE_SHA256.txt';rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('MANDATORY_FIRST_PAGINATION_PATCH_OK',flush=True)
