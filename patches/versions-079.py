"""v0.7.9: evidence-based driver version inventory and update eligibility."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:100])
    p.write_text(s.replace(before,after),encoding='utf-8')

(root/'driver_status.py').write_text(r'''"""Read-only INF inspection. No package execution or driver installation."""
import re,tempfile,zipfile
from pathlib import Path
import catalog,engine

MAX_ARCHIVE=64*1024**2
MAX_DOWNLOAD=256*1024**2
MAX_EXPANDED=512*1024**2

def version_text(v):
    return '.'.join(map(str,v)) if v else ''

def provider_key(value):
    value=re.sub(r'[^a-z0-9]+',' ',str(value or '').casefold()).split()
    while value and value[-1] in {'corporation','corp','inc','incorporated','ltd','limited','co','company','llc','gmbh'}:
        value.pop()
    return ' '.join(value)

def inf_provider(p):
    section=''; value=''; strings={}
    for raw in engine.read_inf(p).splitlines():
        line=raw.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'):
            section=line[1:-1].lower()
        elif '=' in line:
            k,v=line.split('=',1); k=k.strip().lower();v=v.strip().strip('"')
            if section=='version' and k=='provider':value=v
            if section=='strings':strings[k]=v
    if value.startswith('%') and value.endswith('%'):
        value=strings.get(value[1:-1].lower(),'')
    return value

def choose(d,files):
    """Use exact original Windows IDs, not normalized search aliases."""
    if not d.get('Instance') or engine.RISK.search(d.get('Name') or ''):
        return None,'Критичний або невідомий пристрій'
    missing=d.get('Code')==28
    if not missing and not engine.dp_update_allowed(d):
        return None,'Клас або стан потребує ручної перевірки'
    current=engine.version_tuple(d.get('Version'))
    rows=[]
    for p in dict.fromkeys(files):
        try:
            if p.stat().st_size>8*1024**2:continue
            match=engine.inf_match(p,engine.ids(d))
            v=engine.inf_version(p) if match else None
            if not v:continue
            if not missing and engine.inf_class(p)!=str(d.get('Class') or '').lower():continue
            rows.append((match[0],v,p,inf_provider(p)))
        except (OSError,ValueError):
            continue
    if not rows:return None,'Точний INF із версією не підтверджено'
    rank=min(x[0] for x in rows)
    rows=[x for x in rows if x[0]==rank]
    if len(rows)!=1:
        return None,'Кілька рівнозначних INF: потрібна ручна перевірка'
    rank,v,p,provider=rows[0]
    same_provider=bool(provider_key(provider)) and provider_key(provider)==provider_key(d.get('Provider'))
    if missing:state='missing'
    elif not current or not same_provider:state='unknown'
    elif v>current:state='outdated'
    else:state='current'
    return {'version':version_text(v),'status':state,'path':p,'provider':provider}, (
        'Виробники або гілки версій не зіставлені; потрібна ручна перевірка' if state=='unknown'
        else 'Версію прочитано з точного INF; Windows і підпис CAT перевіряються перед встановленням' if state in ('outdated','missing')
        else 'У перевіреному INF новішої версії немає')

class Probe:
    def __init__(self,root,stop,emit):
        self.root=Path(root);self.stop=stop;self.emit=emit
        self.downloaded=0;self.expanded=0;self.cache={}
    def files(self,url):
        if url in self.cache:
            files,note=self.cache[url]
            return files,note
        result=([],'Не перевірено')
        try:
            if self.stop():raise RuntimeError('Сканування зупинено')
            if self.downloaded>=MAX_DOWNLOAD:raise RuntimeError('Вичерпано ліміт завантажень для сканування')
            folder=self.root/str(len(self.cache));folder.mkdir()
            archive=folder/'driver.zip';last=0
            def progress(done,total):
                nonlocal last
                self.downloaded+=max(0,done-last);last=done
                if self.stop():raise RuntimeError('Сканування зупинено')
                if done>MAX_ARCHIVE or total>MAX_ARCHIVE or self.downloaded>MAX_DOWNLOAD:
                    raise RuntimeError('Пакет завеликий для перевірки версії під час сканування')
                self.emit(min(100,int(done*100/total)) if total else None)
            catalog.download_zip(url,archive,progress)
            with zipfile.ZipFile(archive) as z:
                entries=z.infolist()
                total=sum(e.file_size for e in entries)
                if len(entries)>12000 or total>MAX_EXPANDED or self.expanded+total>MAX_EXPANDED:
                    raise RuntimeError('Вичерпано ліміт розпакування для сканування')
            self.expanded+=total
            target=folder/'package'
            engine.safe_extract(archive,target)
            files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
            result=(files,'')
        except Exception as e:
            result=([],str(e)[:250])
        self.cache[url]=result
        return result

def wu_version(title):
    # WUA exposes DriverVerDate, not a guaranteed numeric driver version.
    # Use a numeric title suffix only when it is explicit, never the date.
    m=re.search(r'\s[-–]\s([0-9]{1,5}(?:\.[0-9]{1,5}){1,3})\s*$',str(title or ''))
    return version_text(engine.version_tuple(m[1])) if m else ''
''',encoding='utf-8')

replace('server.py','import engine,catalog,offline,browserflow','import engine,catalog,offline,browserflow,driver_status\nimport tempfile')
# Put the inventory statuses on the actual Windows device records. They are
# distinct from install queue statuses and do not grant installation rights.
replace('server.py','def scan_local(devices,index,issues):', '''def mark_device(d,status=None,available=None,source=None,note=None):
    with LOCK:
        if status is not None:d['DriverStatus']=status
        if available is not None:d['AvailableVersion']=available
        if source is not None:d['DriverSource']=source
        if note is not None:d['DriverNote']=note

def initial_status(d):
    if d.get('Code')==28:return 'missing'
    if inbox_device(d):return 'system'
    return 'unknown'

def scan_local(devices,index,issues):''')
replace('server.py', '''        found,note=offline.candidate(d,index)
        if found:
            p,v,hwid=found;matches+=1;key=secrets.token_hex(8)
            publish({'key':key,'source':'DriverFinder','name':d.get('Name') or 'Невідомий пристрій','provider':'Локальна база','hwid':hwid,'version':str(d.get('Version') or '—')+' → '+'.'.join(map(str,v)),'status':'ready','message':note,'allowed':True}, {'source':'local','instance':d.get('Instance'),'path':str(p)})''', '''        if not inbox_device(d):
            files=[]
            for h in engine.ids(d):
                for p,v in index.get(h.upper(),[]):
                    try:files.append(offline.safe_inf(p))
                    except (OSError,ValueError):pass
            result,note=driver_status.choose(d,files)
            if result:
                status=result['status']
                mark_device(d,status,result['version'],'Локальна база',note)
                if status in ('outdated','missing'):
                    matches+=1;key=secrets.token_hex(8)
                    publish({'key':key,'source':'DriverFinder','name':d.get('Name') or 'Невідомий пристрій','provider':result['provider'] or 'Локальна база','hwid':(engine.ids(d) or [''])[0],'version':str(d.get('Version') or '—')+' → '+result['version'],'status':'ready','message':note,'allowed':True}, {'source':'local','instance':d.get('Instance'),'path':str(result['path']),'expected_version':result['version']})
            else:
                mark_device(d,note=note,source='Локальна база')''')
replace('server.py','def scan(use_dp):', '''def scan(use_dp):
    # Keep archives only for the duration of this scan. Installation still
    # re-reads hardware and downloads/revalidates the selected package.
    with tempfile.TemporaryDirectory(prefix='driverfinder-versions-',ignore_cleanup_errors=True) as directory:
        probe=driver_status.Probe(directory,STOP.is_set,lambda n:change(detail=n))
        scan_with_versions(use_dp,probe)

def scan_with_versions(use_dp,probe):''')
replace('server.py',"    devices=catalog.scan_devices();change(devices=devices,scanTotal=len(devices)); log(f'Windows: {len(devices)} пристроїв')",'''    devices=catalog.scan_devices()
    for d in devices:
        mark_device(d,initial_status(d),'','',
                    'Вбудований драйвер Windows' if inbox_device(d) else 'Ще не підтверджено версію у джерелах')
    change(devices=devices,scanTotal=len(devices)); log(f'Windows: {len(devices)} пристроїв')''')
p=root/'server.py'
s=p.read_text(encoding='utf-8')
start=s.index('                if candidates:\n                    matches+=1')
end=s.index('                else:\n                    log(f\'{name}: {note}\')',start)
s=s[:start]+'''                if candidates:
                    hwid,page,url=candidates[0]
                    result=None
                    if len(candidates)!=1:
                        note='Кілька ZIP: версію не підтверджено, потрібна ручна перевірка'
                    elif not (d.get('Code')==28 or engine.dp_update_allowed(d)) or engine.RISK.search(name):
                        note='Клас або стан потребує ручної перевірки'
                    else:
                        change(phase='Перевірка версії INF · '+name,detail=None)
                        files,note=probe.files(url)
                        if not note:
                            result,note=driver_status.choose(d,files)
                    if result:
                        status=result['status']
                        mark_device(d,status,result['version'],'DriverFinder',note)
                        if status in ('outdated','missing'):
                            matches+=1
                            key=secrets.token_hex(8)
                            publish({'key':key,'source':'DriverFinder','name':name,'provider':result['provider'] or 'Публічний каталог','hwid':hwid,'version':str(d.get('Version') or '—')+' → '+result['version'],'status':'ready','message':note,'allowed':True,'page':page}, {'source':'dp','instance':d.get('Instance'),'url':url,'expected_version':result['version']})
                    else:
                        mark_device(d,note=note,source='DriverFinder')
                    log(f'{name}: {note}')
                    change(detail=None)
''' +s[end:]
s=s.replace("                else:\n                    log(f'{name}: {note}')\n                    if 'Каталог недоступний'","                else:\n                    mark_device(d,note=note,source='DriverFinder')\n                    log(f'{name}: {note}')\n                    if 'Каталог недоступний'",1)
p.write_text(s,encoding='utf-8')
replace('server.py', '''                key=secrets.token_hex(8);allowed=engine.wu_allowed(u)
                publish({'key':key,'source':'Windows Update','name':u['name'],'provider':u.get('provider') or 'Microsoft Update','hwid':u.get('hwid') or '', 'version':u.get('date') or '','status':'ready' if allowed else 'review','message':'Доступне оновлення' if allowed else 'Критичний або інтерактивний пакет','allowed':allowed},dict(u,source='wu'))''', '''                key=secrets.token_hex(8)
                hwid=str(u.get('hwid') or '').upper()
                version=driver_status.wu_version(u.get('name'))
                offered=engine.version_tuple(version)
                targets=[d for d in devices if hwid and hwid in [h.upper() for h in engine.ids(d)]]
                compatible=bool(targets) and all(d.get('Code')==28 or (
                    d.get('Code')==0 and offered and engine.version_tuple(d.get('Version'))
                    and offered>engine.version_tuple(d.get('Version'))
                    and driver_status.provider_key(u.get('provider'))
                    and driver_status.provider_key(u.get('provider'))==driver_status.provider_key(d.get('Provider'))
                    ) for d in targets)
                allowed=bool(compatible and engine.wu_allowed(u))
                for d in targets:
                    current=engine.version_tuple(d.get('Version'))
                    existing=engine.version_tuple(d.get('AvailableVersion'))
                    newer=bool(offered and current and offered>current and
                        driver_status.provider_key(u.get('provider')) and
                        driver_status.provider_key(u.get('provider'))==driver_status.provider_key(d.get('Provider')))
                    if d.get('Code')==28 or newer:
                        if not existing or offered and offered>existing:
                            mark_device(d,'missing' if d.get('Code')==28 else 'outdated',version,'Windows Update','Windows Update запропонував пакет')
                    elif d.get('DriverStatus') not in ('missing','outdated'):
                        mark_device(d,'offered',version,'Windows Update','Windows Update пропонує пакет; числове порівняння не підтверджено')
                installed=' / '.join(dict.fromkeys(str(d.get('Version') or '—') for d in targets)) or '—'
                publish({'key':key,'source':'Windows Update','name':u['name'],'provider':u.get('provider') or 'Microsoft Update','hwid':hwid,'version':installed+' → '+(version or 'версію не підтверджено'),'status':'ready' if allowed else 'review','message':'Доступне оновлення' if allowed else 'Потрібна ручна перевірка версії, класу або Hardware ID','allowed':allowed},dict(u,source='wu'))''')
# Keep the visual system, add a compact summary and per-device version columns.
replace('DriverFinderByFilonenko.html','.badge.working{background:#343d24;color:var(--lime)}','.badge.working{background:#343d24;color:var(--lime)}.badge.current{background:#2a3929;color:var(--green)}.badge.outdated,.badge.offered{background:#3c3227;color:var(--orange)}.badge.missing{background:#462b2b;color:var(--red)}.badge.system{background:#25354a;color:#a9c8ff}.badge.unknown{background:#2b3037;color:#b8c0ca}')
replace('DriverFinderByFilonenko.html','<h2>Пакети драйверів</h2>','<h2>Пакети драйверів</h2>')
replace('DriverFinderByFilonenko.html','<div class="sectionhead"><div><h2>Пакети драйверів</h2>', '<div class="sourcebar" id="driverSummary" style="flex-wrap:wrap;margin-top:14px"></div><div class="sectionhead"><div><h2>Пакети драйверів</h2>')
replace('DriverFinderByFilonenko.html','<th>Версія драйвера</th><th>Стан Windows</th>','<th>Встановлено</th><th>Доступна версія</th><th>Стан драйвера</th>')
replace('DriverFinderByFilonenko.html',"cell(tr,d.Version);c=cell(tr,'');badge(c,d.Code===0?'done':'review',d.Code===0?'OK':d.Code===28?'Без драйвера':'Код '+(d.Code??'—'))}if(!b.rows.length)blank(b,3,", """cell(tr,d.Version||'—');c=cell(tr,d.AvailableVersion||'—');if(d.DriverSource)c.append(div(d.DriverSource,'sub'));c=cell(tr,'');let status=d.DriverStatus||'unknown';badge(c,status,driverLabels[status]||driverLabels.unknown);if(d.DriverNote)c.append(div(d.DriverNote,'sub'));if(d.Code&&d.Code!==28)c.append(div('Код Windows '+d.Code,'sub'))}if(!b.rows.length)blank(b,4,""")
replace('DriverFinderByFilonenko.html','function hardware(){','''const driverLabels={current:'Актуальний у базі',outdated:'Застарілий',missing:'Відсутній',system:'Системний',unknown:'Не перевірено',offered:'Оновлення запропоновано'};function driverSummary(){let b=$('driverSummary');b.replaceChildren();for(let k of Object.keys(driverLabels)){let count=state.devices.filter(d=>(d.DriverStatus||'unknown')===k).length;badge(b,k,driverLabels[k]+': '+count)}}function hardware(){''')
replace('DriverFinderByFilonenko.html','renderRows();hardware();','renderRows();hardware();driverSummary();')
replace('DriverFinderByFilonenko.html','Версія 0.6 · Windows x64','Версія 0.7.9 · Windows x64')
replace('DriverFinderByFilonenko.html','Для вже встановлених драйверів новішу версію перевіряє за INF перед встановленням.','Під час сканування порівнює версії точних INF у межах 64 МБ на ZIP та 256 МБ завантажень. Якщо даних недостатньо, стан «Не перевірено». Перед встановленням перевірка повторюється.')
# Tests do not make real network calls or install drivers.
(root/'test_driver_status.py').write_text(r'''import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import driver_status,engine,server,catalog
from test_engine import INF

class StatusTests(unittest.TestCase):
    def test_numeric_comparison_and_provider(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'net.inf'
            (p.parent/'driver.cat').touch()
            p.write_text(INF.replace('[Version]','[Version]\nProvider=Realtek\nDriverVer=01/01/2025,10.10.0.1'))
            d={'Instance':'nic','Code':0,'Class':'Net','Version':'10.9.0.9','Provider':'Realtek','Ids':[r'PCI\VEN_10EC&DEV_8168']}
            self.assertEqual(driver_status.choose(d,[p])[0]['status'],'outdated')
            self.assertEqual(driver_status.choose(dict(d,Version='10.10.0.1'),[p])[0]['status'],'current')
            self.assertEqual(driver_status.choose(dict(d,Version='11.0.0.0'),[p])[0]['status'],'current')
            self.assertEqual(driver_status.choose(dict(d,Provider='Microsoft'),[p])[0]['status'],'unknown')
            self.assertEqual(driver_status.choose(dict(d,Code=28),[p])[0]['status'],'missing')
            self.assertIsNone(driver_status.choose(dict(d,Ids=[r'PCI\VEN_10EC&DEV_8169']),[p])[0])
    def test_unverified_is_not_current(self):
        d={'Instance':'nic','Code':0,'Class':'Net','Version':'1.2.3.4','Provider':'Realtek','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        self.assertEqual(server.initial_status(d),'unknown')
        self.assertIsNone(driver_status.choose(d,[])[0])
    def test_windows_update_version(self):
        self.assertEqual(driver_status.wu_version('Realtek - Net - 10.10.0.1'),'10.10.0.1')
        self.assertEqual(driver_status.wu_version('Realtek - Net - 12/12/2026'),'')
    def test_scan_budget(self):
        with tempfile.TemporaryDirectory() as td:
            probe=driver_status.Probe(td,lambda:False,lambda n:None)
            def download(url,dest,progress):progress(4,driver_status.MAX_ARCHIVE+1)
            with patch.object(catalog,'download_zip',side_effect=download) as mock:
                self.assertIn('завеликий',probe.files('example')[1])
                self.assertEqual(probe.files('example')[0],[])
                self.assertEqual(mock.call_count,1)
''',encoding='utf-8')
# Revalidate the version observed during scanning if the package changes.
replace('engine.py', '''            if m and (missing or (inf_class(p)==str(device.get('Class') or '').lower() and inf_version(p) is not None and inf_version(p)>current)): candidates.append((m[0],p,m[1]))''', '''            observed=version_tuple(row.get('expected_version'))
            if observed and inf_version(p)!=observed:
                continue
            if m and (missing or (inf_class(p)==str(device.get('Class') or '').lower() and inf_version(p) is not None and inf_version(p)>current)): candidates.append((m[0],p,m[1]))''')
# Older offline fixture lacked provider information. The newer regression tests
# explicitly verify that missing or differing provider data is not "current".
replace('test_offline.py', "'Version':version,'Class':'Net'", "'Version':version,'Provider':'Realtek','Class':'Net'")
replace('test_offline.py', "INF.replace('Class=Net','DriverVer=12/01/2025,'+ver+'\\nClass=Net')", "INF.replace('Class=Net','Provider=Realtek\\nDriverVer=12/01/2025,'+ver+'\\nClass=Net')")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=9
    v['StringFileInfo'][key]='0.7.9.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.9: evidence-based per-device status and bounded INF version checks.')
