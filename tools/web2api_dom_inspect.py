"""Read structural DOM diagnostics from one explicitly selected CDP tab.
No navigation, submission, page mutation, cookie access or profile changes.
"""
import argparse
import asyncio
import json
import urllib.request
import websockets

JS = r'''(() => {
const visible=e=>!!e&&e.isConnected&&e.getClientRects().length>0&&!e.closest('[hidden],[inert],[aria-hidden="true"]');
const selectors=['main','[data-conversation-transcript]','[data-message-role]','[data-message-author-role]','[data-message-id]','[data-assistant-markdown-root]','[data-user-message-copy]','[data-assistant-message-actions]','[data-testid^="conversation-turn-"]','.markdown','article','iframe'];
const describe=e=>{const s=getComputedStyle(e);return {tag:e.tagName,id:e.id,
 attrs:Object.fromEntries(Array.from(e.attributes).filter(a=>/^(role|hidden|inert|aria-hidden|aria-busy|data-testid|data-message-role|data-message-author-role|data-message-id|data-message-complete|data-assistant-content-started)$/.test(a.name)).map(a=>[a.name,a.value])),
 data_names:Array.from(e.attributes).map(a=>a.name).filter(n=>n.startsWith('data-')),
 display:s.display,visibility:s.visibility,opacity:s.opacity,rects:e.getClientRects().length,
 blocked_ancestor:(e.closest('[hidden],[inert],[aria-hidden="true"]')||{}).tagName||null,
 text_chars:(e.innerText||e.textContent||'').trim().length,
 parents:Array.from((function*(n){for(let i=0;n&&i<6;i++,n=n.parentElement)yield n;})(e.parentElement)).map(p=>({tag:p.tagName,id:p.id,display:getComputedStyle(p).display,aria_hidden:p.getAttribute('aria-hidden')}))};};
const report={path:location.pathname,ready:document.readyState,counts:{},samples:{}};
for(const selector of selectors){const nodes=Array.from(document.querySelectorAll(selector));report.counts[selector]={all:nodes.length,visible:nodes.filter(visible).length};report.samples[selector]=nodes.slice(-12).map(describe);}
report.unrecognized=Array.from(document.querySelectorAll('*')).filter(e=>Array.from(e.attributes).some(a=>/message|transcript|assistant/.test(a.name))&&!e.matches(selectors.join(','))).slice(-30).map(describe);
report.main_children=Array.from(document.querySelector('main')?.children||[]).map(describe);
return JSON.stringify(report);
})()'''

async def main(target_id):
    with urllib.request.urlopen('http://127.0.0.1:9222/json/list',timeout=5) as r:
        targets=json.load(r)
    selected=[t for t in targets if t.get('id')==target_id and t.get('type')=='page' and t.get('url','').startswith('https://chatgpt.com/')]
    if len(selected)!=1:
        raise SystemExit('Owned target not found; obtain current Created owned tab ID from logs.')
    async with websockets.connect(selected[0]['webSocketDebuggerUrl'],max_size=2000000,open_timeout=5) as ws:
        await ws.send(json.dumps({'id':1,'method':'Runtime.evaluate','params':{'expression':JS,'returnByValue':True}}))
        async with asyncio.timeout(15):
            while True:
                message=json.loads(await ws.recv())
                if message.get('id')!=1:continue
                if message.get('error') or message.get('result',{}).get('exceptionDetails'):
                    raise RuntimeError('DOM read failed')
                print(json.dumps(json.loads(message['result']['result']['value']),ensure_ascii=False,indent=2))
                break

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',required=True)
    asyncio.run(main(parser.parse_args().target))
