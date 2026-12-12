"""v0.7.8: correct hardware lookup ordering and skip already-working inbox devices."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

replace('catalog.py', '$signed[$_.DeviceID]=$_.DriverVersion', '$signed[$_.DeviceID]=$_')
replace('catalog.py', 'Version=$signed[$_.PNPDeviceID]', 'Version=$signed[$_.PNPDeviceID].DriverVersion; Provider=$signed[$_.PNPDeviceID].DriverProviderName; Inf=$signed[$_.PNPDeviceID].InfName; CompatibleIds=@($_.CompatibleID)')
replace('catalog.py', 'def fetch_candidates(ids,target,cache=None,page_reader=None):', r'''def lookup_ids(ids):
    """Search aliases only. Installation still matches original hardware IDs."""
    result=[]
    def add(value):
        if isinstance(value,str) and ID_RE.fullmatch(value) and value.upper() not in result:
            result.append(value.upper())
    for value in ids:
        if not isinstance(value,str):
            continue
        # Windows reports both the expanded ACPI vendor/device form and
        # the compact ACPI identifier used by the public catalog.
        match=re.fullmatch(r'ACPI\\VEN_([A-Z0-9]{3,4})&DEV_([A-F0-9]{4})',value,re.I)
        if match:
            add('ACPI\\'+match[1]+match[2])
        add(value)
    return result

def fetch_candidates(ids,target,cache=None,page_reader=None):''')
replace('catalog.py', 'for hwid in list(dict.fromkeys(ids))[:4]:', 'for hwid in lookup_ids(ids)[:8]:')
# No-result pages and a page that fails to contain the requested ID are
# different outcomes. Do not count arbitrary HTML as a successful lookup.
replace('catalog.py', '                links,_=parse_page(raw,hwid)', '''                links,visible=parse_page(raw,hwid)
                if hwid.casefold() not in visible.casefold():
                    raise ValueError('Каталог не підтвердив запитаний Hardware ID')
                if re.search(r'\\b(?:access denied|error 1020|you have been blocked|403 forbidden)\\b',visible,re.I):
                    raise BrowserUnavailable('HTTP 403: доступ відхилено')''')
# Only standard Microsoft system INF or the explicitly identified timer
# may be omitted when the device has no Windows problem code. Missing
# devices and genuine OEM system/chipset devices still get searched.
replace('server.py', 'def scan(use_dp):', r'''def inbox_device(d):
    if d.get('Code')!=0:
        return False
    ids=set(catalog.lookup_ids(engine.ids(d)))
    if r'ACPI\PNP0100' in ids and str(d.get('Class') or '').lower()=='system':
        return True
    return (str(d.get('Class') or '').lower()=='system'
            and str(d.get('Provider') or '').casefold()=='microsoft'
            and str(d.get('Inf') or '').casefold()=='machine.inf')

def lookup_order(d):
    if d.get('Code')==28: return 0
    if engine.dp_update_allowed(d): return 1
    return 3 if inbox_device(d) else 2

def device_lookup_ids(d):
    # Try actual HardwareIDs first, then only Windows-reported compatible
    # IDs containing a concrete vendor and product. Never query broad class
    # matches (PCI\\CC_..., USB\\Class_...) or guess a subsystem.
    ids=engine.ids(d)
    compatible=d.get('CompatibleIds') or []
    extra=[i for i in compatible if isinstance(i,str) and re.fullmatch(
        r'(?:PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',i,re.I)]
    return catalog.lookup_ids(ids+extra)

def scan(use_dp):''')
# Keep the UI's original inventory count and progress, but search useful
# devices before already-working system components.
replace('server.py', '''        for d in devices:
            if STOP.is_set():break
            name=d.get('Name') or 'Невідомий пристрій'
            change(phase=f'DriverFinder · {processed} із {len(devices)} пристроїв',detail=None)
            hwids=engine.ids(d)
            if not hwids:''','''        import re
        for d in sorted(devices,key=lookup_order):
            if STOP.is_set():break
            name=d.get('Name') or 'Невідомий пристрій'
            change(phase=f'DriverFinder · {processed} із {len(devices)} пристроїв',detail=None)
            hwids=device_lookup_ids(d)
            if inbox_device(d):
                log(f'{name}: вбудований системний драйвер Windows; пошук у зовнішньому каталозі не потрібен')
            elif not hwids:''')
replace('server.py','import json,secrets,threading,webbrowser,time,sys,os,ctypes,subprocess','import json,secrets,threading,webbrowser,time,sys,os,ctypes,subprocess,re')
replace('server.py', '''                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader) if reader else catalog.fetch_candidates(hwids,target,cache)''','''                log(f'{name}: пошук {", ".join(hwids[:8])} · {target}')
                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader) if reader else catalog.fetch_candidates(hwids,target,cache)''')
# Preserve the existing installed-driver comparison and exact INF matching.
# Tests based on the reported timer and an independently inspected catalog page.
replace('test_engine.py','    def test_queue_mock(self):',r'''    def test_lookup_aliases(self):
        self.assertEqual(catalog.lookup_ids([r'ACPI\VEN_INT&DEV_3408',r'ACPI\INT3408']),[r'ACPI\INT3408',r'ACPI\VEN_INT&DEV_3408'])
        self.assertEqual(catalog.lookup_ids([r'PCI\VEN_10EC&DEV_8168']),[r'PCI\VEN_10EC&DEV_8168'])
        d={'Ids':[r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025'],'CompatibleIds':[r'PCI\CC_0200',r'PCI\VEN_10EC&DEV_8168']}
        self.assertEqual(server.device_lookup_ids(d),[r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025',r'PCI\VEN_10EC&DEV_8168'])
    def test_catalog_known_acpi_page(self):
        # Representative markup from public ACPI INT3408 catalog listing.
        hwid=r'ACPI\INT3408'
        link='https://dl.driverpack.io/driverpacks/repack/Chipset/Intel/FORCED/DPTF/10x64/DPTF_8.7.10200.12510/Intel-FORCED-DPTF-10x64-DPTF_8.7.10200.12510-drp.zip'
        raw='<h1>'+hwid+'</h1><p>Operating Systems: Windows 10 x64</p><a href="'+link+'">ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([r'ACPI\VEN_INT&DEV_3408'],'windows-10-x64',page_reader=lambda url:raw)
        self.assertEqual(rows,[(hwid,catalog.catalog_url(hwid,'windows-10-x64'),link)])
        self.assertEqual(note,'')
    def test_timer_skip_but_missing_device_is_searched(self):
        timer={'Name':'System timer','Class':'System','Code':0,'Ids':[r'ACPI\VEN_PNP&DEV_0100'],'Provider':'Microsoft','Inf':'machine.inf'}
        self.assertTrue(server.inbox_device(timer))
        self.assertFalse(server.inbox_device(dict(timer,Code=28)))
        nic={'Name':'NIC','Class':'Net','Code':28,'Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(catalog,'scan_devices',return_value=[timer,nic]),patch.object(catalog,'fetch_candidates',return_value=([],'ZIP не знайдено')) as fetch,patch.object(engine,'ps',return_value={'rows':[]}):
            server.scan(True)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(fetch.call_args.args[0],nic['Ids'])
        self.assertEqual(server.STATE['scanDone'],2)
    def test_queue_mock(self):''')
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=8
    v['StringFileInfo'][key]='0.7.8.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.8: prioritize missing drivers, use actual Windows hardware IDs and ACPI aliases; retain exact INF checks.')
