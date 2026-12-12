"""Allow only observed public map rendering scripts/styles in the map shell."""
import hashlib,sys
from pathlib import Path
root=Path(sys.argv[1]);p=root/'category_routes_v5.py';s=p.read_text()
old="""def allow_map_shell_request(url,kind,method='GET'):
    if not host_is(url,MAP_HOST):return False"""
new="""def allow_map_shell_request(url,kind,method='GET'):
    # The native map shell loads its UI bundle from this observed first-party CDN.
    # This is not a data endpoint; no fetch/XHR, document, POST or challenge route.
    if host_is(url,'maps-service.pstatic.net'):
        return method in ('GET','HEAD') and kind in ('script','stylesheet')
    if not host_is(url,MAP_HOST):return False"""
assert s.count(old)==1
s=s.replace(old,new,1);compile(s,str(p),'exec');p.write_text(s)
manifest=root/'SOURCE_SHA256.txt';rows=[x.split('  ',1) for x in manifest.read_text().splitlines()]
manifest.write_text(''.join(hashlib.sha256((root/rel).read_bytes()).hexdigest()+'  '+rel+'\n' for _,rel in rows))
print('OBSERVED_MAP_STATIC_ASSET_PATCH_OK',flush=True)
