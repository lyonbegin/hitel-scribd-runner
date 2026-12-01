"""Read structural DOM diagnostics from one explicitly selected CDP tab.
No navigation, submission, page mutation, cookie access or profile changes.
"""
import argparse
import asyncio
import json
import urllib.request
import websockets

JS = r'''(() => {
const visible=e=>!!e&&e.isConnected&&e.getClientRects().length>0&&!e.closest('[hidden],[inert],[aria-hidden="true"]')&&(()=>{for(let n=e;n;n=n.parentElement){let s=getComputedStyle(n);if(s.display==='none'||s.visibility==='hidden')return false;}return true;})();
const mains=Array.from(document.querySelectorAll('main')).filter(visible);
if(mains.length!==1)return JSON.stringify({error:'ambiguous_visible_main',count:mains.length});
const root=mains[0];
const attrs=e=>Object.fromEntries(Array.from(e.attributes).filter(a=>/^(id|class|role|title|type|disabled|aria-(label|busy|hidden)|data-(testid|transcript.*|turn.*|final.*|local-conversation.*|chatgpt-(search|selection|assistant).*|dil.*|markdown.*|state|stream.*|complete.*|is-.*))$/.test(a.name)).map(a=>[a.name,a.value]));
const node=e=>({tag:e.tagName,attrs:attrs(e),visible:visible(e),display:getComputedStyle(e).display,text_chars:(e.innerText||e.textContent||'').trim().length});
const selectors=['[data-rail-chat-transcript]','[data-turn-transcript]','[data-transcript-key]','[data-user-message-bubble]','[data-turn-response]','[data-chatgpt-assistant-response]','[data-markdown-copy]','[data-dil-response]','button','[aria-busy="true"]'];
const result={path:location.pathname,main_id:root.id,samples:{}};
for(const sel of selectors)result.samples[sel]=Array.from(root.querySelectorAll(sel)).filter(visible).slice(-30).map(e=>({...node(e),text:sel==='[data-user-message-bubble]'||sel==='[data-markdown-copy]'||sel==='button'?(e.innerText||'').slice(0,600):undefined,parents:Array.from((function*(n){for(let i=0;n&&n!==root&&i<8;i++,n=n.parentElement)yield n;})(e.parentElement)).map(node)}));
return JSON.stringify(result);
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
