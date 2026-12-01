"""Passive SSE diagnostics for a browser's own authorized request.
No request replay, cookie access, token extraction, or hidden reasoning output.
The decoder accepts only an explicitly visible final assistant text message.
"""
import asyncio
import base64
import codecs
import json
import logging
import re
from urllib.parse import urlsplit

LOG = logging.getLogger('hitel.stream')
LIMIT = 4_000_000
ID = re.compile(r'^[A-Za-z0-9_-]{8,128}$')

class StreamError(RuntimeError):
    pass

class FinalText:
    """One response stream; never accumulate non-final or hidden reasoning."""
    def __init__(self):
        self.cid = None
        self.current = None
        self.messages = {}
        self.done = False
        self.complete = False
        self.visible_marker = set()
        self.failed = False
        self.events = 0

    def feed(self, name, raw):
        self.events += 1
        if self.events > 50000:
            raise StreamError('STREAM_EVENT_LIMIT')
        if name == 'delta_encoding':
            return
        if raw.strip() == '[DONE]':
            self.done = True
            return
        try:
            obj = json.loads(raw)
        except (TypeError, ValueError):
            raise StreamError('STREAM_INVALID_JSON') from None
        if not isinstance(obj, dict):
            return
        v = obj.get('v')
        body = v if isinstance(v, dict) else obj
        cid = body.get('conversation_id') or obj.get('conversation_id')
        if cid:
            if not isinstance(cid, str) or not ID.fullmatch(cid) or (self.cid and cid != self.cid):
                raise StreamError('STREAM_CONVERSATION_MISMATCH')
            self.cid = cid
        if body.get('error') or body.get('error_code') or obj.get('type') == 'error':
            self.failed = True
        if obj.get('type') == 'message_stream_complete':
            self.complete = True
        if obj.get('type') == 'message_marker' and obj.get('marker') == 'user_visible_token':
            mid = obj.get('message_id')
            if isinstance(mid, str): self.visible_marker.add(mid)
        m = body.get('message')
        if isinstance(m, dict):
            self.current = None
            content = m.get('content') or {}
            if (m.get('author') or {}).get('role') == 'assistant' and m.get('channel') == 'final' and content.get('content_type') == 'text' and m.get('recipient') == 'all':
                mid = m.get('id')
                if not isinstance(mid, str) or not ID.fullmatch(mid):
                    raise StreamError('STREAM_BAD_MESSAGE_ID')
                parts = content.get('parts') or []
                if not isinstance(parts,list) or len(parts)>256 or any(not isinstance(p, str) for p in parts):
                    raise StreamError('STREAM_UNSUPPORTED_CONTENT')
                meta = m.get('metadata') or {}
                self.current = mid
                self.messages[mid] = {'parts': list(parts), 'text': ''.join(parts), 'status': m.get('status'), 'end': m.get('end_turn'), 'hidden': bool(meta.get('is_visually_hidden_from_conversation')), 'complete': meta.get('is_complete')}
        patches = v if isinstance(v, list) else [obj] if 'p' in obj else []
        if self.current and patches:
            target = self.messages[self.current]
            for p in patches:
                if not isinstance(p, dict): continue
                path, op, value = p.get('p'), p.get('o'), p.get('v')
                part_path = re.fullmatch(r'/message/content/parts/(\d+|-)', path or '')
                if part_path and op in ('append', 'replace', 'add', 'remove'):
                    parts = target['parts']
                    key = part_path.group(1)
                    index = len(parts) if key == '-' else int(key)
                    if index >= 256 or index > len(parts):
                        raise StreamError('STREAM_PART_INDEX_INVALID')
                    if op == 'remove':
                        if index >= len(parts): raise StreamError('STREAM_PART_INDEX_INVALID')
                        parts.pop(index)
                    else:
                        if not isinstance(value,str): raise StreamError('STREAM_UNSUPPORTED_CONTENT')
                        if op == 'add': parts.insert(index,value)
                        elif index == len(parts):
                            if op != 'append': raise StreamError('STREAM_PART_INDEX_INVALID')
                            parts.append(value)
                        else: parts[index] = parts[index] + value if op == 'append' else value
                    target['text'] = ''.join(parts)
                elif path == '/message/content/parts' and op in ('replace','add'):
                    if not isinstance(value,list) or len(value)>256 or any(not isinstance(x,str) for x in value):
                        raise StreamError('STREAM_UNSUPPORTED_CONTENT')
                    target['parts']=list(value);target['text']=''.join(value)
                elif path == '/message/metadata/is_complete' and op in ('replace','add'):
                    target['complete']=value
                elif path == '/message/status' and op == 'replace': target['status'] = value
                elif path == '/message/end_turn' and op == 'replace': target['end'] = value
                elif path == '/message/metadata/is_visually_hidden_from_conversation':
                    if op == 'remove': target['hidden'] = False
                    elif op in ('replace', 'add'): target['hidden'] = bool(value)
                elif path == '/message/metadata' and isinstance(value, dict):
                    if 'is_visually_hidden_from_conversation' in value: target['hidden'] = bool(value['is_visually_hidden_from_conversation'])
                    if 'is_complete' in value: target['complete'] = value['is_complete']
                if len(target['text'].encode('utf-8')) > LIMIT: raise StreamError('STREAM_TEXT_LIMIT')

    def result(self):
        if self.failed: raise StreamError('STREAM_REMOTE_ERROR')
        if not (self.done and self.complete and self.cid): return None
        candidates = [(mid,m) for mid,m in self.messages.items() if not m['hidden'] and m['text'].strip() and m['status']=='finished_successfully' and m['end'] is True and m['complete'] is not False]
        if len(candidates) != 1: raise StreamError('STREAM_FINAL_AMBIGUOUS_OR_MISSING')
        mid,m = candidates[0]
        return {'conversation_id':self.cid, 'message_id':mid, 'text':m['text']}

