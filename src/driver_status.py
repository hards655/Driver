"""Read-only INF inspection. No package execution or driver installation."""
import re,tempfile,zipfile
from pathlib import Path
import catalog,engine,winmatch,cabpackage

MAX_ARCHIVE=64*1024**2
MAX_DOWNLOAD=256*1024**2
MAX_EXPANDED=512*1024**2

def version_text(v):
    return '.'.join(map(str,v)) if v else ''

SUFFIXES={'corporation','corp','inc','incorporated','ltd','limited','co','company','llc','gmbh','ag','sa','bv','plc','semiconductor','semiconductors','technologies','technology','international','electronics','r','tm','c'}
ALIASES={'advanced micro devices':'amd','ati':'amd','ati technologies':'amd','amd':'amd',
         'nvidia':'nvidia','intel':'intel','realtek':'realtek','qualcomm atheros':'qualcomm',
         'atheros':'qualcomm','qualcomm':'qualcomm','mediatek':'mediatek','ralink':'mediatek',
         'broadcom':'broadcom','marvell':'marvell','killer networking':'killer','rivet networks':'killer',
         'conexant':'synaptics','synaptics':'synaptics','microsoft':'microsoft','microsoft windows':'microsoft'}

def provider_key(value):
    value=re.sub(r'[^a-z0-9]+',' ',str(value or '').casefold()).split()
    while value and value[-1] in SUFFIXES:
        value.pop()
    key=' '.join(value)
    for alias,canonical in ALIASES.items():
        if key==alias or key.startswith(alias+' '):return canonical
    return key

def same_vendor(a,b):
    """Provider strings differ across INF/WMI/catalogs ("Realtek" vs
    "Realtek Semiconductor Corp."); compare normalized vendor keys."""
    a,b=provider_key(a),provider_key(b)
    if not a or not b:return False
    return a==b or a.startswith(b+' ') or b.startswith(a+' ')

def generic_driver(d):
    """Microsoft inbox (class or generic) driver: vendor driver versions are not
    numerically comparable with it; Windows ranking decides instead."""
    inf=str(d.get('Inf') or '').casefold()
    return provider_key(d.get('Provider'))=='microsoft' and not inf.startswith('oem')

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
    if d.get('NativeMatch'):
        return choose_native(d,files)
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
    if missing:state='missing'
    elif not current:state='unknown'
    elif same_vendor(provider,d.get('Provider')):state='outdated' if v>current else 'current'
    elif generic_driver(d):state='outdated' # vendor driver replaces a generic Microsoft one
    else:state='unknown'
    installed=version_text(current) or 'невідомо'
    return {'version':version_text(v),'status':state,'path':p,'provider':provider}, (
        f'Різні постачальники ({d.get("Provider") or "—"} / {provider or "—"}); потрібна ручна перевірка' if state=='unknown'
        else f'Стандартний драйвер Microsoft {installed} → драйвер виробника {version_text(v)}' if state=='outdated' and generic_driver(d) and not same_vendor(provider,d.get('Provider'))
        else f'Встановлено {installed}, у пакеті {version_text(v)}: доступна новіша версія' if state=='outdated'
        else f'Драйвер відсутній; у пакеті {version_text(v)}' if state=='missing'
        else f'Встановлено {installed}, у пакеті {version_text(v)}: новішої версії немає')

