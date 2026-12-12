"""v0.7.21: truthful outcomes and normal user-specified DriverPack listing route."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Use the ordinary public listing the user actually demonstrated, from the
# first request. No alternate URL retries, browser automation or challenge
# bypass on HTTP 403/429. Keep internal cache keys OS-specific.
replace('catalog.py','def request(url, archive=False):',r'''def public_listing_url(url):
    if not allowed(url):raise ValueError('Неприпустима адреса каталогу')
    path=urlsplit(url).path
    hwid=unquote(path.rstrip('/').rsplit('/',1)[-1])
    if not ID_RE.fullmatch(hwid):raise ValueError('Некоректний Hardware ID')
    return 'https://driverpack.io/ru/hwids/'+quote(hwid,safe='')

def request(url, archive=False):''')
replace('catalog.py',"    return build_opener(RestrictedRedirect(archive)).open(Request(url, headers={'User-Agent':'DriverPackFinder/0.1 (manual driver lookup)','Accept':'*/*'}), timeout=20)", """    # The listing has all OS cards; select by explicit OS and DeviceID.
    # Archive requests retain their original URL and behavior.
    if not archive:url=public_listing_url(url)
    return build_opener(RestrictedRedirect(archive)).open(Request(url, headers={'User-Agent':'DriverFinder/0.7.21 (public driver lookup)','Accept':'*/*'}), timeout=20)""")
# Known virtual interfaces are not physical devices for vendor-driver search.
# Only healthy instances qualify; missing/broken devices remain visible.
replace('server.py',"""    ids=set(catalog.lookup_ids(engine.ids(d)))
    if r'ACPI\\PNP0100' in ids""",r'''    ids=set(catalog.lookup_ids(engine.ids(d)))
    name=str(d.get('Name') or '')
    instance=str(d.get('Instance') or '')
    if (instance.upper().startswith('ROOT\\KDNIC\\') or r'ROOT\KDNIC' in ids
            or name.casefold().startswith('wan miniport (')):
        return True
    if r'ACPI\PNP0100' in ids''')
# For remaining devices after an access restriction, preserve inventory and
# report that online checking is unavailable, not that no driver exists.
replace('server.py',"""            if blocked:break
            # Avoid repeatedly hitting an unavailable service.""","""            if blocked:
                break
            # Avoid repeatedly hitting an unavailable service.""")
replace('server.py',"""        log('DriverFinder: прямий пошук ZIP без відкриття зовнішніх вікон. HTTP 403/429 зупиняє мережевий пошук.')""","""        log('DriverFinder: звичайні сторінки /ru/hwids/<ID> без параметра ОС; відбір за ОС у картці. HTTP 403/429 припиняє прямі запити.')""")
# Classify catalog-only evidence separately from verified package status.
# "No newer version" is not "no compatible package"; avoid treating a
# catalog-only match as proof of actual INF compatibility or global currency.
replace('server.py',"""                attempted=0
                for candidate,meta in mscatalog.matching_details""","""                attempted=0;not_newer=[]
                for candidate,meta in mscatalog.matching_details""")
replace('server.py',"""                        log('Microsoft Catalog · '+row['name']+' · '+meta['version']+' не новіша за '+str(device.get('Version')))
                        continue""","""                        not_newer.append(meta['version'])
                        log('Microsoft Catalog · '+row['name']+' · '+meta['version']+' не новіша за '+str(device.get('Version')))
                        continue""")
replace('server.py',"""                return None,note
            files,note=probe.files(private['url'],private['source'])""","""                if not attempted and not_newer:
                    newest=max(not_newer,key=lambda v:engine.version_tuple(v) or ())
                    return {'version':newest,'status':'catalog-current','provider':'Microsoft Catalog'},(
                        'Збіг за ОС, AMD64 і Hardware ID у каталозі. Серед перевірених записів новішої версії немає; '
                        'встановлено '+str(device.get('Version'))+', знайдено '+newest+'. CAB не завантажувався.')
                return None,note
            files,note=probe.files(private['url'],private['source'])""")
replace('server.py',"""        if result and d:
            previous=d.get('DriverStatus')""","""        if result and d and result['status']!='catalog-current':
            previous=d.get('DriverStatus')""")
replace('server.py',"""        row_status(key,status='ready' if eligible else 'review',allowed=eligible,canCheck=False,""","""        outcome='ready' if eligible else 'current' if result and result['status'] in ('current','catalog-current') else 'review'
        row_status(key,status=outcome,allowed=eligible,canCheck=False,""")
# Do not spend metadata requests on same/older versions unless no newer
# version exists and catalog confirmation of the current version is useful.
replace('server.py',"""                for candidate,meta in mscatalog.matching_details(device,private.get('alternatives',[]),catalog.default_os(),probe,lambda msg:log('Microsoft Catalog · '+row['name']+' · '+msg)):""","""                alternatives=private.get('alternatives',[])
                current=engine.version_tuple(device.get('Version'))
                if device.get('Code')!=28 and current:
                    newer=[r for r in alternatives if (engine.version_tuple(r.get('driverVersion')) or ())>current]
                    if newer:alternatives=newer
                for candidate,meta in mscatalog.matching_details(device,alternatives,catalog.default_os(),probe,lambda msg:log('Microsoft Catalog · '+row['name']+' · '+msg)):""")
# Explicit source label during download/check rather than a generic bar.
replace('server.py',"""    change(phase='Завантаження для перевірки · '+row['name'],detail=0)""","""    change(phase=row['source']+' · завантаження для перевірки · '+row['name'],detail=0)""")
replace('DriverFinderByFilonenko.html',"const labels={ready:'Готовий',review:'Перевірити',","const labels={current:'Новішої версії не знайдено',ready:'Готовий',review:'Перевірити',")
replace('DriverFinderByFilonenko.html','Версія 0.7.20 TURBO · Windows x64','Версія 0.7.21 TURBO · Windows x64')
(root/'test_truthful_status.py').write_text(r'''import unittest
from unittest.mock import patch
import catalog,server
ID=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
OS='windows-10-x64'
class TruthfulStatusTests(unittest.TestCase):
    def test_primary_public_listing(self):
        url=catalog.catalog_url(ID,OS)
        self.assertEqual(catalog.public_listing_url(url),'https://driverpack.io/ru/hwids/HDAUDIO%5CFUNC_01%26VEN_10EC%26DEV_0892')
        with patch.object(catalog,'build_opener') as opener:
            catalog.request(url)
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url,catalog.public_listing_url(url))
        with self.assertRaises(ValueError):catalog.public_listing_url('https://driverpack.io.evil/ru/hwids/test')
    def test_skip_only_healthy_virtuals(self):
        d={'Name':'Microsoft Kernel Debug Network Adapter','Instance':r'ROOT\KDNIC\0000','Ids':[r'ROOT\KDNIC'],'Code':0,'Class':'Net'}
        self.assertTrue(server.inbox_device(d))
        self.assertFalse(server.inbox_device(dict(d,Code=28)))
        self.assertTrue(server.inbox_device({'Name':'WAN Miniport (PPTP)','Code':0,'Ids':[]}))
        self.assertFalse(server.inbox_device({'Name':'Qualcomm Atheros','Code':0,'Class':'Net','Ids':[r'PCI\VEN_1969&DEV_10A1']}))
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=21
    v['StringFileInfo'][key]='0.7.21.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.21: demonstrated public listing route, skip virtual devices, distinguish current catalog matches from failures.')
