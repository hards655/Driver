"""v0.7.13: render public catalog metadata and explicit in-app package verification."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Only ordinary public page metadata; no challenge manipulation, cookie export,
# or execution of third-party download buttons. The actual ZIP must be from
# the existing allowlisted CDN, and installation still checks exact INF/CAT.
replace('catalog.py','def default_os():',r'''def page_metadata(raw,hwid,target):
    p=Visible();p.feed(raw)
    visible=' '.join(' '.join(p.parts).split())
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog',visible,re.I):return {}
    if not re.search(r'(?<![A-Z0-9_])'+re.escape(hwid)+r'(?![A-Z0-9_&.\\-])',visible,re.I):return {}
    os_name=target.replace('windows-','Windows ').replace('-',' ')
    # Require the selected package's OS field, not the list in the selector.
    if not re.search(r'Operating Systems?\s*:\s*'+re.escape(os_name)+r'\b',visible,re.I):return {}
    ver=re.search(r'\bVersion\s*:\s*(\d{1,5}(?:\.\d{1,5}){1,3})\s*(?:\(\s*recommended\s*\))?',visible,re.I)
    if not ver:return {}
    def field(pattern):
        m=re.search(pattern,visible,re.I)
        return m[1].strip()[:160] if m else ''
    return {'version':ver[1],
            'date':field(r'\bDate\s*:\s*(\d{1,2}\.\d{1,2}\.\d{4})'),
            'provider':field(r'\bManufacturer\s*:\s*(.{1,150}?)(?=\s+(?:Operating Systems?|Device ID|File\s*\*?\.inf|Category)\s*:|$)'),
            'inf':field(r'\bFile\s*\*?\.inf\s*:\s*([A-Z0-9_.-]+\.inf)\b'),
            'os':os_name}

def preferred_links(links,meta):
    if len(links)<2 or not meta.get('version'):return links
    pattern=r'(?<![0-9.])'+re.escape(meta['version'])+r'(?![0-9.])'
    matches=[u for u in links if re.search(pattern,urlsplit(u).path)]
    return matches if len(matches)==1 else links

def default_os():''')
replace('catalog.py','def fetch_candidates(ids,target,cache=None,page_reader=None,on_lookup=None):','def fetch_candidates(ids,target,cache=None,page_reader=None,on_lookup=None,on_metadata=None):')
replace('catalog.py','            if cache is not None and url in cache: links=cache[url]','''            if cache is not None and url in cache:
                links=cache[url];meta=cache.get(('meta',url),{})''')
replace('catalog.py','                if cache is not None: cache[url]=links','''                meta=page_metadata(raw,hwid,target)
                if cache is not None:
                    cache[url]=links;cache[('meta',url)]=meta''')
replace('catalog.py','            successful+=1\n            if links:', '''            successful+=1
            if meta and on_metadata is not None:on_metadata(hwid,meta)
            if links:''')
replace('catalog.py',"                if links:\n                    notify(hwid,'found',str(len(links))+' ZIP')","                links=preferred_links(links,meta)\n                if links:\n                    notify(hwid,'found',str(len(links))+' ZIP')")
# The URL may omit os= when the site uses its currently selected OS.
# Accept ONLY when the same hardware ID and explicit package OS are confirmed
# in the returned document; no other origin, device or explicit OS is accepted.
replace('browserflow.py','def mismatch_reason(expected,actual):','def mismatch_reason(expected,actual,raw=None):')
replace('browserflow.py',"    if a[1]!=b[1]:\n        return 'ОС не збігається: очікується '+a[1]+', відкрито '+(b[1] or 'сторінку без вибраної ОС')+'. Виберіть потрібну Windows у каталозі.'","""    if a[1]!=b[1]:
        if (b[1] is None and not parse_qs(urlsplit(actual).query,keep_blank_values=True).get('os')
                and isinstance(raw,str) and len(raw.encode('utf-8'))<=8*1024*1024
                and catalog.page_metadata(raw,a[0],a[1])):
            return ''
        return 'ОС не збігається: очікується '+a[1]+', відкрито '+(b[1] or 'сторінку без вибраної ОС')+'. Виберіть потрібну Windows у каталозі.'""")
replace('browserflow.py',"    if not same_page(expected,actual): return 'wrong'","    if mismatch_reason(expected,actual,raw): return 'wrong'")
replace('desktop.py',"""                reason=browserflow.mismatch_reason(task['url'],actual)
                if reason:""","""                raw=popup.evaluate_js('document.documentElement.outerHTML')
                reason=browserflow.mismatch_reason(task['url'],actual,raw)
                if reason:""")
replace('desktop.py',"""                raw=popup.evaluate_js('document.documentElement.outerHTML')
                status=browserflow.page_status(raw,task['url'],actual)""","""                status=browserflow.page_status(raw,task['url'],actual)""")
replace('desktop.py',"browserflow.mismatch_reason(task['url'],actual) if detail=='wrong' else ''","browserflow.mismatch_reason(task['url'],actual,raw) if detail=='wrong' else ''")
replace('server.py',"browserflow.mismatch_reason(task['url'],data.get('url')) or ('Стан сторінки: '+status)","browserflow.mismatch_reason(task['url'],data.get('url'),data.get('html')) or ('Стан сторінки: '+status)")
# Keep catalog claims separate from verified INF version/status.
replace('server.py',"""                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader,on_lookup=lookup_progress)""","""                def metadata_progress(hwid,meta):
                    with LOCK:d['CatalogMetadata']=dict(meta,hwid=hwid)
                    log(f'{name}: каталог повідомляє версію {meta["version"]}; {meta.get("provider") or ""}; {meta.get("inf") or ""}')
                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader,on_lookup=lookup_progress,on_metadata=metadata_progress)""")
replace('server.py',"""                    else:
                        mark_device(d,note=note,source='DriverFinder')
                    log(f'{name}: {note}')
                    change(detail=None)""","""                    else:
                        mark_device(d,note=note,source='DriverFinder')
                    # Show found packages even when no verified version or
                    # update eligibility is available yet. Never mark ready
                    # on the strength of untrusted catalog metadata alone.
                    if not result or result['status'] not in ('outdated','missing'):
                        meta=d.get('CatalogMetadata',{})
                        key=secrets.token_hex(8)
                        can_check=(not result and len(candidates)==1 and bool(d.get('Instance'))
                                   and (d.get('Code')==28 or engine.dp_update_allowed(d)) and not engine.RISK.search(name))
                        publish({'key':key,'source':'DriverFinder','name':name,'provider':meta.get('provider') or 'Публічний каталог','hwid':hwid,
                                 'version':str(d.get('Version') or '—')+' → '+((result or {}).get('version') or meta.get('version') or 'не підтверджено'),
                                 'catalogMetadata':meta,'status':'review','message':note,'allowed':False,'page':page,'canCheck':bool(can_check)},
                                {'source':'dp','instance':d.get('Instance'),'url':url})
                    log(f'{name}: {note}')
                    change(detail=None)""")
replace('server.py',"""                else:
                    mark_device(d,note=note,source='DriverFinder')
                    log(f'{name}: {note}')""","""                else:
                    mark_device(d,note=note,source='DriverFinder')
                    meta=d.get('CatalogMetadata')
                    if meta:
                        key=secrets.token_hex(8)
                        publish({'key':key,'source':'DriverFinder','name':name,'provider':meta.get('provider') or 'Публічний каталог','hwid':meta['hwid'],
                                 'version':str(d.get('Version') or '—')+' → '+meta['version'],'catalogMetadata':meta,
                                 'status':'review','message':'Версія є на сторінці, прямий ZIP не підтверджено. '+note,'allowed':False},
                                {'source':'catalog-only'})
                    log(f'{name}: {note}')""")
# An explicit in-app action downloads a single archive for read-only inspection.
# It never executes an EXE, writes to a user-provided path, or installs a driver.
replace('driver_status.py',"    def __init__(self,root,stop,emit):","    def __init__(self,root,stop,emit,max_archive=MAX_ARCHIVE,max_download=MAX_DOWNLOAD):")
replace('driver_status.py',"        self.downloaded=0;self.expanded=0;self.cache={}","        self.downloaded=0;self.expanded=0;self.cache={};self.max_archive=max_archive;self.max_download=max_download")
replace('driver_status.py',"if self.downloaded>=MAX_DOWNLOAD:","if self.downloaded>=self.max_download:")
replace('driver_status.py',"if done>MAX_ARCHIVE or total>MAX_ARCHIVE or self.downloaded>MAX_DOWNLOAD:","if done>self.max_archive or total>self.max_archive or self.downloaded>self.max_download:")
replace('server.py','def install(keys,allow_without):', '''def check_package(key):
    row=next(r for r in STATE['rows'] if r['key']==key)
    private=PRIVATE[key]
    row_status(key,status='working',canCheck=False,message='Завантаження ZIP для перевірки')
    change(phase='Завантаження для перевірки · '+row['name'],detail=0)
    try:
        device=next((d for d in catalog.scan_devices() if d.get('Instance')==private['instance']),None)
        if not device:raise ValueError('Пристрій більше не підключено')
        with tempfile.TemporaryDirectory(prefix='driverfinder-check-',ignore_cleanup_errors=True) as td:
            probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=256*1024**2,max_download=256*1024**2)
            files,note=probe.files(private['url'])
            result=None
            if not note:result,note=driver_status.choose(device,files)
        d=next((d for d in STATE['devices'] if d.get('Instance')==private['instance']),None)
        if result and d:mark_device(d,result['status'],result['version'],'DriverFinder',note)
        eligible=bool(result and result['status'] in ('outdated','missing') and not STOP.is_set())
        if eligible:
            with LOCK:private['expected_version']=result['version']
        row_status(key,status='ready' if eligible else 'review',allowed=eligible,canCheck=False,
                   version=str(device.get('Version') or '—')+' → '+(result['version'] if result else 'не підтверджено'),message=note)
        log(row['name']+': '+note)
    except Exception as e:
        row_status(key,status='review',allowed=False,canCheck=False,message=str(e)[:400])
        log(row['name']+': '+str(e))
    finally:change(phase='Перевірку пакета завершено',percent=100,detail=None)

def install(keys,allow_without):''')
replace('server.py',"""                elif action=='install':
                    keys=data.get('keys');available=""","""                elif action=='check-package':
                    key=data.get('key')
                    if not STATE['scanned'] or not isinstance(key,str) or not any(r['key']==key and r.get('canCheck') and r['status']=='review' for r in STATE['rows']) or PRIVATE.get(key,{}).get('source')!='dp':
                        raise ValueError('Пакет недоступний для перевірки')
                    start('check',check_package,key)
                elif action=='install':
                    keys=data.get('keys');available=""")
# Use the original graphite/lime controls and textContent rendering.
replace('DriverFinderByFilonenko.html',"""c.append(div(r.message||'','sub'));if(r.page){""","""c.append(div(r.message||'','sub'));if(r.catalogMetadata){let m=r.catalogMetadata;c.append(div(['Каталог (не INF): '+m.version,m.date,m.inf,m.os].filter(Boolean).join(' · '),'sub'))}if(r.canCheck){let check=document.createElement('button');check.className='secondary';check.textContent='Завантажити для перевірки';check.disabled=state.busy||actionBusy||!state.scanned;check.onclick=()=>command('check-package',{key:r.key});c.append(check)}else if(r.allowed&&r.status==='ready'){let install=document.createElement('button');install.className='secondary';install.textContent='Завантажити та встановити';install.disabled=state.busy||actionBusy||!state.scanned||!state.admin;install.onclick=()=>confirmInstall([r]);c.append(install)}if(r.page){""")
replace('DriverFinderByFilonenko.html',"""if(d.DriverSource)c.append(div(d.DriverSource,'sub'));c=cell(tr,'');""","""if(d.DriverSource)c.append(div(d.DriverSource,'sub'));if(d.CatalogMetadata){let m=d.CatalogMetadata;c.append(div(['Каталог: '+m.version,m.date,m.provider,m.inf].filter(Boolean).join(' · '),'sub'))}c=cell(tr,'');""")
replace('DriverFinderByFilonenko.html','Версія 0.7.12 · Windows x64','Версія 0.7.13 · Windows x64')
(root/'test_catalog_metadata.py').write_text(r'''import unittest
from unittest.mock import patch
import catalog,browserflow
ID=r'PCI\VEN_8086&DEV_0412'
OS='windows-10-x64'
URL=catalog.catalog_url(ID,OS)
ZIP='https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip'
# Representative markup using the public catalog fields shown for this ID.
RAW='<h1>'+ID+'</h1><p>Version: <b>20.19.15.5171</b> (recommended)</p><p>Date: 04.11.2020</p><p>Manufacturer: Intel Corporation</p><p>Operating Systems: Windows 10 x64</p><p>Device ID: '+ID+'</p><p>File *.inf: igdlh64.inf</p><a href="'+ZIP+'">Download ZIP</a><a href="https://driverpack.io/install.exe">Install drivers automatically</a>'
class MetadataTests(unittest.TestCase):
    def test_visible_fields_and_zip(self):
        m=catalog.page_metadata(RAW,ID,OS)
        self.assertEqual(m['version'],'20.19.15.5171')
        self.assertEqual(m['provider'],'Intel Corporation')
        self.assertEqual(m['inf'],'igdlh64.inf')
        self.assertEqual(m['date'],'04.11.2020')
        self.assertEqual(catalog.parse_page(RAW,ID)[0],[ZIP])
        self.assertEqual(catalog.page_metadata(RAW,ID,'windows-10-x86'),{})
        self.assertEqual(catalog.page_metadata(RAW,ID.replace('0412','0416'),OS),{})
    def test_metadata_without_zip_and_cache(self):
        events=[];cache={}
        raw=RAW.replace(ZIP,'https://example.com/driver.zip')
        with patch.object(catalog.time,'sleep'):
            for _ in range(2):
                rows,note=catalog.fetch_candidates([ID],OS,cache,page_reader=lambda url:raw,on_metadata=lambda *x:events.append(x))
                self.assertEqual(rows,[])
        self.assertEqual(len(events),2)
        self.assertEqual(events[0][1]['version'],'20.19.15.5171')
    def test_missing_query_requires_explicit_package_os(self):
        actual=URL.split('?')[0]
        self.assertEqual(browserflow.page_status(RAW,URL,actual),'catalog')
        self.assertEqual(browserflow.page_status(RAW.replace('Windows 10 x64','Windows 10 x86'),URL,actual),'wrong')
        self.assertEqual(browserflow.page_status(RAW,URL,actual+'?os=windows-10-x86'),'wrong')
    def test_prefer_exact_catalog_version(self):
        old=ZIP.replace('20.19.15.5171','20.19.15.5166')
        self.assertEqual(catalog.preferred_links([old,ZIP],{'version':'20.19.15.5171'}),[ZIP])
''',encoding='utf-8')
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=13
    v['StringFileInfo'][key]='0.7.13.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.13: visible catalog metadata, in-app package check, verified installation only.')