def choose_native(d,files):
    files=list(dict.fromkeys(files))
    if not files:return None,'Архів не містить INF'
    if len(files)>512:return None,'Забагато INF для перевірки Windows'
    # Ask Windows for decorated model/architecture/OS selection and actual
    # device ranking. Do not treat search-only aliases as compatibility.
    try:current_rank,current_date,rows=winmatch.query(d['Instance'],files)
    except Exception as e:return None,'SetupAPI: '+str(e)[:180]
    if not rows:return None,f'Windows не знайшла сумісного INF серед {len(files)} файлів'
    # Same order Windows uses when it picks a driver: rank, newest date, highest version.
    rows.sort(key=lambda r:(r[0],-r[1],tuple(-x for x in r[2])))
    rank,date,version,path,provider=rows[0]
    missing=d.get('Code')==28
    current_version=engine.version_tuple(d.get('Version'))
    vendor=same_vendor(provider,d.get('Provider'))
    generic=generic_driver(d)
    state='missing' if missing else winmatch.compare(rank,date,version,current_rank,current_date,current_version,vendor,generic)
    from datetime import datetime,timedelta
    def fmt_date(value):
        try:return (datetime(1601,1,1)+timedelta(microseconds=value//10)).strftime('%Y-%m-%d')
        except (TypeError,OverflowError,ValueError):return 'невідома'
    note=(f'Windows: INF {path.name}; встановлено {version_text(current_version) or "невідомо"} ({fmt_date(current_date)}), '
          f'пакет {version_text(version)} ({fmt_date(date)}); ранг 0x{rank:08X}; встановлений '
          +(f'0x{current_rank:08X}' if current_rank is not None else 'невідомий'))
    prefers=winmatch.windows_prefers(rank,date,version,current_rank,current_date,current_version)
    if state=='missing':note+='; відсутній драйвер'
    elif state=='outdated':
        note+=('; стандартний драйвер Microsoft буде замінено драйвером виробника, Windows оцінює пакет вище'
               if generic and not vendor else '; новіша версія, Windows обере цей пакет')
    elif state=='current':
        if vendor:note+='; '+('та сама версія' if current_version==version else 'пакет старіший — не оновлюємо')
        else:note+='; Windows оцінює встановлений драйвер краще'
    elif not vendor:note+=f'; різні постачальники ({d.get("Provider") or "—"} / {provider or "—"}) — потрібна ручна перевірка'
    elif current_rank is None or current_date is None or not current_version:note+='; дані встановленого драйвера неповні'
    elif prefers is False and rank>current_rank:note+='; гірший ранг — Windows не обере цей пакет'
    elif prefers is False:note+='; старіша дата — Windows не обере цей пакет'
    result={'version':version_text(version),'status':state,'path':path,'provider':provider,'rank':rank}
    guard=engine.inf_match(path,engine.ids(d),native=True)
    if not guard or (not missing and engine.inf_class(path)!=str(d.get('Class') or '').lower()):
        if state in ('outdated','missing'):result['status']='unknown'
        return result,note+('; сумісний за Windows, але обмеження безпеки INF/CAT потребують ручної перевірки' if state in ('outdated','missing') else '')
    if state in ('outdated','missing'):
        for cat in guard[1]:
            try:
                if not engine.ps('signature','-FilePath',cat).get('ok'):raise ValueError('CAT не підтверджено')
            except Exception as e:
                result['status']='unknown';return result,note+'; '+str(e)[:160]
    return result,note

class Probe:
    def __init__(self,root,stop,emit,max_archive=MAX_ARCHIVE,max_download=MAX_DOWNLOAD,full=False):
        self.root=Path(root);self.stop=stop;self.emit=emit
        self.downloaded=0;self.expanded=0;self.cache={};self.max_archive=max_archive;self.max_download=max_download;self.full=full;self.ms_details={};self.ms_budget=24;self.ms_blocked=False;self.dp_blocked=False
    def files(self,url,source="dp"):
        if url in self.cache:
            files,note=self.cache[url]
            return files,note
        result=([],'Не перевірено')
        try:
            if self.stop():raise RuntimeError('Сканування зупинено')
            if source!='mscab' and self.dp_blocked:raise RuntimeError('DriverPack: нові завантаження зупинено після HTTP 403/429')
            if self.downloaded>=self.max_download:raise RuntimeError('Вичерпано ліміт завантажень для сканування')
            folder=self.root/str(len(self.cache));folder.mkdir()
            archive=folder/('driver.cab' if source=='mscab' else 'driver.zip');last=0
            def progress(done,total):
                nonlocal last
                self.downloaded+=max(0,done-last);last=done
                if self.stop():raise RuntimeError('Сканування зупинено')
                if done>self.max_archive or total>self.max_archive or self.downloaded>self.max_download:
                    raise RuntimeError('Пакет завеликий для перевірки версії під час сканування')
                self.emit(min(100,int(done*100/total)) if total else None)
            if source=='mscab':
                cabpackage.download(url,archive,progress)
                target=folder/'package';cabpackage.extract(archive,target)
                files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
                self.expanded+=sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
                if self.expanded>3*1024**3:raise ValueError('Ліміт повного розпакування')
                self.cache[url]=(files,'');return self.cache[url]
            catalog.download_zip(url,archive,progress)
            if self.full:
                target=folder/'package';engine.safe_extract(archive,target)
                files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
                self.expanded+=sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
                if self.expanded>3*1024**3:raise ValueError('Ліміт повного розпакування')
                self.cache[url]=(files,'');return self.cache[url]
            with zipfile.ZipFile(archive) as z:
                entries=z.infolist()
                total=sum(e.file_size for e in entries if not e.is_dir() and Path(e.filename).suffix.lower() in ('.inf','.cat'))
                if len(entries)>12000 or total>MAX_EXPANDED or self.expanded+total>MAX_EXPANDED:
                    raise RuntimeError('Вичерпано ліміт читання INF/CAT')
            target=folder/'package'
            engine.safe_extract(archive,target,suffixes={'.inf','.cat'},max_selected=MAX_EXPANDED-self.expanded)
            self.expanded+=total
            files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
            result=(files,'')
        except Exception as e:
            if source!='mscab' and getattr(e,'code',None) in (403,429):self.dp_blocked=True
            result=([],str(e)[:250])
        self.cache[url]=result
        return result

def wu_version(title):
    # WUA exposes DriverVerDate, not a guaranteed numeric driver version.
    # Use a numeric title suffix only when it is explicit, never the date.
    m=re.search(r'\s[-–]\s([0-9]{1,5}(?:\.[0-9]{1,5}){1,3})\s*$',str(title or ''))
    return version_text(engine.version_tuple(m[1])) if m else ''
