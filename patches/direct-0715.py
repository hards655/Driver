"""v0.7.15: no automatic catalog windows; published direct ZIP index and link extraction."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

# A local, explicitly sourced index of publicly published direct downloads.
# This is not a mirror, a guessed URL, a challenge bypass or a freshness claim.
# All entries still require hardware/OS and signed INF checks before install.
replace('catalog.py','def default_os():',r'''PUBLIC_ZIPS={
    (r'PCI\VEN_8086&DEV_0412','windows-10-x64'): {
        'url':'https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip',
        'version':'20.19.15.5171','date':'04.11.2020','provider':'Intel Corporation',
        'inf':'igdlh64.inf','os':'Windows 10 x64','origin':'Збережене публічне посилання; актуальність не підтверджена',
    },
}

def public_index(target):
    cache={}
    for (hwid,os_target),entry in PUBLIC_ZIPS.items():
        if os_target!=target or not allowed(entry['url'],True):continue
        page=catalog_url(hwid,target)
        cache[page]=[entry['url']]
        cache[('meta',page)]={k:v for k,v in entry.items() if k!='url'}
    return cache

def default_os():''')
# Recognize literal printed ZIP URLs as well as real href/data-href and
# HTML-escaped URLs. Keep strict CDN / ZIP allowlist and existing ID check.
replace('catalog.py',"""    links=list(dict.fromkeys(u for u in URL_RE.findall(decoded) if allowed(u, True)))
    return links, visible""",r'''    class ZipAnchors(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True);self.urls=[]
        def handle_starttag(self,tag,attrs):
            if tag not in ('a','button','input'):return
            for key,value in attrs:
                if key not in ('href','data-href','data-url','data-download-url') or not isinstance(value,str):continue
                value=value.strip()
                if value.startswith('//dl.driverpack.io/'):value='https:'+value
                try:
                    if allowed(value,True):self.urls.append(value)
                except (ValueError,TypeError):pass
    anchors=ZipAnchors();anchors.feed(raw)
    links=[]
    for u in anchors.urls+URL_RE.findall(visible)+URL_RE.findall(decoded):
        try:
            if allowed(u,True) and u not in links:links.append(u)
        except (ValueError,TypeError):pass
    return links, visible''')
# Scan never invokes browser_reader/browser_page, even with WebView2 available.
# Normal direct HTTP access is permitted; 403/429 terminates remote requests.
# Existing manual browser code is retained for compatibility tests only.
replace('server.py','target=catalog.default_os();cache={};matches=errors=0;processed=0;blocked=False','target=catalog.default_os();cache=catalog.public_index(target);matches=errors=0;processed=0;blocked=False')
replace('server.py',"""        reader=browser_reader(prefetch.read,prefetch.guard) if prefetch and BROWSER_ENABLED else prefetch.read if prefetch else browser_reader() if BROWSER_ENABLED else None""","""        reader=prefetch.read if prefetch else None
        log('DriverFinder: прямий пошук ZIP без відкриття зовнішніх вікон. HTTP 403/429 зупиняє мережевий пошук.')""")
replace('server.py',"""        ordered=sorted(devices,key=lookup_order)""","""        # Resolve local published links before any remote access restriction.
        def cached_priority(d):
            if inbox_device(d):return 2
            return 0 if any(catalog.catalog_url(h,target) in cache for h in device_lookup_ids(d)) else 1
        ordered=sorted(devices,key=lambda d:(cached_priority(d),lookup_order(d))) if target else sorted(devices,key=lookup_order)""")
# A local seed has not proven freshness. Make its provenance and direct URL
# explicit on the review row, not an invented "latest" version.
replace('server.py',"""                def metadata_progress(hwid,meta):
                    with LOCK:d['CatalogMetadata']=dict(meta,hwid=hwid)""","""                def metadata_progress(hwid,meta):
                    with LOCK:d['CatalogMetadata']=dict(meta,hwid=hwid)""")
replace('server.py',"""                    hwid,page,url=candidates[0]
                    result=None""","""                    hwid,page,url=candidates[0]
                    with LOCK:
                        d['DirectZip']=url if len(candidates)==1 and catalog.allowed(url,True) else ''
                    result=None""")
replace('server.py',"""'catalogMetadata':meta,'status':'review','message':note,'allowed':False,'page':page,'canCheck':bool(can_check)""","""'catalogMetadata':meta,'directZip':url if len(candidates)==1 and catalog.allowed(url,True) else '',
                                 'status':'review','message':note,'allowed':False,'page':page,'canCheck':bool(can_check)""")
replace('server.py',"""                    elif prefetch:
                        note='TURBO: пакет знайдено; версію INF перевіримо під час завантаження'""","""                    elif prefetch or d.get('CatalogMetadata',{}).get('origin'):
                        note='Прямий ZIP знайдено; версію INF перевіримо під час завантаження'""")
# No catalog button that opens external browsing during the scan. A blocked
# catalog is partial, not "driver not found"; Windows Update still runs.
replace('server.py',"""                change(finderMode='blocked',error='DriverFinder: зовнішній каталог недоступний. Якщо перевірка не відкрилася або сайт відхилив доступ, онлайн-пошук неповний. Див. журнал.')""","""                change(finderMode='blocked',error='DriverFinder: сайт обмежив прямий доступ; онлайн-пошук неповний. Збережені пакети та Windows Update залишаються доступними. Зовнішнє вікно не відкривалося.')""")
replace('DriverFinderByFilonenko.html',"""['Каталог (не INF): '+m.version,m.date,m.inf,m.os]""","""['Каталог (не INF): '+m.version,m.date,m.inf,m.os,m.origin]""")
replace('DriverFinderByFilonenko.html',"""if(r.canCheck){let check=document.createElement('button');""","""if(r.directZip){let details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Пряме посилання ZIP';details.append(summary);let link=div(r.directZip,'sub');link.style.overflowWrap='anywhere';link.style.userSelect='text';details.append(link);c.append(details)}if(r.canCheck){let check=document.createElement('button');""")
replace('DriverFinderByFilonenko.html',"""['Каталог: '+m.version,m.date,m.provider,m.inf]""","""['Каталог: '+m.version,m.date,m.provider,m.inf,m.origin]""")
replace('DriverFinderByFilonenko.html','Версія 0.7.14 TURBO · Windows x64','Версія 0.7.15 TURBO · Windows x64')
(root/'test_direct_zip.py').write_text(r'''import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog,server,turbo

ID=r'PCI\VEN_8086&DEV_0412'
FULL=ID+r'&SUBSYS_04121849&REV_06'
OS='windows-10-x64'
URL=catalog.catalog_url(ID,OS)
ZIP=catalog.PUBLIC_ZIPS[(ID,OS)]['url']

class DirectZipTests(unittest.TestCase):
    def test_actual_published_link_from_text_and_anchor(self):
        raw='<h1>'+ID+'&nbsp;</h1><p>Version: 20.19.15.5171</p><p>Operating Systems: Windows 10 x64</p><p>'+ZIP+'</p><a href="https://driverpack.io/installer.exe">Download driver</a>'
        self.assertEqual(catalog.parse_page(raw,ID)[0],[ZIP])
        raw='<h1>'+ID+'</h1><a href="'+ZIP.replace('https:','')+'">Download ZIP</a>'
        self.assertEqual(catalog.parse_page(raw,ID)[0],[ZIP])
        self.assertEqual(catalog.parse_page(raw,ID.replace('0412','0416'))[0],[])
    def test_seed_is_local_and_os_specific(self):
        events=[]
        with patch.object(catalog,'request',side_effect=AssertionError('network is unnecessary')):
            rows,note=catalog.fetch_candidates([FULL],OS,catalog.public_index(OS),on_metadata=lambda *x:events.append(x))
        self.assertEqual(rows,[(ID,URL,ZIP)])
        self.assertEqual(note,'')
        self.assertIn('Збережене',events[0][1]['origin'])
        self.assertFalse(catalog.public_index('windows-10-x86'))
    def test_scan_never_opens_catalog_on_403(self):
        d={'Name':'NIC','Instance':'nic','Code':28,'Class':'Net','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(server,'BROWSER_ENABLED',True),patch.object(catalog,'scan_devices',return_value=[d]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(catalog,'request',side_effect=HTTPError(URL,403,'Forbidden',{},None)),patch.object(server,'browser_page') as popup,patch.object(server.engine,'ps',return_value={'rows':[]}):
            server.scan(True,False)
            popup.assert_not_called()
        self.assertEqual(server.STATE['scanStatus'],'partial')
        self.assertEqual(server.STATE['wuCount'],0)
    def test_seed_visible_in_turbo_before_forbidden(self):
        gpu={'Name':'Intel HD Graphics 4600','Instance':'gpu','Code':0,'Class':'Display','Version':'20.19.15.4352','Provider':'Intel Corporation','Ids':[FULL,ID]}
        nic={'Name':'NIC','Instance':'nic','Code':28,'Class':'Net','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(server,'BROWSER_ENABLED',True),patch.object(catalog,'scan_devices',return_value=[nic,gpu]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(catalog,'request',side_effect=HTTPError(URL,403,'Forbidden',{},None)),patch.object(server,'browser_page') as popup,patch.object(server.engine,'ps',return_value={'rows':[]}):
            server.scan(True,True)
            popup.assert_not_called()
        row=next(r for r in server.STATE['rows'] if r['name']==gpu['Name'])
        self.assertEqual(row['directZip'],ZIP)
        self.assertTrue(row['canCheck'])
        self.assertFalse(row['allowed'])
        self.assertEqual(server.STATE['scanStatus'],'partial')
''',encoding='utf-8')
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=15
    v['StringFileInfo'][key]='0.7.15.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.15: no catalog popup during scan, direct published Intel ZIP index, direct URL display, safe verification.')
