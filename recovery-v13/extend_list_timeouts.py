"""Change only the three observed list wait deadlines in the verified V13 source."""
import ast,hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);p=root/'windows_run.py';s=p.read_text();tree=ast.parse(s)
fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='capture_list')
print('BEFORE_CAPTURE_LIST_SOURCE',ast.get_source_segment(s,fn),flush=True)
targets={'PAGE1_INITIAL_JSON':(3,15),'PAGE2_JSON':(5,15),'PAGE1_CLICK_JSON':(20,40)}
lines=s.splitlines(keepends=True);edits=[]
for n in ast.walk(fn):
    if not isinstance(n,ast.Call):continue
    kw={k.arg:k.value for k in n.keywords if k.arg}
    label=kw.get('label')
    if not isinstance(label,ast.Constant) or label.value not in targets:continue
    old,new=targets[label.value]
    t=next((kw[k] for k in ('timeout','timeout_s','seconds') if k in kw),None)
    if t is None:
        candidates=[a for a in n.args if isinstance(a,ast.Constant) and a.value==old]
        if len(candidates)==1:t=candidates[0]
    if t is None and label.value=='PAGE1_CLICK_JSON':
        wait=next(f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name=='wait_until')
        pairs=dict(zip([a.arg for a in wait.args.args][-len(wait.args.defaults):],wait.args.defaults))
        pairs.update(zip([a.arg for a in wait.args.kwonlyargs],wait.args.kw_defaults))
        assert isinstance(pairs.get('timeout'),ast.Constant) and pairs['timeout'].value==old,ast.dump(wait.args)
        assert label.lineno==label.end_lineno
        # Insert an explicit deadline after the label value, leaving the shared default unchanged.
        edits.append((label.end_lineno-1,label.end_col_offset,label.end_col_offset,', timeout=40',label.value,old))
        continue
    assert isinstance(t,ast.Constant) and t.value==old,(label.value,ast.dump(n))
    assert t.lineno==t.end_lineno
    edits.append((t.lineno-1,t.col_offset,t.end_col_offset,str(new),label.value,old))
assert len(edits)==3 and {x[4] for x in edits}==set(targets),edits
for lineno,a,b,new,label,old in sorted(edits,reverse=True):
    line=lines[lineno].encode('utf-8')
    lines[lineno]=(line[:a]+new.encode()+line[b:]).decode('utf-8')
    print('LIST_TIMEOUT_CHANGED',label,old,'->',new,flush=True)
newsrc=''.join(lines);compile(newsrc,str(p),'exec');p.write_text(newsrc)
manifest=root/'SOURCE_SHA256.txt'
rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('LIST_TIMEOUT_PATCH_OK',flush=True)
