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

# Scan only metadata. Full downloads are reserved for explicit checking/install.
replace('server.py','import mscatalog,cabpackage,drp_api','import mscatalog,cabpackage,drp_api,metadata_compare')
replace('server.py',"    if not STOP.is_set():\n        auto_verify()\n","    if not STOP.is_set():\n        log('Сканування метаданих завершено; пакети не завантажувались')\n")
p=root/'server.py'
s=p.read_text(encoding='utf-8')
start=s.index("                    result=None\n                    if len(candidates)!=1:")
end=s.index("                    log(f'{name}: {note}')",start)
s=s[:start]+"""                    meta=d.get('CatalogMetadata',{})
                    if len(candidates)!=1 or meta.get('zip')!=url:
                        meta={}
                    verdict,note=metadata_compare.verdict(d,meta)
                    version=meta.get('version') or ''
                    can_check=(len(candidates)==1 and bool(d.get('Instance'))
                               and (d.get('Code')==28 or engine.dp_update_allowed(d))
                               and not engine.RISK.search(name) and verdict!='not_newer')
                    if not can_check and verdict in ('newer','vendor','missing'):
                        verdict='unknown'
                        note='Пакет або пристрій потребує ручної перевірки'
                    status='missing' if verdict=='missing' else 'offered' if verdict in ('newer','vendor') else 'catalog_current' if verdict=='not_newer' else initial_status(d)
                    mark_device(d,status,version,'DriverFinder',note)
                    if verdict in ('newer','missing','vendor'):matches+=1
                    key=secrets.token_hex(8)
                    publish({'key':key,'source':'DriverFinder','name':name,
                             'provider':meta.get('provider') or 'Публічний каталог','hwid':hwid,
                             'version':str(d.get('Version') or '—')+' → '+(version or 'не підтверджено'),
                             'catalogMetadata':meta,'directZip':url if len(candidates)==1 and catalog.allowed(url,True) else '',
                             'status':'current' if verdict=='not_newer' else 'review','message':note,
                             'metadataVerdict':verdict,'allowed':False,'page':page,'canCheck':bool(can_check)},
                            {'source':'dp','instance':d.get('Instance'),'url':url,'catalog_version':version})
"""+s[end:]
p.write_text(s,encoding='utf-8')
replace('server.py',"            files,note=probe.files(private['url'],private['source'])\n            result=None\n            if not note:result,note=driver_status.choose(device,files)\n            return result,note",
"""            files,note=probe.files(private['url'],private['source'])
            result=None
            if not note:result,note=driver_status.choose(device,files)
            if result and private.get('catalog_version') and engine.version_tuple(result['version'])!=engine.version_tuple(private['catalog_version']):
                return None,'Версія INF відрізняється від метаданих каталогу; автоматичне встановлення заблоковано'
            return result,note""")
replace('server.py',"                    if meta:\n                        key=secrets.token_hex(8)","                    if meta:\n                        mark_device(d,available=meta.get('version') or '',source='DriverFinder',note=note)\n                        key=secrets.token_hex(8)")
replace('server.py',"                        r=compatible[0];key=secrets.token_hex(8)",
"""                        r=compatible[0];key=secrets.token_hex(8)
                        if not d.get('AvailableVersion'):
                            mark_device(d,available=r['driverVersion'],source='Microsoft Catalog',note='Версія з каталогу; сумісність ще не підтверджено')""")
replace('server.py',"' → варіанти каталогу','status':'review'","' → '+r['driverVersion']+' (каталог)','status':'review'")
replace('DriverFinderByFilonenko.html','Версія 0.7.21 TURBO','Версія 0.7.24')
replace('DriverFinderByFilonenko.html',"current:'Актуальний у базі',outdated:","current:'Актуальний у базі',catalog_current:'Не новіший у каталозі',outdated:")
replace('DriverFinderByFilonenko.html',"offered:'Оновлення запропоновано'","offered:'Кандидат на оновлення'")
replace('DriverFinderByFilonenko.html',"function allCandidates(){return [...eligible(),...checkable()]}","function allCandidates(){return [...eligible(),...checkable().filter(r=>r.metadataVerdict!=='unknown')]}")
replace('DriverFinderByFilonenko.html',"driverpack.io?'))return","driverpack.io та update.drp.su (до 64 пристроїв у запиті, без завантаження пакетів під час сканування)?'))return")
replace('catalog.py','DriverFinder/0.7.22 (public driver lookup)','DriverFinder/0.7.24 (public driver lookup)')
import json
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for k in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][k]['Patch']=24
    v['StringFileInfo'][k]='0.7.24.0'
p.write_text(json.dumps(v,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

# Public product branding; the Delorean protocol remains unchanged.
replace('DriverFinderByFilonenko.html','<title>Driver finder by Filonenko — Driver management</title>','<title>Driver finder by Filonenko v2</title>')
replace('DriverFinderByFilonenko.html','<small>by Filonenko</small>','<small>by Filonenko v2</small>')
replace('desktop.py',"TITLE = 'Driver finder by Filonenko'","TITLE = 'Driver finder by Filonenko v2'")
replace('desktop.py','Запустіть зовнішній Driver finder by Filonenko.exe.','Запустіть зовнішній Driver finder by Filonenko v2.exe.')
replace('native/splash_windows.go','BY FILONENKO  /  STARTUP','BY FILONENKO V2  /  STARTUP')
replace('native/splash_windows.go','Driver finder by Filonenko — запуск','Driver finder by Filonenko v2 — запуск')
replace('native/main_windows.go','"Driver finder by Filonenko"','"Driver finder by Filonenko v2"')
replace('server.py',"print('Driver finder by Filonenko: ","print('Driver finder by Filonenko v2: ")
replace('build.py',"NAME='Driver finder by Filonenko.exe'","NAME='Driver finder by Filonenko v2.exe'")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for k in ('FileDescription','ProductName'):
    v['StringFileInfo'][k]='Driver finder by Filonenko v2'
v['StringFileInfo']['OriginalFilename']='DriverFinderByFilonenko_v2.exe'
p.write_text(json.dumps(v,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
