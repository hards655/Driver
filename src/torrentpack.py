"""Selective official DriverPack torrent transport; never execute pack contents."""
import hashlib, os, re, subprocess, tempfile, time, zipfile, io
from pathlib import Path
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

TORRENTS=('https://dl.driverpack.io/DriverPack_Update.torrent',
          'https://dl.drp.su/DriverPack_Update.torrent',
          'https://dl.driverpack.io/DriverPack-Offline.torrent')
ARIA_URL='https://github.com/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip'
ARIA_SHA='67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288'
MAX_META=16*1024**2
MAX_PACK=2*1024**3
MAX_SELECTED=1024**3
RESERVED=re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(\.|$)',re.I)

def safe_component(s):
    if not isinstance(s,str) or not s or len(s)>180 or s in ('.','..') or s.endswith(('.', ' ')) or RESERVED.match(s) or re.search(r'[\\/<>:"|?*\x00-\x1f]',s):
        raise ValueError('Небезпечний шлях в архіві')
    return s

def parts(path):
    if not isinstance(path,str) or len(path)>700:raise ValueError('Некоректний шлях')
    return tuple(safe_component(x) for x in path.replace('\\','/').split('/'))

def decode(data):
    """Strict bounded bencode parser; canonical dictionary keys prevent alias ambiguity."""
    pos=0;nodes=0
    def item(depth):
        nonlocal pos,nodes
        nodes+=1
        if depth>32 or nodes>500000 or pos>=len(data):raise ValueError('Некоректний torrent')
        c=data[pos:pos+1]
        if c==b'i':
            end=data.find(b'e',pos+1)
            if end<0 or end-pos>24:raise ValueError('Некоректне число torrent')
            raw=data[pos+1:end]
            if not re.fullmatch(rb'0|-?[1-9][0-9]*',raw):raise ValueError('Некоректне число torrent')
            pos=end+1;return int(raw)
        if c in (b'd',b'l'):
            pos+=1;out={} if c==b'd' else [];prev=None
            while pos<len(data) and data[pos:pos+1]!=b'e':
                v=item(depth+1)
                if c==b'd':
                    if not isinstance(v,bytes) or (prev is not None and v<=prev):raise ValueError('Некоректний ключ torrent')
                    prev=v;out[v]=item(depth+1)
                else:out.append(v)
            if pos>=len(data):raise ValueError('Неповний torrent')
            pos+=1;return out
        end=data.find(b':',pos,min(len(data),pos+14))
        if end<0:raise ValueError('Некоректний рядок torrent')
        raw=data[pos:end]
        if not re.fullmatch(rb'0|[1-9][0-9]*',raw):raise ValueError('Некоректний рядок torrent')
        n=int(raw);pos=end+1
        if n>MAX_META or pos+n>len(data):raise ValueError('Неповний torrent')
        v=data[pos:pos+n];pos+=n;return v
    out=item(0)
    if pos!=len(data) or not isinstance(out,dict):raise ValueError('Некоректні метадані torrent')
    return out

def encode(value):
    if type(value)==int:return b'i'+str(value).encode()+b'e'
    if isinstance(value,bytes):return str(len(value)).encode()+b':'+value
    if isinstance(value,list):return b'l'+b''.join(map(encode,value))+b'e'
    if isinstance(value,dict):return b'd'+b''.join(encode(k)+encode(value[k]) for k in sorted(value))+b'e'
    raise ValueError('Некоректний тип torrent')

def txt(value):
    if not isinstance(value,bytes):raise ValueError('Некоректне ім’я torrent')
    return safe_component(value.decode('utf-8'))

class BudgetExceeded(ValueError):
    """Do not fall back to other transports after exceeding a user-approved budget."""

