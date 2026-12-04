#!/usr/bin/env python3
"""Preserve and profile already-acquired local research JSON. No network access."""
import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(p)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def payload(obj):
    if not isinstance(obj,dict):return None,None
    for z in (obj,obj.get("body"),obj.get("json"),obj.get("data"),obj.get("response")):
        if not isinstance(z,dict):continue
        if isinstance(z.get("articleList"),list) and isinstance(z.get("isMoreData"),bool):return "list",z
        if isinstance(z.get("articleDetail"),dict):return "detail",z
    return None,None

def profile(rows):
    count=Counter()
    types=defaultdict(Counter)
    for x in rows:
        if not isinstance(x,dict):continue
        for k,v in x.items():
            count[k]+=1
            types[k][type(v).__name__]+=1
    return [{"field":k,"present":count[k],"types":dict(types[k])} for k in sorted(count)]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    root=Path(a.root)
    out=Path(a.output)
    records=[]
    catalog=[]
    unique=set()
    lists=[]
    details=[]
    seen_ids=set()
    details_ids=set()
    errors=[]
    def ingest(obj,label):
        kind,body=payload(obj)
        if kind is None:return
        # Preserve the original captured JSON object, including its envelope where available.
        b=json.dumps(obj,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode("utf-8")
        sha=digest(b)
        if sha in unique:return
        unique.add(sha)
        filename=f"raw/{kind}/{sha}.json"
        dst=out/filename
        write(dst,obj)
        entry={"kind":kind,"source":label,"normalized_sha256":sha,"file":filename}
        if kind=="list":
            rows=[r for r in body["articleList"] if isinstance(r,dict)]
            lists.extend(rows)
            for r in rows:
                if r.get("articleNo") is not None:seen_ids.add(str(r["articleNo"]))
            entry.update(rows=len(rows),isMoreData=body["isMoreData"],response_fields=sorted(body))
        else:
            d=body["articleDetail"]
            details.append(d)
            if d.get("articleNo") is not None:details_ids.add(str(d["articleNo"]))
            entry["response_fields"]=sorted(body)
        catalog.append(entry)
    for path in sorted((root/"list-survey-20261204").glob("*.json")):
        try:ingest(json.loads(path.read_text(encoding="utf-8-sig")),str(path.relative_to(root)))
        except (ValueError,OSError) as e:errors.append({"source":path.name,"type":type(e).__name__})
    journal=root/"ajax.jsonl"
    if journal.is_file():
        with journal.open(encoding="utf-8-sig") as f:
            for i,line in enumerate(f,1):
                try:
                    obj=json.loads(line)
                    if isinstance(obj,dict) and obj.get("status",200)!=200:continue
                    ingest(obj,f"ajax.jsonl:{i}")
                except (ValueError,OSError) as e:errors.append({"source":f"ajax.jsonl:{i}","type":type(e).__name__})
    meta={"created_at_utc":datetime.now(timezone.utc).isoformat(),"purpose":"offline research snapshot, not operational inventory","network_requests":0,"list_payloads":sum(x["kind"]=="list" for x in catalog),"detail_payloads":sum(x["kind"]=="detail" for x in catalog),"list_rows":len(lists),"unique_list_ids":len(seen_ids),"detail_rows":len(details),"unique_detail_ids":len(details_ids),"list_fields":len(profile(lists)),"detail_fields":len(profile(details)),"errors":errors}
    write(out/"manifest.json",{"summary":meta,"captures":catalog})
    write(out/"schema_profile.json",{"listing_fields":profile(lists),"detail_fields":profile(details)})
    print("CORPUS_SUMMARY "+json.dumps(meta,ensure_ascii=False),flush=True)
    print("FIELD_NAMES "+json.dumps({"list":[x["field"] for x in profile(lists)],"detail":[x["field"] for x in profile(details)]},ensure_ascii=False),flush=True)
    if not lists:raise SystemExit("NO_EXISTING_LIST_DATA")

if __name__=="__main__":main()
