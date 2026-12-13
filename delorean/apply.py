"""Apply a small, auditable patch to the checksum-pinned original source."""
import sys
from pathlib import Path
root=Path(sys.argv[1])
def replace(path, old, new):
    p=root/path
    s=p.read_text(encoding='utf-8')
    if s.count(old)!=1:
        raise RuntimeError(f'Expected exactly one patch anchor in {path}: {old[:80]}')
    p.write_text(s.replace(old,new),encoding='utf-8')
replace('catalog.py','Class=$_.PNPClass; Ids=', 'Class=$_.PNPClass; ClassGuid=$_.ClassGuid; Ids=')
replace('server.py','import mscatalog,cabpackage','import mscatalog,cabpackage,drp_api')
replace('server.py',"        reader=prefetch.read if prefetch else None",
"""        reader=prefetch.read if prefetch else None
        api_results={}
        api_restricted=None
        if target and not STOP.is_set():
            try:
                api_results=drp_api.lookup([d for d in devices if not inbox_device(d)],target)
                if api_results:log(f'DriverPack Delorean API: {len(api_results)} ZIP; INF/CAT verification required')
            except HTTPError as e:
                log(f'DriverPack Delorean API: HTTP {e.code}')
                if e.code in (403,429):
                    api_restricted=e.code
            except Exception as e:
                log(f'DriverPack Delorean API unavailable ({type(e).__name__}); public catalog fallback')
        if api_restricted:
            def restricted_reader(url):
                raise HTTPError(url,api_restricted,'DriverPack API restricted',{},None)
            reader=restricted_reader""")
replace('server.py',"        if prefetch:\n            log('TURBO:","        if prefetch and not api_restricted:\n            log('TURBO:")
replace('server.py',"lambda d:[] if inbox_device(d) else device_lookup_ids(d),target,cache)","lambda d:[] if inbox_device(d) or d.get('Instance') in api_results else device_lookup_ids(d),target,cache)")
replace('server.py',"                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader,on_lookup=lookup_progress,on_metadata=metadata_progress)",
"""                api_result=api_results.get(d.get('Instance'))
                if api_result:
                    candidates,meta=api_result
                    api_hwid=candidates[0][0]
                    lookup_progress(api_hwid,'search','Delorean API')
                    metadata_progress(api_hwid,meta)
                    lookup_progress(api_hwid,'found','Delorean API ZIP')
                    note=''
                else:
                    candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader,on_lookup=lookup_progress,on_metadata=metadata_progress)""")
