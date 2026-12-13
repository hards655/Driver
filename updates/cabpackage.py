"""Download one public Microsoft CAB and extract via a restricted SetupAPI callback."""
import ctypes as c,json,html,re
from ctypes import wintypes as w
from transfer import ShortDownload, retry_download
from pathlib import Path
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
import mscatalog

HOSTS={'download.windowsupdate.com','www.download.windowsupdate.com','catalog.s.download.windowsupdate.com','catalog.sf.dl.delivery.mp.microsoft.com'}
MAX=512*1024**2
def allowed(url):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and u.hostname in HOSTS and not u.username and not u.password and u.port in (None,443) and u.path.lower().endswith('.cab')
    except (ValueError,TypeError):return False
class Redirect(HTTPRedirectHandler):
    def __init__(self,validator):self.validator=validator
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not self.validator(newurl):raise ValueError('Стороннє перенаправлення CAB')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def links(raw):
    urls=[]
    for value in re.findall(r"downloadInformation\[\d+\]\.files\[\d+\]\.url\s*=\s*['\"]([^'\"]+)['\"]",raw,re.I):
        value=html.unescape(value)
        if value.startswith('http://'):value='https://'+value[7:]
        if allowed(value) and value not in urls:urls.append(value)
    return urls
def resolve(guid):
    if not isinstance(guid,str) or not re.fullmatch(mscatalog.UUID,guid,re.I):raise ValueError('Некоректний UpdateID')
    url='https://'+mscatalog.HOST+'/DownloadDialog.aspx'
    body=urlencode({'updateIDs':json.dumps([{'size':0,'updateID':guid,'uidInfo':guid}])}).encode()
    with build_opener(Redirect(lambda u:u==url)).open(Request(url,data=body,headers={'User-Agent':'DriverFinder/0.7.18','Content-Type':'application/x-www-form-urlencoded'}),timeout=20) as r:
        raw=r.read(2*1024**2+1)
        if len(raw)>2*1024**2:raise ValueError('Завелика відповідь Microsoft')
    urls=links(raw.decode('utf-8',errors='replace'))
    if len(urls)!=1:raise ValueError('Microsoft Catalog: потрібен один однозначний CAB; знайдено '+str(len(urls)))
    return urls[0]
def download(url,dest,progress):
    import aria_download
    if not allowed(url):
        raise ValueError('Недозволений CAB URL')
    if aria_download.CLIENT.is_file():
        def open_cab(headers):
            return build_opener(Redirect(allowed)).open(Request(url, headers=headers), timeout=30)
        def valid_cab(path):
            with path.open('rb') as stream:
                return stream.read(4) == b'MSCF'
        return aria_download.download(dest, open_cab, MAX, valid_cab, progress)
    return retry_download(lambda: _download_once(url,dest,progress))

def _download_once(url,dest,progress):
    if not allowed(url):raise ValueError('Недозволений CAB URL')
    dest=Path(dest);part=dest.with_name(dest.name+'.part')
    if dest.exists(): raise FileExistsError(dest)
    created=False
    try:
        with build_opener(Redirect(allowed)).open(Request(url,headers={'User-Agent':'DriverFinder/0.7.18'}),timeout=30) as r,part.open('xb') as f:
            created=True
            total=int(r.headers.get('Content-Length') or 0)
            first=r.read(4)
            if len(first)<4: raise ShortDownload('Неповний заголовок пакета')
            if first!=b'MSCF':raise ValueError('Відповідь не є CAB')
            f.write(first);done=4;progress(done,total)
            while True:
                chunk=r.read(256*1024)
                if not chunk:break
                done+=len(chunk)
                if done>MAX or total>MAX:raise ValueError('CAB перевищує 512 МБ')
                f.write(chunk);progress(done,total)
            if total and done!=total:raise ShortDownload('Неповне завантаження CAB')
        part.rename(dest)
    finally:
        if created:part.unlink(missing_ok=True)

def member_path(name):
    parts=name.replace('\\','/').split('/')
    reserved=re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(\.|$)',re.I)
    if not parts or any(not x or x in ('.','..') or x.endswith(('.', ' ')) or reserved.match(x) or re.search(r'[<>:"|?*\x00-\x1f]',x) for x in parts):
        raise ValueError('Небезпечний шлях у CAB')
    return parts

def extract(archive,dest):
    dest=Path(dest).resolve();dest.mkdir();seen=set();total=0;failure=[]
    class File(c.Structure):
        _fields_=[('name',w.LPCWSTR),('size',w.DWORD),('error',w.DWORD),('date',w.WORD),('time',w.WORD),('attr',w.WORD),('target',w.WCHAR*260)]
    class Paths(c.Structure):
        _fields_=[('target',w.LPCWSTR),('source',w.LPCWSTR),('error',w.UINT),('flags',w.DWORD)]
    callback_type=c.WINFUNCTYPE(w.UINT,c.c_void_p,w.UINT,c.c_size_t,c.c_size_t)
    @callback_type
    def callback(ctx,event,a,b):
        nonlocal total
        try:
            if event==0x12:raise ValueError('Багатотомний CAB не підтримується')
            if event==0x13:
                error=Paths.from_address(a).error
                if error:raise OSError(error,'Помилка розпакування CAB')
                return 0
            if event!=0x11:return 0
            item=File.from_address(a);parts=member_path(item.name)
            key='/'.join(parts).casefold();total+=item.size
            if key in seen or len(seen)>=12000 or total>3*1024**3 or item.attr&0x400:raise ValueError('CAB: ліміт або небезпечний запис')
            seen.add(key)
            target=dest.joinpath(*parts)
            if len(str(target))>=260 or target.exists():raise ValueError('CAB: неприпустимий цільовий шлях')
            target.parent.mkdir(parents=True,exist_ok=True);item.target=str(target)
            return 1 # FILEOP_DOIT
        except Exception as e:
            failure.append(str(e))
            return 0 if event==0x11 else 13
    api=c.WinDLL('setupapi',use_last_error=True).SetupIterateCabinetW
    api.argtypes=[w.LPCWSTR,w.DWORD,callback_type,c.c_void_p];api.restype=w.BOOL
    ok=api(str(archive),0,callback,None)
    if failure:raise ValueError(failure[0])
    if not ok:raise c.WinError(c.get_last_error())
