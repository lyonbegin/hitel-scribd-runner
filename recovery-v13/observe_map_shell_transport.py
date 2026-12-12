"""Do not intercept normal map UI traffic; strictly retain the data capture gate."""
import hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);p=root/'category_routes_v5.py';s=p.read_text()
old="""def guard_page(page, transport=None, map_shell=False):
    # transport is only for synthetic tests; normal mode never replays a request."""
new="""def guard_page(page, transport=None, map_shell=False):
    # Ordinary map UI must load its own scripts, CSS, and initialization resources.
    # Only the browser's native traffic is observed; no request is synthesized,
    # replayed or altered. Browser.done continues to enforce its capture allowlist.
    # Keep access-stop detection active; a visible challenge is never solved.
    if map_shell:
        if transport is not None:raise ValueError('MAP_NATIVE_OBSERVATION_ONLY')
        print('MAP_BROWSER_TRANSPORT_NATIVE data_capture_scope_unchanged',flush=True)
        return None
    # transport is only for synthetic tests; normal mode never replays a request."""
assert s.count(old)==1
s=s.replace(old,new,1);compile(s,str(p),'exec');p.write_text(s)
manifest=root/'SOURCE_SHA256.txt';rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('MAP_NATIVE_OBSERVATION_PATCH_OK',flush=True)
