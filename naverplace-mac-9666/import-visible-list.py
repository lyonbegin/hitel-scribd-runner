#!/usr/bin/env python3
"""Import public, visibly rendered business names/IDs from one already loaded PCMAP list.
No navigation, network replay, external endpoint calls, or persisted raw cache."""
import importlib.util,json,re,tempfile
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parent
MARKERS=[ROOT/"data/observer-access-stop",ROOT/"data/worker-v3-stop.json",Path.home()/"HITEL-NaverPlace-mac/database-v1/site-probe-stop.json"]
def guarded():
    if any(p.exists() for p in MARKERS):
        raise SystemExit("STOP_PRESENT")
JS=r"""() => {
 const cache=window.__APOLLO_STATE__;
 if (!cache || typeof cache!=='object') return {state:'NO_CACHE',items:[]};
 const root=cache.ROOT_QUERY||{};
 const fieldName=k=>k.split('(')[0].split(':')[0];
 const resolve=x=>x&&typeof x==='object'&&typeof x.__ref==='string'?cache[x.__ref]:x;
 const permitted=new Set(['placeList','restaurants','openingRestaurants','businesses','places','searchPlaces','searchResults']);
 const metadata=Object.keys(root).map(k=>({field:fieldName(k),shape:Object.keys(resolve(root[k])||{}).slice(0,25).map(fieldName)})).slice(0,50);
 const text=document.body?.innerText||'';
 const seen=new Set(),items=[];
 function walk(value,depth){
  if(depth>7||items.length>=50)return;
  let v=resolve(value);
  if(!v||typeof v!=='object'||seen.has(v))return;
  seen.add(v);
  if(Array.isArray(v)){for(const x of v)walk(x,depth+1);return;}
  const id=String(v.id??v.placeId??v.businessId??'');
  const name=typeof v.name==='string'?v.name.trim():typeof v.businessName==='string'?v.businessName.trim():'';
  if(/^[0-9]{5,20}$/.test(id)&&name.length>0&&name.length<=150&&text.includes(name)){
   if(!items.some(x=>x.id===id))items.push({id,name});
   return;
  }
  for(const [k,x] of Object.entries(v)){
   if(['items','businesses','places','restaurants','list','results','edges','node','nodes','data','placeList','openingRestaurants','searchResults'].includes(fieldName(k)))walk(x,depth+1);
  }
 }
 for(const [k,x] of Object.entries(root))if(permitted.has(fieldName(k)))walk(x,0);
 return {state:'OK',metadata,items};
}"""
def main():
    guarded()
    spec=importlib.util.spec_from_file_location("collector",ROOT/"collector-mac.py")
    collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(collector)
    print("BEFORE",json.dumps(collector.status(collector.DB)),flush=True)
    with sync_playwright() as p:
        b=p.chromium.connect_over_cdp("http://127.0.0.1:9566",timeout=10000)
        pages=[pg for c in b.contexts for pg in c.pages if urlsplit(pg.url).hostname=="pcmap.place.naver.com" and urlsplit(pg.url).path=="/restaurant/list"]
        if len(pages)!=1:raise SystemExit("EXPECTED_ONE_PUBLIC_LIST")
        page=pages[0]
        if page.evaluate("performance.getEntriesByType('navigation')[0]?.responseStatus??0")!=200:
            raise SystemExit("STATUS_NOT_200")
        obs=importlib.util.spec_from_file_location("stop_guard",ROOT/"observe-public.py")
        guard=importlib.util.module_from_spec(obs);obs.loader.exec_module(guard)
        reason=guard.stop_reason(200,page.url,"document") or guard.rendered_reason(page)
        if reason:
            guard.capture_restriction(page,reason)
            raise SystemExit("PAGE_RESTRICTION "+reason)
        result=page.evaluate(JS)
    guarded()
    print("PUBLIC_LIST_SHAPE",json.dumps(result.get("metadata",[]),ensure_ascii=False),flush=True)
    items=result.get("items",[])
    if not items:
        print("NO_VERIFIED_VISIBLE_ITEMS",result.get("state"),flush=True)
        return
    if not all(re.fullmatch(r"[0-9]{5,20}",i["id"]) and 0<len(i["name"])<=150 and set(i)=={"id","name"} for i in items):
        raise SystemExit("INVALID_ITEMS")
    print("VERIFIED_VISIBLE_ITEMS",len(items),flush=True)
    with tempfile.TemporaryDirectory(prefix="visible-place-") as tmp:
        f=Path(tmp)/"visible-public-list-sample.jsonl"
        payload={"event":"AJAX_BODY","status":200,"provenance":"visible_public_page_sample_not_network_capture","body":{"data":{"placeList":{"businesses":{"items":items}}}}}
        f.write_text(json.dumps(payload,ensure_ascii=False)+"\n",encoding="utf-8")
        guarded()
        n=collector.ingest(collector.DB,f,mode="authorized_input")
    print("IMPORTED_ROOTS",n,flush=True)
    print("AFTER",json.dumps(collector.status(collector.DB)),flush=True)
if __name__=="__main__":main()