class SSE:
    """Incremental UTF-8 / SSE framing, including split codepoints and CRLF."""
    def __init__(self, sink):
        self.sink=sink; self.utf=codecs.getincrementaldecoder('utf-8')(); self.buf=''; self.name='message'; self.lines=[]; self.size=0
    def feed(self, data):
        self.size+=len(data)
        if self.size>LIMIT*8: raise StreamError('STREAM_BYTE_LIMIT')
        self.buf+=self.utf.decode(data)
        while '\n' in self.buf:
            line,self.buf=self.buf.split('\n',1); line=line.rstrip('\r')
            if not line:
                if self.lines: self.sink.feed(self.name,'\n'.join(self.lines))
                self.lines=[];self.name='message'
            elif line.startswith('event:'): self.name=line[6:].lstrip(' ')
            elif line.startswith('data:'): self.lines.append(line[5:].removeprefix(' '))

class NDJSONFinal:
    """Decode the observed guest conversation response, not hidden activity.
    Only a completed content record with explicit assistant-start evidence
    and terminal events is eligible. Unknown revision modes fail closed.
    """
    def __init__(self):
        self.cid=None; self.started=set(); self.started_without_id=False
        self.messages={}; self.terminal=False; self.done=False
        self.events=0; self.failed=False; self.buf=b''; self.size=0
        self.modes=set()
    def feed(self,data):
        self.size+=len(data)
        if self.size>LIMIT*8: raise StreamError('NDJSON_BYTE_LIMIT')
        self.buf+=data
        while b'\n' in self.buf:
            line,self.buf=self.buf.split(b'\n',1)
            if line.strip(): self.record(json.loads(line))
    def finish(self):
        if self.buf.strip(): self.record(json.loads(self.buf))
        self.buf=b''
    def record(self,obj):
        self.events+=1
        if self.events>50000 or not isinstance(obj,dict):
            raise StreamError('NDJSON_INVALID_RECORD')
        t=obj.get('type'); detail=obj.get('detail')
        if not isinstance(detail,dict): detail={}
        cid=detail.get('conversationId')
        if cid is not None:
            if not isinstance(cid,str) or not ID.fullmatch(cid) or (self.cid and cid!=self.cid):
                raise StreamError('NDJSON_CONVERSATION_MISMATCH')
            self.cid=cid
        if t=='error' or obj.get('error'): self.failed=True
        if t=='control':
            kind=detail.get('kind')
            if kind=='assistant-content-started':
                mid=detail.get('messageId')
                if isinstance(mid,str) and ID.fullmatch(mid): self.started.add(mid)
                elif mid is None: self.started_without_id=True
            elif kind=='terminal-received': self.terminal=True
        elif t=='end': self.done=True
        elif t=='content':
            mid=obj.get('messageId'); rev=obj.get('revision'); mode=obj.get('mode')
            text=obj.get('markdown'); status=obj.get('status')
            if isinstance(mode,str) and re.fullmatch(r'[a-zA-Z_-]{1,32}',mode): self.modes.add(mode)
            if not isinstance(mid,str) or not ID.fullmatch(mid) or type(rev) is not int or not isinstance(text,str):
                return
            if len(text.encode())>LIMIT: raise StreamError('NDJSON_TEXT_LIMIT')
            previous=self.messages.get(mid)
            if previous and rev<=previous['revision']: return
            # Do not assume that a patch is a full snapshot. Support only
            # explicitly named snapshot/replace modes or append with a matching base.
            if mode in ('replace','snapshot','full'):
                full=text
            elif mode=='append' and previous and previous['text'] is not None and obj.get('baseRevision')==previous['revision']:
                full=previous['text']+text
            else:
                full=None
            if full is not None and len(full.encode())>LIMIT: raise StreamError('NDJSON_TEXT_LIMIT')
            self.messages[mid]={'revision':rev,'text':full,'status':status}
    def result(self):
        if self.failed: raise StreamError('NDJSON_REMOTE_ERROR')
        if not (self.done and self.terminal and self.cid): return None
        candidates=[(mid,m) for mid,m in self.messages.items() if m['status']=='complete' and m['text'] and m['text'].strip() and (mid in self.started or (self.started_without_id and len(self.messages)==1))]
        if not candidates and any(m['status']=='complete' and m['text']=='' for m in self.messages.values()):
            raise StreamError('NDJSON_EMPTY_PUBLIC_TEXT')
        if len(candidates)!=1: raise StreamError('NDJSON_FINAL_AMBIGUOUS_OR_MISSING')
        mid,m=candidates[0]
        return {'conversation_id':self.cid,'message_id':mid,'text':m['text']}

