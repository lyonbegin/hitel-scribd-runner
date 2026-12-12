"""Apply item-level failure classification to the reproducible V13 candidate."""
import hashlib,sys
from pathlib import Path

def replace(s,a,b):
    if s.count(a)!=1:raise ValueError('ANCHOR_MISMATCH '+a[:100])
    return s.replace(a,b,1)

def patch(root):
    p=root/'detail_public_v13.py';s=p.read_text()
    s=replace(s,"HOSTS=DATA_HOSTS","""HOSTS=DATA_HOSTS

class DetailItemUnresolved(RuntimeError):
    # Normal scoped HTTP response confirmed, but no usable detail root.
    pass""")
    s=replace(s,"docs=set();pending=[];denied=[];results={};started=time.monotonic()","""docs=set();pending=[];denied=[];results={};started=time.monotonic()
    stats={'graphql_finished':0,'frame_rejected':0,'json_200':0,'clean_batches':0,'body_errors':0,'non_json_or_status':0,'oversize':0,'empty_projection':0}
    roots_seen=set()
    restriction_codes={'FORBIDDEN','UNAUTHENTICATED','TOO_MANY_REQUESTS','RATE_LIMITED','ACCESS_DENIED'}""")
    s=replace(s,"        if (same_host(req.url) or host_is(req.url,API)) and u.path=='/graphql' and req.method=='POST' and frame_id(req.frame.url)==pid:pending.append(req)","""        if (same_host(req.url) or host_is(req.url,API)) and u.path=='/graphql' and req.method=='POST':
            stats['graphql_finished']+=1
            if frame_id(req.frame.url)==pid:pending.append(req)
            else:stats['frame_rejected']+=1""")
    s=replace(s,"        deadline=time.monotonic()+timeout","""        deadline=time.monotonic()+timeout
        log('DETAIL_PUBLIC_WAIT_START',place_id=pid,timeout_s=timeout,document_status=nav.status,navigation_ms=round((time.monotonic()-started)*1000))""")
    s=replace(s,"""                    if r is None or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():continue
                    if int(r.headers.get('content-length','0') or 0)>2000000:continue
                    data=project_batch(r.json(),req.post_data_json,pid,m.w.project)""","""                    if r is None or r.status!=200 or 'json' not in r.headers.get('content-type','').lower():
                        stats['non_json_or_status']+=1;continue
                    if int(r.headers.get('content-length','0') or 0)>2000000:
                        stats['oversize']+=1;continue
                    raw=r.json();ops=req.post_data_json
                    stats['json_200']+=1
                    rs=raw if isinstance(raw,list) else [raw]
                    os=ops if isinstance(ops,list) else [ops]
                    for envelope in rs:
                        if not isinstance(envelope,dict):continue
                        for err in envelope.get('errors') or []:
                            if not isinstance(err,dict):continue
                            ext=err.get('extensions') or {}
                            code=str(ext.get('code','')).upper() if isinstance(ext,dict) else ''
                            msg=str(err.get('message',''))
                            if code in restriction_codes or re.search(r'captcha|too many requests|rate limit|access denied|자동입력 방지|비정상적인 접근|접근이 제한|보안 확인',msg,re.I):
                                m.w.atomic(m.STOP,{'time':m.utc(),'reason':'GRAPHQL_ACCESS_RESTRICTION'})
                                raise m.AccessStop('GRAPHQL_ACCESS_RESTRICTION')
                    if rs and len(rs)==len(os) and all(isinstance(e,dict) and not e.get('errors') and isinstance(e.get('data'),dict) for e in rs):
                        stats['clean_batches']+=1
                    for e in rs:
                        if isinstance(e,dict) and isinstance(e.get('data'),dict):
                            roots_seen.update(k for k in e['data'] if isinstance(k,str) and k in ROOTS)
                    data=project_batch(raw,ops,pid,m.w.project)
                    if not data:stats['empty_projection']+=1
                    log('DETAIL_PUBLIC_BATCH',place_id=pid,response_count=len(rs),operation_count=len(os),accepted_roots=sorted(data),allowed_roots_seen=sorted(roots_seen),elapsed_ms=round((time.monotonic()-started)*1000),**stats)""")
    s=replace(s,"""                except Exception as exc:
                    log('DETAIL_PUBLIC_BODY_ERROR',place_id=pid,error=type(exc).__name__)""","""                except m.AccessStop:raise
                except Exception as exc:
                    stats['body_errors']+=1
                    log('DETAIL_PUBLIC_BODY_ERROR',place_id=pid,error=type(exc).__name__)""")
    s=replace(s,"            if time.monotonic()>=deadline:raise RuntimeError('PUBLIC_DETAIL_JSON_NOT_CONFIRMED')","""            if time.monotonic()>=deadline:
                check()
                frame_ok=any(frame_id(f.url)==pid for f in page.frames)
                normal=pid in docs and frame_ok and stats['clean_batches']>0
                log('DETAIL_PUBLIC_TIMEOUT',place_id=pid,timeout_s=timeout,elapsed_ms=round((time.monotonic()-started)*1000),document_confirmed=pid in docs,frame_confirmed=frame_ok,normal_response_confirmed=normal,allowed_roots_seen=sorted(roots_seen),**stats)
                if normal:raise DetailItemUnresolved('NORMAL_JSON_NO_VERIFIED_DETAIL_ROOT')
                raise RuntimeError('PUBLIC_DETAIL_JSON_NOT_CONFIRMED')""")
    p.write_text(s)
    p=root/'windows_run.py';s=p.read_text()
    s=replace(s,"""            except m.AccessStop:raise
            except Exception as exc:
                errors[pid]=type(exc).__name__+':'+str(exc)[:100]
                log('DETAIL_PUBLIC_FAILED',place_id=pid,reason=errors[pid])
                # No automatic repeat; stop the current page on an unconfirmed response.
                break""","""            except m.AccessStop:raise
            except public_v13.DetailItemUnresolved as exc:
                errors[pid]=type(exc).__name__+':'+str(exc)[:100]
                log('DETAIL_ITEM_FAILED_CONTINUE',place_id=pid,index=i,reason=errors[pid])
                g.check()
                continue
            except Exception as exc:
                errors[pid]=type(exc).__name__+':'+str(exc)[:100]
                log('DETAIL_PUBLIC_FAILED',place_id=pid,reason=errors[pid])
                # Unconfirmed transport, storage failure or access ambiguity: stop safely.
                break""")
    s=replace(s,"    attempted=previous=saved=0;errors={}","    attempted=previous=saved=0;errors={};attempted_ids=set()")
    s=replace(s,"""            attempted+=1
            log('DETAIL_PROGRESS',index=i,target_total=len(targets),place_id=pid,mode='PUBLIC_PAGE_NO_CLICK')""","""            attempted+=1;attempted_ids.add(pid)
            log('DETAIL_PROGRESS',index=i,target_total=len(targets),place_id=pid,mode='PUBLIC_PAGE_NO_CLICK')""")
    s=replace(s,"    for pid in missing:log('DETAIL_TARGET_MISSING',place_id=pid,reason=errors.get(pid,'NO_VERIFIED_SAVED_ROOT'))","    for pid in missing:log('DETAIL_TARGET_MISSING',place_id=pid,reason=errors.get(pid,'NO_VERIFIED_SAVED_ROOT' if pid in attempted_ids else 'NOT_ATTEMPTED'))")
    s=replace(s,"version='2026-12-12-v13-recovery'","version='2026-12-12-v13-recovery-item-continuation'")
    p.write_text(s)
    p=root/'windows_run.py';s=p.read_text()
    s=replace(s,'def detail_page(c, m, g, frame, sid, seq, event):','''class DetailPageItemPartial(DetailPageIncomplete):
    pass


def detail_page(c, m, g, frame, sid, seq, event):''')
    s=replace(s,"    if missing:raise DetailPageIncomplete(f'DETAIL_PAGE_INCOMPLETE:{resolved}/{len(targets)}')","""    if missing:
        message=f'DETAIL_PAGE_INCOMPLETE:{resolved}/{len(targets)}'
        if all(errors.get(pid,'').startswith('DetailItemUnresolved:') for pid in missing):
            raise DetailPageItemPartial(message)
        raise DetailPageIncomplete(message)""")
    s=replace(s,"def task(c, m, context, fixture=False, fixture_base=None, existing_page=None, resume=None):","def task(c, m, context, fixture=False, fixture_base=None, existing_page=None, resume=None, exclude_tasks=()):")
    s=replace(s,"    job = resume if resume is not None else m.region.claim(c)","    job = resume if resume is not None else (m.region.claim(c,exclude_tasks) if exclude_tasks else m.region.claim(c))")
    s=replace(s,'        log("TASK_ERROR", task=job["task_id"], error=type(exc).__name__, message=str(exc))','''        if isinstance(exc,DetailPageItemPartial):exc.task_id=job['task_id']
        log("TASK_ERROR", task=job["task_id"], error=type(exc).__name__, message=str(exc))''')
    s=replace(s,"        if jobs == 0:\n            candidates =","        deferred=set()\n        if jobs == 0:\n            candidates =")
    s=replace(s,"                except (m.AccessStop, DetailPageIncomplete): raise","""                except DetailPageItemPartial:
                    deferred.add(key)
                    log('DETAIL_RESUME_ITEM_PARTIAL_CONTINUE',task=key,page_id=pg)
                except (m.AccessStop, DetailPageIncomplete): raise""")
    s=replace(s,"                    result = task(c, m, context, existing_page=page)\n                except (m.AccessStop, DetailPageIncomplete):","""                    result = task(c, m, context, existing_page=page,exclude_tasks=deferred)
                except DetailPageItemPartial as exc:
                    deferred.add(exc.task_id)
                    log('QUEUE_ITEM_PARTIAL_CONTINUE',task=exc.task_id,deferred_this_run=len(deferred))
                    result=True
                except (m.AccessStop, DetailPageIncomplete):""")
    s=replace(s,"        wc.status(db)\n        log('QUEUE_FINAL'","        wc.status(db)\n        log('QUEUE_DEFERRED_ITEM_FAILURES',count=len(deferred),tasks=sorted(deferred))\n        log('QUEUE_FINAL'")
    p.write_text(s)
    # Discover the original region module by exact claim SQL and definition, not by a guessed filename.
    old='''        r=c.execute("SELECT task_id,scope_json,attempt_count FROM collection_task WHERE kind=? AND state IN ('PENDING','PARTIAL') AND attempt_count<? ORDER BY CASE state WHEN 'PENDING' THEN 0 ELSE 1 END,attempt_count,task_id LIMIT 1",(KIND,MAX_ATTEMPTS)).fetchone()'''
    found=[f for f in (root/'database-v1').glob('*.py') if old in f.read_text()]
    assert len(found)==1,found
    region=found[0];s=region.read_text()
    s=replace(s,'def claim(c):','def claim(c,exclude_tasks=()):')
    s=replace(s,old,'''        excluded=tuple(sorted(set(exclude_tasks)))
        exclusion=(" AND task_id NOT IN ("+",".join("?" for _ in excluded)+")") if excluded else ""
        r=c.execute("SELECT task_id,scope_json,attempt_count FROM collection_task WHERE kind=? AND state IN ('PENDING','PARTIAL') AND attempt_count<?"+exclusion+" ORDER BY CASE state WHEN 'PENDING' THEN 0 ELSE 1 END,attempt_count,task_id LIMIT 1",(KIND,MAX_ATTEMPTS)+excluded).fetchone()''')
    region.write_text(s)
    manifest=root/'SOURCE_SHA256.txt'
    rows=[line.split('  ',1) for line in manifest.read_text().splitlines()]
    changed={'windows_run.py','detail_public_v13.py',str(region.relative_to(root))}
    for h,rel in rows:
        f=root/rel;compile(f.read_bytes(),str(f),'exec')
        assert rel in changed or hashlib.sha256(f.read_bytes()).hexdigest()==h,rel
    manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
    print('ITEM_RECOVERY_PATCH_OK changed='+','.join(sorted(changed)))
if __name__=='__main__':patch(Path(sys.argv[1]))