def select(data,pack,zip_only=False):
    if zip_only:
        safe_component(pack)
        if not pack.lower().endswith('.zip'):raise ValueError('Некоректна назва ZIP')
    elif not re.fullmatch(r'DP_[A-Za-z0-9_-]+\.7z',pack or '',re.I):raise ValueError('Некоректна назва пакета')
    meta=decode(data);info=meta.get(b'info')
    if not isinstance(info,dict):raise ValueError('Відсутня секція info')
    root=txt(info[b'name'])
    if b'name.utf-8' in info and txt(info[b'name.utf-8'])!=root:raise ValueError('Неоднозначна назва torrent')
    files=info.get(b'files');found=[];seen=set();total=0
    if files is None:files=[{b'path':[info[b'name']],b'length':info.get(b'length')}];root=None
    if not isinstance(files,list) or not 0<len(files)<=50000:raise ValueError('Некоректний список torrent')
    for idx,entry in enumerate(files,1):
        if not isinstance(entry,dict) or b'l' in entry.get(b'attr',b''):raise ValueError('Спеціальний файл torrent')
        path=entry.get(b'path');n=entry.get(b'length')
        if not isinstance(path,list) or not path or len(path)>20 or type(n)!=int or n<0:raise ValueError('Некоректний запис torrent')
        names=tuple(txt(x) for x in path)
        if b'path.utf-8' in entry and tuple(txt(x) for x in entry[b'path.utf-8'])!=names:raise ValueError('Неоднозначний шлях torrent')
        full=((root,) if root else ())+names
        key=tuple(x.casefold() for x in full)
        if key in seen:raise ValueError('Дублікат шляху torrent')
        seen.add(key);total+=n
        if names[-1].casefold()==pack.casefold():found.append((idx,full,n))
    if any(k[:i] in seen for k in seen for i in range(1,len(k))):raise ValueError('Конфлікт шляхів torrent')
    piece=info.get(b'piece length');hashes=info.get(b'pieces')
    if type(piece)!=int or not 0<piece<=32*1024**2 or not isinstance(hashes,bytes) or len(hashes)!=20*((total+piece-1)//piece) or total>1024**4:
        raise ValueError('Некоректні хеші частин torrent')
    if zip_only and len(files)!=1:raise ValueError('Очікується торрент одного ZIP, не повна колекція')
    if len(found)!=1:raise ValueError('Точний пакет '+pack+' відсутній або неоднозначний у torrent')
    idx,path,n=found[0]
    if not 0<n<=MAX_PACK:raise ValueError('Пакет перевищує ліміт 2 ГіБ')
    # Drop web seeds (untrusted arbitrary HTTP fetches). Preserve canonical info
    # bytes / info hash. Only trackers and P2P transport remain.
    meta.pop(b'url-list',None);meta.pop(b'httpseeds',None)
    return idx,path,n,encode(meta)

class Redirect(HTTPRedirectHandler):
    def __init__(self,hosts):self.hosts=hosts
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        if u.scheme!='https' or u.hostname not in self.hosts or u.username or u.password or u.port not in (None,443):
            raise HTTPError(req.full_url,code,'Blocked redirect',headers,fp)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def get(url,hosts,limit,stop):
    request=Request(url,headers={'User-Agent':'DriverFinder/3.0-alpha.4','Accept-Encoding':'identity'})
    data=bytearray()
    with build_opener(Redirect(hosts)).open(request,timeout=15) as r:
        while True:
            if stop():raise RuntimeError('Зупинено')
            b=r.read(128*1024)
            if not b:break
            data.extend(b)
            if len(data)>limit:raise ValueError('Ліміт розміру завантаження')
    return bytes(data)

def metadata(pack,stop):
    local=os.environ.get('DF_DRIVERPACK_TORRENT')
    if local:
        p=Path(local)
        if p.stat().st_size>MAX_META:raise ValueError('Torrent завеликий')
        return select(p.read_bytes(),pack)
    errors=[];blocked=set()
    for url in TORRENTS:
        if stop():raise RuntimeError('Зупинено')
        host=urlsplit(url).hostname
        if host in blocked:continue
        try:return select(get(url,{'dl.driverpack.io','dl.drp.su'},MAX_META,stop),pack)
        except Exception as e:
            if isinstance(e,HTTPError) and e.code in (403,429):raise
            errors.append(str(e)[:140])
    raise RuntimeError('DriverPack torrent недоступний: '+'; '.join(errors))

def aria(root,stop):
    raw=get(ARIA_URL,{'github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'},12*1024**2,stop)
    if hashlib.sha256(raw).hexdigest()!=ARIA_SHA:raise ValueError('SHA256 aria2 не збігається')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=[x for x in z.infolist() if x.filename.replace('\\','/').split('/')[-1]=='aria2c.exe']
        if len(entries)!=1 or not 0<entries[0].file_size<=32*1024**2:raise ValueError('Некоректний пакет aria2')
        exe=root/'aria2c.exe';exe.write_bytes(z.read(entries[0]))
    return exe

def zip_torrent_url(url):
    import catalog
    if not isinstance(url,str) or not catalog.allowed(url,True):raise ValueError('Неприпустима адреса ZIP')
    u=urlsplit(url)
    if u.query or u.fragment:raise ValueError('Неприпустима адреса ZIP')
    # Reject encoded traversal, escaped separators, Windows special names and ADS.
    for component in u.path.split('/')[1:]:
        decoded=unquote(component)
        safe_component(decoded)
        if '%' in decoded:raise ValueError('Неоднозначний шлях ZIP')
    return url+'.torrent',safe_component(unquote(u.path.rsplit('/',1)[-1]))

def zip_metadata(url,stop):
    torrent_url,filename=zip_torrent_url(url)
    return select(get(torrent_url,{'dl.driverpack.io','dl.drp.su'},MAX_META,stop),filename,zip_only=True)

def download(root,pack,stop,charge,emit):
    return download_selection(root,metadata(pack,stop),pack,stop,charge,emit)

def download_selection(root,selection,pack,stop,charge,emit,deadline_seconds=1800):
    idx,path,n,raw=selection
    charge(n) # reserve budget BEFORE fetching any pieces
    torrent=root/'selection.torrent';torrent.write_bytes(raw)
    exe=aria(root,stop);destination=root/'download';destination.mkdir()
    args=[str(exe),'--no-conf=true','--enable-rpc=false','--check-integrity=true','--seed-time=0',
          '--bt-stop-timeout=90','--bt-enable-lpd=false','--enable-dht6=false',
          '--dht-file-path='+str(root/'dht.dat'),'--bt-remove-unselected-file=true',
          '--file-allocation=none','--auto-file-renaming=false','--allow-overwrite=false',
          '--quiet=true','--max-tries=2','--select-file='+str(idx),'--dir='+str(destination),str(torrent)]
    emit('BitTorrent · '+pack)
    proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          cwd=root,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    deadline=time.monotonic()+deadline_seconds
    try:
        while proc.poll() is None:
            if stop() or time.monotonic()>deadline:raise RuntimeError('BitTorrent зупинено або вичерпано час')
            time.sleep(.5)
        if proc.returncode:raise RuntimeError('BitTorrent: aria2 код '+str(proc.returncode))
    finally:
        if proc.poll() is None:
            proc.kill();proc.wait()
    import offline
    result=destination.joinpath(*path)
    if not all(offline.regular(destination.joinpath(*path[:i])) for i in range(1,len(path)+1)) or not result.is_file() or result.stat().st_size!=n:
        raise ValueError('Вибраний архів не завантажено повністю')
    return result

def extract(archive,root,meta):
    import py7zr
    expected=parts(meta['directory']);inf=safe_component(meta['inf'])
    if not inf.lower().endswith('.inf'):raise ValueError('Некоректний INF')
    want=tuple(x.casefold() for x in expected);selected=[];seen=set();total=0;selected_size=0;matches=[]
    with py7zr.SevenZipFile(archive,'r') as z:
        if z.needs_password():raise ValueError('Зашифрований 7z не підтримується')
        entries=z.list()
        if len(entries)>100000:raise ValueError('Забагато записів 7z')
        for e in entries:
            p=parts(e.filename.rstrip('/\\'));key=tuple(x.casefold() for x in p)
            if key in seen or e.is_symlink or not (e.is_directory or e.is_file):raise ValueError('Спеціальний або дубльований запис 7z')
            seen.add(key)
            if not e.is_file:continue
            n=e.uncompressed
            if type(n)!=int or n<0:raise ValueError('Некоректний розмір 7z')
            total+=n
            if total>16*1024**3:raise ValueError('Ліміт розпакування 7z')
            if key[:len(want)]==want:
                selected.append(e.filename);selected_size+=n
                if key==want+(inf.casefold(),):matches.append(p)
        if len(matches)!=1 or not selected or len(selected)>12000 or selected_size>MAX_SELECTED:
            raise ValueError('Точний INF або допустимий каталог у 7z не підтверджено')
        root.mkdir()
        z.extract(path=root,targets=selected,recursive=False)
    import offline
    for name in selected:
        p=parts(name);path=root.joinpath(*p)
        if not path.is_file() or not all(offline.regular(root.joinpath(*p[:i])) for i in range(1,len(p)+1)):
            raise ValueError('Неприпустимий розпакований файл')
    actual=root.joinpath(*matches[0])
    offline.safe_inf(actual,root)
    return actual

def extract_zip(archive,root,meta):
    """ZIP is already one driver package; require the exact catalog INF."""
    import engine,offline
    name=safe_component(meta['inf'])
    if not name.lower().endswith('.inf'):raise ValueError('Некоректний INF')
    engine.safe_extract(archive,root)
    matches=[p for p in root.rglob('*') if p.is_file() and p.name.casefold()==name.casefold()]
    if len(matches)!=1:raise ValueError('Точний INF у ZIP відсутній або неоднозначний')
    return offline.safe_inf(matches[0],root)

def direct_zip(url,root,stop,charge,emit):
    import catalog
    zip_torrent_url(url) # same strict URL validation for HTTPS
    dest=root/'driver.zip'
    reserved=0
    def progress(done,total):
        nonlocal reserved
        if stop():raise RuntimeError('Зупинено')
        required=max(done,total)
        if required>MAX_PACK:raise ValueError('ZIP перевищує ліміт 2 ГіБ')
        if required>reserved:
            charge(required-reserved);reserved=required
    emit('Резервне завантаження ZIP через HTTPS')
    catalog.download_zip(url,dest,progress)
    return dest

def transport_fallback(exc,stop):
    if stop() or isinstance(exc,BudgetExceeded):raise exc
    # Do not use fallback to evade access restrictions or rate limits.
    if isinstance(exc,HTTPError) and exc.code in (403,429):raise exc

def prepare(meta,stop,charge,emit):
    """Prefer a small ZIP torrent, then HTTPS ZIP, then exact 7z collection file.
    The verified package is reused by PnPUtil. Never fall back after an INF or
    archive integrity rejection; only switch on failed transport.
    """
    temp=tempfile.TemporaryDirectory(prefix='df-torrent-',ignore_cleanup_errors=True)
    try:
        root=Path(temp.name);target=root/'package'
        archive=None;is_zip=False;errors=[]
        url=meta.get('zip') or ''
        if url:
            try:
                _,name=zip_torrent_url(url)
                selection=zip_metadata(url,stop)
                folder=root/'zip-torrent';folder.mkdir()
                archive=download_selection(folder,selection,name,stop,charge,emit,deadline_seconds=180)
                is_zip=True
            except Exception as e:
                transport_fallback(e,stop)
                errors.append('ZIP torrent: '+str(e)[:180])
                emit('ZIP torrent недоступний; перевіряємо HTTPS')
            if archive is None:
                try:
                    folder=root/'https';folder.mkdir()
                    archive=direct_zip(url,folder,stop,charge,emit)
                    is_zip=True
                except Exception as e:
                    transport_fallback(e,stop)
                    errors.append('HTTPS ZIP: '+str(e)[:180])
        if archive is None:
            if not meta.get('pack') or not meta.get('directory'):
                raise RuntimeError('Пакет недоступний: '+'; '.join(errors))
            if errors:emit('ZIP недоступний; вибираємо точний 7z з DriverPack torrent')
            folder=root/'pack-torrent';folder.mkdir()
            archive=download(folder,meta['pack'],stop,charge,emit)
        if stop():raise RuntimeError('Зупинено')
        if is_zip:
            emit('Розпакування ZIP та перевірка точного INF')
            inf=extract_zip(archive,target,meta)
        else:
            emit('Розпакування лише вибраного каталогу 7z')
            inf=extract(archive,target,meta)
        if stop():raise RuntimeError('Зупинено')
        return temp,target,inf
    except BaseException:
        temp.cleanup();raise
