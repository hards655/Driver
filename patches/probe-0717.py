"""v0.7.17: selective INF/CAT extraction, visible pending packages, sorted Microsoft results."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Keep the same validation of ALL paths, types and total declared size.
# Only materialize INF and CAT during read-only probing. Installation still
# calls safe_extract with its original full-extraction limits.
replace('engine.py','def safe_extract(src,dest):','def safe_extract(src,dest,suffixes=None,max_selected=512*1024**2):')
replace('engine.py','dest=Path(dest); dest.mkdir(); seen=set(); total=0','dest=Path(dest); dest.mkdir(); seen=set(); total=0; selected=0')
replace('engine.py',"""            p=dest.joinpath(*parts)
            if e.is_dir(): p.mkdir(parents=True,exist_ok=True)""","""            p=dest.joinpath(*parts)
            if suffixes is not None:
                if e.is_dir() or p.suffix.lower() not in suffixes:continue
                selected+=e.file_size
                if selected>max_selected:raise ValueError('INF/CAT перевищують ліміт перевірки')
            if e.is_dir(): p.mkdir(parents=True,exist_ok=True)""")
replace('driver_status.py',"""                total=sum(e.file_size for e in entries)
                if len(entries)>12000 or total>MAX_EXPANDED or self.expanded+total>MAX_EXPANDED:
                    raise RuntimeError('Вичерпано ліміт розпакування для сканування')
            self.expanded+=total
            target=folder/'package'
            engine.safe_extract(archive,target)""","""                total=sum(e.file_size for e in entries if not e.is_dir() and Path(e.filename).suffix.lower() in ('.inf','.cat'))
                if len(entries)>12000 or total>MAX_EXPANDED or self.expanded+total>MAX_EXPANDED:
                    raise RuntimeError('Вичерпано ліміт читання INF/CAT')
            target=folder/'package'
            engine.safe_extract(archive,target,suffixes={'.inf','.cat'},max_selected=MAX_EXPANDED-self.expanded)
            self.expanded+=total""")
# Report the number of found archives independently of verified candidates.
replace('server.py',"""        log(f'DriverFinder: {processed} із {len(devices)} пристроїв; кандидатів: {matches}; помилок: {errors}')""","""        with LOCK:
            found=sum(1 for r in STATE['rows'] if r['source']=='DriverFinder' and (r.get('directZip') or r.get('allowed')))
        log(f'DriverFinder: {processed} із {len(devices)} пристроїв; знайдено пакетів: {found}; готових кандидатів: {matches}; помилок: {errors}')""")
# Correct HDAUDIO model searches; these aliases are never used as new
# evidence for actual INF compatibility.
replace('catalog.py',r'''        add(value)
        usb=re.fullmatch''',r'''        audio=re.fullmatch(r'(HDAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if audio:
            add(audio.group(1))
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
        add(value)
        usb=re.fullmatch''')
replace('mscatalog.py',r'''|ACPI\\(?:[A-Z0-9]{7,8}|VEN_[A-Z0-9]{3,4}&DEV_[0-9A-F]{4}))''',r'''|HDAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}(?:&(?:SUBSYS_[0-9A-F]{8}|REV_[0-9A-F]{4}))*|ACPI\\(?:[A-Z0-9]{7,8}|VEN_[A-Z0-9]{3,4}&DEV_[0-9A-F]{4}))''')
replace('mscatalog.py','import re\n','import re\nfrom datetime import datetime\n')
replace('mscatalog.py','def parse(raw):',r'''def numeric_version(row):
    # Microsoft's Version column is frequently "n/a". The driver title
    # often ends in an explicit numeric version; do not parse dates as versions.
    value=str(row.get('version') or '').strip()
    if not re.fullmatch(r'\d{1,5}(?:\.\d{1,5}){1,3}',value):
        m=re.search(r'\s[-–]\s(\d{1,5}(?:\.\d{1,5}){1,3})\s*$',str(row.get('title') or ''))
        value=m[1] if m else ''
    return value

def sort_results(rows):
    def key(row):
        value=numeric_version(row)
        parts=tuple(map(int,value.split('.'))) if value else ()
        try:date=datetime.strptime(row['date'],'%m/%d/%Y').toordinal()
        except (KeyError,ValueError):date=0
        return (bool(parts),parts+(0,)*(4-len(parts)),date)
    return [dict(r,driverVersion=numeric_version(r)) for r in sorted(rows,key=key,reverse=True)]

def parse(raw):''')
replace('mscatalog.py',"if p.rows:return [x for x in p.rows if 'driver' in x['classification'].casefold()]","if p.rows:return sort_results([x for x in p.rows if 'driver' in x['classification'].casefold()])")
# Prefer meaningful device classes and let other devices receive their first
# query before spending the limited request budget on fallback IDs.
replace('server.py',"""    devices.sort(key=lambda d:(d.get('DriverStatus')!='missing',d.get('DriverStatus') not in ('unknown','missing'),lookup_order(d)))""","""    devices.sort(key=lambda d:(d.get('DriverStatus')!='missing',str(d.get('Class') or '').lower() not in engine.DP_CLASSES,d.get('DriverStatus') not in ('unknown','missing'),lookup_order(d)))""")
replace('server.py',"""    for d in devices:
        if STOP.is_set() or blocked:break
        if inbox_device(d) or d.get('DriverStatus') in ('system','current','outdated'):continue
        ids=mscatalog.device_ids(d)
        if not ids:continue
        for hwid in ids:""","""    # Round-robin: first identifier of every relevant device before aliases.
    jobs=[(d,mscatalog.device_ids(d)) for d in devices if not inbox_device(d) and d.get('DriverStatus') not in ('system','current','outdated')]
    for d,ids in [(d,ids[i:i+1]) for i in range(3) for d,ids in jobs if i<len(ids)]:
        if STOP.is_set() or blocked:break
        if d.get('MicrosoftCatalog'):continue
        for hwid in ids:""")
replace('server.py',"d['MicrosoftCatalog']=rows[:5]","d['MicrosoftCatalog']=rows[:25]")
# A visible top-of-dashboard button and a counter for packages waiting for
# verification. Preserve explicit user confirmation and scan/install locks.
replace('DriverFinderByFilonenko.html','id="verifyAll" disabled>Перевірити всі пакети','id="verifyAll" disabled>Завантажити / перевірити знайдені')
replace('DriverFinderByFilonenko.html','<small>Готові кандидати</small><strong id="readyCount">—</strong>','<small>Готові / на перевірку</small><strong id="readyCount">—</strong>')
replace('DriverFinderByFilonenko.html',"text('readyCount',state.scanned||state.busy?n:'—');","text('readyCount',state.scanned||state.busy?n+' / '+checkable().length:'—');")
replace('DriverFinderByFilonenko.html','Збіги: ${state.scanMatches||0} · помилки: ${state.scanErrors||0}','Знайдено: ${state.rows.filter(r=>r.source===\'DriverFinder\'&&(r.directZip||r.allowed)).length} · готові: ${state.scanMatches||0} · помилки: ${state.scanErrors||0}')
replace('DriverFinderByFilonenko.html',"text('selectedCount','Вибрано '+sel.length)","text('selectedCount','Вибрано '+sel.length+' · на перевірку '+checkable().length)")
replace('DriverFinderByFilonenko.html',"summary.textContent='Microsoft Catalog · результати'","summary.textContent='Microsoft Catalog · '+(d.MicrosoftCatalog||[]).length+' записів першої сторінки (за версією)'")
replace('DriverFinderByFilonenko.html',"m.title+' · '+m.products+' · '+m.date+' · '+m.size","(m.driverVersion?'Версія '+m.driverVersion+' · ':'')+m.title+' · '+m.products+' · '+m.date+' · '+m.size")
replace('DriverFinderByFilonenko.html','Версія 0.7.16 TURBO · Windows x64','Версія 0.7.17 TURBO · Windows x64')

(root/'test_selective_probe.py').write_text(r'''import tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import engine,driver_status,mscatalog,catalog

class ProbeTests(unittest.TestCase):
    def test_metadata_only_and_full_install_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);z=base/'sample.zip'
            with zipfile.ZipFile(z,'w',compression=zipfile.ZIP_DEFLATED) as f:
                f.writestr('gpu/test.inf','[Version]')
                f.writestr('gpu/test.cat',b'cat')
                f.writestr('gpu/payload.sys',b'0'*1024*1024)
            engine.safe_extract(z,base/'meta',suffixes={'.inf','.cat'},max_selected=64)
            self.assertTrue((base/'meta/gpu/test.cat').is_file())
            self.assertFalse((base/'meta/gpu/payload.sys').exists())
            engine.safe_extract(z,base/'full')
            self.assertTrue((base/'full/gpu/payload.sys').is_file())
            def download(url,dest,progress):dest.write_bytes(z.read_bytes())
            with patch.object(catalog,'download_zip',side_effect=download),patch.object(driver_status,'MAX_EXPANDED',64):
                probe=driver_status.Probe(base,lambda:False,lambda n:None)
                files,note=probe.files('example')
            self.assertEqual(note,'')
            self.assertEqual(len(files),1)
            self.assertFalse((files[0].parent/'payload.sys').exists())
    def test_reject_traversal_even_if_not_selected(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);z=base/'bad.zip'
            with zipfile.ZipFile(z,'w') as f:f.writestr('../unsafe.sys',b'x')
            with self.assertRaises(ValueError):
                engine.safe_extract(z,base/'meta',suffixes={'.inf','.cat'})
    def test_audio_and_numeric_sort(self):
        base=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
        full=base+r'&SUBSYS_1849C892&REV_1003'
        self.assertEqual(mscatalog.device_ids({'Ids':[full]})[0],base)
        rows=mscatalog.sort_results([{'title':'Realtek - MEDIA - 6.0.99.1','date':'12/1/2025','version':'n/a'},{'title':'Realtek - MEDIA - 6.0.100.1','date':'1/1/2024','version':'n/a'}])
        self.assertEqual(rows[0]['driverVersion'],'6.0.100.1')
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=17
    v['StringFileInfo'][key]='0.7.17.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.17: selective INF/CAT verification, separate found/ready counters, HDAUDIO and numeric Microsoft sorting.')
