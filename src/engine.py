import ctypes, json, os, re, subprocess, tempfile, zipfile, shutil, stat, time
from pathlib import Path, PurePosixPath
import catalog
ROOT=Path(__file__).resolve().parent
CLASSES={'net','bluetooth','display','media','audioendpoint','hidclass','mouse','keyboard','image','camera','printer','usb','softwarecomponent','extension'}
RISK=re.compile(r'firmware|\bBIOS\b|\bRAID\b|\bNVMe\b|storage|SCSI|\bSATA\b',re.I)
# Deliberately narrower for third-party packages, no class-level filters or storage drivers.
DP_CLASSES={'net':'{4d36e972-e325-11ce-bfc1-08002be10318}','media':'{4d36e96c-e325-11ce-bfc1-08002be10318}','display':'{4d36e968-e325-11ce-bfc1-08002be10318}','bluetooth':'{e0cbf06c-cd8b-4647-bb8a-263b43f0f974}','camera':'{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}','image':'{6bdd1fc6-810f-11d0-bec7-08002be2092f}'}
def is_admin():
    return os.name=='nt' and bool(ctypes.windll.shell32.IsUserAnAdmin())
def supported():
    return os.name=='nt' and catalog.default_os() in ('windows-10-x64','windows-11-x64')
def ps(action,*args,phase=lambda x:None):
    if not supported(): raise RuntimeError('Потрібна Windows 10/11 x64')
    exe=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    # No shell or user-provided PowerShell source. Installation actions are allowed only from server-held scan rows.
    with subprocess.Popen([str(exe),'-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',str(ROOT/'windows.ps1'),'-Action',action,*map(str,args)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW) as p:
        last=None; output=[]
        for line in p.stdout:
            try: data=json.loads(line.lstrip('\ufeff'))
            except ValueError: output.append(line.strip()); continue
            if 'phase' in data: phase(data['phase'])
            else: last=data
        rc=p.wait()
    if last is None: raise RuntimeError('PowerShell: '+' '.join(output)[-650:])
    if rc and 'outcome' not in last: raise RuntimeError(last.get('message','PowerShell error'))
    return last

def wu_allowed(row):
    return str(row.get('class','')).lower() in CLASSES and not row.get('interactive') and not RISK.search(row.get('name') or '')
def ids(d): return [i for i in (d.get('Ids') or []) if isinstance(i,str) and len(i)<=512 and catalog.ID_RE.fullmatch(i)]
def safe_extract(src,dest,suffixes=None,max_selected=512*1024**2):
    # Reject traversal, Windows device names, reparse/symlink entries, ADS and decompression bombs.
    dest=Path(dest); dest.mkdir(); seen=set(); total=0; selected=0
    reserved=re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(\.|$)',re.I)
    with zipfile.ZipFile(src) as z:
        entries=z.infolist()
        if len(entries)>12000: raise ValueError('Забагато файлів у ZIP')
        for e in entries:
            raw=e.filename.replace('\\','/'); parts=raw.rstrip('/').split('/')
            if not parts or any(not p or p in ('.','..') or p.endswith(('.', ' ')) or reserved.match(p) or re.search(r'[<>:"|?*\x00-\x1f]',p) for p in parts): raise ValueError('Небезпечний шлях у ZIP')
            kind=stat.S_IFMT(e.external_attr>>16)
            if kind not in (0,stat.S_IFREG,stat.S_IFDIR) or e.external_attr & 0x400: raise ValueError('Спеціальний файл у ZIP')
            key='/'.join(parts).casefold()
            if key in seen: raise ValueError('Повторний шлях у ZIP')
            seen.add(key); total+=e.file_size
            if total>3*1024**3: raise ValueError('ZIP перевищує ліміт розпакування')
            p=dest.joinpath(*parts)
            if suffixes is not None:
                if e.is_dir() or p.suffix.lower() not in suffixes:continue
                selected+=e.file_size
                if selected>max_selected:raise ValueError('INF/CAT перевищують ліміт перевірки')
            if e.is_dir(): p.mkdir(parents=True,exist_ok=True)
            else:
                p.parent.mkdir(parents=True,exist_ok=True)
                with z.open(e) as f,p.open('xb') as out: shutil.copyfileobj(f,out,256*1024)

def read_inf(p):
    raw=p.read_bytes()
    if len(raw)>8*1024*1024: return ''
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')): return raw.decode('utf-16',errors='replace')
    if b'\x00' in raw: return raw.decode('utf-16-le',errors='replace')
    return raw.decode('utf-8-sig',errors='replace')
def inf_match(p,hwids,native=False):
    sections={}; sec=''
    for raw in read_inf(p).splitlines():
        line=raw.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'): sec=line[1:-1].lower(); sections.setdefault(sec,[])
        elif line and sec: sections[sec].append(line)
    version={}
    for line in sections.get('version',[]):
        if '=' in line:
            k,v=line.split('=',1);version[k.strip().lower()]=v.strip().strip('"')
    cls=version.get('class','').lower()
    if cls not in DP_CLASSES or version.get('classguid','').lower()!=DP_CLASSES[cls]: return None
    # Require explicit amd64 manufacturer models; no compatible-ID substring matching.
    model_sections=[]
    for line in sections.get('manufacturer',[]):
        if '=' not in line: continue
        tokens=[v.strip().lower() for v in line.split('=',1)[1].split(',')]
        for deco in tokens[1:]:
            if deco=='ntamd64' or deco.startswith('ntamd64.'): model_sections.append(tokens[0]+'.'+deco)
    ranked=[]; hw=[x.upper() for x in hwids]
    for sec in model_sections:
        for line in sections.get(sec,[]):
            if '=' not in line: continue
            parts=[v.strip().strip('"').upper() for v in line.split('=',1)[1].split(',')]
            if len(parts)>1 and parts[1] in hw: ranked.append(hw.index(parts[1]))
    if not ranked and not native: return None
    # Block boot-start services and class-wide filters. Device-level filters
    # written under HKR (common in audio/camera packages) are allowed.
    text='\n'.join(line for v in sections.values() for line in v)
    if re.search(r'(?im)^\s*StartType\s*=\s*(?:0x0+|0+)\s*$',text): return None
    if re.search(r'(?im)^\s*HKLM\s*,[^\n]*\b(?:UpperFilters|LowerFilters)\b',text): return None
    if any(s.startswith('classinstall32') for s in sections) and re.search(r'\b(?:UpperFilters|LowerFilters)\b',text): return None
    cats=[v for k,v in version.items() if k=='catalogfile' or k=='catalogfile.ntamd64' or k.startswith('catalogfile.ntamd64.')]
    if not cats or any(not re.fullmatch(r'[^\\/:*?"<>|]+\.cat',v,re.I) or not (p.parent/v).is_file() for v in cats): return None
    return min(ranked) if ranked else 0,[p.parent/v for v in set(cats)]
def version_tuple(value):
    value=str(value or '').strip()
    if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}',value): return None
    parts=tuple(map(int,value.split('.')))
    return parts+(0,)*(4-len(parts))