class NetworkTurn:
    """Observer on the existing CDP event dispatch; no private HTTP replay.
    Scope.future is supplied by the already-installed browser identity listener.
    Two independent decoders prevent duplicate appends if CDP emits both forms.
    """
    EVENTS=('Network.requestWillBeSent','Network.responseReceived','Network.eventSourceMessageReceived','Network.dataReceived','Network.loadingFinished','Network.loadingFailed')
    def __init__(self, driver, scope):
        self.d=driver;self.scope=scope;self.old={};self.event=FinalText();self.raw=FinalText();self.sse=SSE(self.raw)
        self.ndjson=None;self.request_id=None;self.response=None;self.finished=False;self.failure=None;self.raw_error=None;self.event_error=None
        self.enable_task=None;self.pending=[];self.pending_size=0;self.raw_enabled=False;self.closed=False
        self.candidates=set(); self.early=[]; self.early_bytes=0
        self.diagnostic_counts={key:0 for key in self.EVENTS}
    def attach(self):
        for key in self.EVENTS:
            old=self.d._cdp_event_handlers.get(key);self.old[key]=old
            def handler(msg,k=key,o=old):
                if o: o(msg)
                try: self.on(k,msg.get('params') or {})
                except Exception as exc: self.failure=type(exc).__name__;LOG.warning('stream observer error=%s',self.failure)
            self.d._cdp_event_handlers[key]=handler
    def _match(self):
        f=self.scope.future
        if f and f.done() and not f.cancelled():
            proof=f.result()
            if proof.uuid and proof.request_id: self.request_id=proof.request_id
        return self.request_id
    def on(self,key,p):
        if self.closed: return
        if key in self.diagnostic_counts: self.diagnostic_counts[key]+=1
        rid=p.get('requestId')
        if key=='Network.requestWillBeSent':
            req=p.get('request') or {};url=urlsplit(req.get('url',''))
            if req.get('method')=='POST' and url.scheme=='https' and url.hostname=='chatgpt.com' and url.path=='/backend-api/f/conversation' and len(self.candidates)<4:
                self.candidates.add(rid)
            return
        if not self._match():
            if rid in self.candidates:
                # Handle the async UUID match racing the first response event.
                cost=len(p.get('data',''))+256
                self.early_bytes+=cost
                if self.early_bytes>LIMIT*8: raise StreamError('STREAM_EARLY_LIMIT')
                if key=='Network.responseReceived':
                    r=p.get('response') or {};p={'requestId':rid,'response':{'status':r.get('status'),'mimeType':r.get('mimeType','')}}
                self.early.append((key,p))
            return
        self.flush_early()
        if rid!=self.request_id: return
        self.consume(key,p)
    def flush_early(self):
        if self.early:
            events=self.early;self.early=[];self.early_bytes=0
            for key,p in events:
                if p.get('requestId')==self.request_id: self.consume(key,p)
    def consume(self,key,p):
        if key=='Network.responseReceived':
            r=p.get('response') or {};self.response=(r.get('status'),r.get('mimeType',''))
            LOG.info('stream HTTP status=%s mime=%s',self.response[0],self.response[1])
            if self.response[0]!=200 or not any(x in self.response[1].lower() for x in ('event-stream','ndjson')): self.failure='STREAM_HTTP_OR_MIME';return
            if 'ndjson' in self.response[1].lower(): self.ndjson=NDJSONFinal()
            if self.enable_task is None: self.enable_task=asyncio.create_task(self.enable_raw())
        elif key=='Network.eventSourceMessageReceived':
            if not self.event_error:
                try: self.event.feed(p.get('eventName','message'),p.get('data',''))
                except Exception as e: self.event_error=str(e)
        elif key=='Network.dataReceived' and p.get('data'):
            try:
                b=base64.b64decode(p['data'],validate=True)
                if self.raw_enabled: (self.ndjson or self.sse).feed(b)
                else:
                    self.pending_size+=len(b)
                    if self.pending_size>LIMIT*8: raise StreamError('STREAM_BYTE_LIMIT')
                    self.pending.append(b)
            except Exception as e: self.raw_error=str(e)
        elif key=='Network.loadingFinished': self.finished=True
        elif key=='Network.loadingFailed': self.failure='STREAM_NETWORK_FAILED'
    async def enable_raw(self):
        try:
            r=await self.d._cdp('Network.streamResourceContent',{'requestId':self.request_id},timeout=10)
            decoder=self.ndjson or self.sse
            decoder.feed(base64.b64decode(r.get('bufferedData',''),validate=True))
            for b in self.pending: decoder.feed(b)
            self.pending.clear();self.raw_enabled=True
        except Exception as exc:
            self.raw_error=type(exc).__name__;LOG.warning('raw stream unavailable: %s',self.raw_error)
    async def wait(self,timeout):
        if not self._match(): raise StreamError('STREAM_SEND_ID_UNCONFIRMED')
        self.flush_early()
        LOG.info('stream matched browser request; waiting for visible answer')
        loop=asyncio.get_running_loop();start=loop.time();deadline=start+timeout;next_log=start+10
        while loop.time()<deadline:
            if loop.time()>=next_log:
                LOG.info('stream waiting elapsed_s=%.1f http=%s event_count=%d raw_count=%d network_finished=%s event_error=%s raw_error=%s',loop.time()-start,self.response[0] if self.response else None,self.event.events,self.raw.events,self.finished,self.event_error,self.raw_error)
                next_log=loop.time()+10
            if self.failure: raise StreamError(self.failure)
            for reader,error in ((self.ndjson,self.raw_error),) if self.ndjson else ((self.event,self.event_error),(self.raw,self.raw_error)):
                if not error:
                    try: result=reader.result()
                    except StreamError as e:
                        if reader is self.event: self.event_error=str(e)
                        else: self.raw_error=str(e)
                        continue
                    if result:
                        if self.response is None or self.response[0]!=200: raise StreamError('STREAM_HTTP_UNCONFIRMED')
                        LOG.info('stream complete events=%d text_bytes=%d',reader.events,len(result['text'].encode('utf-8')))
                        return result
            if self.finished:
                if self.enable_task and not self.enable_task.done():
                    await asyncio.sleep(.1);continue
                # No replay; read only the response already completed in this browser.
                try:
                    r=await self.d._cdp('Network.getResponseBody',{'requestId':self.request_id},timeout=10)
                    body=r.get('body',''); data=base64.b64decode(body,validate=True) if r.get('base64Encoded') else body.encode()
                    if self.ndjson:
                        replay=NDJSONFinal(); replay.feed(data); replay.finish(); result=replay.result()
                    else:
                        replay=FinalText(); SSE(replay).feed(data);result=replay.result()
                    if result and self.response and self.response[0]==200: return result
                except Exception as exc: LOG.warning('completed response read unavailable: %s',type(exc).__name__)
                raise StreamError('STREAM_ENDED_WITHOUT_FINAL')
            await asyncio.sleep(.1)
        raise StreamError('STREAM_TIMEOUT_NO_VERIFIED_FINAL')
    def close(self):
        LOG.info('TURN_TRACE stage=observer_summary observed_events=%s candidate_count=%d matched=%s http_status=%s finished=%s failure_present=%s decoder_error_present=%s',self.diagnostic_counts,len(self.candidates),bool(self.request_id),self.response[0] if self.response else None,self.finished,bool(self.failure),bool(self.raw_error or self.event_error))
        self.closed=True
        if self.enable_task and not self.enable_task.done(): self.enable_task.cancel()
        for k,v in self.old.items():
            if v is None:self.d._cdp_event_handlers.pop(k,None)
            else:self.d._cdp_event_handlers[k]=v
        self.pending.clear()
