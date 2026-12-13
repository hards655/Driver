"""Local driver pack lookup. Only extracted packages, never run installers."""
import os, sys, re, stat
from pathlib import Path
import engine
ROOT=(Path(os.environ.get('DRIVERFINDER_WRAPPER',sys.executable)).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent)/'Drivers'

def regular(p):
    try:
        s=p.lstat()
        return not p.is_symlink() and not getattr(s,'st_file_attributes',0)&0x400
    except OSError: return False

def safe_inf(p,root=None):
    root=ROOT if root is None else Path(root)
    p=Path(p)
    if not p.is_absolute(): raise ValueError('Некоректний шлях INF')
    try: rel=p.relative_to(root)
    except ValueError: raise ValueError('INF за межами локальної бази')
    if '..' in rel.parts or not regular(root): raise ValueError('Некоректний шлях бази')
    for a in (root.joinpath(*rel.parts[:i]) for i in range(1,len(rel.parts)+1)):
        if not regular(a): raise ValueError('Посилання у локальній базі заборонені')
    if p.suffix.lower()!='.inf' or not p.is_file(): raise ValueError('INF недоступний')
    return p

def build(devices,stop,emit,root=None):
    root=ROOT if root is None else Path(root)
    index={}; count=0; issues=0
    wanted={i.upper() for d in devices for i in engine.ids(d)}
    if not root.is_dir() or not regular(root): return index,count,issues
    def err(_):
        nonlocal issues
        issues+=1
    for folder,dirs,files in os.walk(root,onerror=err,followlinks=False):
        if stop(): break
        dirs[:]=[x for x in dirs if regular(Path(folder)/x)]
        for f in files:
            if stop(): break
            if not f.lower().endswith('.inf'):continue
            p=Path(folder)/f
            try:
                safe_inf(p,root);count+=1
                if p.stat().st_size>8*1024*1024: raise ValueError('INF too large')
                raw=engine.read_inf(p)
                # Candidate IDs must be complete comma-delimited model fields.
                found=set(re.findall(r'(?im),\s*"?([A-Z0-9_.-]+\\[A-Z0-9_&.+{}#\\-]+)"?(?=\s*[,;\r\n]|\s*$)',raw.upper())) & wanted
                if found:
                    ver=engine.inf_version(p)
                    if ver and engine.inf_match(p,list(found)):
                        for h in found:
                            if engine.inf_match(p,[h]):index.setdefault(h,[]).append((p,ver))
            except (OSError,ValueError): issues+=1
            if count%100==0:emit(count)
    emit(count)
    return index,count,issues

def candidate(d,index):
    if engine.RISK.search(d.get('Name') or '') or not d.get('Instance'):return None,'Критичний або невідомий пристрій'
    missing=d.get('Code')==28
    if not missing and not engine.dp_update_allowed(d):return None,'Клас або стан потребує ручної перевірки'
    current=engine.version_tuple(d.get('Version')); hwids=engine.ids(d)
    for i,h in enumerate(hwids):
        options=[]
        for p,v in index.get(h.upper(),[]):
            if not missing and v<=current:continue
            if not missing and engine.inf_class(p)!=str(d.get('Class') or '').lower():continue
            options.append((p,v))
        if options:
            highest=max(v for p,v in options); best=list(dict.fromkeys(p for p,v in options if v==highest))
            if len(best)!=1:return None,'Кілька рівнозначних локальних INF'
            return (best[0],highest,h),'Локальний пакет; підпис перевіряється перед встановленням'
    return None,'Новіший сумісний INF не знайдено'