def inf_class(p):
    sec=''
    for raw in read_inf(p).splitlines():
        line=raw.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'): sec=line[1:-1].lower()
        elif sec=='version' and '=' in line:
            key,val=line.split('=',1)
            if key.strip().lower()=='class':return val.strip().strip(chr(34)).lower()
    return ''
def inf_version(p):
    sec='';value='';strings={}
    for raw in read_inf(p).splitlines():
        line=raw.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'): sec=line[1:-1].strip().lower()
        elif '=' in line:
            key,val=line.split('=',1);key=key.strip().lower()
            if sec=='version' and key=='driverver' and not value:value=val
            elif sec=='strings':strings[key]=val.strip().strip('"')
    # DriverVer may use %token% substitutions from [Strings].
    value=re.sub(r'%([^%]+)%',lambda m:strings.get(m[1].strip().lower(),m[0]),value)
    if ',' not in value:return None
    return version_tuple(value.split(',',1)[1].strip().strip('"'))
def dp_update_allowed(d):
    return d.get('Code')==0 and str(d.get('Class') or '').lower() in DP_CLASSES and bool(version_tuple(d.get('Version'))) and not RISK.search(d.get('Name') or '')
def install_dp(row,emit):
    # Re-scan so we never use a third-party archive on a device already fixed by WUA.
    device=next((d for d in catalog.scan_devices() if d.get('Instance')==row['instance']),None)
    if not device or RISK.search(device.get('Name') or '') or (device.get('Code')!=28 and not dp_update_allowed(device)): return {'outcome':'skip','message':'Пристрій від’єднаний або не дозволений для автоматичного оновлення'}
    missing=device.get('Code')==28
    current=version_tuple(device.get('Version'))
    hwids=ids(device)
    if not hwids: return {'outcome':'skip','message':'Немає точного Hardware ID'}
    with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
        base=Path(td); archive=base/'driver.zip'; unpacked=base/'package'
        if row.get('source')=='local':
            import offline
            p=offline.safe_inf(Path(row['path']))
            files=[p]
            emit('Перевірка локального INF та підпису',None)
        elif row.get('source')=='torrent':
            import offline
            p=offline.safe_inf(Path(row['torrent_inf']),Path(row['torrent_root']))
            files=[p]
            emit('Перевірка завантаженого torrent INF та підпису',None)
        elif row.get('source')=='mscab':
            import cabpackage
            archive=base/'driver.cab'
            emit('Завантаження Microsoft CAB',0)
            cabpackage.download(row['url'],archive,lambda done,total:emit('Завантаження Microsoft CAB',min(100,int(100*done/total)) if total else None))
            cabpackage.extract(archive,unpacked)
            files=(p for p in unpacked.rglob('*') if p.suffix.lower()=='.inf' and p.is_file())
        else:
            emit('Завантаження ZIP',0)
            def progress(done,total): emit('Завантаження ZIP',min(100,int(100*done/total)) if total else None)
            catalog.download_zip(row['url'],archive,progress)
            emit('Перевірка INF та підпису',None);safe_extract(archive,unpacked)
            files=(p for p in unpacked.rglob('*') if p.suffix.lower()=='.inf' and p.is_file())
        if row.get('catalog_inf'):
            files=[p for p in files if p.name.casefold()==row['catalog_inf'].casefold()]
        native=bool(device.get('NativeMatch'))
        if native:
            import driver_status
            selected,note=driver_status.choose(device,list(files))
            if not selected or selected['status'] not in ('outdated','missing') or (row.get('expected_version') and version_tuple(selected['version'])!=version_tuple(row['expected_version'])):
                return {'outcome':'skip','message':note}
            if row.get('expected_provider') and not driver_status.same_vendor(selected.get('provider'),row['expected_provider']):
                return {'outcome':'skip','message':'Виробник пакета змінився після перевірки'}
            files=[selected['path']]
        candidates=[]
        observed=version_tuple(row.get('expected_version'))
        for p in files:
            m=inf_match(p,hwids,native=native)
            v=inf_version(p)
            if not m or v is None or (observed and v!=observed):
                continue
            if missing:
                candidates.append((m[0],p,m[1]));continue
            if inf_class(p)!=str(device.get('Class') or '').lower():continue
            # Native path: Windows ranking already decided (it also covers a
            # vendor driver replacing a generic Microsoft one). Otherwise a
            # strictly newer numeric version is required.
            if native or (current is not None and v>current): candidates.append((m[0],p,m[1]))
        if not candidates: return {'outcome':'skip','message':'Не знайдено відповідного INF або новішої версії'}
        best=min(c[0] for c in candidates); winners=[c for c in candidates if c[0]==best]
        if len(winners)!=1: return {'outcome':'skip','message':'Кілька рівнозначних INF — потрібна ручна перевірка'}
        _,p,cats=winners[0]
        target_version=inf_version(p)
        for cat in cats:
            if row.get('source') in ('local','torrent') and not offline.regular(cat): return {'outcome':'skip','message':'Неприпустиме посилання CAT'}
            sig=ps('signature','-FilePath',cat)
            if not sig.get('ok'): return {'outcome':'skip','message':'Недійсний або неперевірений цифровий підпис CAT'}
        emit('Встановлення через PnPUtil',None)
        exe=Path(os.environ['SystemRoot'])/'System32/pnputil.exe'
        # Quiet native installation, without vendor EXEs, force or automatic restart.
        try:
            proc=subprocess.run([str(exe),'/add-driver',str(p),'/install'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,timeout=180,check=False)
        except subprocess.TimeoutExpired:
            return {'outcome':'error','message':'PnPUtil не завершився за 180 секунд; повторно проскануйте обладнання'}
        if proc.returncode not in (0,3010): return {'outcome':'error','message':f'PnPUtil: код {proc.returncode}'}
        # Exit code 0 can mean staged but not selected. Confirm device state, not merely command success.
        if proc.returncode==3010: return {'outcome':'skip','reboot':True,'message':'Пакет додано; перевірка після перезавантаження'}
        installed=None
        for _ in range(4):
            time.sleep(2)
            d=next((d for d in catalog.scan_devices() if d.get('Instance')==row['instance']),None)
            installed=version_tuple(d.get('Version')) if d else None
            # Confirm the device now runs exactly the package version (this also
            # covers a vendor driver whose number is lower than Microsoft's generic one).
            if d and d.get('Code')==0 and installed is not None and installed==target_version:
                import driver_status
                expected=driver_status.inf_provider(p)
                if expected and not driver_status.same_vendor(expected,d.get('Provider')):continue
                return {'outcome':'done','message':'Windows підтвердила драйвер '+'.'.join(map(str,installed))}
        if installed is not None and current is not None and installed==current:
            return {'outcome':'skip','message':'Пакет додано, але Windows залишила поточний драйвер '+'.'.join(map(str,current))}
        return {'outcome':'skip','message':'Пакет додано, але робочий драйвер не підтверджено'}
