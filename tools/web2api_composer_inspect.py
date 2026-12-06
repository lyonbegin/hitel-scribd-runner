"""Read-only diagnostics of live ChatGPT editor/button structure on Fly Chrome.
No navigation, submit, input, cookies, message text, or request/header collection.
"""
import argparse, asyncio, json, urllib.request
from urllib.parse import urlsplit
import websockets

JS = r"""(() => {
 const exact='form[data-chatgpt-composer] [data-composer-markdown][contenteditable=true],#prompt-textarea[contenteditable=true],div.ProseMirror[contenteditable=true],textarea#prompt-textarea,textarea[name=prompt-textarea],textarea#mobile-composer-prompt,textarea[data-mobile-composer-prompt],textarea[name=prompt][aria-label="Chat with ChatGPT"]';
 const fallback='main form [contenteditable=true],main form textarea';
 const visible=e=>e.isConnected&&e.getClientRects().length>0&&e.offsetWidth>0&&e.offsetHeight>0&&!e.closest('[hidden],[inert],[aria-hidden=true]')&&(()=>{for(let n=e;n;n=n.parentElement){const c=getComputedStyle(n);if(c.display==='none'||c.visibility==='hidden'||c.visibility==='collapse'||c.opacity==='0')return false;}return true;})();
 const editable=e=>visible(e)&&(e.isContentEditable||(e.tagName==='TEXTAREA'&&!e.disabled&&!e.readOnly));
 const desc=e=>{if(!e)return null;const r=e.getBoundingClientRect(),f=e.closest('form');return {
  tag:e.tagName,id:e.id||null,cls:typeof e.className==='string'?e.className.slice(0,220):null,
  attrs:Object.fromEntries(Array.from(e.attributes).filter(a=>/^(role|name|type|contenteditable|aria-label|aria-multiline|aria-disabled|aria-busy|data-testid|data-composer-markdown|data-chatgpt-composer|data-mobile-composer-prompt|data-composer-voice-start|data-dictation-button)$/.test(a.name)).map(a=>[a.name,a.value])),
  data_names:Array.from(e.attributes).map(a=>a.name).filter(n=>n.startsWith('data-')),
  visible:visible(e),editable:editable(e),disabled:!!e.disabled,readOnly:!!e.readOnly,active:document.activeElement===e,
  bounds:{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)},
  text_chars:(e.tagName==='TEXTAREA'||e.tagName==='INPUT'?e.value||'':e.innerText||'').length,
  form:f?{id:f.id,attrs:Array.from(f.attributes).map(a=>a.name)}:null,
  parents:Array.from((function*(n){for(let i=0;n&&i<5;i++,n=n.parentElement)yield n;})(e.parentElement)).map(p=>({tag:p.tagName,id:p.id||null,role:p.getAttribute('role'),testid:p.getAttribute('data-testid')}))
 };};
 const es=Array.from(document.querySelectorAll(exact)).filter(editable);
 const fs=Array.from(document.querySelectorAll(fallback)).filter(e=>editable(e)&&!!e.closest('form')&&(e.getAttribute('aria-multiline')==='true'||(e.isContentEditable&&e.getAttribute('role')==='textbox')||!!e.closest('fieldset'))&&!e.closest('nav,aside,[role=dialog]'));
 const editor=es.length?(es.length===1?es[0]:null):(fs.length===1?fs[0]:null);
 const form=editor?.closest('form');
 const buttons=form?Array.from(form.querySelectorAll('button')).filter(b=>b.form===form&&visible(b)&&!b.disabled&&b.getAttribute('aria-disabled')!=='true'&&b.getAttribute('aria-busy')!=='true'&&!b.matches('[data-testid=stop-button],[data-composer-voice-start],[data-dictation-button]')):[];
 const strong=buttons.filter(b=>b.matches('[data-testid=send-button],button[type=submit][aria-label="보내기"],button[type=submit][aria-label*="Send" i]'));
 const structural=buttons.filter(b=>b.getAttribute('type')==='submit');
 const hasText=!!editor&&!!(editor.tagName==='TEXTAREA'?editor.value:editor.innerText)?.trim();
 const selected=hasText?(strong.length?(strong.length===1?strong[0]:null):(structural.length===1?structural[0]:null)):null;
 return {ready:document.readyState,visibility:document.visibilityState,has_focus:document.hasFocus(),
  active:desc(document.activeElement),exact_count:es.length,fallback_count:fs.length,resolved_editor:desc(editor),
  resolved_send:desc(selected),editor_has_text:hasText,strong_count:strong.length,submit_count:structural.length,
  editor_candidates:Array.from(document.querySelectorAll('textarea,input:not([type=hidden]),[contenteditable],[role=textbox]')).slice(0,40).map(desc),
  button_candidates:Array.from(document.querySelectorAll('button,[role=button],input[type=submit]')).filter(b=>visible(b)&&(!b.closest('nav,aside,header')||b.closest('form'))).slice(-80).map(desc)
 };
})()"""

def targets():
    with urllib.request.urlopen('http://127.0.0.1:9222/json/list',timeout=5) as r:
        return [t for t in json.load(r) if t.get('type')=='page' and urlsplit(t.get('url','')).hostname=='chatgpt.com' and urlsplit(t.get('url','')).scheme=='https']

async def inspect(t):
    async with websockets.connect(t['webSocketDebuggerUrl'],max_size=4_000_000,open_timeout=5) as ws:
        await ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':JS,'returnByValue':True}}))
        async with asyncio.timeout(10):
            while True:
                r=json.loads(await ws.recv())
                if r.get('id')!=1:continue
                if r.get('error') or r.get('result',{}).get('exceptionDetails'):raise RuntimeError('DOM_READ_FAILED')
                return {'target_id':t['id'],'path_kind':urlsplit(t['url']).path.split('/')[1] if '/' in urlsplit(t['url']).path else '',**r['result']['result']['value']}

async def main(args):
    end=asyncio.get_running_loop().time()+args.watch
    prev={}
    while True:
        for t in targets():
            if args.target and t['id']!=args.target:continue
            try:
                report=await inspect(t)
                signature=json.dumps(report,sort_keys=True,ensure_ascii=False)
                if prev.get(t['id'])!=signature:
                    prev[t['id']]=signature
                    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
            except Exception as e:
                print(json.dumps({'target_id':t['id'],'error':type(e).__name__}),flush=True)
        if asyncio.get_running_loop().time()>=end:break
        await asyncio.sleep(1)
    if not prev:print('NO_CHATGPT_PAGE_FOUND',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--target')
    p.add_argument('--watch',type=int,default=0,choices=range(0,121),metavar='SECONDS')
    asyncio.run(main(p.parse_args()))
